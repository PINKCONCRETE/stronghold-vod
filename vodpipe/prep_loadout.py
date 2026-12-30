"""Join hover, shelf, target identity and pocket evidence without fabricating UIDs."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from .io import load


def item_rules(file):
    groups = defaultdict(set)
    for v in json.loads(load(Path(file))).values():
        if v["itemType"] != "EQUIP":
            continue
        tier, duration = v["tier"], v["duration"]
        if (type(tier) is not int or not 1 <= tier <= 6 or type(duration) is not int
                or duration not in (-1, 0) or not v["name"]):
            continue
        groups[v["name"]].add((tier, duration))
    # Standard and golden forms may have the same display name. Never
    # resolve a conflict between two different rules by insertion order.
    return {name: next(iter(kinds)) for name, kinds in groups.items() if len(kinds) == 1}


def _stable(rows):
    return (len(rows) >= 2 and rows[-1]["t"]-rows[0]["t"] >= .12
            and all(.001 <= b["t"]-a["t"] <= .46 for a, b in zip(rows, rows[1:])))


def _same_shelf(a, b):
    return len(a) == len(b) and all(abs(x-u) <= 4 and t == k for (x, t), (u, k) in zip(a, b))


def debit(before, after, tier):
    """A single matching tier vanishes. Ignore reorders, replacements and camera shifts."""
    if not _stable(before) or not _stable(after):
        return None
    for side in (before, after):
        if any(q["shelf"] is None or not _same_shelf(q["shelf"], side[0]["shelf"]) for q in side):
            return None
    left, right = before[0]["shelf"], after[0]["shelf"]
    missing = [x for i, (x, value) in enumerate(left)
               if value == tier and _same_shelf(left[:i]+left[i+1:], right)]
    return missing[0] if len(missing) == 1 else None


def _count(rows):
    values = [q["count"] for q in rows if q["count"] is not None]
    if _stable(rows) and len(values) >= 2 and len(set(values)) == 1:
        return values[0]


def match(drag, gear, samples, rules):
    h = gear.get("hover")
    if (not h or h["full"] or h["pocket"] not in (0, 1) or gear.get("dialog")
            or drag["action"] != "item_drag" or drag["id"] != gear["id"]
            or not drag.get("name") or drag["name"] not in rules or drag["name"] != gear["name"]):
        return None
    tier, duration = rules[drag["name"]]
    groups = []
    for times in ("before", "after"):
        wanted = set(drag["proof"]["slot_times"][times])
        values = [q for q in samples if q["slot"] == h["slot"] and q["t"] in wanted]
        if not _stable(values) or len(values) != len(wanted):
            return None
        groups.append(values)
    before, after = groups
    if not before[-1]["t"] < h["start"] <= h["t"] < after[0]["t"]:
        return None
    if len({(q["tier"], q["high"]) for q in before+after}) != 1:
        return None
    hits = [q["pose"] for q in before+after if q["pose"]["passed"]]
    names = {q["top"] for q in hits}
    if len(names) != 1 or h.get("prior_name") and h["prior_name"] not in names:
        return None
    target, = names
    # Require independent high-margin matches both before and after this item drag.
    for side in groups:
        if not any(q["pose"]["passed"] and q["pose"]["score"] >= .70 and q["pose"]["gap"] >= .12
                   for q in side):
            return None
    old, new = _count(before), _count(after)
    pocket = h["pocket"]
    gone = debit(before, after, tier)
    valid = (old == pocket and new == pocket+(duration == -1) and gone is not None
             and drag["proof"]["name_frames"] >= 2 and not set(drag["flags"]) - {"item_result_unseen"}
             and "target_conflict" not in gear["flags"])
    return dict(slot=h["slot"], target=target, consumable=duration == 0, item_tier=tier,
                before=old, after=new, removed_x=gone, supported=valid,
                prior=[q["t"] for q in before], later=[q["t"] for q in after],
                matched_at=[q["t"] for q in hits])


def attach(row, gear, samples, rules):
    actions = {v["id"]: v for v in row["actions"]}
    for v in gear:
        q = match(actions[v["id"]], v, samples, rules)
        if q:
            v["loadout"] = q
            if q["supported"]:
                v["flags"] = sorted(set(v["flags"])-{"item_result_unseen"} | {"equipment_recheck"})


def effective_action(q, gear):
    """Provide a review-only intent on a copy, preserving the original drag evidence."""
    moved = (gear or {}).get("reorder")
    if (moved and q["action"] == "item_drag" and q["id"] == gear["id"] and q.get("name") == gear["name"]
            and not gear.get("hover") and not gear.get("dialog") and not gear.get("loadout")
            and gear["flags"] == ["item_reorder"]):
        return dict(q, action="move", intent="g.move", kind_of_card="item", verb="item_reorder",
                    origin=moved["origin"], dest=moved["dest"], status="review", flags=["item_reorder"])
    check = (gear or {}).get("loadout")
    if (not check or not check["supported"] or q["action"] != "item_drag"
            or gear["id"] != q["id"] or gear["name"] != q.get("name")
            or check["slot"] != gear["hover"]["slot"] or not check["target"]
            or check["removed_x"] is None or check["before"] != gear["hover"]["pocket"]
            or check["after"] != check["before"]+(not check["consumable"])
            or gear["flags"] != ["equipment_recheck"]):
        return q
    return dict(q, action="equip", intent="g.equip", target_name=check["target"], status="review",
                flags=sorted((set(q["flags"])-{"item_result_unseen"}) | {"equipment_recheck"}))
