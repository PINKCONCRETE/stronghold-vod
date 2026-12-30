"""Integrate source-gated rechecks with the inventory and verify them on export."""
from __future__ import annotations

from . import prep_source_bench, prep_source_decision as rules, prep_source_probe
from .prep_tray_layout import pitch


def _apply(book, q, view, hit, *, flag="source_recheck"):
    origin, tier, name = hit["origin"], hit["tier"], hit["name"]
    if hit["kind"] == "steady":
        return dict(name=name, origin=origin, basis="rack_steady", applied=False, flags=[flag])
    if hit["kind"] == "order":
        change = dict(tier=tier, before=hit["left"], after=hit["right"])
        action = dict(q, name=name, origin=origin, dest=hit["dest"])
        result = book.reorder(action, dict(reorder=change), q["t_s"])
        result["verb"] = "item_reorder"
    else:
        old, new = hit["bars"]
        layout = hit["layout"]
        proof = dict(supported=True, target=hit["target"], slot=hit["dest"], item_tier=tier,
                     removed_x=layout+int(origin[1:])*pitch(layout), consumable=hit["kind"] == "consume",
                     before=old["count"], after=new["count"])
        action = dict(q, name=name, target_name=hit["target"])
        left = dict(view["before"], shelf=hit["left"], layout=layout)
        result = book.equip(action, dict(loadout=proof), dict(view, before=left), q["t_s"])
    if not result["applied"] or result.get("origin") != origin:
        raise ValueError("Incompatible source recheck")
    result["flags"].append(flag)
    return result


def recover(reader, history, book, row, events, index, items, view, before, rolls):
    q = events[index]
    if not rules.eligible(q, items.get(q["id"])):
        return
    rule = view.get("item_rule")
    name = q["name"]
    if not rule or book.items.get(name) != rule[0]:
        return
    options = history.options(q, name, before, rule)
    if not options:
        return
    prior = history.steps
    for first in range(rules.fragments(events, index, prior, items), index+1):
        if any(s["basis"] != "unverified_item" for s in prior[first:]):
            continue
        data = prep_source_probe.capture(reader, row, events, first, index, cash=rule[1] == 0)
        hit = rules.decide(row, events, first, index, items, rule, before, options, data, prior, rolls)
        if not hit:
            continue
        if hit["kind"] in ("gain", "consume"):
            target = hit["target"]
            pose = view["before"]["names"].get(hit["dest"], {})
            if book.tiers.get(target) != hit["bars"][0]["tier"] or pose.get("name") not in (None, target):
                continue
        outcome = _apply(book, q, view, hit)
        outcome["source_review"] = dict(samples=data, result=hit)
        # The historical records are retained even if the drag changed nothing
        # for several seconds. Only the event at release can carry a command.
        for step in prior[first:]:
            step.pop("item_issue", None)
            step.update(basis="item_continuation", source_part=q["id"])
        return outcome


def _bound(s, hit):
    src, dst, kind = hit["origin"], hit.get("dest"), hit["kind"]
    before, after = s["before"], s["after"]
    if (s.get("name") != hit["name"] or s.get("origin") != src or s.get("dest") != dst
            or s["applied"] != (kind != "steady")):
        return False
    if kind == "steady":
        return (s["basis"] == "rack_steady" and not s.get("ref")
                and (src not in before or before[src] == after.get(src)))
    ref = s.get("ref")
    if not ref or src in before and before[src]["ref"] != ref:
        return False
    if hit["source"] == "receipt" and not s["item_source"].get("linked"):
        return False
    if hit["source"] == "other_copy" and any(
            after.get(v["slot"], {}).get("ref") != v["ref"] for v in s["item_source"]["items"]):
        return False
    if kind == "order":
        if (s.get("verb") != "item_reorder" or after.get(dst, {}).get("ref") != ref
                or after[dst]["name"] != hit["name"] or after[dst]["tier"] != hit["tier"]):
            return False
        peer = hit["left"][int(dst[1:])]
        if not peer:
            return s["basis"] == "shelf_move" and src not in after and not s.get("peer")
        return (s["basis"] == "shelf_swap" and s.get("peer") and s["peer"] != ref
                and s["peer"] == after.get(src, {}).get("ref") and after[src]["tier"] == peer
                and (dst not in before or before[dst]["ref"] == s["peer"]))
    unit = after.get(dst, {})
    if (unit.get("ref") != hit["target_ref"] or s.get("target_ref") != hit["target_ref"]
            or s.get("target") != hit["target"] or unit.get("name") != hit["target"]
            or any(v["ref"] == ref for v in after.values())):
        return False
    old, new = before[dst].get("gear", []), unit.get("gear", [])
    if kind == "consume":
        return s["basis"] == "consumed" and old == new
    if hit.get("history_gap"):
        old = [None]*hit["bars"][0]["count"]
    refill_tier = hit["right"][int(src[1:])] if hit.get("source") == "visual" else hit["tier"]
    return (s["basis"] == "equipped" and new and new[:-1] == old and new[-1]["ref"] == ref
            and new[-1]["name"] == hit["name"] and (not hit["refill"] or
                after.get(src, {}).get("tier") == refill_tier and after[src]["ref"] != ref))


