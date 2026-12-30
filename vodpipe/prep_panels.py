"""Additional footage around a full-equipment replacement panel, for review only."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_gear import _match
from .prep_pockets import segments
from .prep_scan import digest


def bounds(row, gear):
    actual = {v["id"]: v for v in row["actions"]}
    for info in gear["items"]:
        panel = info.get("dialog")
        if not panel:
            continue
        q = actual[info["id"]]
        end = min([window(v)[0] for v in row["actions"]+row["automatic"]
                   if v["id"] != q["id"] and v["t_s"] > q["t_s"]]+[row["t"]])
        if q["t_s"] < panel["start"] < panel["t"] < end:
            yield q["id"], panel["start"], panel["t"], end, (info.get("hover") or {}).get("slot")


def inspect(cap, row, jobs, ui, ranks, cues):
    fps = cap.get(cv2.CAP_PROP_FPS)
    found = {}
    for key, first, last, limit, site in jobs:
        # Sample every frame during the final half second. Stop at the next input.
        frames = set(range(round(max(first, last-.50)*fps), round((last+.34)*fps)+1))
        frames.update(round((last+d)*fps) for d in (.40, .50, .60, .70, .80, .95, 1.1, 1.25, 1.4))
        start = row["start"]
        samples = []
        plan = sorted(round((n/fps-start)*1000) for n in frames)
        for _, stamp, image in sparse(cap, start, plan, max(first-.02, start), min(limit-.035, last+1.45)):
            t = round(stamp, 3)
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            buttons = [_match(gray, cues["replace"], (x-70, 526, x+70, 574))[2] for x in (875, 1091)]
            if min(buttons) >= .77:
                u, v, score = _match(gray, cues["pointer"], (742, 450, 1225, 640))
                x, y = u-21, v-24
                samples.append(dict(t=t, panel=buttons, x=x, y=y, score=score))
            elif t > last:
                hud = read_frame(image, ui, ranks, row["round"] >= 14, set())
                sample = dict(t=t, mode=hud["mode"])
                if hud["mode"] == "shop":
                    sample.update(shelf=hud["shelf"], layout=hud["layout"])
                    if site in hud["slots"]:
                        plaque = hud["slots"][site]
                        sample.update(slot=site, tier=plaque[0], count=segments(gray, site, plaque)["count"])
                samples.append(sample)
        found[key] = dict(samples=samples, until=limit)
    return found


def cached(folder, signature, row, gear, views, get_cap, ui, ranks, cues):
    jobs = list(bounds(row, gear))
    if not jobs:
        return
    modules = [digest(Path(__file__).with_name(m+".py")) for m in
               ("prep_panels", "prep_gear", "prep_contacts", "prep_pockets", "board_frames", "prep_shelf")]
    key = field_id([signature, modules, row["key"], jobs])
    file = Path(folder)/(key+".json")
    if file.exists():
        sample = json.loads(load(file))
        if sample["key"] != key or field_id(sample["data"]) != sample["digest"]:
            raise ValueError("Invalid replacement footage")
        data = sample["data"]
    else:
        data = inspect(get_cap(), row, jobs, ui, ranks, cues)
        save(file, json.dumps(dict(key=key, data=data, digest=field_id(data)), separators=(",", ":"), allow_nan=False))
    if data.keys() != {q[0] for q in jobs}:
        raise ValueError("Missing replacement footage")
    for ident, item in data.items():
        views[ident]["replacement"] = item
