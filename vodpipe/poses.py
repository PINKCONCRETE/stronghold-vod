"""Match registered board cells against a local bank of transparent sprites.

The input point is the midpoint between the feet in a 1280 x 720 BGR frame.
A pass is one frame of evidence. Temporal agreement belongs to the caller.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import product
from operator import index
import os
from pathlib import Path
from zipfile import BadZipFile

import cv2
import numpy as np


WIDTH, HEIGHT = 136, 148
X, Y = 68, 126
_SCALES = {9: 1.13, 10: 1.086, 11: 1.025, 12: .986}
_YY, _XX = np.ogrid[:HEIGHT, :WIDTH]
_GRID_X = np.arange(24) * 3 - 34.5
_GRID_Y = np.arange(30) * 3 - 88.5


def load_poses(path: Path) -> tuple[list[tuple[str, str, str]], np.ndarray]:
    """Read (name, skin, front/back) and BGRA canvases with feet at (80, 119)."""
    try:
        data = np.load(path, allow_pickle=False)
        if not isinstance(data, np.lib.npyio.NpzFile):
            raise ValueError("Expected a pose NPZ archive")
        with data:
            names, bgra = data["names"], data["bgra"]
    except (KeyError, EOFError, BadZipFile) as exc:
        raise ValueError("Invalid pose archive, expected names and bgra") from exc
    if (not isinstance(names, np.ndarray) or not isinstance(bgra, np.ndarray)
            or names.ndim != 2 or names.shape[1] != 3 or names.dtype.kind != "U"
            or not len(names) or bgra.shape != (len(names), 140, 160, 4)
            or bgra.dtype != np.uint8):
        raise ValueError("Expected N x 3 pose names and N x 140 x 160 x 4 uint8 BGRA")
    metadata = []
    for name, skin, face in names.tolist():
        if not name.strip() or not skin.strip() or face not in ("front", "back"):
            raise ValueError("Invalid pose metadata")
        metadata.append((name.strip(), skin.strip(), face))
    return metadata, bgra


def _row(cell):
    try:
        col, row = map(int, cell.split(","))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Expected a board cell such as '6,10'") from exc
    if not 0 <= col <= 9 or row not in _SCALES:
        raise ValueError("Board cell outside the calibrated grid")
    return row


def _cyan(frame, left, top):
    # The halo covers the opening and dilation kernels without processing the
    # entire frame once for each cell.
    x0, y0 = max(0, left - 24), max(0, top - 3)
    patch = frame[y0:top + HEIGHT + 3, x0:left + WIDTH + 24]
    bar = cv2.inRange(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV), (80, 40, 100), (116, 255, 255))
    bar = cv2.morphologyEx(bar, cv2.MORPH_OPEN, np.ones((1, 19), np.uint8))
    bar = cv2.dilate(bar, np.ones((7, 8), np.uint8))
    return bar[top - y0:top - y0 + HEIGHT, left - x0:left - x0 + WIDTH]


def _upper_bar(b, g, r, scale):
    """A device overlapping the head has a short, wide red bar at its base."""
    radius = round(30 * scale)
    red = (b < 130) & (r > 130) & (r - g >= 55) & (g - b >= 10)
    band = red[:, X - radius:X + radius].mean(axis=1) >= .75
    edges = np.diff(np.pad(band.astype(np.int8), (1, 1)))
    cuts = [bottom for top, bottom in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
            if 2 <= bottom - top <= 6 and 56 * scale < Y - top < 96 * scale]
    return cuts[0] + 5 if len(cuts) == 1 else 0


def visible_patch(frame, xy, cell, anchors):
    """Return a BGR view, float32 visibility weights and perspective scale.

    Anchors are measured feet keyed by 'column,row'. The input is never drawn on.
    """
    if frame.shape != (720, 1280, 3) or frame.dtype != np.uint8:
        raise ValueError("Expected a registered 1280 x 720 uint8 BGR frame")
    x, y = map(index, xy)
    left, top = x - X, y - Y
    if not (0 <= left <= 1280 - WIDTH and 0 <= top <= 720 - HEIGHT):
        raise ValueError("Pose patch outside the frame")
    row = _row(cell)
    scale = _SCALES[row]
    roi = frame[top:top + HEIGHT, left:left + WIDTH]
    mask = (_cyan(frame, left, top) == 0).astype(np.float32)
    b, g, r = cv2.split(roi.astype(np.int16))
    mask[:_upper_bar(b, g, r, scale)] = 0

    # White attack flashes often sit inside a larger red impact.
    hit = (r >= 190) & (r - b > 26) & (r - g > 40)
    light = cv2.dilate(hit.astype(np.uint8), np.ones((11, 11), np.uint8))
    flash = (r >= 246) & (b > 203) & (g > 186) & (light > 0)
    if flash.sum() > 75:
        mask[cv2.dilate(flash.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0] = 0

    # A foreground head covers the feet of the operator behind it. Keep a
    # conservative mask in case the wider hair/weapon estimate covers too much.
    wider = np.ones_like(mask)
    for key, (u, v) in anchors.items():
        if _row(key) != row - 1 or abs(x - u) >= 48:
            continue
        s = _SCALES[row - 1]
        dx, dy = _XX - (u - left), _YY - (v - top)
        if abs(x - u) < 46:
            mask[(np.abs(dx) < 32 * s) & (dy > -87 * s)] *= .08
        extent = dy + 104 * s - (dx / 11) ** 2
        wider *= np.clip(1 - extent / 10, .015, 1)
    wider *= mask
    # Suppress thin red beams crossing the edge of the crop.
    red = ((r > 120) & (r - g > 28) & (np.abs(g - b) < 18)).astype(np.uint8)
    red = cv2.dilate(red, np.ones((3, 4), np.uint8))
    streak = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((1, 28), np.uint8))
    for x0, y0, w, h, _ in cv2.connectedComponentsWithStats(streak)[2][1:]:
        if w > 42 and h < 16 and (x0 <= 4 or x0 + w >= WIDTH - 4):
            wider[max(0, y0 - 3):y0 + h + 3] *= .1
    if wider[36:125, 40:94].mean() > .30:
        mask = wider
    return roi, mask, scale


def dim_patch(roi, mask, scale):
    """Undo low-contrast shading only when the visible center is consistent with it."""
    region = np.s_[Y - 77:Y - 14, X - 15:X + 15]
    valid = mask[region] > .4
    if not valid.any():
        return None
    low, median, high = np.percentile(roi[region][valid].mean(axis=1), [10, 50, 75])
    if high > 115 or median > 94 or low < 21:
        return None
    pixels = roi.astype(np.float32)
    weight = np.clip((123 - pixels.mean(axis=2)) / 23, 0, 1)
    visible = mask * cv2.erode(weight, np.ones((2, 2), np.uint8))
    # De-emphasize horizontal seams that would otherwise dominate after boosting.
    residual = pixels[4:-4] - .5 * (pixels[:-8] + pixels[8:])
    seams = (np.abs(residual).max(axis=2) > 36).mean(axis=1) > .46
    for y in np.flatnonzero(seams) + 4:
        visible[y - 2:y + 3] *= .08
    if visible[38:123, 42:94].mean() < .27:
        return None
    return np.clip((pixels - 34) * 3.7, 0, 255), visible, scale


def _bank(images):
    # Premultiply before downsampling to 3 px bins. Transparent pixels in a
    # sprite must never supply a background color to the correlation.
    data = images[:, 29:119, 44:116].astype(np.float32)
    data[..., :3] *= data[..., 3:] / 255
    data = data.reshape(len(data), 30, 3, 24, 3, 4).mean(axis=(2, 4))
    alpha = data[..., 3].reshape(len(data), -1)
    color = data[..., :3].reshape(len(data), -1, 3) * 255 / np.maximum(1, alpha[..., None])
    t = (color - 125) / 85
    a = np.clip((alpha - 114) / 122, 0, 1)
    y, x = np.ogrid[:30, :24]
    a *= np.where((abs(x - 11.5) <= 8.5) & (y >= 3) & (y < 23), 1, .66).ravel()
    return (a, a * t.sum(2), a * (t * t).sum(2), (a[..., None] * t).reshape(len(a), -1))


@lru_cache(maxsize=4)
def _coarse_grid(scale):
    transforms = []
    params = []
    for gain, dx, dy in product((.925, .975, 1.025, 1.075), (-4, -1, 2, 5), (-6, -3, 0, 3)):
        s = scale * gain
        transforms.append(np.float32([[3*s, 0, X + dx - 34.5*s - .45],
                                      [0, 3*s, Y + dy - 88.5*s - .5]]))
        params.extend((dx, dy, round(s, 4), flip) for flip in (False, True))
    return transforms, params


def _correlation(w, sx, st, sxx, stt, sxt):
    """Color ZNCC under the product of frame visibility and sprite opacity."""
    count = np.maximum(3 * w, 1e-4)
    vx = sxx - sx * sx / count
    vt = stt - st * st / count
    corr = (sxt - sx * st / count) / np.sqrt(np.maximum(vx, 1e-5) * np.maximum(vt, 1e-5))
    corr[(count < 150) | (vx <= 1e-5) | (vt <= 1e-5)] = -1
    return np.clip(corr, -1, 1)


def _project(samples, templates):
    # A default multithreaded BLAS can spend more time coordinating workers
    # than computing the small projections. Limit tile sizes without changing
    # the application's thread settings. One-thread workers can use one GEMM.
    tile = 32 if samples.shape[1] == 720 else 8
    if len(templates) <= tile or os.environ.get("OPENBLAS_NUM_THREADS") == "1":
        return samples @ templates.T
    blocks = [samples @ templates[i:i+tile].T for i in range(0, len(templates), tile)]
    return np.concatenate(blocks, axis=1)


def _coarse(image, scale, bank):
    transforms, params = _coarse_grid(scale)
    sample = np.empty((len(transforms), 2, 30, 24, 4), np.float32)
    for i, matrix in enumerate(transforms):
        cv2.warpAffine(image, matrix, (24, 30), dst=sample[i, 0],
                       flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    sample[:, 1] = sample[:, 0, :, ::-1]
    z = sample.reshape(-1, 720, 4)
    x, v = (z[..., :3] - 125) / 85, np.ascontiguousarray(z[..., 3])
    a, at, att, t = bank
    b, g, r = x[..., 0], x[..., 1], x[..., 2]
    corr = _correlation(_project(v, a), _project((b + g + r) * v, a), _project(v, at),
                        _project((b*b + g*g + r*r) * v, a), _project(v, att),
                        _project((x * v[..., None]).reshape(len(v), -1), t))
    # Rank individual outfits and facings first. Only merge names after fitting.
    keep = corr.max(axis=0).argsort()[::-1][:32]
    return [(int(i), *params[corr[:, i].argmax()]) for i in keep]


def _fine(image, bank, candidates, step, delta):
    """Refit each selected pose at 27 nearby shifts and scales in one remap."""
    offsets = tuple(product((-delta, 0, delta), (-step, 0, step), (-step, 0, step)))
    pts = [(i, dx+u, dy+v, s+ds, flip) for i, dx, dy, s, flip in candidates
           for ds, u, v in offsets]
    _, dx, dy, scale, flip = np.array(pts).T[:, :, None, None]
    cols = X + dx + scale * (1 - 2*flip) * _GRID_X - .5
    rows = Y + dy + scale * _GRID_Y[:, None] - .5
    maps = [np.ascontiguousarray(m, np.float32).reshape(-1, 24)
            for m in np.broadcast_arrays(cols, rows)]
    z = cv2.remap(image, *maps, cv2.INTER_LINEAR)
    b, g, r, v = [q.reshape(len(candidates), -1, 720) for q in cv2.split(z)]
    for channel in (b, g, r):
        channel -= 125
        channel /= 85
    idx = [i for i, *_ in candidates]
    a, at, att, t = (m[idx] for m in bank)

    def dot(q, p):
        return np.einsum("ijk,ik->ij", q, p)

    w = dot(v, a)
    cross = sum(dot(ch * v, t[:, j::3].copy()) for j, ch in enumerate((b, g, r)))
    corr = _correlation(w, dot((b + g + r) * v, a), dot(v, at),
                        dot((b*b + g*g + r*r) * v, a), dot(v, att), cross)
    for k, j in enumerate(corr.argmax(axis=1)):
        if corr[k, j] <= -1:
            continue
        params = pts[k * len(offsets) + j]
        yield params, round(float(corr[k, j]), 4), round(float(w[k, j] / a[k].sum()), 3)


class PoseMatcher:
    """Keep the downsampled bank in memory. No frame or previous votes are retained."""
    visible_patch = staticmethod(visible_patch)

    @staticmethod
    def abstain():
        return dict(top="", second="", score=0., gap=0., coverage=0., passed=False)

    def __init__(self, path: Path):
        self.names, images = load_poses(path)
        self._bank = _bank(images)

    def _rank(self, image, candidates, step, delta):
        by_name = {}
        for params, score, coverage in _fine(image, self._bank, candidates, step, delta):
            name = self.names[params[0]][0]
            if name not in by_name or score > by_name[name][1]:
                by_name[name] = (params, score, coverage)
        return sorted(by_name.values(), key=lambda item: -item[1])

    def match(self, frame, xy, cell, anchors, *, dim=False, refine=False):
        """Optionally compensate dimming or add a final one-pixel refinement."""
        patch = visible_patch(frame, xy, cell, anchors)
        if dim:
            patch = dim_patch(*patch)
            if patch is None:
                return self.abstain()
        return self.match_patch(*patch, refine=refine)

    def match_patch(self, roi, mask, scale, *, refine=True):
        """Fit an already registered visible region, including locked preparation."""
        if roi.shape != (HEIGHT, WIDTH, 3) or mask.shape != (HEIGHT, WIDTH) or not .6 <= scale <= 1.5:
            raise ValueError("Expected a registered pose patch and visibility mask")
        # A solid tint has inter-channel variance but no spatial information.
        center = np.s_[Y-90:Y, X-36:X+36]
        _, spread = cv2.meanStdDev(roi[center], mask=(mask[center] > .4).astype(np.uint8))
        if spread.max() < 2:
            return self.abstain()
        image = np.dstack((roi, mask)).astype(np.float32, copy=False)
        image = cv2.GaussianBlur(image, (5, 5), scale * .95)
        candidates = _coarse(image, scale, self._bank)
        ranked = self._rank(image, candidates, 2, .026)
        if refine and ranked:
            ranked = self._rank(image, [v[0] for v in ranked[:20]], 1, .014)
        if not ranked:
            return self.abstain()
        (i, dx, dy, s, flip), score, coverage = ranked[0]
        name, skin, face = self.names[i]
        second = self.names[ranked[1][0][0]][0] if len(ranked) > 1 else ""
        gap = round(score - ranked[1][1], 4) if second else 0.
        return dict(top=name, second=second, score=score, gap=gap, coverage=coverage,
                    passed=score >= .74 and gap >= .06 and coverage >= .30,
                    skin=skin, face=face, flip=flip, dx=dx, dy=dy, scale=round(s, 4),
                    pose_index=i)
