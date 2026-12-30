"""Require the same immediate balance change in multiple frames around one confirmation."""
from __future__ import annotations

from collections import Counter

import cv2
import numpy as np

from .board_frames import sparse
from .digits import read_counter
from .vision import canonical, crop, ROI


def balance(image):
    """Income flashes fade through the same printed glyphs. Vary the ink threshold."""
    b, g, r = cv2.split(image.astype(np.int16))
    votes = Counter()
    for v in range(96, 239, 9):
        mask = (r > v) & (g > .72*v) & (r-b > 23)
        # Reuse the normal digit classifier after isolating the rendered ink.
        plain = np.zeros_like(image)
        plain[mask] = (0, 162, 234)
        value = read_counter(plain)
        if value is not None:
            votes[value] += 1
    if not votes:
        return None
    value, n = votes.most_common(1)[0]
    if n >= 2 and n >= .72*sum(votes.values()):
        return value
    return None


def sample(get_cap, row, q, covers):
    if not covers:
        return []
    a, b = covers[0], covers[-1]
    # Do not follow the player through a reward choice, purchase, sale or drag.
    stop = min([row["t"], b+.68]+[v["t_s"]-.02 for v in row["actions"]
               if v["id"] != q["id"] and v["t_s"] > b])
    if b-a > 4 or stop-b < .12:
        return []
    start = max(row["start"]-.04, q["before_s"]-.22, a-.4)
    stamps = sorted({round((x+dt)*1000) for x, shifts in (
        (a, (-.36, -.24, -.16, -.09, 0., .045)), (b, (-.08, 0., .065, .13, .2, .3, .4, .52, .64)))
                     for dt in shifts})
    return [dict(t=round(t, 3), gold=balance(crop(canonical(image), ROI["gold"])))
            for _, t, image in sparse(get_cap(), 0, stamps, start, stop)]


def settle(samples, covers):
    if not covers or len(samples) < 4:
        return None
    a, b = covers[0], covers[-1]
    previous = [s for s in samples if a-.42 <= s["t"] <= a+.025 and s["gold"] is not None]
    # A confirmation can still be fading out on the first debited frame.
    # Allow its exact last timestamp, but never a debit partway through.
    post = [s for s in samples if b <= s["t"] < b+.7 and s["gold"] is not None]
    if len(previous) < 2 or len(post) < 2:
        return None
    # Adjacent video frames can be closer than the evidence threshold.
    # Keep the latest reading and use its closest sufficiently separated
    # predecessor. The continuity check below still covers every sample.
    first = next((v for v in reversed(previous[:-1]) if previous[-1]["t"]-v["t"] >= .035), None)
    if first is None:
        return None
    pre = [first, previous[-1]]
    left = pre[-1]["gold"]
    outcome = [v for v in post if v["gold"] != left]
    if (len(outcome) < 2 or outcome[0]["gold"] >= left or len({v["gold"] for v in outcome}) > 1
            or post[-1]["gold"] == left):
        return None
    last = next((v for v in outcome[1:] if v["t"]-outcome[0]["t"] >= .035), None)
    if last is None:
        return None
    right = outcome[0]["gold"]
    # A different balance even briefly interrupts a transaction.
    if any(s["gold"] not in (None, left if s["t"] < outcome[0]["t"] else right)
           for s in samples if s["t"] >= pre[0]["t"]):
        return None
    return dict(before=left, after=right, paid=left-right,
                times=[s["t"] for s in pre+[outcome[0], last]])
