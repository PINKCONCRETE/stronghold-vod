"""Screen geometry for a registered 16:9 battle view. No roster or labels."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from .poses import HEIGHT, WIDTH, X, Y
from .vision import canonical, viewport


# Nominal bar top, raised bar top, and bar-to-feet offset by perspective row.
ROWS = {9: (489, 470, 9), 10: (408, 390, 9), 11: (334, 315, 11), 12: (264, 246, 12)}
RADII = {9: 1.04, 10: 1., 11: .945, 12: .91}
# Include the full leftmost rail on a mirrored map (centre around x=210).
LEFT = 150


def register(image):
    layout = viewport(image)
    if layout != "canvas_16x9":
        image = canonical(image, layout)[54:1026]
    if image.shape[:2] != (720, 1280):
        image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA)
    return image


def _thin_bars(bgr):
    # Blue ice can join an HSV component to the entire background. Score
    # two very thin rows at each possible height, independently of connectivity.
    blue, green, red = cv2.split(bgr.astype(np.int16))
    ok = ((blue >= 189) & (blue <= 250) & (green >= 158) & (green <= 213)
          & (red >= 73) & (red <= 157) & (blue-red > 60) & (green-red > 32)
          & (blue-green > 8) & (blue-green < 65))
    distance = abs(blue-220) + abs(green-187) + abs(red-116)
    weights = ok.astype(np.float32)*(.6+.4*np.maximum(0, 1-distance.astype(np.float32)/77))
    score = cv2.boxFilter(weights, cv2.CV_32F, (54, 2), anchor=(27, 0))
    for row, (base, raised, offset) in ROWS.items():
        for col in range(10):
            ctr = round((36+2*(12-row))*20/9*(col-5)+675.56)-LEFT
            options = []
            for height in (base, raised):
                a = height-220-5
                _, strength, _, (dx, dy) = cv2.minMaxLoc(score[a:a+11, ctr-3:ctr+4])
                options.append((strength, a+dy, ctr+dx-3))
            strength, y, x = max(options)
            if strength < .48:
                continue
            valid = np.flatnonzero(ok[y:y+2, x-36:x+37].any(axis=0))
            if len(valid):
                center = round(x-36+.5*(valid[0]+valid[-1]))
                u = min(ctr+5, max(ctr-5, center))
                yield f"{col},{row}", [u+LEFT, y+220-offset]


@lru_cache(maxsize=1)
def _warning_symbol():
    # Geometric icon inside the friendly goal. Its lower rim can be exactly
    # aligned with the HP track of a raised tile, including on mirrored maps.
    mark = np.zeros((31, 37), np.uint8)
    cv2.polylines(mark, [np.int32([[18, 2], [2, 28], [34, 28]])], True, 255, 3)
    mark[12:21, 17:20] = 255
    mark[23:26, 17:20] = 255
    return mark


def _goal_rim(frame, x, y):
    # Require two wide cyan edges *and* the alert marker. Ice and skill
    # effects can easily produce the edges alone. Never blacklist a tile.
    def width(strip):
        b, g, r = cv2.split(strip.astype(np.int16))
        cyan = (b > 161) & (b-r > 37) & (g-r > 10) & (g > 105)
        return cyan.sum(axis=1).max()

    if (width(frame[y-4:y+5, x-65:x+65]) < 82 or
            width(frame[y-100:y-73, x-65:x+65]) < 60):
        return False
    crop = cv2.cvtColor(frame[y-72:y-22, x-45:x+45], cv2.COLOR_BGR2GRAY)
    return cv2.matchTemplate(crop, _warning_symbol(), cv2.TM_CCOEFF_NORMED).max() >= .58


def _short_bars(region, *, softened=False):
    """A depleted upper rail can still have a full orange rail under it."""
    warm = cv2.inRange(region, (0, 105, 160), (74, 200, 255))
    warm = cv2.morphologyEx(warm, cv2.MORPH_OPEN, np.ones((1, 32), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(warm)[2][1:].tolist():
        if not (45 <= w <= 69 and 2 <= h <= 6 and area >= 1.6*w):
            continue
        top = y+220-4
        row = min(ROWS, key=lambda r: min(abs(top-v) for v in ROWS[r][:2]))
        if min(abs(top-v) for v in ROWS[row][:2]) > 4:
            continue
        center = x+LEFT+w//2
        pitch = (36+2*(12-row))*20/9
        col = round((center-675.56)/pitch)+5
        if not 0 <= col <= 9 or abs(center-675.56-pitch*(col-5)) > 12:
            continue
        if y < 6:
            continue
        b, g, r = cv2.split(region[y-6:y+h, x:x+w].astype(np.int16))
        blue = (b > 177) & (g > 140) & (b-r > 52) & (b-g > 6)
        orange = (r-g > 38) & (g-b > 51)
        if (blue[:5, :32].sum(axis=1) >= 21).sum() < 2:
            continue
        warm_rows = orange[6:].sum(axis=1)
        if softened:
            # Antialiasing along the top edge. These candidates additionally
            # require a confirmed shield emblem in the locked formation.
            if h < 3 or not 32 <= warm_rows[0] < 40 or min(warm_rows[1:3]) < 40:
                continue
        elif min(warm_rows[:2]) < 40:
            continue
        yield f"{col},{row}", [center, top-ROWS[row][2]]


def shield_bars(frame):
    for cell, xy in _short_bars(frame[220:520, LEFT:1150], softened=True):
        if not _goal_rim(frame, xy[0], xy[1]+ROWS[int(cell.split(",")[1])][2]):
            yield cell, xy


def anchors(frame):
    """Propose ground and elevated cells only from visible friendly bars."""
    if frame.shape != (720, 1280, 3) or frame.dtype != np.uint8:
        raise ValueError("Expected registered 1280x720 uint8 BGR frame")
    region = frame[220:520, LEFT:1150]
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    cyan = cv2.inRange(hsv, (80, 40, 100), (116, 255, 255))
    cyan = cv2.morphologyEx(cyan, cv2.MORPH_OPEN, np.ones((1, 19), np.uint8))
    result = {}
    for x, y, width, h, area in cv2.connectedComponentsWithStats(cyan)[2][1:].tolist():
        if not (54 <= width <= 69 and 2 <= h <= 6 and area >= .68*width*h):
            continue
        y += 220
        row = min(ROWS, key=lambda r: min(abs(y-v) for v in ROWS[r][:2]))
        if not -29 <= y-ROWS[row][0] <= 12:
            continue
        u = x+LEFT+width//2
        pitch = (36+2*(12-row))*20/9
        col = round((u-675.56)/pitch)+5
        if 0 <= col <= 9 and abs(u-675.56-pitch*(col-5)) <= 14:
            result[f"{col},{row}"] = [u, y-ROWS[row][2]]
    for key, xy in _thin_bars(region):
        if key not in result or not close_to(result[key], xy):
            result[key] = xy
    candidates = {cell: xy for cell, xy in result.items() if bar_contrast(frame, cell, xy)}
    for cell, xy in _short_bars(region):
        candidates.setdefault(cell, xy)
    return {cell: xy for cell, xy in candidates.items()
            if not _goal_rim(frame, xy[0], xy[1]+ROWS[int(cell.split(",")[1])][2])}


def bar_contrast(frame, cell, xy):
    """A cyan bar has a contrasting second rail below it, even on blue ice."""
    x, y = xy
    y += ROWS[int(cell.split(",")[1])][2]
    blue, green, red = cv2.split(frame[y:y+9, x-25:x+25].astype(np.int16))
    core = ((blue >= 174) & (green >= 132) & (red <= 174)
            & (blue-red > 40) & (blue-green > 5))
    if core[:4].any(axis=0).mean() < .50:
        return False
    contrast = blue-red
    edge = ((blue[:4].max(0)-blue[5:9].min(0) >= 36)
            & (contrast[:4].max(0)-contrast[5:9].min(0) >= 34))
    return bool(edge.mean() >= .40)


def close_to(xy, center):
    return bool(xy and center and abs(xy[0]-center[0]) <= 8 and abs(xy[1]-center[1]) <= 9)


def view_signature(image):
    small = cv2.resize(image, (640, 360), interpolation=cv2.INTER_AREA)
    return tuple(small[t:b, l:r].astype(np.float32) for l, t, r, b in
                 ((38, 90, 71, 220), (237, 24, 398, 46), (550, 0, 600, 43), (175, 290, 515, 333)))


def same_view(a, b):
    scores = [float(cv2.matchTemplate(u, v, cv2.TM_CCOEFF_NORMED)[0, 0]) for u, v in zip(a, b)]
    return scores[3] >= .65 and sum(v < .65 for v in scores[:3]) < 2


@lru_cache(maxsize=16)
def _wedge(s, direction):
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    u, v = (xx-X)/s, (yy-Y+15*s)/s
    a, b = {"右": (u, v), "左": (-u, v), "上": (-v/.79, u*.78), "下": (v/.79, u*.78)}[direction]
    h = abs(b)
    wedge = (h <= 18.5) & (a >= 28.5-.019*h**2) & (a <= 40.-.89*h)
    if direction in ("上", "下"):
        wedge &= abs(u) <= 20
    yy, xx = np.where(wedge)
    l, t, r, b = xx.min(), yy.min(), xx.max()+1, yy.max()+1
    mask = wedge[t-3:b+3, l-3:r+3].astype(np.float32)
    ring = cv2.dilate(mask, np.ones((7, 7), np.uint8))-mask
    kernel = mask/mask.sum()-.74*ring/max(1, ring.sum())
    return (l, t, r, b), kernel, xx, yy


def pointer(frame, xy, row):
    """Local orange arrow, with two-arm support required for vertical directions."""
    x, y = xy
    patch = frame[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH]
    h, sat, val = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV))
    ink = ((h >= 12) & (h <= 23) & (sat >= 167) & (val >= 145)).astype(np.float32)
    s = RADII[row]
    results = []
    for direction in ("右", "左", "上", "下"):
        (l, t, r, b), kernel, xx, yy = _wedge(s, direction)
        score_map = cv2.matchTemplate(ink[t-6:b+6, l-6:r+6], kernel, cv2.TM_CCORR)
        _, score, _, (ox, oy) = cv2.minMaxLoc(score_map)
        pts = ink[yy+oy-3, xx+ox-3]
        if direction in ("上", "下"):
            valid = min(pts[xx-X < -5].sum(), pts[xx-X > 5].sum()) >= max(5, 8*s*s)
        else:
            valid = pts.sum() >= 24*s*s and np.ptp(yy[pts > 0]) > 9*s
        results.append((round(max(0., score), 3), direction, bool(valid)))
    results.sort(reverse=True)
    score, direction, valid = results[0]
    if valid and score >= .18 and score-results[1][0] >= .09:
        return direction
    return None
