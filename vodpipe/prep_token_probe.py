"""Find non-sellable deployment panels in quiet stretches of an existing scan."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from . import prep_grid, prep_wide_hand
from .board_frames import _score, gray, sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_pointer import pointer
from .prep_scan import digest


def windows(row, rows):
    intervals = [window(q) for q in row["actions"]+row["automatic"]]
    start = None
    for i, frame in enumerate(rows):
        if frame["mode"] in ("open", "other") and not frame.keys()-{"t", "gold", "mode"}:
            if start is None:
                start = i
            continue
        if start is None:
            continue
        first = start
        start = None
        if not first or i-first < 3:
            continue
        a, z = rows[first]["t"], rows[i-1]["t"]
        if not any(x["mode"] == "open" for x in rows[first:i]):
            continue
        if not .15 <= z-a < 5 or any(a-.02 <= end and begin <= z+.06 for begin, end in intervals):
            continue
        lower = max([row["start"]-.05]+[end+.04 for _, end in intervals if end < a])
        upper = min([row["t"]]+[begin-.04 for begin, _ in intervals if begin > z])
        if lower < a < z < upper:
            yield a, z, lower, upper


def _highlight(image, hd, ui):
    """A picked-up summon lights the entire reserve, including the spectator strip.

    Never override the back button. Require a folded personal shop and the
    reserve colour on both sides and above the bottom-centre banner.
    """
    back = _score(image[162:454, 70:151], ui.refs["back"])
    folded = ui.bank.score(hd, "folded")
    if back >= .56 or folded < .94:
        return
    b, g, r = cv2.split(image[600:645, 520:992].astype(np.int16))
    cyan = (b > 110) & (g > 100) & (b-r > 65) & (g-r > 50) & (abs(b-g) < 35)
    support = [float(cyan[ys, xs].mean()) for ys in (slice(0, 21), slice(22, 45))
               for xs in (slice(0, 220), slice(260, 472))]
    if min(support) >= .35 and sum(support) >= 2.3:
        return dict(back=round(back, 4), folded=round(folded, 4), support=[round(x, 4) for x in support])


def panel(image, ui, titles):
    # Cyan horizontal divider plus a detail anchor. The usual sale target
    # would identify a regular operator drag and belongs to the primary scan.
    ribbon = image[334:338, 81:246]
    if np.median(ribbon[:, :, 0].astype(np.int16)-ribbon[:, :, 2]) < 85:
        return
    hd = gray(image)
    if (not ui.bank.hit(hd, "rest") or not ui.bank.hit(hd, "ready") or ui.bank.hit(hd, "sale")
            or not (ui.bank.hit(hd, "range") or ui.bank.hit(hd, "health"))):
        return
    highlight = None
    if ui.spectator(image):
        highlight = _highlight(image, hd, ui)
        if not highlight:
            return
    hit = titles.read(image)
    if highlight:
        if hit["score"] < .80 or hit["margin"] < .18:
            return
        hit = dict(hit, highlight=highlight)
    if hit["name"] in titles.owners and hit["score"] >= .68 and hit["margin"] >= .10:
        return hit


def capture(get_cap, ui, ranks, cue, titles, boss, limits):
    a, z, lower, upper = limits
    cap = get_cap()
    # Read the label first. Most brief HUD interruptions need no pointer or board pass.
    start = round(a*1000)
    # A cyan pickup glow can briefly cover the spectator template. Keep
    # adjacent clear samples, but never use the covered frames as witnesses.
    schedule = [start+i for i in (-34, 0, 33, 67, 100, 133)]
    schedule.extend(range(start+166, round(z*1000)+18, 33 if z-a < .53 else 66))
    labels = []
    for _, t, img in sparse(cap, 0, schedule, lower, upper):
        if hit := panel(img, ui, titles):
            labels.append(dict(t=round(t, 3), **hit))
    if not labels:
        return
    names = {v["name"] for v in labels}
    relations = {name: sorted(titles.owners[name]) for name in names}
    slots = {round(a*1000)-dt for dt in (507, 407, 333, 267, 233, 200, 167, 133, 100, 67, 33)}
    slots.update(round(z*1000)+dt for dt in (33, 67, 100, 133, 200, 267, 333, 400, 500, 567))
    slots.update(round(a*1000)+dt for dt in (0, 33, 67, 100, 133))
    press, before, after = [], [], []
    for _, t, img in sparse(cap, 0, sorted(slots), lower, upper):
        t = round(t, 3)
        if a-.41 < t < a+.15:
            press.append(dict(t=t, **pointer(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cue)))
        if a <= t <= z:
            continue
        f = read_frame(img, ui, ranks, boss, ())
        if boss and prep_grid.left(f):
            f["slots"].update(prep_grid.fill(f, prep_grid.badges(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), ranks)))
        (before if t < a else after).append(dict(t=t, mode=f["mode"], slots=f.get("slots", {})))
    if (not any(v["mode"] == "shop" for v in before+after)
            and any(v.get("highlight") for v in labels)):
        wide = prep_wide_hand.token(cap, ui, ranks, cue, limits, labels, relations)
        if wide:
            return wide
    return dict(start=a, end=z, labels=labels, owners=relations, press=press, before=before, after=after)


def collect(cache, signature, row, rows, get_cap, ui, ranks, cue, titles):
    schedule = list(windows(row, rows))
    if not schedule:
        return []
    key = field_id([signature, titles.tag, digest(__file__), digest(prep_wide_hand.__file__), row["key"], schedule])
    path = Path(cache)/(key+".json")
    if path.is_file():
        data = json.loads(load(path))
        if data["key"] != key or field_id(data["hits"]) != data["digest"]:
            raise ValueError("Invalid token panel evidence")
        return data["hits"]
    hits = []
    for limits in schedule:
        if contact := capture(get_cap, ui, ranks, cue, titles, row["round"] >= 14, limits):
            hits.append(contact)
    save(path, json.dumps(dict(key=key, digest=field_id(hits), hits=hits), ensure_ascii=False, allow_nan=False))
    return hits
