"""Recheck apparently unchanged equipment through a short hover animation."""
from __future__ import annotations

from itertools import combinations
import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_release import compare
from .prep_scan import digest


def _hold(hover, samples):
    if not hover:
        return True
    from .prep_rack import _bar
    a, b = (_bar(samples[s], hover["slot"]) for s in ("before", "after"))
    expected = 2 if hover.get("full") else hover.get("pocket")
    return bool(a and b and expected in (0, 1, 2) and a["count"] == b["count"] == expected
                and a["tier"] == b["tier"] and a["high"] == b["high"] and abs(a["x"]-b["x"]) <= 3)


def _steady_bars(samples):
    # Exclude a refill of the same item after a successful equip. A single
    # missing bar reading is not a change. Every visible unit must still
    # be present with the same cost, height and readable equipment count.
    sides = []
    for side in ("before", "after"):
        units = {}
        times = {}
        for f in samples[side]:
            for key, u in f["units"].items():
                values = units.setdefault(key, set())
                if u["count"] is not None:
                    values.add((u["tier"], u["high"], u["count"]))
                    times.setdefault(key, set()).add(f["t"])
        if any(len(times.get(key, ())) < 2 for key in units):
            return False
        sides.append(units)
    return bool(sides[0] and sides[0] == sides[1] and all(len(v) == 1 for v in sides[0].values()))


def _clear_edges(values, old, i, edge):
    # Require comparable colours, detailed contours and a unique match.
    # All peer icons must agree in the original colour crops.
    detail, gradient, other = edge
    return (len(values) == 5 and .89 <= detail <= 1 and .90 <= gradient <= 1
            and -1 <= other <= detail-.20 and .82 <= values[i][0] <= 1 and 0 <= values[i][1] <= 25
            and all(not tier or j == i or .92 <= values[j][0] <= 1 and 0 <= values[j][1] <= 16
                    for j, tier in enumerate(old)))


def confirm(samples, info, hover):
    """Two pre-drag images must each match three post-drag images, across the shelf."""
    vals = samples.get("icon_run")
    if (not vals or info["left"] != info["right"] or info["layout"] not in (506, 292, 543)
            or not _hold(hover, samples)):
        return
    a, b = info["before"], info["after"]
    pos = int(info["origin"][1:])
    x, y, matrix = (vals[k] for k in ("before", "after", "scores"))
    if (len(x) != 2 or len(y) != 3 or len(matrix) != 6
            or not x[0]+.055 <= x[1] < y[0] or x[1] < a[-1]-.17
            or not y[0] < y[1] < y[2] or y[2]-y[0] < .10 or y[2] < b[-1]-.18
            or not set(x).issubset(a) or not set(y).issubset(b)):
        return
    if "edges" in vals:
        edges = vals["edges"]
        if (not hover and len(edges) == len(matrix) and _steady_bars(samples)
                and all(_clear_edges(vals, info["left"], pos, e) for vals, e in zip(matrix, edges))):
            return dict(before=x, after=y, outline=True)
        return
    for scores in matrix:
        if (len(scores) != 5 or not all(not rank or .88 <= score <= 1 and 0 <= error <= 18
                                        for rank, (score, error) in zip(info["left"], scores))
                or scores[pos][0] < .90):
            return
    if max(s[pos][0] for s in matrix) >= .93:
        return dict(before=x, after=y)


def read(reader, row, q, data, view_tier):
    from .prep_contacts import window
    from .prep_rack import _pickup, _stable
    layout = next((f["layout"] for f in data["before"] if f["layout"]), None)
    if layout not in (506, 292, 543):
        return
    left = _stable([f for f in data["before"] if f["shelf"] is not None])
    right = _stable([f for f in data["after"] if f["shelf"] is not None], .028)
    if not left or not right:
        return
    old, a = left
    new, b = right
    if old != new or min(len(a), len(b)) < 3:
        return
    picked = _pickup(layout, data["press"], window(q)[0], old, view_tier)
    if not picked:
        return
    key = field_id([reader.signature, digest(__file__), row["key"], q["id"], layout, old, a, b, picked])
    path = Path(reader.cache)/("still-"+key+".json")
    if path.exists():
        obj = json.loads(load(path))
        if obj["key"] != key or field_id(obj["hit"]) != obj["digest"]:
            raise ValueError("Stale repeated shelf match")
        return obj["hit"]
    stamps = [round(t*1000) for t in a+b]
    icons = {}
    for _, t, img in sparse(reader.get_cap(), 0, stamps, a[0]-.04, b[-1]+.04):
        icons[round(t, 3)] = [cv2.resize(img[357:405, x+4:x+64], (36, 40), interpolation=cv2.INTER_AREA)
                              for x in range(layout, layout+5*74, 74)]
    result = match(icons, old, a, b, picked[0])
    save(path, json.dumps(dict(key=key, hit=result, digest=field_id(result)), allow_nan=False))
    return result


def _edges(x, frames, old, i):
    def layers(image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype("float32")
        return gray-cv2.GaussianBlur(gray, (0, 0), 4.), cv2.Sobel(gray, cv2.CV_32F, 0, 1)

    def score(p, image):
        # Skip the hand's price badge at lower left.
        core = p[2:-4, 8:-5]
        if core.std() < 5:
            return -1.
        return round(float(cv2.matchTemplate(image, core, cv2.TM_CCOEFF_NORMED).max()), 3)

    detail, grad = layers(x)
    results = [layers(f) for f in frames]
    other = max((score(detail, v[0]) for j, v in enumerate(results) if j != i and old[j]), default=-1.)
    return [score(detail, results[i][0]), score(grad, results[i][1]), other]


def match(icons, old, a, b, i):
    # TM_CCOEFF_NORMED reports a perfect match for a constant template.
    usable = {t for t, frames in icons.items() if len(frames) == len(old)
              and all(not rank or max(img[4:-4, 5:-5].std(axis=(0, 1))) > 4
                      for rank, img in zip(old, frames))}
    scores, contours = {}, {}
    for t in a:
        for u in b:
            if t >= u or t not in usable or u not in usable:
                continue
            vals = [compare(x, y) for x, y in zip(icons[t], icons[u])]
            if vals[i][0] >= .90 and all(not rank or c >= .88 and e <= 18 for rank, (c, e) in zip(old, vals)):
                scores[t, u] = vals
            if .82 <= vals[i][0] and vals[i][1] <= 25:
                edge = _edges(icons[t][i], icons[u], old, i)
                if _clear_edges(vals, old, i, edge):
                    contours[t, u] = vals, edge
    result = _sequence(old, a, b, i, scores)
    if result or not contours:
        return result
    return _sequence(old, a, b, i, {k: v[0] for k, v in contours.items()}, contours)


def _sequence(old, a, b, i, scores, contours=None):
    best = None
    for left in combinations(a, 2):
        if left[1]-left[0] < .055 or left[1] < a[-1]-.17:
            continue
        common = [u for u in b if all((t, u) in scores for t in left)]
        if len(common) < 3 or common[-1]-common[0] < .10 or common[-1] < b[-1]-.18:
            continue
        right = [common[0], common[len(common)//2], common[-1]]
        matrix = [scores[t, u] for t in left for u in right]
        floor = min(c for row in matrix for rank, (c, e) in zip(old, row) if rank)
        if (contours or max(s[i][0] for s in matrix) >= .93) and (not best or floor > best[0]):
            result = dict(before=list(left), after=right, scores=matrix)
            if contours:
                result["edges"] = [contours[t, u][1] for t in left for u in right]
            best = floor, result
    if best:
        return best[1]
