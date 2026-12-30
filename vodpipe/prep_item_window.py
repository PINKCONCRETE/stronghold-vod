"""Bind an item pickup, a release and the first stable inventory after it."""
from __future__ import annotations

from . import prep_item_probe, prep_rack_probe, prep_source_probe as probe, prep_source_signals as signals
from .prep_shelf_drop import CENTRE
from .prep_tray_layout import WIDE_PITCH, WIDE_X, pitch


def _sequence(samples, allowed, start, end, *, dense=False):
    times = [v["t"] for v in samples]
    if not times or times[0] < start or times[-1] > end:
        return False
    if dense:
        return times == [t for t in allowed if start <= t <= end]
    return (set(times) <= set(allowed)
            and all(.012 <= b-a <= .072 for a, b in zip(times, times[1:])))


def _shelf(rows, *, short=None):
    """A missing plaque may reappear, but a different positive reading is a conflict."""
    if len(rows) < 4 or rows[-1]["t"]-rows[0]["t"] < .09:
        return
    values = []
    for i in range(5):
        hits = [v["shelf"][i] for v in rows if v["shelf"][i] is not None]
        if len(set(hits)) > 1:
            return
        if hits and len(hits) < 4:
            if i != short or len(hits) < 2 or any(v["shelf"][i] != hits[0] for v in rows[-2:]):
                return
        values.append(hits[0] if hits else None)
    return values


def window(row, events, index, gear, data):
    q = events[index]
    bounds = probe.panel(data["panel"], [q], tail=2.55)
    if not bounds:
        return
    start, end = bounds
    release = q["t_s"] if end-q["t_s"] > .18 else end
    times = [t for t, _ in data["panel"]]
    low, high = prep_item_probe.limits(row, events, index, gear)
    if (times[0] < low-.001 or times[-1] > high+.001 or times[-1]-times[0] > 8
            or bool(data.get("dialog")) != (end != release)):
        return
    for key, a, z in (("before", start-.60, start-.001), ("after", end+.001, end+.98),
                      ("press", start-.44, start+.045), ("release", release-.25, release+.11),
                      ("prompts", max(start, release-.25), release)):
        if not _sequence(data[key], times, a, z, dense=key not in ("before", "after")):
            return
    if data.get("dialog") and not _sequence(data["dialog"], times, release+.10, end, dense=True):
        return
    before, after = data["before"], data["after"]
    lo, hi = before[0]["t"], after[-1]["t"]
    if (hi >= prep_item_probe.settled_until(row, q, end)
            or start-before[-1]["t"] > .20 or after[0]["t"]-end > .28
            or any(yes and (lo <= t < start or end < t <= hi) for t, yes in data["panel"])
            or any(v["id"] != q["id"] and lo <= v["t_s"] <= hi for v in row["actions"]+row["automatic"])):
        return
    layout = before[0]["layout"]
    if layout not in CENTRE or any(
            v["mode"] != "shop" or v["layout"] != layout or len(v["shelf"]) != 5
            or (v.get("camera") == "folded") != (layout == WIDE_X) for v in before+after):
        return
    endpoints = [prep_rack_probe.endpoints(rows) for rows in (before, after)]
    pairs = [(v["before"], v["after"]) for v in data["pairs"]]
    if len(pairs) != 2 or pairs != [(a["t"], b["t"]) for a, b in zip(*endpoints)]:
        return
    return dict(layout=layout, held=[start, release], closed=end,
                times=[before[-1]["t"], pairs[0][1], pairs[1][1]])


def _edge(data, info, tier):
    """Pointer hotspots near a border require a unique tier and a continuous approach."""
    x0, start = info["layout"], info["held"][0]
    width = pitch(x0)
    low, high = (447, 531) if x0 == WIDE_X else (349, 442)
    groups = {}
    for i, old in enumerate(data["before"][-1]["shelf"]):
        if old != tier:
            continue
        hits = [f for f in data["press"] if start-.26 <= f["t"] < start and low <= f["y"] <= high
                and f["score"] >= .60 and f["gray"] >= .25 and f["margin"] >= .13
                and -8 <= f["x"]-x0-i*width < width]
        if len(hits) < 3:
            continue
        tail = hits[-3:]
        stamps = [v["t"] for v in tail]
        if (stamps[-1] >= start-.105 and signals._continuous(stamps) and stamps[-1]-stamps[0] > .05
                and all(max(f[k] for f in tail)-min(f[k] for f in tail) <= 36 for k in ("x", "y"))):
            groups[i] = stamps
    if len(groups) == 1:
        return next(iter(groups.items()))


def pickup(data, info, tier, before):
    press = signals.pickup(data, info) if info["layout"] != WIDE_X else None
    if not press or data["before"][-1]["shelf"][press[0]] != tier:
        press = _edge(data, info, tier)
    if not press:
        return
    i, stamps = press
    origin = f"t{i}"
    item = before.get(origin, {})
    short = i if item.get("tier") == tier and item.get("ref") else None
    left, right = _shelf(data["before"], short=short), _shelf(data["after"])
    if (not left or not right or left[i] != tier or item.get("tier") not in (None, tier)
            or not any(v["t"] <= stamps[-1]+.04 and v["shelf"][i] == tier for v in data["before"])):
        return
    return dict(info, tier=tier, origin=origin, press=stamps, left=left, right=right,
                brief=sum(v["shelf"][i] == tier for v in data["before"]) < 4)


def peers(data, info, *changed):
    for i, (a, b) in enumerate(zip(info["left"], info["right"])):
        if i in changed:
            continue
        if a != b or a and max(p["icons"][i][i][0] for p in data["pairs"]) < .76:
            return False
    return True


def drop(data, info):
    """Require a stationary pointer on the last lit frames and through the strip's fade."""
    if info["layout"] == WIDE_X:
        return
    frames = data["release"]
    for i in range(2, len(frames)-1):
        group = frames[i-2:i+2]
        if (abs(group[2]["t"]-info["held"][1]) > .075
                or any(sum(v["active"]) < 130 for v in group[:2])
                or any(sum(v["active"]) > 55 for v in group[2:])):
            continue
        contact = group[:3]
        if (any(v["score"] < .48 or v["margin"] < .14 or not 450 <= v["y"] <= 540 for v in contact)
                or max(f["score"] for f in group[2:]) < .60
                or any(max(v[k] for v in contact)-min(v[k] for v in contact) > 12 for k in ("x", "y"))):
            continue
        for col in range(5):
            x = CENTRE[info["layout"]]+WIDE_PITCH*col
            if all(abs(v["x"]-x) < 36 for v in contact):
                return col, [v["t"] for v in contact]
