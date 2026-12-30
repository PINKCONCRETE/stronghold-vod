"""Check release chevrons and appearance changes at equal-cost slots."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse
from .board_prep import locate
from .io import field_id, load, save
from .prep_compass import measure
from .prep_contacts import actions, window
from .prep_scan import digest
from .prep_spots import adjacent, ranks, split


def tiles(q):
    dest = q.get("dest")
    if dest:
        return [dest] if "," in dest else []
    return [k for k in q["proof"]["right"] if "," in k][:2]


def patch(image, slot, plaque):
    """A short-lived appearance template for comparing the same view of a tile."""
    if slot.startswith("h"):
        y, scale = 487, .94
        x = plaque[1]+23
    else:
        _, y, scale = locate("shop", slot, plaque[3])
        x = plaque[1]+round(32*scale)
    w = round(26*scale)
    short = image[y-round(77*scale):y-round(20*scale), x-w:x+w]
    return cv2.resize(short, (36, 40), interpolation=cv2.INTER_AREA)


def compare(a, b):
    """Allow a small shift in idle poses. Correlation alone does not identify a unit."""
    x = cv2.GaussianBlur(a, (5, 5), 1.)
    y = cv2.GaussianBlur(b, (5, 5), 1.)
    fit = cv2.matchTemplate(y, x[4:-4, 5:-5], cv2.TM_CCOEFF_NORMED)
    _, peak, _, (u, v) = cv2.minMaxLoc(fit)
    delta = cv2.absdiff(y[v:v+32, u:u+26], x[4:-4, 5:-5])
    return [round(peak, 3), round(float(delta.mean()), 2)]


def changes(a, b, crops):
    result = {}
    if not a or not b:
        return result
    before, after = ranks(a), ranks(b)
    common = sorted(k for k in before if before[k] == after.get(k))
    for k in common:
        usable = []
        for span in (a, b):
            frames = [f for f in span if k in f["slots"] and f["slots"][k][0] == before[k]]
            if len(frames) < 2 or frames[-1]["t"]-frames[0]["t"] < .06:
                break
            usable.append(frames[-1])
        if len(usable) != 2:
            continue
        first, last = usable
        if (first["slots"][k][3] != last["slots"][k][3] or
                abs(first["slots"][k][1]-last["slots"][k][1]) > 4):
            continue
        ref, cur = crops[first["t"], k], crops[last["t"], k]
        result[k] = dict(before=first["t"], after=last["t"], tier=before[k], same=compare(ref, cur))
    for k, v in result.items():
        if v["same"][0] > .78:
            continue
        v["cross"] = {p: compare(crops[v["before"], k], crops[o["after"], p]) for p, o in result.items()
                      if k != p and o["tier"] == v["tier"] and o["same"][0] <= .78}
    return result


def inspect(cap, row, frames):
    groups = split(row, frames)
    start = row["start"]
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not np.isfinite(fps) or not 10 <= fps <= 120:
        raise ValueError("Unsupported recording FPS")
    sites, markers = {}, defaultdict(set)
    drags = [q for q in actions(row) if q["action"] in ("move", "drag")]
    spans = {}
    for q in drags:
        a, z = window(q)
        for n in range(round(max(a, z-.30)*fps), round((z+.065)*fps)+1):
            for slot in tiles(q):
                markers[n].add((q["id"], slot))
        if q["action"] == "drag":
            pre, post = (adjacent(groups[q["id"], s], s) for s in ("before", "after"))
            spans[q["id"]] = pre, post
            for f in pre+post:
                sites[round(f["t"]*fps)] = f
    plan = [round(1000*(n/fps-start)) for n in sorted(sites.keys() | markers.keys())]
    crops = {}
    evidence = defaultdict(list)
    for _, t, image in sparse(cap, start, plan, max(0., start-.04), row["t"]):
        n = round(t*fps)
        if n in sites:
            f = sites[n]
            if abs(f["t"]-t) > .002:
                raise ValueError("Release and slot frame disagree")
            for slot, plaque in f["slots"].items():
                crops[f["t"], slot] = patch(image, slot, plaque)
        if n in markers:
            white = cv2.inRange(image, (175, 216, 222), (255, 255, 255)) // 255
            for key, slot in sorted(markers[n]):
                evidence[key].append(dict(t=round(t, 3), slot=slot,
                                          corners=measure(white, slot, row["round"] >= 14)))
    return [dict(id=q["id"], diamond=evidence[q["id"]],
                 changes=changes(*spans[q["id"]], crops) if q["id"] in spans else {}) for q in drags]


def profile():
    return field_id([digest(Path(__file__).with_name(f+".py")) for f in (
        "prep_release", "prep_compass", "prep_spots", "prep_contacts", "board_frames",
        "board_geometry", "board_prep", "scan")])


def cached(cache, signature, row, frames, get_cap):
    key = field_id([signature, row["board_key"], row["round"], row["start"], row["t"],
                    [[q["id"], window(q), tiles(q)] for q in actions(row) if q["action"] in ("move", "drag")],
                    frames])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or field_id(data["readings"]) != data["digest"]:
            raise ValueError("Invalid release evidence cache")
        return data["readings"]
    readings = inspect(get_cap(), row, frames)
    save(file, json.dumps(dict(key=key, digest=field_id(readings), readings=readings),
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return readings
