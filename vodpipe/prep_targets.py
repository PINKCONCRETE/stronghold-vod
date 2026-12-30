"""Densely sample the last part of a missed equipment hover, including upper tiles."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_gear import _match, from_prompt
from .prep_scan import digest


def locate(x, y):
    direct = from_prompt(x, y, False)
    upper = from_prompt(x, y+17, False)
    if direct:
        return direct[0], direct[1], False
    if upper and "," in upper[0]:
        return upper[0], upper[1], True


def resolve(samples, event):
    """A stable target near release. Ignore glances while moving past other units."""
    a, z = window(event)
    group = []
    for sample in reversed(samples):
        t = sample["t"]
        if not a-.018 <= t <= z+.045 or z-t > .33:
            continue
        if sample.get("full"):
            return None
        hit = locate(sample["x"], sample["y"]) if sample["score"] >= .82 else None
        if not hit:
            if group or z-t > .115:
                break
            continue
        if not group and z-t > .115:
            return None
        if group and (hit != group[-1][0] or not .012 <= group[-1][1]["t"]-t <= .077):
            break
        group.append((hit, sample))
    if (len(group) < 3 or group[0][1]["t"]-group[-1][1]["t"] < .06 or
            max(sample["score"] for _, sample in group) < .88):
        return None
    (slot, pocket, high), end = group[0]
    return dict(slot=slot, pocket=pocket, high=high, full=False, start=group[-1][1]["t"],
                t=end["t"], samples=[sample for _, sample in reversed(group)])


def cached(cache, signature, row, gear, get_cap, cues, *, samples=None):
    items = {q["id"]: q for q in gear["items"]}
    selected = {}
    for q in row["actions"]:
        if q["action"] not in ("item_drag", "equip"):
            continue
        v = items.get(q["id"])
        if v and not v.get("hover") and not v.get("dialog") and not v.get("reorder"):
            selected[q["id"]] = q
    if not selected:
        return {}
    modules = [digest(Path(__file__).with_name(v+".py")) for v in
               ("prep_targets", "prep_gear", "board_prep", "board_frames", "board_geometry", "scan")]
    key = field_id([signature, modules, row["key"], sorted(selected)])
    path = Path(cache)/(key+".json")
    if path.exists():
        data = json.loads(load(path))
        if data["key"] != key or field_id(data["samples"]) != data["digest"]:
            raise ValueError("Stale equipment hover")
        by_id = data["samples"]
    else:
        cap = get_cap()
        fps = cap.get(cv2.CAP_PROP_FPS)
        wanted = defaultdict(set)
        start = row["start"]
        for k, q in selected.items():
            a, z = window(q)
            for frame in range(round(max(a, z-.31)*fps), round((z+.036)*fps)+1):
                wanted[round(1000*(frame/fps-start))].add(k)
        by_id = defaultdict(list)
        for dt, t, image in sparse(cap, start, sorted(wanted), max(0., start-.04), row["t"]):
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            region = (85, 110, 1170, 552)
            x, y, score = _match(gray, cues["active"], region)
            full = _match(gray, cues["full"], region)[2] >= .82
            for k in sorted(wanted[dt]):
                by_id[k].append(dict(t=round(t, 3), x=x, y=y, score=score, full=full))
        save(path, json.dumps(dict(key=key, samples=by_id, digest=field_id(by_id)),
                              allow_nan=False, separators=(",", ":")))
    if samples is not None:
        samples.update(by_id)
    return {k: value for k, q in selected.items() if (value := resolve(by_id.get(k, []), q))}
