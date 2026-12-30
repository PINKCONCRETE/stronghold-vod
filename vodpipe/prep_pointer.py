"""Optional, local cursor evidence. A hover alone is never a transaction."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import actions, window
from .prep_scan import digest


def edge(gray):
    """Suppress the game imagery behind a translucent cursor."""
    base = cv2.GaussianBlur(gray, (15, 15), 2.5)
    sharp = cv2.subtract(gray, base, dtype=cv2.CV_16S)
    return (np.clip(sharp, -78, 78)+128).astype(np.uint8)


def pointer(gray, cue):
    if cue.shape != (46, 46):
        raise ValueError("Expected a 46x46 local pointer")
    x0, y0 = 70, 55
    heat = cv2.matchTemplate(edge(gray[y0:608, x0:1210]), edge(cue)[2:-2, 2:-2], cv2.TM_CCOEFF_NORMED)
    _, best, _, (x, y) = cv2.minMaxLoc(heat)
    heat[max(0, y-15):y+16, max(0, x-15):x+16] = -1
    second = float(heat.max())
    u, v = x+x0-2, y+y0-2
    raw = float(cv2.matchTemplate(gray[v:v+46, u:u+46], cue, cv2.TM_CCOEFF_NORMED)[0, 0])
    return dict(x=u+2, y=v-1, score=round(best, 3), margin=round(best-second, 3), gray=round(raw, 3))


def plan(row):
    events = actions(row)
    for i, q in enumerate(events):
        if q["action"] not in ("move", "drag"):
            continue
        start, end = window(q)
        lower = max(row["start"], events[i-1]["t_s"]+.065 if i else 0.)
        for delta in (.333, .267, .233, .2, .167, .133, .10, .067):
            if start-delta > lower+.018:
                yield start-delta, q["id"], "press"
        if q["action"] == "drag" and not q.get("dest"):
            for delta in (.20, .133, .10, .067, .033, 0.):
                if end-delta >= start:
                    yield end-delta, q["id"], "release"


def cached(cache, signature, row, get_cap, cue):
    wanted = list(plan(row))
    if not wanted:
        return {}
    key = field_id([row["key"], signature, digest(__file__), digest(Path(__file__).with_name("board_frames.py"))])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or data["digest"] != field_id(data["hits"]):
            raise ValueError("Invalid pointer recheck")
        return data["hits"]
    cap = get_cap()
    fps = cap.get(cv2.CAP_PROP_FPS)
    requests = defaultdict(set)
    start = row["start"]
    for t, ident, phase in wanted:
        requests[round((round(t*fps)/fps-start)*1000)].add((ident, phase))
    hits = defaultdict(lambda: {"press": [], "release": []})
    for dt, t, image in sparse(cap, start, sorted(requests), max(0., start-.04), row["t"]):
        match = dict(t=round(t, 3), **pointer(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cue))
        for ident, phase in sorted(requests[dt]):
            hits[ident][phase].append(match)
    save(file, json.dumps(dict(key=key, digest=field_id(hits), hits=hits), allow_nan=False, separators=(",", ":")))
    return hits
