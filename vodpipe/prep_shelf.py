"""Inventory reorders are g.move to the temporary equipment row, not g.equip."""
from __future__ import annotations

import cv2

from .board_frames import sparse
from .prep_pockets import inventory


def decode(items, boss=False):
    """Return an unambiguous layout and the screen-order costs on its five tiles."""
    if not items or len(items) > 5:
        return None
    layouts = []
    for x0 in (292, 543) if boss else (506,):
        slots = [None]*5
        for x, tier in items:
            i = round((x-x0)/74)
            if not 0 <= i < 5 or abs(x-x0-74*i) > 4 or slots[i] is not None:
                break
            slots[i] = tier
        else:
            layouts.append((x0, tuple(slots)))
    return layouts[0] if len(layouts) == 1 else None


def change(before, after, tier):
    """A single move or a reciprocal exchange, no gain/loss or same-tier guessing."""
    if not before or not after or before[0] != after[0]:
        return None
    a, b = before[1], after[1]
    moved = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    sources = [i for i in moved if a[i] == tier]
    if len(moved) != 2 or len(sources) != 1:
        return None
    src = sources[0]
    dest = next(i for i in moved if i != src)
    if b[dest] != tier or b[src] != a[dest]:
        return None
    return dict(origin=f"t{src}", dest=f"t{dest}", swapped=a[dest] is not None,
                tier=tier, layout=before[0], before=list(a), after=list(b))


def reorder(q, gear, frames, rules):
    if (q["action"] != "item_drag" or q.get("name") not in rules or q["name"] != gear["name"]
            or q["id"] != gear["id"] or gear.get("hover") or gear.get("dialog")
            or set(q["flags"])-{"item_result_unseen"} or q["proof"]["name_frames"] < 2):
        return None
    times = q["proof"]["slot_times"]
    a, b = times["before"], times["after"]
    if not a or not b or not a[-1] < q["before_s"] <= q["t_s"] < b[0]:
        return None
    for span in (a, b):
        if (len(span) < 2 or span[-1]-span[0] < .12 or any(not .001 <= y-x <= .46 for x, y in zip(span, span[1:]))
                or not frames.get(span[0]) or any(frames.get(t) != frames[span[0]] for t in span)):
            return None
    proof = change(frames[a[0]], frames[b[0]], rules[q["name"]][0])
    return dict(proof, prior=a, later=b) if proof else None


def inspect(cap, row, gear, ranks, rules):
    raw = {q["id"]: q for q in row["actions"]}
    drags, targets = [], {}
    start = row["start"]
    for v in gear:
        q = raw[v["id"]]
        if v.get("hover") or v.get("dialog") or q["action"] != "item_drag" or q.get("name") not in rules:
            continue
        times = q["proof"]["slot_times"]
        if len(times["before"]) < 2 or len(times["after"]) < 2:
            continue
        drags.append((q, v))
        for t in times["before"]+times["after"]:
            targets[round((t-start)*1000)] = t
    frames = {}
    boss = row["round"] >= 14
    for dt, t, image in sparse(cap, start, sorted(targets), max(0., start-.04), row["t"]):
        if abs(t-targets[dt]) > .002:
            raise ValueError("Item row does not match this preparation")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        frames[targets[dt]] = decode(inventory(gray, ranks, boss), boss)
    for q, v in drags:
        info = reorder(q, v, frames, rules)
        if info:
            v["reorder"] = info
            v["flags"] = ["item_reorder"]
