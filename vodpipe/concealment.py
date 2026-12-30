"""Syracusan concealment is a visual hypothesis, separate from identity and facing.

Call within a single continuous shot. A dropped lock never means withdrawal.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Emblem:
    state: str
    x: int
    y: int
    score: float
    runner: float


def badge_grade(frame, x, y):
    # White I / II above the glyph, excluding the stack count and blue rim.
    a = frame[y-21:y-13, x-7:x+7].min(axis=2).mean(axis=0)
    if a.size != 14:
        return "unknown"
    keep = np.flatnonzero(a >= 176)
    if not len(keep):
        return "unknown"
    strips = np.split(keep, np.flatnonzero(np.diff(keep) > 1)+1)
    if any(len(s) > 3 or a[s].max() < 199 for s in strips):
        return "unknown"
    if len(strips) == 1 and 4.0 <= strips[0].mean() <= 8.5:
        return "I"
    if len(strips) == 2:
        l, r = strips
        if (2.9 <= r.mean()-l.mean() <= 5.1 and 4.7 <= (l.mean()+r.mean())/2 <= 8.2
                and a[l[-1]+1:r[0]].min() < 144):
            return "II"
    return "unknown"


class Emblems:
    def __init__(self, lit, grey):
        if any(a.shape != (22, 28, 3) or a.dtype != np.uint8 for a in (lit, grey)):
            raise ValueError("Expected 22x28 BGR emblem crops")
        self.lit, self.grey = lit.copy(), grey.copy()

    @staticmethod
    def locate(frame, ref):
        # Bond order moves with the number of slots.
        out = cv2.matchTemplate(frame[50:92, 376:887], ref, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(out)
        return score, x+390, y+61

    def read(self, frame):
        if frame.shape != (720, 1280, 3):
            raise ValueError("Expected registered 1280x720 BGR frame")
        on, x, y = self.locate(frame, self.lit)
        off, u, v = self.locate(frame, self.grey)
        state = "unknown"
        if on >= .79 and on-off >= .075:
            state = badge_grade(frame, x, y)
        elif off >= .79 and off-on >= .075:
            state, x, y = "grey", u, v
        elif max(on, off) < .58:
            state = "not_seen"
        return Emblem(state, x, y, round(max(on, off), 4), round(min(on, off), 4))


def paired(times):
    """Count distinct video timestamps, in milliseconds."""
    return any(100 <= b-a <= 1200 for a in times for b in times)


def stable_state(samples):
    deciding = [(dt, b.state) for dt, b in samples if b.state in ("I", "II", "grey")]
    modes = {state for dt, state in deciding}
    if len(modes) == 1 and paired([dt for dt, _ in deciding]):
        return deciding[0][1]
    if not modes and paired([dt for dt, b in samples if b.state == "not_seen"]):
        return "not_seen"
    return "unknown"


def measured(region, mask, scale):
    # Reject a black silhouette or a patch mostly covered by another unit.
    y, x = np.ogrid[:region.shape[0], :region.shape[1]]
    rx, h = np.abs((x-68)/scale), (126-y)/scale
    inside = (rx < 15) & (h >= 15) & (h <= 77)
    valid = inside & (mask > .4)
    visible = valid.sum()/max(1, inside.sum())
    if visible < .28:
        return None
    bgr = region[valid].astype(np.float32)
    light = bgr.mean(1)
    low, mid, high = np.percentile(light, [10, 50, 75])
    core = np.mean((light >= 23) & (light < 112) & (np.ptp(bgr, axis=1) < 52))
    return dict(visible=round(float(visible), 3), p10=round(float(low), 1),
                p50=round(float(mid), 1), p75=round(float(high), 1), band=round(float(core), 3))


def dim_observation(m):
    return bool(m and m["p10"] >= 21 and m["p50"] <= 94 and m["p75"] <= 115 and m["band"] >= .61)


def effect_route(state, frames):
    """Only direct bar observations in the same shot can support compensation."""
    valid = [f for f in frames if f["view"] and f["hp"] and f.get("metrics") is not None]
    dark = [f["dt"] for f in valid if dim_observation(f["metrics"])]
    ratio = len(dark)/max(1, len(valid))
    if len(valid) < 2:
        mode = "unclear"
    elif paired(dark) and ratio >= .50:
        mode = "bond_dim" if state == "II" else "dim_unattributed"
    elif state == "II" and ratio >= .2:
        mode = "unclear"
    else:
        mode = "standard"
    return dict(mode=mode, used=len(valid), hits=len(dark), ratio=round(ratio, 3), times=dark)
