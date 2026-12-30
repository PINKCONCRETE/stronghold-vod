"""Recover camera anchors *before* a promotion that precedes the first drag."""
from __future__ import annotations

from .prep_paths import stable


def limit(event):
    p = event["proof"]
    return min(event["t_s"], event["before_s"], p.get("receipt_s", event["t_s"]))


def collect(row, samples):
    if row["round"] < 14:
        return {}
    result = {}
    for q in row["automatic"]:
        if q["action"] != "promote":
            continue
        end = limit(q)
        frames = []
        for f in samples:
            if (end-.82 <= f["t"] < end and f["mode"] == "open" and f.get("slots")
                    and not f.get("drag")):
                slots = {k: v[0] for k, v in f["slots"].items() if "," in k and v[2] >= .7}
                frames.append(dict(t=f["t"], slots=slots))
        if frames:
            result[q["id"]] = frames[-4:]
    return result


def anchors(row, event, frames):
    """Require stable rank maps and independent repeated names in the same interval."""
    end = limit(event)
    times = [f["t"] for f in frames]
    if (len(times) not in (3, 4) or not stable(times) or times != sorted(set(times))
            or not max(row["start"]-.05, end-.82) <= times[0] < times[-1] < end
            or any(not .09 <= y-x <= .25 for x, y in zip(times, times[1:]))):
        return
    slots = frames[0]["slots"]
    if len(slots) < 4 or any(f["slots"] != slots for f in frames):
        return
    names = {}
    for v in row["sightings"]:
        slot = v["slot"]
        if slot not in slots or not times[0] <= v["start"] < v["t"] <= times[-1] or v["hits"] < 2:
            continue
        if (not v.get("name") or v["tier"] != slots[slot]
                or slot in names and names[slot]["name"] != v["name"]):
            return
        names[slot] = v
    if len(names) >= 3:
        return dict(times=times, slots=slots, names=names)
