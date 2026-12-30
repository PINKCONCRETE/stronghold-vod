"""Match enlarged shelf icons through a cursor and the ready-state overlay."""
from __future__ import annotations

import cv2
import numpy as np

from .prep_release import compare
from .prep_tray_layout import WIDE_X, WIDE_PITCH


def capture(image, cursor):
    """Keep pixels in memory only. The cost badge lies above each crop."""
    row = image[447:514, 480:980]
    mono = cv2.cvtColor(row, cv2.COLOR_BGR2GRAY)
    rgb = cv2.GaussianBlur(row.astype(np.float32), (5, 5), 1.)
    levels, crops = [], []
    for index in range(5):
        x = round(WIDE_X+WIDE_PITCH*index)-14
        lo = x-480
        levels.append(round(float(np.percentile(mono[:, lo:lo+71], 92))))
        crop = rgb[:, lo:lo+71]
        keep = np.ones(crop.shape[:2], np.uint8)
        if cursor["score"] >= .52:
            # The pointer hotspot is near the upper left of the local cue.
            contour = np.array([[-6, -5], [6, -5], [44, 17], [45, 41], [28, 49], [-6, 11]], np.int32)
            contour += (cursor["x"]-x, cursor["y"]-447)
            cv2.fillConvexPoly(keep, contour, 0)
        crops.append((crop, keep.astype(bool)))
    return levels, crops


def illumination(old, new):
    """A single changing icon must not switch the illumination correction."""
    def dim(a, b):
        return sum(120 <= x <= 174 and y >= 185 and .63 <= x/y <= .82 for x, y in zip(a, b)) >= 3
    if dim(old, new):
        return 1/.72, 1.
    if dim(new, old):
        return 1., 1/.72
    return 1., 1.


def match(a, b):
    left, pre = a
    right, post = b
    base = left[6:-6, 6:-6]
    keep = pre[6:-6, 6:-6]
    height, width = base.shape[:2]
    best = [-1., 255.]
    if (keep & post[6:-6, 6:-6]).mean() < .52:
        return best
    # Registration is fixed up to a few pixels of icon sway. Never match
    # a neighbouring tile or a fragment almost entirely covered by a cursor.
    for dx in range(0, 13, 2):
        for dy in range(2, 11, 2):
            other = right[dy:dy+height, dx:dx+width]
            valid = keep & post[dy:dy+height, dx:dx+width]
            if valid.mean() < .52:
                continue
            l, r = base[valid], other[valid]
            x, y = l-l.mean(0), r-r.mean(0)
            den = np.sqrt((x*x).sum()*(y*y).sum()+1e-6)
            score = float((x*y).sum()/den)
            if score > best[0]:
                best = [score, float(np.abs(l-r).mean())]
    return [round(best[0], 3), round(best[1], 2)]


def register(pairs, covers, patches):
    for m in pairs:
        t, u = m["before"], m["after"]
        (pre, a), (post, b) = covers[t], covers[u]
        f, g = illumination(pre, post)
        m["levels"] = [pre, post]
        m["adjusted"] = f != g
        left = [(crop*f, mask) for crop, mask in a]
        right = [(crop*g, mask) for crop, mask in b]
        m["icons"] = [[match(x, y) for y in right] for x in left]
        if f != g:
            # Apply the same global change to the sprite check. Do not
            # estimate independent gains from the unit being identified.
            early, late = patches[t][0], patches[u][0]
            for slot in m["units"]:
                m["units"][slot] = compare(early[slot].astype(np.float32)*f, late[slot].astype(np.float32)*g)
