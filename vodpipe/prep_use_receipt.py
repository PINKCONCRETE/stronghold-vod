"""A confirmed choice or a linked promotion can outlast the original drop.

Bound the extra shelf reads by the next independent gesture. Never add a
second promotion, infer a click from a reward alone or treat a shop effect
as a paid refresh.
"""
from __future__ import annotations

from .io import field_id
from .prep_contacts import window
from .prep_rack import _pickup, _stable
from .prep_rack_probe import endpoints
from .prep_replace_check import _occupied, _pointed, marked

COPY = "拟态物质"
STAFF = "人事部记录"


def _promotion(row, q, slots, name, slot, tier, limit):
    group = [v for v in row["automatic"] if v["action"] == "promote" and v["proof"].get("cause") == q["id"]]
    if len(group) != 1 or q["action"] != "equip" or q.get("target_name") != name:
        return
    m, = group
    p = m["proof"]
    cells = set((p.get("before") or {}).get("slots", []))
    final = (p.get("after") or {}).get("slots", [])
    normal = {k for k, c in slots.items() if c["name"] == name and not c.get("elite") and not k.startswith("t")}
    if (p.get("source") != "item_drag" or p.get("item") != COPY or p.get("required") != 3
            or not p.get("grant") or p["grant"] != q["proof"].get("result")
            or m["name"] != name or m["t_s"] != limit or not 0 < limit-q["t_s"] < 2.5
            or cells != normal or len(cells) != 2 or slot not in cells or len(final) != 1
            or len({slots[k]["ref"] for k in cells}) != 2 or any(slots[k]["tier"] != tier for k in cells)):
        return
    reward = [v for v in row["actions"] if v["id"] == p["grant"] and v["action"] == "reward"
              and v.get("parent") == m["id"] and v["before_s"] == limit and v["t_s"] > limit]
    if len(reward) != 1:
        return
    stop = min([row["t"]]+[window(v)[0] for v in row["actions"]+row["automatic"]
                           if v["id"] not in (q["id"], m["id"]) and v["t_s"] > q["t_s"]])
    seen = [v for v in row["sightings"] if v["name"] == name and v["tier"] == tier and v["hits"] >= 2]
    start = window(q)[0]
    before = [v for v in seen if start-.8 < v["t"] < start]
    after = [v for v in seen if limit <= v["t"] < min(limit+1.35, stop) and v["start"] > q["t_s"]]
    if {v["slot"] for v in before} == cells and {v["slot"] for v in after} == set(final):
        return dict(merge=m["id"], grant=p["grant"], survivor=final[0], sight=min(v["t"] for v in after),
                    stop=min(stop, limit+.5))


def _shop(row, q, name, release, limit):
    start = window(q)[0]
    changes = [v for v in row["actions"] if v["action"] == "refresh" and q["t_s"] < v["t_s"] < limit]
    buys = [v for v in row["actions"] if v["action"] == "buy" and v["t_s"] == limit and v.get("name") == name]
    if len(changes) != 1 or len(buys) != 1:
        return
    change, = changes
    buy, = buys
    signal = change["proof"].get("trigger") or {}
    old = change.get("before") or {}
    at = change["after_s"]
    if (change.get("payment") != "unknown" or not 0 < release-q["t_s"] < 3
            or not 0 < at-release <= .7 or not 0 < start-change["before_s"] <= .45
            or signal.get("changed_slots") != list(range(6)) or signal.get("matched") is not False
            or signal.get("gold_delta") != 0 or signal.get("free_delta") != 0
            or not old or old.get("free") != 0 or type(old.get("gold")) is not int
            or old != change.get("after") or buy.get("before") != old
            or not at+.18 < buy["before_s"] < at+1.35
            or any(v["id"] not in (q["id"], change["id"], buy["id"])
                   and q["t_s"] < v["t_s"] < limit for v in row["actions"]+row["automatic"])):
        return
    return dict(roll=change["id"], observed=at, buy=buy["id"], stop=buy["before_s"])


