"""Read a small HUD counter by matching printed glyphs, without a model or video assets."""
from functools import lru_cache

import cv2
import numpy as np


def _feature(mask):
    tile = np.zeros((30, 24), np.float32)
    tile[2:-2, 2:-2] = cv2.resize(mask.astype(np.float32), (20, 26))
    tile = cv2.GaussianBlur(tile, (5, 5), 1.2)
    return (tile / max(1e-6, float(np.linalg.norm(tile)))).ravel()


@lru_cache(maxsize=1)
def _alphabet():
    # Shape variants are generated once. No calibration screenshots in the package.
    def glyph(digit, face, thickness):
        mat = np.zeros((74, 64), np.uint8)
        cv2.putText(mat, str(digit), (0, 58), face, 2, 1, thickness)
        x, y, w, h = cv2.boundingRect(mat)
        return _feature(mat[y:y+h, x:x+w])

    fonts = (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_COMPLEX)
    return np.array([[glyph(i, f, t) for f in fonts for t in (3, 6)] for i in range(10)])


def _digit(mask):
    h, w = mask.shape
    # A narrow 1 needs a continuous stem. Reject unrelated vertical edges.
    if w < .56 * h:
        return 1 if .24*h <= w and mask.sum(axis=0).max() > .8*h and mask.mean() < .70 else None
    scores = (_alphabet() @ _feature(mask)).max(axis=1)
    # A footed 1 can be as wide as a 2. Keep its template in the competition.
    if mask.sum(axis=0).max() < .78*h:
        scores[1] = 0
    # Distinguish the open left edge of a 3 from the two loops of an 8.
    if mask[h//3:2*h//3, :max(1, w//5)].mean() < .20:
        scores[8] = 0
    best, runner_up = np.argsort(-scores)[:2]
    if scores[best] < .83 or scores[best] - scores[runner_up] < .024:
        return None
    return int(best)


def read_counter(patch, *, free=False):
    """A canonical gold crop or the area immediately following the FREE label."""
    if patch.size == 0:
        return None
    if free:
        mask = patch.min(axis=2) > 136
    else:
        b, g, r = cv2.split(patch.astype(np.int16))
        # A gold-income flash can join the first digit to the outline.
        if np.median(g) > 95:
            return None
        mask = (r > 136) & (g > 93) & (r-b > 40)
    mask = mask.astype(np.uint8)
    components = cv2.connectedComponentsWithStats(mask)[2][1:]
    boxes = sorted((int(x), int(y), int(w), int(h)) for x, y, w, h, area in components
                   if 13 <= h <= 22 and 3 <= w <= 19 and 24 <= area <= 230)
    if not 1 <= len(boxes) <= (2 if free else 3):
        return None
    if not free:
        center = (boxes[0][0]+boxes[-1][0]+boxes[-1][2]) / 2
        if abs(center - patch.shape[1]/2) > 5:
            return None
    number = 0
    for index, (x, y, w, h) in enumerate(boxes):
        if x == 0 or x+w == mask.shape[1] or abs(y+h/2 - mask.shape[0]/2) > 4:
            return None
        if index:
            px, py, pw, ph = boxes[index-1]
            if not 0 <= x-px-pw <= 7 or abs(py+ph-y-h) > 3:
                return None
        value = _digit(mask[y:y+h, x:x+w])
        if value is None or (not index and value == 0 and len(boxes) > 1):
            return None
        number = number*10 + value
    return number if not free or number > 0 else None
