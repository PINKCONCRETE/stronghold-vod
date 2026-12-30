"""Corroborate a difficult equipment drop with the item row and its target sprite."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_paths import stable
from .prep_pointer import pointer
from .prep_press import dwell
from .prep_release import compare, patch
from .prep_scan import digest


def select(row, views):
    tasks = {}
    for q in row["actions"]:
        key = q["id"]
        v = views.get(key, {})
        p = v.get("pockets")
        if not p or not p["before"] or not p["after"]:
            continue
        a, b = v["before"], v["after"]
        if not a["layout"] or b["layout"] not in (None, a["layout"]):
            continue
        left, right = a["shelf"], b["shelf"]
        if not left:
            continue
        slot = p["slot"]
        if (not a["slots"].get(slot) or a["slots"][slot] != b["slots"].get(slot)
                or any(not stable([s["t"] for s in p[side]]) for side in ("before", "after"))):
            continue
        # Easy cases have already been handled by the original loadout reader.
        times = {side: [f["t"] for f in p[side]] for side in ("before", "after")}
        tasks[key] = dict(slot=slot, start=window(q)[0], layout=a["layout"],
                          left=left, right=right, times=times)
    return tasks


def capture(cap, row, tasks, frames, cue):
    start = row["start"]
    fps = cap.get(cv2.CAP_PROP_FPS)
    by_time = {f["t"]: f for f in frames if f["mode"] == "shop"}
    needed = defaultdict(list)
    for key, task in tasks.items():
        for side in ("before", "after"):
            times = task["times"][side]
            for t in (times[0], times[-1]):
                if t in by_time and task["slot"] in by_time[t]["slots"]:
                    needed[round((t-start)*1000)].append((key, side, t))
        # Sample a pointer only if a full shelf can silently refill.
        if None not in task["left"]:
            for d in (.30, .233, .20, .167, .133, .10, .067):
                t = round((task["start"]-d)*fps)/fps
                if task["times"]["before"][0]-.035 <= t < task["start"]:
                    needed[round((t-start)*1000)].append((key, "press", t))
    clips = {k: dict(before=[], after=[], press=[]) for k in tasks}
    for dt, t, image in sparse(cap, start, sorted(needed), max(0., start-.04), row["t"]):
        cached_pointer = None
        for key, phase, stamp in needed[dt]:
            if abs(t-stamp) > .002:
                raise ValueError("Tray and preparation timestamps do not align")
            if phase == "press":
                if cached_pointer is None:
                    cached_pointer = dict(t=round(t, 3), **pointer(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cue))
                clips[key][phase].append(cached_pointer)
            else:
                task = tasks[key]
                s = task["slot"]
                sprite = patch(image, s, by_time[stamp]["slots"][s])
                icons = [cv2.resize(image[361:405, x+6:x+64], (36, 40), interpolation=cv2.INTER_AREA)
                         for x in (task["layout"]+i*74 for i in range(5))]
                clips[key][phase].append((stamp, sprite, icons))
    results = {}
    for key, parts in clips.items():
        pairs = []
        for (a, sprite, icons), (b, after, right) in zip(parts["before"], parts["after"]):
            pairs.append(dict(before=a, after=b, unit=compare(sprite, after),
                              icons=[compare(x, y) for x, y in zip(icons, right)]))
        results[key] = dict(samples=parts["press"], pairs=pairs)
    return results


def origin(layout, samples, start):
    centers = {f"t{i}": (layout+74*i+32, 406) for i in range(5)}
    hit = dwell(samples, centers, start)
    if hit and len(hit["hits"]) >= 3 and hit["times"][-1]-hit["times"][0] >= .06:
        return hit


def cached(cache, signature, row, views, frames, get_cap, cue):
    tasks = select(row, views)
    if not tasks:
        return
    modules = [digest(Path(__file__).with_name(k+".py")) for k in
               ("prep_trays", "prep_pointer", "prep_release", "board_prep", "board_frames", "board_geometry", "scan")]
    key = field_id([signature, row["key"], modules, tasks, frames])
    path = Path(cache)/(key+".json")
    if path.exists():
        data = json.loads(load(path))
        if data["key"] != key or field_id(data["results"]) != data["digest"]:
            raise ValueError("Unrelated equipment evidence")
        results = data["results"]
    else:
        results = capture(get_cap(), row, tasks, frames, cue)
        save(path, json.dumps(dict(key=key, results=results, digest=field_id(results)), allow_nan=False,
                              separators=(",", ":")))
    if results.keys() != tasks.keys():
        raise ValueError("Missing tray evidence")
    for ident, task in tasks.items():
        value = results[ident]
        hit = origin(task["layout"], value["samples"], task["start"])
        views[ident]["tray"] = dict(pairs=value["pairs"], press=hit)
