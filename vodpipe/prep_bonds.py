"""A sparse corroboration of a badge use from the small counters above the board."""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import sparse
from .digits import _digit
from .prep_contacts import window


def _number(mask):
    boxes = sorted((int(x), int(y), int(w), int(h)) for x, y, w, h, area in
                   cv2.connectedComponentsWithStats(mask)[2][1:] if h >= 6 and area >= 8)
    if not 1 <= len(boxes) <= 3 or abs(boxes[0][0]+boxes[-1][0]+boxes[-1][2]-mask.shape[1]) > 5:
        return
    result = 0
    for i, (x, y, w, h) in enumerate(boxes):
        if (not 7 <= h <= 11 or not 2 <= w <= 10 or not 9 <= y+h <= 13
                or i and not 0 <= x-boxes[i-1][0]-boxes[i-1][2] <= 4):
            return
        digit = _digit(mask[y:y+h, x:x+w])
        if digit is None or not i and digit == 0 and len(boxes) > 1:
            return
        result = 10*result+digit
    return result


def counter(patch):
    channel = np.min(patch, axis=2)
    readings = [_number((channel >= n).astype(np.uint8)) for n in (140, 150, 160, 170)]
    valid = [v for v in readings if v is not None]
    if len(valid) >= 2 and len(set(valid)) == 1:
        return valid[0]


def probe(cap, row, q):
    start, end = window(q)
    times = [start-d for d in (.45, .32, .19, .10)]+[end+d for d in (.43, .56, .69, .82)]
    wanted = [round(1000*t) for t in times if row["start"] <= t <= row["t"]]
    proof = []
    for _, stamp, image in sparse(cap, 0, wanted, row["start"], row["t"]):
        cells = [counter(image[79:93, x-16:x+16]) for x in range(429, 820, 65)]
        proof.append(dict(t=round(stamp, 3), cells=cells))
    return proof


def assess(q, proof):
    start, end = window(q)
    if any(len(v["cells"]) != 7 or any(d is not None and (type(d) is not int or not 0 <= d < 1000)
                                      for d in v["cells"]) for v in proof):
        return
    a = [v for v in proof if start-.49 <= v["t"] <= start-.05]
    b = [v for v in proof if end+.38 <= v["t"] <= end+.87]
    if a+b != proof:
        return
    for group in (a, b):
        times = [v["t"] for v in group]
        if not 3 <= len(group) <= 4 or any(not .045 < y-x <= .19 for x, y in zip(times, times[1:])):
            return
    changed, stable = [], []
    for i in range(7):
        before, after = ([v["cells"][i] for v in group if v["cells"][i] is not None] for group in (a, b))
        if len(set(before)) > 1 or len(set(after)) > 1:
            return
        if not before or not after:
            continue
        old, new = before[0], after[0]
        if new == old:
            if min(len(before), len(after)) >= 3:
                stable.append(i)
        elif new-old == 3 and min(len(before), len(after)) >= 3:
            changed.append([i, old, new])
        else:
            return
    if len(changed) >= 2 and len(stable) >= 2:
        return dict(kind="bond", gains=changed, unchanged=stable, times=[a[-1]["t"], b[0]["t"], b[-1]["t"]])
