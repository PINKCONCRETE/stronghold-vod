"""Follow a recorded pointer through a fast release or a suspect orange fit.

Only called for an already settled placement. Keep these samples separate
from the ordinary arrow reader and its cache. No observation of the later
board, or of a subsequent drag, may decide a heading.
"""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import sparse
from .board_geometry import _wedge
from .board_prep import locate
from .poses import X, Y
from .prep_compass import corners
from .prep_contacts import window
from .prep_pointer import pointer


def _ink(image, dest, anchor):
    """Measure the orange pixels of precisely the original winning wedge."""
    _, x, _, high = anchor["p"]
    _, y, scale = locate("shop", dest, high)
    _, _, xx, yy = _wedge(round(.93*scale, 4), anchor["a"]["top"])
    dx, dy = anchor["a"]["offset"]
    pixels = image[y+dy+yy-Y, x+round(29*scale)+dx+xx-X]
    hsv = cv2.cvtColor(pixels[None], cv2.COLOR_BGR2HSV)[0]
    h, s, v = hsv.T
    mask = (h >= 12) & (h <= 23) & (s >= 154) & (v >= 94)
    return dict(total=len(hsv), count=int(mask.sum()),
                saturated=int((mask & (s >= 200) & (v >= 185)).sum()),
                bright=int((mask & (s >= 210) & (v >= 215)).sum()),
                median=int(np.median(s[mask])) if mask.any() else 0)


def _faded(marker, ink):
    """Veto only combinations of weak colour AND unreliable geometry."""
    n = ink["count"]
    if (not 0 < n == marker["pixels"] <= ink["total"] or ink["bright"]
            or not 154 <= ink["median"] <= 180 or not 0 <= ink["saturated"] <= .18*n):
        return False
    edge = abs(marker["offset"][0]) >= 6 and marker["score"] < .54
    glow = marker["top"] == "上" and (marker["gap"] <= .21 or n >= .82*ink["total"])
    return edge or glow


def _tip(frames, end):
    from .prep_chevron import _outline
    last = max((i for i, frame in enumerate(frames) if _outline(frame)), default=-1)
    if not 2 <= last < len(frames)-1:
        return []
    run = frames[last-2:last+2]
    if (not end-.075 <= run[2]["t"] <= end+.04 or not all(_outline(f) for f in run[:3])
            or not all(.012 <= b["t"]-a["t"] <= .056 for a, b in zip(run, run[1:]))):
        return []
    return [f["t"] for f in run]


def _sweep(points, dest, boss):
    """Measure the motion from inside the outline through its disappearance.

    The cursor hotspot is often below the centre. Require a lateral stroke
    within the diamond, plus a further step on the first frame without it.
    """
    if (len(points) != 4 or any(p["score"] < .54 or p["margin"] < .19 or p["gray"] < .32
                              for p in points)):
        return
    left, _, right, _ = corners(dest, boss)
    x, y = (left[0]+right[0])*.5, left[1]
    pos = [(p["x"]-x, p["y"]-y) for p in points]
    if abs(pos[0][0]) > 49 or abs(pos[0][1]) > 62:
        return
    sign = 1 if pos[2][0] > 0 else -1
    forward = [p[0]*sign for p in pos]
    cross = [abs(y0-pos[0][1]) for _, y0 in pos]
    if (not 45 <= forward[2] <= 242 or not forward[2]+10 <= forward[3] <= 282
            or forward[2]-forward[0] < max(50, 2.3*cross[2]) or forward[3]-forward[0] < max(70, 2.3*cross[3])
            or min(b-a for a, b in zip(forward, forward[1:])) < -4 or forward[3] < 1.5*abs(pos[3][1])):
        return
    return "右" if sign == 1 else "左"


def _support(anchors, side):
    if any(v["a"]["passed"] and v["a"]["top"] != side for v in anchors):
        return []
    good = [v for v in anchors if v["mode"] == "shop" and v["a"]["top"] == side
            and v["a"]["score"] >= .16 and v["a"]["gap"] >= .14]
    if (len(good) < 3 or good[-1]["t"]-good[0]["t"] < .06
            or len(good) < 5 and not any(v["a"]["passed"] for v in good)
            or any(b["t"]-a["t"] > .16 for a, b in zip(good, good[1:]))):
        return []
    return [v["t"] for v in good]


