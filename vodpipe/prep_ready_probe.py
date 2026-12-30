"""Sparse, local reads of the top-right preparation controls."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from . import prep_ready, prep_wide_hand
from .board_frames import gray as hd, sparse
from .io import field_id, load, save
from .prep_pointer import edge
from .prep_scan import digest


def _arrow(gray, cue):
    # The body of the cursor can extend past the usual board search area.
    if cue.shape != (46, 46):
        raise ValueError("Expected a 46x46 local pointer")
    crop = gray[18:169, 1030:1278]
    heat = cv2.matchTemplate(edge(crop), edge(cue)[2:-2, 2:-2], cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(heat)
    heat[max(0, y-15):y+16, max(0, x-15):x+16] = -1.
    if score < .50:
        return None
    patch = gray[y+16:y+62, x+1028:x+1074]
    raw = cv2.matchTemplate(patch, cue, cv2.TM_CCOEFF_NORMED)[0, 0]
    return dict(x=x+1030, y=y+15, score=round(score, 3), margin=round(score-float(heat.max()), 3),
                raw=round(float(raw), 3))


def observe(ui, ts, image, cue):
    large = hd(image)
    reading = {k: round(float(ui.bank.score(large, k)), 3) for k in
               ("rest", "ready", "unready", "waiting", "folded", "round_label")}
    b, g, r = cv2.split(image[29:75, 1106:1155].astype(np.int16))
    blue = (b > 185) & (g > 127) & (g-r > 17) & (b-r > 45)
    light = (b > 200) & (g > 188) & (r > 162)
    reading.update(t=round(ts, 3), own=not ui.spectator(image), blue=round(float(blue.mean()), 3),
                   light=round(float(light.mean()), 3))
    if (not reading["own"] and reading["folded"] >= .94 and ui.bank.hit(large, "range")
            and (levels := prep_wide_hand.hand_light(image, large, ui))):
        reading.update(own=True, hand_light=levels)
    if cue is not None:
        pointer = _arrow(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cue)
        if pointer:
            reading["pointer"] = pointer
    return reading


def collect(cache, signature, row, raw, get_cap, ui, cursor):
    if not ui.bank.has("round_label"):
        return []
    windows = list(prep_ready.windows(row, raw))
    if not windows:
        return []
    cue, pointer = cursor or (None, None)
    key = field_id([signature, pointer, row["key"], windows, digest(__file__), digest(prep_wide_hand.__file__),
                    digest(Path(__file__).with_name("prep_pointer.py"))])
    path = Path(cache)/(key+".json")
    if path.exists():
        data = json.loads(load(path))
        if (key != data["key"] or data["digest"] != field_id(data["samples"])
                or len(windows) != len(data["samples"])):
            raise ValueError("Stale ready evidence")
        samples = data["samples"]
    else:
        cap = get_cap()
        fps = cap.get(cv2.CAP_PROP_FPS)
        samples = []
        for _, (start, end) in windows:
            ticks = range(round(start*fps), round(end*fps)+1, max(1, round(fps/30)))
            offsets = [round(i*1000/fps) for i in ticks if start+.006 < i/fps < end-.006]
            frames = [observe(ui, ts, im, cue) for _, ts, im in sparse(cap, 0, offsets, start, end)
                      if start < round(ts, 3) < end]
            samples.append(frames)
        save(path, json.dumps(dict(key=key, samples=samples, digest=field_id(samples)),
                              allow_nan=False, separators=(",", ":")))
    result = []
    for (gap, _), frames in zip(windows, samples, strict=True):
        if found := prep_ready.transitions(row, gap, frames):
            result.append(dict(gap=gap, result=found[0], further=found[1:], samples=frames))
    list(prep_ready.reconstruct(row, result))
    return result
