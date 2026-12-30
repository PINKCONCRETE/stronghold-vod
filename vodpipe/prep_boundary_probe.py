"""Read equipment bars on either side of battle, in the player's own shop."""
from __future__ import annotations

import json

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_rack import _bar
from .prep_rack_probe import _scene
from .prep_release import compare
from .prep_scan import digest


def limits(row, last):
    ignored = {"ready", "cancel", "freeze", "unfreeze", "refresh"}
    if last:
        ignored.update(("move", "drag"))  # Check relevant movement by instance below.
    actions = [window(q) for q in row["actions"]+row["automatic"] if q["action"] not in ignored]
    if last:
        return max([row["start"], row["t"]-75]+[t+.21 for _, t in actions]), row["t"]-.05
    return row["start"]-.02, min([row["t"]-.03, row["start"]+6]+[t-.035 for t, _ in actions])


def schedule(rows, row, last):
    lo, hi = limits(row, last)
    batch = []
    for v in reversed(rows) if last else rows:
        if not (lo < v["t"] < hi and v["mode"] == "open" and len(v.get("slots", {})) >= 2):
            continue
        if batch and abs(v["t"]-batch[-1]) > .30:
            if len(batch) >= 2:
                break
            batch = []
        batch.append(v["t"])
        if len(batch) == 4:
            break
    if len(batch) == 1:
        return [round(batch[0]+dt, 3) for dt in (-.14, -.1, -.06, 0, .06, .1, .14)
                if lo < batch[0]+dt < hi]
    return sorted(set(batch+[round((x+y)/2, 3) for x, y in zip(batch, batch[1:])]))


def _take(reader, times, boss):
    shots, crops = [], {}
    for _, stamp, image in sparse(reader.get_cap(), 0, [round(t*1000) for t in times],
                                  times[0]-.06, times[-1]+.06):
        t = round(stamp, 3)
        shot, images = _scene(t, image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), reader.ui, reader.ranks, boss)
        if images:
            shots.append(shot)
            crops[t] = images[0]
    return shots, crops


def _collect(reader, n, left, right):
    before, a = _take(reader, left, n-1 >= 14)
    after, b = _take(reader, right, n >= 14)
    results = {}
    for slot in sorted({k for f in before for k in f["units"]}):
        old, new = _bar(before, slot), _bar(after, slot)
        if not old or not new or (old["count"], new["count"]) not in ((1, 0), (2, 1)):
            continue
        pairs = []
        for i in (0, -1):
            x, y = old["times"][i], new["times"][i]
            pairs.append(dict(before=x, after=y, units={slot: compare(a[x][slot], b[y][slot])}))

        def compact(frames):
            return [dict(t=f["t"], units={slot: f["units"][slot]}, shelf=f["shelf"], layout=f["layout"])
                    for f in frames if slot in f["units"]]
        results[slot] = dict(before=compact(before), after=compact(after), pairs=pairs)
    return results


def observations(reader, previous, row, left, right):
    if not left or not right:
        return {}
    key = field_id([digest(__file__), reader.signature, previous["board_key"], row["board_key"],
                    row["round"], left, right])
    file = reader.cache.parent/"gear_boundary_cache"/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or data["digest"] != field_id(data["observations"]):
            raise ValueError("Stale equipment boundary frames")
        return data["observations"]
    data = _collect(reader, row["round"], left, right)
    save(file, json.dumps(dict(key=key, observations=data, digest=field_id(data)), allow_nan=False))
    return data
