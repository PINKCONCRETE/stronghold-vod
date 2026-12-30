"""Search all 40 placement diamonds only after a drag loses its normal target."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .io import field_id, load, save
from .prep_compass import corners, measure, pick
from .prep_contacts import arrow, window
from .prep_paths import compass, stable
from .prep_scan import digest


@lru_cache(maxsize=2)
def outlines(boss):
    cells = [f"{x},{y}" for x in range(10) for y in range(9, 13)]
    points = np.array([corners(s, boss) for s in cells])
    u = np.linspace(.06, .94, 20)[None, None, :, None]
    segments = (1-u)*points[:, :, None, :]+u*np.roll(points, 1, axis=1)[:, :, None, :]
    return cells, np.rint(segments).astype(np.int32)


def detect(image, boss):
    """Cheap line test, then match vertices exactly. A stroke does not imply facing."""
    white = cv2.inRange(image, (175, 216, 222), (255, 255, 255)) // 255
    cells, segments = outlines(boss)
    broad = cv2.dilate(white, np.ones((21, 21), np.uint8))
    values = broad[segments[:, :, :, 1], segments[:, :, :, 0]].mean(axis=(1, 2))
    result = []
    for i in np.argsort(-values)[:3]:
        if values[i] < .60:
            break
        wall = measure(white, cells[i], boss)
        scores = [v[0] for v in wall]
        if min(scores) >= .34 and sum(scores) >= 1.70:
            result.append(dict(slot=cells[i], corners=wall))
    return result[0] if len(result) == 1 else None


def _offset(slots, boss):
    if not boss:
        return 0
    scores = []
    for name, p in slots.items():
        if "," not in name:
            continue
        x, y = map(int, name.split(","))
        expected = (586, 584, 583, 581)[12-y]+(x-5)*(61.4, 64.8, 67., 69.8)[12-y]
        scores.append(p[1]-expected)
    if len(scores) < 2:
        return None
    return min((8, 34), key=lambda bias: abs(bias-np.median(scores)))


def search(image, ranks, slot, frame, boss):
    """A boss map can shift an edge column several pixels beyond the main grid."""
    known = frame["slots"].get(slot)
    if known:
        return known
    offset = _offset(frame["slots"], boss)
    if offset is None:
        return None
    col, row = map(int, slot.split(","))
    j = 12-row
    x = round((586, 584, 583, 581)[j]+offset+(col-5)*(61.4, 64.8, 67., 69.8)[j])
    y = (132, 180, 235, 292)[j]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    found = []
    for high, cy in ((False, y), (True, y-(13, 14, 14, 15)[j])):
        roi = gray[cy-14:cy+14, x-22:x+22]
        for i, ref in enumerate(ranks):
            _, best, _, (dx, _) = cv2.minMaxLoc(cv2.matchTemplate(roi, ref, cv2.TM_CCOEFF_NORMED))
            found.append((best, i+1, x+dx-13, high))
    a, b = sorted(found, reverse=True)[:2]
    if a[0] >= .81 and a[0]-b[0] >= .065:
        return [a[1], a[2], round(a[0], 3), a[3]]


def select(q, readings):
    if not readings or len({r["slot"] for r in readings}) != 1:
        return None
    times = [r["t"] for r in readings]
    a, z = window(q)
    if (len(times) < 3 or times != sorted(set(times)) or times[-1]-times[0] < .06
            or not a-.021 <= times[0] <= times[-1] <= z+.06 or times[-1] < z-.22
            or any(b-a > .105 for a, b in zip(times, times[1:]))):
        return None
    for r in readings:
        corners_ = [v[0] for v in r["corners"]]
        if len(corners_) != 4 or min(corners_) < .34 or sum(corners_) < 1.70:
            return None
    return readings[0]["slot"]


def refine(q, view, frames, images, ranks, boss):
    markers = []
    for t, image in images.items():
        if max(window(q)[0]-.02, q["t_s"]-.34) <= t <= q["t_s"]+.05:
            match = detect(image, boss)
            if match:
                markers.append(dict(t=t, **match))
    slot = select(q, markers)
    if not slot:
        return None
    info = dict(slot=slot, diamond=markers, filled=[])
    sides = {}
    for side in ("before", "after"):
        samples = []
        for t in view[side]["times"]:
            f = frames.get(t)
            if not f or f.get("mode") != "shop" or t not in images:
                return None
            p = search(images[t], ranks, slot, f, boss)
            arrows = {slot: arrow(images[t], slot, p)} if p else {}
            samples.append(dict(t=t, mode="shop", plaque=p, arrows=arrows))
        if slot not in view[side]["slots"]:
            hits = [s for s in samples if s["plaque"]]
            if hits:
                if (not stable([s["t"] for s in hits]) or 2*len(hits) <= len(samples)
                        or len({(s["plaque"][0], s["plaque"][3]) for s in hits}) != 1):
                    return None
                info["filled"].append(dict(side=side, hits=[dict(t=s["t"], badge=s["plaque"]) for s in hits]))
        sides[side] = samples
    if slot not in view["after"]["slots"] and not any(h["side"] == "after" for h in info["filled"]):
        return None
    # Four geometrically consistent corners establish the target, not a direction.
    cue = compass(dict(q, dest=slot), sides["before"], sides["after"], info)
    cue["outline"] = [r["t"] for r in markers]
    return dict(compass=cue, fringe=info)


def apply(q, view, evidence):
    info = evidence["fringe"]
    slot = select(q, info["diamond"])
    if (not slot or slot != info["slot"] or slot != evidence["compass"]["dest"] or
            view["compass"]["dest"] or q.get("dest") or q["action"] != "drag"):
        raise ValueError("Unrelated fallback diamond")
    result = dict(view, **evidence)
    for check in info["filled"]:
        side = check["side"]
        previous = result[side]
        if slot in previous["slots"]:
            raise ValueError("Cannot overwrite a badge")
        result[side] = dict(previous, slots={**previous["slots"], slot: check["hits"][0]["badge"][0]})
    validate(q, result)
    return result


def validate(q, view):
    info = view["fringe"]
    slot = select(q, info["diamond"])
    cue = view["compass"]
    if (not slot or slot != info["slot"] or slot != cue["dest"] or q.get("dest")
            or q["action"] != "drag" or slot not in view["after"]["slots"]
            or cue["outline"] != [r["t"] for r in info["diamond"]]
            or any(not any(t == r["t"] and pick(r["corners"]) == face for r in info["diamond"])
                   for t, face in cue["prompts"])):
        raise ValueError("Unstable replacement diamond")
    for record in info["filled"]:
        side = record["side"]
        hits = record["hits"]
        stamps = [h["t"] for h in hits]
        tier = view[side]["slots"][slot]
        if (side not in ("before", "after") or not stable(stamps) or stamps != sorted(set(stamps))
                or not set(stamps).issubset(view[side]["times"]) or len(stamps)*2 <= len(view[side]["times"])
                or any(h["badge"][0] != tier or h["badge"][2] < .72 for h in hits)
                or len({h["badge"][3] for h in hits}) != 1):
            raise ValueError("Unstable edge plaque")


def profile(contact):
    return field_id([contact, [digest(Path(__file__).with_name(k+".py")) for k in
                     ("prep_fringe", "prep_paths", "prep_compass")]])


def cached(root, signature, row, frames, views, ranks, get_cap):
    tasks = {q["id"]: q for q in row["actions"] if q["action"] == "drag" and not q.get("dest")
             and not views[q["id"]]["compass"]["dest"] and all(stable(views[q["id"]][s]["times"])
             and not views[q["id"]][s].get("camera") for s in ("before", "after"))}
    if not tasks:
        return
    keys = [(k, views[k]["before"], views[k]["after"]) for k in sorted(tasks)]
    key = field_id([signature, row["key"], keys])
    path = Path(root)/(key+".json")
    if path.is_file():
        stored = json.loads(load(path))
        found = stored["hits"]
        if stored["key"] != field_id([key, found]) or found.keys()-tasks.keys():
            raise ValueError("Unexpected edge cache")
    else:
        by_time = {f["t"]: f for f in frames}
        found = {}
        for k, q in tasks.items():
            view = views[k]
            a, z = window(q)
            times = {round(t*1000) for side in ("before", "after") for t in view[side]["times"]}
            times.update(range(round(max(a, z-.31)*1000), round(z*1000)+43, 32))
            images = {round(t, 3): image for _, t, image in sparse(get_cap(), 0, sorted(times),
                      row["start"]-.04, row["t"])}
            hit = refine(q, view, by_time, images, ranks, row["round"] >= 14)
            if hit:
                found[k] = hit
        save(path, json.dumps(dict(key=field_id([key, found]), hits=found), allow_nan=False))
    for k, v in found.items():
        views[k] = apply(tasks[k], views[k], v)
