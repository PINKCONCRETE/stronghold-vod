"""Tiny synthetic nameplate fallback for a single Latin glyph missed by OCR."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .io import field_id, load, save
from .prep_scan import digest


def _letter():
    glyph = np.zeros((24, 24), np.uint8)
    line = [(5, 5), (8, 17), (11, 5), (12, 5), (15, 17), (18, 5)]
    cv2.polylines(glyph, [np.array(line, np.int32)], False, 255, 1, cv2.LINE_AA)
    return cv2.GaussianBlur(cv2.dilate(glyph, np.ones((1, 2), np.uint8)), (3, 3), .6)


LETTER = _letter()


def match(image):
    region = cv2.cvtColor(image[215:241, 72:147], cv2.COLOR_BGR2GRAY)
    # Reject a visible second character or bright UI underneath a fading title.
    if (region[5:22, 29:53] >= 168).sum() > 5:
        return 0.
    score = cv2.matchTemplate(region[:, :30], LETTER, cv2.TM_CCOEFF_NORMED)
    return round(float(score.max()), 3)


def cached(cache, row, get_cap):
    missing = [v for v in row["actions"] if v["action"] in ("move", "drag") and not v.get("name")]
    if not missing:
        return {}
    wanted = defaultdict(set)
    start = row["start"]
    for q in missing:
        a, z = q["proof"]["drag_start"], q["t_s"]
        for t in np.linspace(a, z, min(12, round((z-a)*30)+1)):
            wanted[int(round((t-start)*1000))].add(q["id"])
    profile = [digest(Path(__file__).with_name(f+".py")) for f in ("prep_letters", "board_frames",
                                                                   "board_geometry", "scan")]
    key = field_id([profile, row["board_key"], start, row["t"], [(k, sorted(v)) for k, v in wanted.items()]])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or field_id(data["labels"]) != data["digest"]:
            raise ValueError("Invalid glyph observations")
        return data["labels"]
    result = defaultdict(list)
    for dt, ts, image in sparse(get_cap(), start, sorted(wanted), max(0., start-.04), row["t"]):
        score = match(image)
        if score >= .855:
            for k in sorted(wanted[dt]):
                result[k].append(dict(t=round(ts, 3), score=score))
    labels = {k: dict(name="W", samples=hits) for k, hits in result.items()
              if len(hits) >= 3 and hits[-1]["t"]-hits[0]["t"] >= .06 and max(h["score"] for h in hits) >= .90}
    save(file, json.dumps(dict(key=key, digest=field_id(labels), labels=labels), allow_nan=False))
    return labels
