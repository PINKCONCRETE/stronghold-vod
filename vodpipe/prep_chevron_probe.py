"""Measure the two bright arms just outside the placement diamond.

The centre line of the selected chevron is about seventeen pixels beyond
the thin outline. Score both arms relative to their own flanks. A bright
tile or a clipped line alone should not win. Only the alternate boss
projection needs the extra horizontal search range.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .io import field_id, load, save
from .prep_compass import corners, measure
from .prep_contacts import window
from .prep_pointer import pointer
from .prep_scan import digest


@lru_cache(maxsize=320)
def _kernel(cell, boss, i):
    polygon = corners(cell, boss)
    x, y = polygon[i]
    axis = ((-1, 0), (0, -1), (1, 0), (0, 1))[i]
    rays = []
    for j in ((i-1) % 4, (i+1) % 4):
        u, v = polygon[j]
        distance = max(abs(x-u), abs(y-v))
        rays.append([(u-x)/distance, (v-y)/distance])
    # Sample seven columns of the thick stroke between two dark bands.
    delta = np.array([-12, -10, -8, -3, -2, -1, 0, 1, 2, 3, 8, 10, 12])
    dx = np.arange(-12, 13, 3) if boss else np.arange(-4, 5, 2)
    offsets = np.stack(np.meshgrid(dx, np.arange(-4, 5, 2)), axis=-1).reshape(-1, 2)
    ray = np.arange(3, 36)[:, None]*np.array(rays, np.float32)[:, None, :]
    pos = np.rint(72+ray[None, :, :, None, :]+(delta[:, None]+17)*np.array(axis)
                  + offsets[:, None, None, None, :]).astype(np.int32)
    return pos[..., 1]*144+pos[..., 0], offsets


def arm_scores(image, cell, boss, i):
    index, offsets = _kernel(cell, boss, i)
    ink = cv2.inRange(image, (173, 214, 222), (255, 255, 255))
    samples = ink.ravel()[index].mean(2)/255
    arms = samples[:, :, 3:-3].mean(2)
    inside = samples[:, :, :3].mean(2)
    outside = samples[:, :, -3:].mean(2)
    scores = arms-.36*(inside+outside)
    values = .5*(scores.mean(1)+scores.min(1))
    best = int(values.argmax())
    return [round(float(x), 3) for x in (values[best], *arms[best], *inside[best], *outside[best])] + offsets[best].tolist()


def _crop(image, x, y):
    x, y = round(x), round(y)
    src = image[max(0, y-72):y+72, max(0, x-72):x+72]
    out = np.zeros((144, 144, 3), np.uint8)
    l, t = max(0, 72-x), max(0, 72-y)
    out[t:t+len(src), l:l+src.shape[1]] = src
    return out


def read_frame(image, cell, boss=False, cue=None):
    scores = [arm_scores(_crop(image, x, y), cell, boss, i) for i, (x, y) in enumerate(corners(cell, boss))]
    white = cv2.inRange(image, (175, 216, 222), (255, 255, 255)) // 255
    contour = [list(v) for v in measure(white, cell, boss)]
    press = None
    if cue is not None and max(v[0] for v in scores) >= .4:
        press = pointer(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cue)
    return dict(s=scores, corners=contour, pointer=press)


def probe(cap, cell, boss, start, end, limit, cue):
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not 10 <= fps <= 120:
        raise ValueError("Unsupported video frame rate")
    lower = max(start, end-.32)
    upper = min(end+.09, limit-.016)
    times = [round(i*1000/fps) for i in range(round(lower*fps), round(upper*fps)+1)]
    frames = []
    for _, t, image in sparse(cap, 0, times, lower-.05, upper+.05):
        stamp = round(t, 3)
        if max(start-.018, end-.34) <= stamp <= end+.09 and stamp < limit:
            frames.append(dict(t=stamp, **read_frame(image, cell, boss, cue)))
    return frames


class Reader:
    def __init__(self, cache, signature, get_cap, cue):
        self.cache, self.get_cap, self.cue = Path(cache), get_cap, cue
        self.signature = field_id([signature, digest(Path(__file__)), digest(Path(__file__).with_name("prep_pointer.py"))])

    def read(self, row, q, cell, limit):
        start, end = window(q)
        boss = row["round"] >= 14
        key = field_id([self.signature, row["key"], q["id"], cell, start, end, boss, limit])
        file = self.cache/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            if data["key"] != key or data["digest"] != field_id(data["samples"]):
                raise ValueError("Stale placement chevron evidence")
            return data["samples"]
        samples = probe(self.get_cap(), cell, boss, start, end, limit, self.cue)
        save(file, json.dumps(dict(key=key, samples=samples, digest=field_id(samples)), allow_nan=False,
                              ensure_ascii=False, separators=(",", ":")))
        return samples