def validate(row, events, ledger, items):
    from . import prep_item_followup
    steps = ledger["steps"]
    parts = {}
    for i, s in enumerate(steps):
        prep_source_bench.validate(row, events, steps, i)
        prep_item_followup.validate(row, events, i, ledger, items)
        proof = s.get("source_review")
        if bool(proof) != ("source_recheck" in s.get("flags", [])):
            raise ValueError("Missing source recheck")
        if not proof:
            continue
        result = proof["result"]
        first = i-len(result["parts"])
        rule = (s["evidence"] or {}).get("item_rule")
        hit = rules.decide(row, events, first, i, items, rule, s["before"], s.get("item_source"),
                           proof["samples"], steps[:i], ledger.get("rolls"))
        if not hit or hit != result or not _bound(s, hit):
            raise ValueError("Equipment decision unsupported by source, contact or outcome")
        for part in hit["parts"]:
            if part in parts:
                raise ValueError("Reused an item drag fragment")
            parts[part] = s["id"]
    for s in steps:
        owner = parts.get(s["id"])
        if (s.get("source_part") != owner or (s["basis"] == "item_continuation") != bool(owner)
                or owner and (s["applied"] or s.get("source_review") or s.get("ref"))):
            raise ValueError("Orphan or applied item drag fragment")


def markers(step, steps):
    """Jump targets for local review. Keep the full numerical samples in the ledger."""
    if step.get("item_landing"):
        times = step["item_landing"]["plan"]["times"]
        yield ["移位前干员", times[0]]
        yield ["物品遮挡中", times[2]]
        yield ["落点再现", times[3]]
    if step.get("source_part"):
        yield ["连续拖动 · 松手", steps[step["source_part"]]["t_s"]]
    if step.get("item_followup"):
        hit = step["item_followup"]["result"]
        yield ["物品名称", hit["title_times"][-1]]
        if panel := hit.get("dialog"):
            if panel["mark"]:
                yield ["选中替换项", panel["mark"]["times"][-1]]
            yield ["替换窗关闭前", hit["closed"]]
    elif step.get("source_review"):
        hit = step["source_review"]["result"]
        source = step["item_source"]
        for v in source["items"]:
            yield ["物品来源 · "+v["source"], v["t"]]
        for v in source["pools"]:
            yield ["层数 · "+v["source"], v["t"]]
    else:
        return
    yield ["物品栏 · 操作前", hit["times"][0]]
    yield ["拿起位置", hit["press"][-1]]
    if hit.get("hover"):
        yield ["装备栏悬停", hit["hover"]["times"][-1]]
    if hit.get("drop"):
        yield ["物品栏落点", hit["drop"][-1]]
    if hit.get("wallet"):
        cash = hit["wallet"]
        yield ["资金变化前", cash["times"][0]]
        if hit.get("amount"):
            yield ["币值", hit["amount"]["icons"][-1]]
        yield ["资金复核", cash["times"][1]]
        if cash["refresh"]:
            yield ["后续刷新", cash["refresh"]["times"][-1]]
    yield ["物品栏 · 操作后", hit["times"][-1]]