def _opposed(cue, frames, anchors, dest, boss, end, result):
    from .prep_chevron import _motion, _outline, _read
    if result["method"] != "chevron" or not result["conflict"]:
        return []
    side = result["side"]
    wins = [f for f in frames if f["t"] in result["times"]][-3:]
    if (len(wins) != 3 or end-wins[-1]["t"] > .09
            or not all(.012 <= b["t"]-a["t"] <= .06 for a, b in zip(wins, wins[1:]))
            or not all(_outline(f) and _read(f)[1] >= .75 and _read(f)[2] >= .34 for f in wins)
            or not all(_motion(f, dest, boss, side) for f in wins[-2:])):
        return []
    rival = [(t, d) for t, d in cue["arrows"] if d != side]
    hits = [v for v in anchors if v["a"]["passed"] and v["a"]["top"] != side]
    if (not hits or rival != [(v["t"], v["a"]["top"]) for v in hits]
            or any(v["a"]["score"] >= .65 for v in hits)):
        return []
    # During zoom the badge is not registered. Require an immediate repeat
    # in the fixed view, with the same position, colour fit and heading.
    for i, hit in enumerate(hits):
        if hit["mode"] == "shop":
            continue
        if hit["mode"] != "zoom" or hit["p"] or i+1 == len(hits):
            return []
        follower = hits[i+1]
        if (follower["mode"] != "shop" or follower["t"]-hit["t"] > .056
                or follower["a"]["top"] != hit["a"]["top"]
                or abs(follower["a"]["score"]-hit["a"]["score"]) > .05
                or max(abs(a-b) for a, b in zip(hit["a"]["offset"], follower["a"]["offset"])) > 2):
            return []
    return [v for v in hits if v["mode"] == "shop"]


def plan(q, dest, tier, boss, cue, frames, anchors, limit, result, prior):
    from .prep_chevron import _read
    start, end = window(q)
    stamps = [v["t"] for v in frames]
    at = [v["t"] for v in anchors]
    plates = [v["p"] for v in anchors if v["mode"] == "shop"]
    if (result and not result["conflict"] or not result and prior or "aim_conflict" in q.get("flags", ())
            or cue.get("dest") != dest or q.get("dest") != dest or not stamps or stamps != sorted(set(stamps))
            or not max(start-.018, end-.34) <= stamps[0] or stamps[-1] > end+.09 or stamps[-1] >= limit
            or at != sorted(set(at)) or any(not end < t < min(end+.62, limit) for t in at)
            or len(plates) < 3 or any(not p or p[0] != tier or p[2] < .8 for p in plates)
            or max(p[1] for p in plates)-min(p[1] for p in plates) > 3 or len({p[3] for p in plates}) != 1):
        return [], []
    if result:
        return [], _opposed(cue, frames, anchors, dest, boss, end, result)
    if cue.get("prompts") or cue.get("conflict") or any(_read(f) for f in frames):
        return [], []
    return _tip(frames, end), []


def read(reader, dest, tips, rivals):
    times = tips or [v["t"] for v in rivals]
    if not times or not getattr(reader, "get_cap", None) or getattr(reader, "cue", None) is None:
        return
    by_time = {v["t"]: v for v in rivals}
    data = []
    for _, t, image in sparse(reader.get_cap(), 0, [round(t*1000) for t in times], times[0]-.05, times[-1]+.05):
        t = round(t, 3)
        if t not in times:
            return
        if tips:
            data.append(dict(t=t, point=pointer(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), reader.cue)))
        else:
            data.append(dict(t=t, ink=_ink(image, dest, by_time[t])))
    return data


def resolve(samples, dest, boss, cue, anchors, result, tips, rivals):
    """Replay the independent evidence at review time."""
    if not samples or [r["t"] for r in samples] != (tips or [r["t"] for r in rivals]):
        return
    if tips:
        side = _sweep([r["point"] for r in samples], dest, boss)
        if side and all(label == side for _, label in cue["arrows"]):
            support = _support(anchors, side)
            if support:
                return dict(method="swipe", side=side, conflict=False, times=tips, landing=support)
    elif rivals and all(_faded(v["a"], r["ink"]) for r, v in zip(samples, rivals, strict=True)):
        return dict(result, conflict=False, faded=[v["t"] for v in rivals])
