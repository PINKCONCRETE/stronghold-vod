"""Verify the local Reprise strategy independently of the catalog's band label."""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import sparse
from .prep_actions import event


def read_band(path):
    shapes = dict(stage=(37, 142), preview=(32, 52), press=(40, 134),
                  selected=(42, 176), reprise=(31, 51))
    with np.load(path, allow_pickle=False) as data:
        if set(data.files) != set(shapes):
            raise ValueError("Expected strategy stage, preview, press, selected and reprise")
        pack = {k: data[k] for k in shapes}
    if any(im.shape != shapes[k] or im.dtype != np.uint8 or im.std() < 5 for k, im in pack.items()):
        raise ValueError("Invalid strategy templates. See docs/PREP.md")
    return pack


def observe(image, t, pack):
    def hit(k, x, y, w, h):
        g = cv2.cvtColor(image[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
        return cv2.minMaxLoc(cv2.matchTemplate(g, pack[k], cv2.TM_CCOEFF_NORMED))[1]
    if hit("stage", 497, 12, 157, 52) < .87:
        return None
    selected = hit("selected", 910, 281, 203, 65) >= .91 and hit("reprise", 915, 330, 76, 50) >= .91
    preview = hit("preview", 964, 352, 76, 54) >= .93
    # The cursor often covers the confirmation label. A partial label is
    # useful only in conjunction with the adjacent name AND the result panel.
    return dict(t=t, selected=selected, preview=preview,
                button=preview and hit("press", 971, 570, 169, 69) >= .55)


def _stable(values, gap, count, interval):
    group = []
    for t in sorted(set(values)):
        if group and t-group[-1] > gap:
            group = []
        group.append(t)
        if len(group) >= count and t-group[0] >= interval:
            return group
    return []


def resolve(rows, catalog_band):
    lock = _stable([q["t"] for q in rows if q["selected"]], .29, 3, .27)
    if not lock:
        return None
    pressed = [q["t"] for q in rows if q["button"] and 0 < lock[0]-q["t"] <= 1.25]
    preview = [q["t"] for q in rows if q["preview"] and 0 < lock[0]-q["t"] <= 1.25]
    button = [-v for v in _stable([-t for t in pressed], .17, 3, .09)][::-1]
    flags = []
    if not button:
        flags.append("band_confirm_unseen")
    if catalog_band and catalog_band != "band_bonus":
        flags.append("band_catalog_conflict")
    t = button[-1] if button else lock[0]
    return event("band" if button else "band_window", min([t]+preview), t, lock[-1],
                 name="复奏", band_id="band_bonus", flags=flags,
                 proof=dict(confirm=button, selected=lock, preview=preview))


def scan_band(cap, first, end, pack, catalog_band):
    """Probe a capped pregame interval and re-read the short transition at 20 Hz."""
    rows = {}
    for _, t, im in sparse(cap, end, range(-165000, 0, 200), first, end):
        q = observe(im, round(t, 3), pack)
        if q and first <= q["t"] < end:
            rows[q["t"]] = q
    base = resolve(list(rows.values()), catalog_band)
    if not base:
        return None
    seen = base["proof"]["selected"][0]
    for _, t, im in sparse(cap, seen, range(-1400, 0, 50), first, seen):
        q = observe(im, round(t, 3), pack)
        if q and first <= q["t"] < seen:
            rows[q["t"]] = q
    return resolve(list(rows.values()), catalog_band)
