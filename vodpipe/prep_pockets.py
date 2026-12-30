"""Check the two small equipment segments next to the cost plaque."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .io import field_id, load, save
from .prep_read import _rank_hits, positions
from .prep_roster import _centers, _match
from .prep_scan import digest


def glyph(n):
    """Synthetic UI glyph for one or two filled equipment positions."""
    image = np.full((10, 35), 21, dtype=np.uint8)
    image[[0, -1]] = 58
    image[3:7, 3:16] = 218
    image[3:7, 19:32] = 218 if n == 2 else 48
    return image


SHAPES = [glyph(1), glyph(2)]


def segments(gray, slot, plaque):
    x = plaque[1]
    if slot.startswith("h"):
        y = 410
    else:
        j = 12-int(slot.split(",")[1])
        y = (132, 180, 235, 292)[j] - ((13, 14, 14, 15)[j] if plaque[3] else 0)
    patch = gray[y-13:y+13, x+7:x+56]
    scores = []
    for n, needle in enumerate(SHAPES, 1):
        _, value, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(patch, needle, cv2.TM_CCOEFF_NORMED))
        scores.append((value, n, dx, dy))
    (best, n, dx, dy), (second, *_) = sorted(scores, reverse=True)
    roi = patch[dy:dy+10, dx:dx+35]
    left = roi[3:7, 4:15].mean()
    right = roi[3:7, 20:31].mean()
    bars = None
    if best < .47:
        bars = 0
    elif (best >= .75 and best-second >= .09 and left > 150
          and (n == 2 and right > 150 or n == 1 and right < 100)):
        bars = n
    return dict(count=bars, score=round(best, 3), margin=round(best-second, 3), offset=[dx+7, dy-13])


def inventory(gray, ranks, boss):
    """Up to five distinct item plaques. Retain screen x to detect camera changes."""
    raw = list(_rank_hits(gray, ranks, 343, 7))
    origins = (292, 543) if boss else (506,)
    visible = []
    for x, tier, score in raw:
        if score < .72 or min(abs(x-(a+74*i)) for a in origins for i in range(5)) > 4:
            return None
        visible.append([x, tier])
    return visible if len(visible) <= 5 else None


def plan(row, gear):
    actions = {q["id"]: q for q in row["actions"]}
    needed = defaultdict(set)
    for v in gear:
        h = v.get("hover")
        if not h or h["full"] or h["pocket"] is None or v["dialog"]:
            continue
        q = actions[v["id"]]
        if q["action"] != "item_drag" or not q["name"]:
            continue
        for times in q["proof"]["slot_times"].values():
            for t in times:
                needed[t].add(h["slot"])
    return needed


def observe(cap, row, needed, ranks, model):
    if not needed:
        return []
    a = row["start"]
    targets = {round((t-a)*1000): t for t in needed}
    result = []
    for dt, t, image in sparse(cap, a, sorted(targets), max(0., a-.04), row["t"]):
        stamp = targets[dt]
        if abs(t-stamp) > .002:
            raise ValueError("Equipment frame and preparation sample disagree")
        spots = positions(image, ranks, row["round"] >= 14)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        wall = _centers(spots)
        shelf = inventory(gray, ranks, row["round"] >= 14)
        for slot in sorted(needed[stamp]):
            if slot not in spots or spots[slot][2] < .72:
                continue
            plaque = spots[slot]
            reading = segments(gray, slot, plaque)
            vote = _match(model, image, stamp, slot, spots, wall)
            result.append(dict(slot=slot, t=stamp, tier=plaque[0], high=plaque[3],
                               shelf=shelf, pose=vote, **reading))
    return result


def profile(board, cues):
    board = Path(board)
    paths = [Path(__file__).with_name(f+".py") for f in (
        "prep_pockets", "prep_read", "prep_roster", "board_rewind", "board_prep", "board_geometry",
        "board_frames", "poses", "scan", "vision")]
    paths.extend([board/"poses.npz", board/"emblems.npz", cues])
    if (board/"boss_poses.npz").is_file():
        paths.append(board/"boss_poses.npz")
    return field_id([digest(p) for p in paths])


def check(cap, row, gear, ranks, model, cache, signature):
    needed = plan(row, gear)
    stamps = [[t, sorted(v)] for t, v in sorted(needed.items())]
    code = field_id([signature, row["board_key"], row["start"], row["t"], stamps])
    path = Path(cache)/(code+".json")
    if path.is_file():
        obj = json.loads(load(path))
        if obj["key"] != code or field_id(obj["readings"]) != obj["digest"]:
            raise ValueError("Stale equipment segment cache")
        return obj["readings"]
    readings = observe(cap, row, needed, ranks, model)
    save(path, json.dumps(dict(key=code, readings=readings, digest=field_id(readings)),
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return readings