def plan(row, q, gear, view, slots, limit):
    if (q.get("name") not in (COPY, STAFF) or not gear or gear["id"] != q["id"]
            or gear.get("name") != q["name"] or q["proof"].get("name_frames", 0) < 3
            or set(q["flags"])-{"copy_target_inferred", "item_result_unseen"}
            or set(gear["flags"])-{"replacement_unconfirmed", "item_result_unseen"}
            or tuple(view.get("item_rule") or ()) != (5, 0)):
        return
    h, dialog = gear.get("hover") or {}, gear.get("dialog")
    slot = h.get("slot")
    target = slots.get(slot) or {}
    name, tier = target.get("name"), target.get("tier")
    if (not name or not tier or not target.get("ref") or h.get("prior_name") not in (None, name)
            or q.get("target_name") not in (None, name) or h["t"]-h["start"] < .05
            or not 0 <= q["t_s"]-h["t"] <= (.2 if dialog else .12) or h["full"] != bool(dialog)):
        return
    result = dict(slot=slot, name=name, tier=tier, target_ref=target["ref"], release=q["t_s"])
    if dialog:
        extra = view.get("replacement") or {}
        mark = marked((extra.get("check") or {}).get("controls", []))
        click = _pointed(extra.get("samples", []), mark) if mark else None
        options, old = dialog["options"], target.get("gear", [])
        if (not click or dialog.get("pointer") not in (None, click["idx"]) or dialog.get("target") != name
                or not q["t_s"] < dialog["start"] <= click["times"][0] <= dialog["t"]+.34
                or not click["times"][-1] < mark["times"][-1] < limit
                or len(old) != 2 or not any(old) or len(options) != 2 or not all(options)
                or any(v and v["name"] != opt for v, opt in zip(old, options))):
            return
        result.update(release=mark["times"][-1], click=click, mark=mark, options=options)
    elif h.get("prior_name") != name or h.get("pocket") != 0 or target.get("gear"):
        return
    if q["name"] == COPY:
        if not slot.startswith("h") or target.get("elite"):
            return
        evidence = _promotion(row, q, slots, name, slot, tier, limit)
    else:
        if not dialog or q["action"] != "item_drag" or q["proof"].get("result"):
            return
        evidence = _shop(row, q, name, result["release"], limit)
    if evidence and result["release"] < evidence["stop"]:
        return dict(result, **evidence)


def assess(row, q, gear, view, slots, data, lower, limit):
    plan_data = plan(row, q, gear, view, slots, limit)
    if not plan_data:
        return
    release, start = plan_data["release"], window(q)[0]
    a, b = data["before"], data["after"]
    for side, lo, hi in ((a, max(lower, start-1.2), start), (data["press"], max(lower, start-.36), start),
                         (b, release, min(plan_data["stop"], release+.95))):
        times = [v["t"] for v in side]
        if times != sorted(set(times)) or any(not lo < t < hi for t in times):
            return
    if (len(a) < 3 or len(b) < 3 or len({v["layout"] for v in a+b}) != 1
            or any(len(v["shelf"]) != 5 or v["mode"] != "shop" for v in a+b)):
        return
    layout = a[0]["layout"]
    left, right = _stable(a), _stable(b)
    if (not left or not right or layout not in (292, 506, 543) or start-left[1][-1] > .35
            or b[0]["t"]-release > .58 or b[0]["t"] >= limit or b[1]["t"] > limit or left[0].count(5) != 1
            or view["before"].get("layout") not in (None, layout)
            or view["before"].get("shelf") not in (None, left[0])):
        return
    hit = _pickup(layout, data["press"], start, left[0], 5)
    if not hit or len(hit[1]) < 3:
        return
    i, press = hit
    src, slot, tier = f"t{i}", plan_data["slot"], plan_data["tier"]
    old = slots.get(src) or {}
    if (old.get("tier", 5) != 5 or old.get("name") not in (None, q["name"])
            or "click" in plan_data and not old.get("ref")
            or [j for j in range(5) if left[0][j] != right[0][j]] != [i]
            or not _occupied(a, slot, tier, 2 if "click" in plan_data else 0)):
        return
    pairs = data["pairs"]
    if len(pairs) != 2:
        return
    for side in ("before", "after"):
        if [v["t"] for v in endpoints(data[side])] != [p[side] for p in pairs]:
            return
    for p in pairs:
        changes = [v[j] for j, v in enumerate(p["icons"])]
        if (len(changes) != 5 or changes[i][0] > .66 or changes[i][1] < 22
                or any(score < .88 or error > 20 for j, (score, error) in enumerate(changes) if j != i)):
            return
    if "roll" in plan_data:
        if (right[0][i] or not _occupied(b, slot, tier, 1)
                or not b[0]["t"]-.09 <= plan_data["observed"] <= b[-1]["t"]+.09):
            return
    elif not b[0]["t"] <= limit <= b[-1]["t"]:
        return
    return dict(plan_data, origin=src, press=press, layout=layout, left=left[0], right=right[0],
                before=left[1], after=right[1])


def replacement(p, item, slots):
    idx = p["click"]["idx"]
    return dict(origin=p["origin"], dest=p["slot"], target=p["name"], target_ref=p["target_ref"],
                incoming=item, ref=slots[p["origin"]]["ref"], chosen=idx, lost=p["options"][idx],
                retained=p["options"][1-idx], consumable=True, pointer=p["click"]["times"], after=p["after"],
                refilled=bool(p["right"][int(p["origin"][1:])]),
                check=dict(receipt=True, mark=p["mark"], press=p["press"], layout=p["layout"],
                           merge=p.get("merge")))


