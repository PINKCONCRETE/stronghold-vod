"""Short confirmation prompts can be shorter than a 10 Hz sample."""
from __future__ import annotations

import math

import cv2

from .board_frames import sparse
from .prep_read import _rank_hits, sale_popup
from .prep_roster import gain_windows


def inspect_target(image, t, xy, cues, model):
    # A click pans the camera towards the selected operator. Both the badge
    # and the confirmation box move. Find the badge again in this very frame.
    if model is None or abs(xy[1]-343) > 4:
        return {}
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    candidates = [(x+23, rank) for x, rank, score in _rank_hits(gray, cues["ranks"], 410)
                  if abs(x+23-xy[0]) <= 29 and score >= .72]
    if len(candidates) != 1:
        return {}
    x, rank = candidates[0]
    centers = {"0,9": (x, 487, .94)}
    fit = model._inspect([(t, image, "shop")], "0,9", centers)["hits"][0]
    if fit["passed"] and fit["score"] >= .70 and fit["gap"] >= .12:
        return dict(pose=fit["top"], score=fit["score"], tier=rank, x=x)
    return {}


def sale_checks(cap, reader, rows, start, end, *, offset=0., model=None):
    if not reader.cues:
        return []
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    found = {}
    for a, z, old, new in gain_windows(rows):
        begin = a-.53
        offsets = (round(i*1000/fps) for i in range(math.ceil((z-begin+.05)*fps)))
        for _, time, image in sparse(cap, begin-offset, offsets, max(0., start-offset-.02), end-offset):
            xy = sale_popup(image, reader.cues["sell"])
            if not xy or reader.ui.spectator(image):
                continue
            t = round(time+offset, 3)
            if t > z or not any(abs(q["t"]-t) < .085 and q["mode"] == "open" for q in rows):
                continue
            hit = dict(t=t, xy=xy, old=old, new=new, left=a, right=z,
                       **inspect_target(image, t, xy, reader.cues, model))
            if reader.studio.ocr:
                (s, score), = reader.studio.read([image[215:241, 75:302]])
                label = reader.studio.sf.canonical_name(s)
                if score >= .90 and reader.studio.names.get(label) is False:
                    hit["name"] = label
            found[t] = hit
    return [found[t] for t in sorted(found)]
