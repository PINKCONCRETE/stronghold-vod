"""Read the signed, single-digit refund printed above the floating sale button."""
from __future__ import annotations

from collections import Counter

import cv2
import numpy as np

from .digits import _digit


def _read(mask):
    labels = cv2.connectedComponentsWithStats(mask)[2][1:]
    signs, numbers = [], []
    for x, y, w, h, area in labels:
        if x <= 0 or x+w >= mask.shape[1] or y <= 0 or y+h >= mask.shape[0]:
            continue
        patch = mask[y:y+h, x:x+w]
        if (2 <= x <= 7 and 6 <= w <= 11 and 6 <= h <= 10 and 14 <= area <= 45
                and max(patch.sum(axis=0)) >= .72*h and max(patch.sum(axis=1)) >= .72*w):
            signs.append(x+w)
        if 12 <= x <= 19 and 4 <= w <= 12 and 9 <= h <= 13 and 21 <= area <= 76:
            numbers.append((x, patch))
    if len(signs) != 1 or len(numbers) != 1 or not 0 <= numbers[0][0]-signs[0] <= 5:
        return
    glyph = numbers[0][1]
    h, w = glyph.shape
    # At 720p the foot on the 1 can be wider than its stem is tall.
    stem = glyph[2:-2]
    if (.26 <= np.nonzero(stem)[1].sum()/max(1, stem.sum()*(w-1)) <= .61
            and max(stem.sum(axis=0)) >= len(stem)-1 and max(stem.sum(axis=1)) <= 4
            and max(glyph[-2:].sum(axis=1)) >= .7*w):
        return 1
    return _digit(glyph)


def amount(image, center):
    x, y = center
    gray = image[y-43:y-27, x+29:x+56].min(axis=2)
    if gray.shape != (16, 27):
        return
    votes = Counter(_read((gray > cutoff).astype(np.uint8)) for cutoff in range(110, 185, 10))
    votes.pop(None, None)
    if votes:
        value, count = votes.most_common(1)[0]
        if value and count >= 4 and count >= .85*sum(votes.values()):
            return value
