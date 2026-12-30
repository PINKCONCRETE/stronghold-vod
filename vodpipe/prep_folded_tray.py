"""Registered equipment observations when the shop is folded."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_folded_icons, prep_tray_layout
from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_gaps import _frame
from .prep_pockets import segments
from .prep_pointer import pointer
from .prep_rack_probe import schedule, _pairs, _contiguous
from .prep_read import _rank_hits
from .prep_release import patch
from .prep_scan import digest
from .prep_tray_layout import WIDE_X as ORIGIN, WIDE_PITCH as SPACING, WIDE_Y


def shelf(hits):
    result = [None]*5
    for x, tier, score in hits:
        i = round((x-ORIGIN)/SPACING)
        if (not 0 <= i < 5 or score < .73 or abs(x-ORIGIN-SPACING*i) > 4
                or result[i] is not None):
            return
        result[i] = tier
    return result


def _shift(slot, high):
    # Health pips keep their pixel size; only their screen row moves.
    if slot.startswith("h"):
        return 527-410
    j = 12-int(slot.split(",")[1])
    return (42, 55, 67, 82)[j]-((2, 2, 3, 2)[j] if high else 0)


def scene(t, image, mono, ui, ranks, boss, cue, covers=None):
    result = _frame(image, ui, ranks, boss)
    if not result or result[0] != "folded":
        return dict(t=t, mode="gap"), None
    slots = result[1]
    badges = shelf(_rank_hits(mono, ranks, WIDE_Y, 7))
    if not badges or len(slots) < 2:
        return dict(t=t, mode="gap"), None
    ptr = pointer(mono, cue)
    if covers is not None:
        covers[t] = prep_folded_icons.capture(image, ptr)
    units, sprites = {}, {}
    for slot, p in slots.items():
        dy = _shift(slot, p[3])
        bar = segments(mono[dy:], slot, p)
        y = 527 if slot.startswith("h") else (174, 235, 302, 374)[12-int(slot.split(",")[1])]
        if p[3]:
            y -= 16
        if (ptr["score"] >= .56 and p[1]-28 <= ptr["x"] <= p[1]+55 and y-44 <= ptr["y"] <= y+9
                and not (bar["count"] == 2 and bar["score"] >= .85 and bar["margin"] >= .15)):
            bar.update(count=None, score=1., occluded=True)
        units[slot] = dict(tier=p[0], x=p[1], high=p[3], **bar)
        sprites[slot] = patch(image[dy:], slot, p)
    icons = []
    for i in range(5):
        x = round(ORIGIN+i*SPACING)
        icons.append(cv2.resize(image[455:513, x+5:x+77], (36, 40), interpolation=cv2.INTER_AREA))
    return (dict(t=t, mode="shop", camera="folded", layout=ORIGIN, shelf=badges, units=units),
            (sprites, {ORIGIN: icons}))


def observe(reader, row, q, low, high):
    cap = reader.get_cap()
    plan = schedule(q, low, high, cap.get(cv2.CAP_PROP_FPS))
    data = dict(press=[], before=[], after=[], pairs=[])
    patches, covers = {}, {}
    for dt, ts, image in sparse(cap, 0, sorted(plan), low, high):
        t = round(ts, 3)
        mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if "press" in plan[dt]:
            data["press"].append(dict(t=t, **pointer(mono, reader.cue)))
        for side in ("before", "after"):
            if side in plan[dt]:
                sample, patches[t] = scene(t, image, mono, reader.ui, reader.ranks, row["round"] >= 14,
                                           reader.cue, covers)
                data[side].append(sample)
    data["before"] = _contiguous(data["before"], True)
    # The old wide plaque can persist for a few frames after the drop.
    data["after"] = _contiguous([v for v in data["after"] if v["t"]-q["t_s"] >= .15], False)
    data["pairs"] = _pairs(data, patches)
    prep_folded_icons.register(data["pairs"], covers, patches)
    return data


def read(reader, row, q, low, high):
    start, end = window(q)
    low, high = max(low, start-1.18), min(high, end+.95)
    key = field_id([reader.signature, row["key"], q["id"], low, high,
                    digest(__file__), digest(Path(__file__).with_name("prep_gaps.py")),
                    digest(prep_folded_icons.__file__), digest(prep_tray_layout.__file__)])
    path = reader.cache/("folded-"+key+".json")
    if path.exists():
        data = json.loads(load(path))
        if data["key"] != key or field_id(data["samples"]) != data["digest"]:
            raise ValueError("Stale folded tray readings")
        return data["samples"]
    samples = observe(reader, row, q, low, high)
    save(path, json.dumps(dict(key=key, samples=samples, digest=field_id(samples)), separators=(",", ":"),
                          allow_nan=False))
    return samples
