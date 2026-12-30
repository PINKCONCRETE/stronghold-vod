"""Validate a full equipment swap. A panel or a pointer alone never spends an item."""
from __future__ import annotations

from .prep_paths import stable


def selection(frames):
    panel = [v for v in frames if "panel" in v]
    group = []
    for f in reversed(panel):
        side = next((i for i, x in enumerate((875, 1091)) if abs(x-f["x"]) <= 84), None)
        if (side is None or min(f["panel"]) < .77 or f["score"] < .69 or not 529 <= f["y"] <= 573
                or group and (side != group[0][0] or not .012 <= group[-1][1]["t"]-f["t"] <= .085
                              or abs(f["x"]-group[0][1]["x"]) > 9 or abs(f["y"]-group[0][1]["y"]) > 9)):
            break
        group.append((side, f))
    if len(group) < 3 or group[0][1]["t"]-group[-1][1]["t"] < .06 or max(v["score"] for _, v in group) < .72:
        return None
    return dict(idx=group[0][0], times=[v["t"] for _, v in reversed(group)])


def assess(q, view, info, book):
    """Only observations inside this one input interval can establish the replacement."""
    extra = view.get("replacement")
    dialog = (info or {}).get("dialog")
    hover = (info or {}).get("hover")
    rule = view.get("item_rule")
    name = q.get("name")
    if (not extra or not dialog or not hover or not hover["full"] or not rule or not name
            or info["id"] != q["id"] or info["name"] != name or q["proof"].get("name_frames", 0) < 2
            or set(q["flags"])-{"item_result_unseen"} or "target_conflict" in info.get("flags", [])):
        return None
    tier, duration = rule
    if book.items.get(name) != tier or duration not in (-1, 0):
        return None
    slot = hover["slot"]
    target = book.slots.get(slot, {})
    person = target.get("name")
    first = view["before"]
    left = first.get("shelf")
    if (not person or not target.get("tier") or target["tier"] != first["slots"].get(slot)
            or not left or not first["layout"] or not stable(first["times"])
            or any(s and s != person for s in (dialog.get("target"), hover.get("prior_name"), q.get("target_name")))
            or not first["times"][-1] < hover["start"] <= hover["t"] < dialog["start"]):
        return None
    options = dialog["options"]
    if len(options) != 2 or not all(options):
        return None
    old = target.get("gear") or []
    if not dialog.get("target") and not hover.get("prior_name") and not (
            len(old) == 2 and any(v and v["name"] == option for v, option in zip(old, options))):
        return None
    if len(old) == 2 and any(v and v["name"] != option for v, option in zip(old, options)):
        return None
    chosen = selection(extra["samples"])
    if not chosen or dialog.get("pointer") not in (None, chosen["idx"]):
        return None
    if extra.get("check"):
        from .prep_replace_check import marked
        button = marked(extra["check"]["controls"])
        if button and button["idx"] != chosen["idx"]:
            return None
    clicked = chosen["times"][-1]
    if not dialog["t"]-.05 <= clicked <= dialog["t"]+.33:
        return None
    # Wait for the stable inventory after the window closes. Refuse a
    # reordering, identical badges, or an absent target in the later view.
    post = [v for v in extra["samples"] if v.get("mode") == "shop" and
            clicked < v["t"] < min(clicked+1.2, extra["until"]) and v.get("shelf") is not None]
    if not post or len({tuple(v["shelf"]) for v in post}) != 1:
        return None
    expected = 1 if duration == 0 else 2
    if any(v.get("layout") not in (None, first["layout"]) or v.get("tier") not in (None, target["tier"])
           or v.get("count") not in (None, expected) for v in post):
        return None
    times = [v["t"] for v in post if v.get("slot") == slot and v.get("tier") == target["tier"]
             and v.get("count") == expected]
    if len(times) < 2 or times[1]-times[0] < .06 or times[1]-times[0] > .26:
        return None
    right = post[0]["shelf"]
    altered = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
    if len(altered) != 1 or left[altered[0]] != tier or right[altered[0]] and None in left:
        return None
    src = f"t{altered[0]}"
    item = book.slots.get(src)
    if not item or item["tier"] != tier or item["name"] not in (None, name):
        return None
    i = chosen["idx"]
    return dict(origin=src, dest=slot, target=person, target_ref=target["ref"], incoming=name, ref=item["ref"],
                chosen=i, lost=options[i], retained=options[1-i], consumable=duration == 0,
                pointer=chosen["times"], after=times, refilled=bool(right[altered[0]]))


def apply(change, book):
    item = book.slots.pop(change["origin"])
    person = book.slots[change["dest"]]
    old = person.get("gear") or []
    if person["ref"] != change["target_ref"] or item["ref"] != change["ref"]:
        raise ValueError("Replacement target or source instance changed")
    keep = change["retained"]
    idx = change["chosen"]
    remaining = old[1-idx] if len(old) == 2 else None
    if not remaining:
        card = book.create(keep, book.items.get(keep), item=True)
        remaining = dict(name=keep, ref=card["ref"])
    removed = old[idx] if len(old) == 2 else None
    person["gear"] = [remaining]
    if not change["consumable"]:
        person["gear"].append(dict(name=change["incoming"], ref=item["ref"]))
    at = change["after"][1]
    book.seen[change["origin"]] = book.seen[change["dest"]] = at
    flags = ["equipment_replacement"]
    if not removed:
        flags.append("gear_history_gap")
    if change["refilled"]:
        flags.append("shelf_refilled")
    result = {k: change[k] for k in ("origin", "dest", "target", "ref", "target_ref")}
    return dict(result, applied=True, name=change["incoming"], replacement=change, effective_s=at,
                replaced_ref=removed["ref"] if removed else None,
                basis="consumed" if change["consumable"] else "equipped", flags=flags)