def _special(transition, p):
    return (transition and transition.get("status") in ("uncertain", "item") and not transition.get("buy")
            and transition.get("changed") == list(range(6)) and transition.get("after_s") == p["observed"])


def apply(reader, book, row, q, gear, view, lower, limit, rolls):
    from . import prep_replace
    prepared = plan(row, q, gear, view, book.slots, limit)
    if not prepared or book.items.get(q["name"]) != 5:
        return
    if "roll" in prepared:
        from .prep_roll import analyze
        key = prepared["roll"]
        record = next(v for v in row["actions"] if v["id"] == key)
        if not rolls or key not in rolls or not _special(analyze(row, record, rolls[key])[0], prepared):
            return
    # Keep the drag start. Only move the exit anchor to the confirmed click.
    probe = dict(q, id=field_id([q["id"], prepared["release"]]), t_s=prepared["release"])
    samples = reader.read(row, probe, lower, prepared["stop"])
    p = assess(row, q, gear, view, book.slots, samples, lower, limit)
    if not p:
        return
    if "click" in p:
        result = prep_replace.apply(replacement(p, q["name"], book.slots), book)
    else:
        prior = dict(view["before"], layout=p["layout"], shelf=p["left"])
        used = dict(slot=p["slot"], target=p["name"], supported=True, consumable=True, item_tier=5,
                    removed_x=p["layout"]+74*int(p["origin"][1:]))
        result = book.equip(q, dict(loadout=used), dict(view, before=prior), q["t_s"])
        if not result["applied"]:
            return
        result["effective_s"] = p["after"][1]
    if "merge" in p:
        result["flags"].append("copier_spent")
    result["flags"].append("consumption_receipt")
    return dict(result, use_receipt=p), dict(view, use_samples=samples)


def validate(row, q, gear, step, lower, limit, steps, landings, changes):
    view = step.get("evidence") or {}
    info = step.get("use_receipt")
    samples = view.get("use_samples")
    change = step.get("replacement") or {}
    if not info:
        if samples or "consumption_receipt" in step["flags"] or change.get("check", {}).get("receipt"):
            raise ValueError("Missing item use receipt")
        return []
    if (not samples or not step["applied"] or step["basis"] != "consumed"
            or "consumption_receipt" not in step["flags"]
            or assess(row, q, gear, view, step["before"], samples, lower, limit) != info):
        raise ValueError("Consumption does not follow from the original trigger")
    src, slot = info["origin"], info["slot"]
    old = step["before"].get(src)
    target = step["after"].get(slot) or {}
    if (target.get("ref") != info["target_ref"] or step.get("target_ref") != info["target_ref"]
            or target.get("name") != info["name"] or step.get("target") != info["name"]
            or step.get("origin") != src or step.get("dest") != slot or step.get("name") != q["name"]
            or not step.get("ref") or old and old["ref"] != step["ref"]
            or not step["effective_s"] == info["after"][1] <= limit
            or any(v["ref"] == step["ref"] or any(x and x["ref"] == step["ref"] for x in v.get("gear", []))
                   for v in step["after"].values())):
        raise ValueError("Inconsistent item consumption")
    if "click" in info:
        if change != replacement(info, q["name"], step["before"]):
            raise ValueError("Different selected replacement")
    elif change or target.get("gear"):
        raise ValueError("Unexpected replacement or attachment")
    marks = [["物品拖起", info["press"][-1]], ["悬停对象", gear["hover"]["t"]],
             ["物品栏变化", info["after"][0]], ["物品栏稳定", info["after"][-1]]]
    if "merge" in info:
        merge = steps.get(info["merge"]) or {}
        sources = merge.get("sources", [])
        if (not merge.get("applied") or merge["basis"] != "merge" or "copier_spent" not in step["flags"]
                or len(sources) != 3 or not any(c.get("cause") == q["id"] for c in sources)
                or not any(c["ref"] == info["target_ref"] and c.get("slot") == slot for c in sources)
                or not any(x["promotion"] == info["merge"] and x["ref"] == merge["ref"]
                           and x["slot"] == info["survivor"] for x in landings)):
            raise ValueError("Unlinked copy or promotion")
        marks.append(["合成后同名小人", info["sight"]])
    else:
        transition = changes.get(info["roll"]) or {}
        if not _special(transition, info):
            raise ValueError("Special shop has no independently observed refresh")
        marks.append(["特殊刷新后六格换卡", info["observed"]])
    return marks
