"""Apply a visual follow-up once, and recompute it from saved measurements on export."""
from __future__ import annotations

from . import prep_item_dialog, prep_item_outcome, prep_item_probe, prep_replace


def recover(reader, history, book, row, events, index, items, view, before, rolls):
    q = events[index]
    gear = items.get(q["id"])
    header = (view.get("item_header") or {}).get("samples") if not q.get("name") and not view.get("title") else None
    label = prep_item_outcome.title(q, gear, view, header)
    if not label or not getattr(reader, "item_rules", None):
        return
    name = label[0]
    rule = list(reader.item_rules.get(name, ()))
    if (not rule or book.items.get(name) != rule[0]
            or q.get("name") and history.options(q, name, before, rule)
            or name == prep_item_outcome.COIN and not reader.sources.coins and not gear.get("dialog")):
        return
    samples = prep_item_probe.capture(reader, row, events, index, gear, dict(q, name=name))
    prior = history.steps[-1] if history.steps else None
    hit = prep_item_outcome.decide(row, events, index, gear, view, before, samples, rule, header, rolls, prior)
    if not hit or hit.get("target") and not book.target_tier(dict(hit, dest=hit["hover"]["slot"])):
        return
    if hit["kind"] == "replace":
        result = prep_replace.apply(prep_item_dialog.replacement(hit, before), book)
        result["flags"].append("item_followup")
    else:
        from .prep_source_review import _apply
        result = _apply(book, q, view, hit, flag="item_followup")
    if hit.get("target") and hit["target"] in book.custom and hit["target"] not in book.tiers:
        result["flags"].append("custom_tier")
    result["item_followup"] = dict(samples=samples, result=hit, rule=rule, header=header)
    return result


def settle(book, view, hit):
    """Keep a temporarily hidden neighbour and give a refill a fresh instance."""
    after = view["after"]
    if after["shelf"] is not None:
        after = dict(after, shelf=hit["right"])
    book.read_side(after)
    if hit.get("refill") and hit["origin"] not in book.slots:
        src = hit["origin"]
        book.locate(src, None, hit["right"][int(src[1:])], hit["times"][-1], "item_changed")


def _bound(step, hit):
    from .prep_source_review import _bound as bound
    if hit["kind"] not in ("replace", "gain", "consume"):
        return bound(step, hit)
    src, dst = hit["origin"], hit["dest"]
    card = step["after"].get(src)
    if hit["refill"]:
        if not card or card["ref"] == step.get("ref") or card["tier"] != hit["right"][int(src[1:])]:
            return False
    elif card:
        return False
    if hit["kind"] != "replace":
        return (bool(hit.get("history_gap")) == ("gear_history_gap" in step.get("flags", []))
                and bound(step, hit))
    change = prep_item_dialog.replacement(hit, step["before"])
    gear = step["after"].get(dst, {}).get("gear", [])
    old = step["before"][dst].get("gear", [])
    kept = old[1-change["chosen"]] if len(old) == 2 else None
    lost = old[change["chosen"]] if len(old) == 2 else None
    return (step.get("replacement") == change and step.get("name") == hit["name"]
            and step["basis"] == "equipped" and step["applied"]
            and step.get("effective_s") == change["after"][1]
            and all(step.get(k) == change[k] for k in ("origin", "dest", "ref", "target_ref", "target"))
            and step["after"][dst]["ref"] == change["target_ref"] and step["after"][dst]["name"] == change["target"]
            and len(gear) == 2 and gear[0] and gear[0]["name"] == change["retained"]
            and (not kept or gear[0] == kept) and step.get("replaced_ref") == (lost or {}).get("ref")
            and gear[1] == dict(ref=change["ref"], name=change["incoming"])
            and ("gear_history_gap" in step["flags"]) == (not lost))


def validate(row, events, index, ledger, items):
    steps = ledger["steps"]
    s = steps[index]
    proof = s.get("item_followup")
    if bool(proof) != ("item_followup" in s.get("flags", [])):
        raise ValueError("Missing item follow-up evidence")
    if not proof:
        return
    hit = prep_item_outcome.decide(row, events, index, items.get(s["id"]), s["evidence"], s["before"],
                                   proof["samples"], proof["rule"], proof.get("header"), ledger.get("rolls"),
                                   steps[index-1] if index else None)
    if (not hit or hit != proof["result"] or not _bound(s, hit)
            or any(s.get(k) for k in ("rack", "item_issue", "source_review", "source_part", "title_hint"))
            or bool(s.get("replacement")) != (hit["kind"] == "replace")):
        raise ValueError("Item follow-up conflicts with its release, inventory or effect")
