"""Read the selected chevron outside the placement diamond before button release."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np


@lru_cache(maxsize=96)
def corners(cell, boss=False):
    col, row = map(int, cell.split(","))
    if not 0 <= col <= 9 or not 9 <= row <= 12:
        raise ValueError("Invalid aim cell")
    j = row-9
    d = col-5
    factor = .984 if boss else 1.
    pitch = (85.7, 81.9, 78.5, 75.2)[j]*factor
    y = (424, 350, 283, 221)[j]
    return [(640 + (d-2.5)*pitch, y), (640+d*pitch*.90, (255, 191, 134, 82)[j]),
            (640 + (d+2.5)*pitch, y), (640+d*pitch*1.12, (638, 548, 464, 387)[j])]


SIDES = ("左", "上", "右", "下")


@lru_cache(maxsize=384)
def _kernel(cell, boss, i):
    """Two arms along the outline and the thicker chevron beyond it."""
    polygon = corners(cell, boss)
    x, y = polygon[i]
    canvas = np.zeros((151, 151), np.float32)
    center = (75, 75)
    for j in ((i-1) % 4, (i+1) % 4):
        u, v = polygon[j]
        gain = 49/max(abs(x-u), abs(y-v))
        cv2.line(canvas, center, (round(75+(u-x)*gain), round(75+(v-y)*gain)), 1., 2)
    thin = canvas/canvas.sum()
    thick = cv2.dilate(canvas, np.ones((4, 4), np.uint8))
    thick /= thick.sum()
    return thin, thick


def measure(white, cell, boss=False):
    """A highlighted stripe alone cannot localize a target. Require the diamond too."""
    votes = []
    for i, (x, y) in enumerate(corners(cell, boss)):
        x, y = round(x), round(y)
        thin, thick = _kernel(cell, boss, i)
        # Match an outline vertex locally, then inspect the parallel stroke
        # OUTSIDE the diamond. The unselected border is bright, but thin.
        pad = 28
        l, top = x-75-pad, y-75-pad
        patch = np.zeros((151+2*pad, 151+2*pad), np.float32)
        a, b, r, d = max(0, l), max(0, top), min(l+len(patch), 1280), min(top+len(patch), 720)
        patch[b-top:d-top, a-l:r-l] = white[b:d, a:r]
        scores = cv2.matchTemplate(patch, thin, cv2.TM_CCORR)
        _, peak, _, (u, v) = cv2.minMaxLoc(scores[pad-12:pad+13, pad-12:pad+13])
        dx, dy = u-12, v-12
        sx, sy = ((-16, 0), (0, -15), (16, 0), (0, 16))[i]
        scores = cv2.matchTemplate(patch, thick, cv2.TM_CCORR)
        cx, cy = pad+sx+dx, pad+sy+dy
        roi = scores[max(0, cy-6):cy+7, max(0, cx-6):cx+7]
        votes.append((round(peak, 3), round(float(roi.max()), 3), dx, dy))
    return votes


def pick(votes):
    order = sorted(range(4), key=lambda i: -votes[i][1])
    a, b = order[:2]
    edge, ink, dx, dy = votes[a]
    margin = ink-votes[b][1]
    aligned = sum(v[0] >= .36 for v in votes)
    if aligned >= 3 and edge >= .22 and ink >= .52 and margin >= .21:
        return SIDES[a]
