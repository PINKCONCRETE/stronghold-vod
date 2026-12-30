"""Compact evidence for a hand drag while the shop stays folded."""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import _score, gray, sparse, standings
from .prep_gaps import folded_slots
from .prep_pointer import pointer


def cursor(mono, cue):
    # The ordinary cursor search ends above the bottom of the wide hand.
    mark = pointer(mono[90:], cue)
    mark["y"] += 90
    return mark


def hand_light(image, hd, ui):
    """Use only to bridge an obscured control, never to read the roster."""
    if (not ui.bank.hit(hd, "rest") or ui.bank.hit(hd, "battle") or standings(image)
            or _score(image[162:454, 70:151], ui.refs["back"]) >= .56):
        return
    b, g, r = cv2.split(image[570:638, 140:1090].astype(np.int16))
    bright = (b >= 145) & (g >= 155) & (g-r > 40) & (b-r > 35) & (abs(g-b) < 35)
    levels = [int(100*v.mean()) for v in np.split(bright, 10, axis=1)]
    if valid_light(levels):
        return levels


def valid_light(levels):
    return (len(levels) == 10 and all(type(v) is int and 0 <= v <= 100 for v in levels)
            and sum(v >= 40 for v in levels) >= 4 and min(levels[7:9]) >= 80 and max(levels[:2]) <= 10)


def folded(image, hd, ui, ranks):
    if (not ui.bank.hit(hd, "rest") or ui.bank.score(hd, "folded") < .92
            or ui.bank.hit(hd, "battle") or ui.spectator(image) or standings(image)
            or any(ui.bank.hit(hd, k) for k in ("range", "health", "sale"))):
        return
    return folded_slots(image, ranks)


def token(cap, ui, ranks, cue, limits, labels, owners):
    """Re-time only the continuous detail panel between clear wide hand views."""
    a, z, lower, upper = limits
    if (not labels or len({v["name"] for v in labels}) != 1 or len(labels) < 3
            or labels[-1]["t"]-labels[0]["t"] < .09 or z-a > 2.5):
        return
    steps = range(round((a-.52)*1000), round((z+.55)*1000), 33)
    frames = []
    for _, ts, img in sparse(cap, 0, steps, lower, upper):
        t = round(ts, 3)
        if not lower < t < upper:
            continue
        hd = gray(img)
        if (not ui.bank.hit(hd, "rest") or ui.bank.hit(hd, "battle") or ui.bank.hit(hd, "sale")
                or standings(img) or _score(img[162:454, 70:151], ui.refs["back"]) >= .56):
            frames.append(dict(t=t, mode="gap"))
            continue
        if ui.bank.hit(hd, "range") or ui.bank.hit(hd, "health"):
            local = not ui.spectator(img) or hand_light(img, hd, ui)
            frames.append(dict(t=t, mode="detail" if local else "gap"))
            continue
        slots = folded(img, hd, ui, ranks)
        if not slots:
            frames.append(dict(t=t, mode="gap"))
            continue
        f = dict(t=t, mode="shop", camera="folded", slots=slots)
        if t < labels[0]["t"]:
            f["cursor"] = dict(t=t, **cursor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cue))
        frames.append(f)
    match = [i for i, v in enumerate(frames) if v["mode"] == "detail"
             and labels[0]["t"]-.05 < v["t"] < labels[-1]["t"]+.05]
    if not match:
        return
    i, j = match[0], match[-1]
    while i and frames[i-1]["mode"] == "detail":
        i -= 1
    while j+1 < len(frames) and frames[j+1]["mode"] == "detail":
        j += 1
    start, end = frames[i]["t"], frames[j]["t"]
    if (any(v["mode"] != "detail" for v in frames[i:j+1]) or not lower < start < end < upper
            or not start-.06 < labels[0]["t"] < labels[-1]["t"] < end+.05):
        return
    pre, post = [], []
    for side, items in ((pre, frames[:i][::-1]), (post, frames[j+1:])):
        for f in items:
            if f["mode"] != "shop" or len(side) == 12:
                break
            side.append({k: v for k, v in f.items() if k != "cursor"})
    if min(len(pre), len(post)) < 4:
        return
    press = [f["cursor"] for f in frames[:i] if "cursor" in f and start-.38 < f["t"] < start]
    return dict(start=start, end=end, labels=labels, owners=owners, before=pre[::-1], after=post,
                press=press, camera="folded")
