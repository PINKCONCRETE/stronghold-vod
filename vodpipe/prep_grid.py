"""Second look at the rear edge of a registered, left-hand boss shop."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import arrow
from .prep_read import _rank_hits
from .prep_scan import digest


def left(frame):
    """Use two independent bearings. Do not shift a right-hand or moving camera."""
    if frame["mode"] != "shop" or frame["layout"] not in (None, 292):
        return False
    votes = int(frame["layout"] == 292)
    for s, (_, x, score, high) in frame["slots"].items():
        if score < .76:
            continue
        if s.startswith("h"):
            d = x-76.8*int(s[1:])
            wanted, other = 202.5, 232.5
        elif not high and s.endswith(",11"):
            d = x-65*int(s.split(",")[0])
            wanted, other = 266, 292
        elif not high and s.endswith(",12"):
            d = x-63*int(s.split(",")[0])
            wanted, other = 277, 302
        else:
            continue
        if abs(d-other) < 5:
            return False
        votes += abs(d-wanted) < 5
    return votes >= 2


def fill(frame, hits):
    # In this layout the back row has ~63 px spacing. Extrapolating the
    # ordinary 61.4 px reference from column five misses its first two cells.
    if not left(frame):
        return {}
    result = {}
    for i in range(10):
        key = f"{i},12"
        if key in frame["slots"]:
            continue
        sites = [(x, tier, score, high) for x, tier, score, high in hits
                 if score >= .78 and abs(x-(277+63*i)) <= 4]
        if len(sites) == 1:
            x, tier, score, high = sites[0]
            result[key] = [tier, x, score, high]
    return result


def badges(gray, ranks):
    return [(x, tier, score, high) for high, y in ((False, 132), (True, 119))
            for x, tier, score in _rank_hits(gray, ranks, y, 4 if high else 5)]


def _measure(row, plan, ranks, get_cap):
    additions = {}
    for dt, ts, image in sparse(get_cap(), 0, sorted(plan), max(0., row["start"]-.05), row["t"]):
        f = plan[dt]
        if abs(f["t"]-ts) > .002:
            raise ValueError("Boss grid frame does not match contact")
        slots = fill(f, badges(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), ranks))
        if slots:
            additions[str(dt)] = dict(slots=slots, arrows={s: arrow(image, s, p) for s, p in slots.items()})
    return additions


def cached(cache, signature, row, frames, ranks, get_cap):
    if row["round"] < 14:
        return frames
    plan = {round(f["t"]*1000): f for f in frames if left(f)}
    if not plan:
        return frames
    key = field_id([signature, digest(__file__), row["key"], frames])
    target = Path(cache)/(key+".json")
    if target.exists():
        data = json.loads(load(target))
        if data["key"] != key or field_id(data["additions"]) != data["digest"]:
            raise ValueError("Inconsistent boss grid cache")
        additions = data["additions"]
    else:
        additions = _measure(row, plan, ranks, get_cap)
        save(target, json.dumps(dict(key=key, additions=additions, digest=field_id(additions)),
                                ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    result = []
    for f in frames:
        extra = additions.get(str(round(f["t"]*1000)))
        if extra:
            if not left(f) or extra["slots"].keys() & f["slots"].keys():
                raise ValueError("Unexpected boss grid correction")
            f = dict(f, slots={**f["slots"], **extra["slots"]}, arrows={**f["arrows"], **extra["arrows"]})
        result.append(f)
    return result
