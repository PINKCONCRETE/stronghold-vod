"""Small HUD counter observations. A crossed interval is not proof of a payout."""
from __future__ import annotations

import cv2

from .concealment import badge_grade
from .prep_bonds import counter


def probe(image, emblems):
    """Locate each named badge anew on a normalised, unobstructed prep frame.

    Supply local 26x19 colour icons and 58x14 captions. The badge order can
    change while placing units. Only the bar position is fixed.
    """
    results = {}
    for name, (logo, label) in emblems.items():
        scores = cv2.matchTemplate(image[56:84, 335:900], logo, cv2.TM_CCOEFF_NORMED)
        _, first, _, (dx, dy) = cv2.minMaxLoc(scores)
        x, y = 348+dx, 65+dy
        if first < .64 or not (366 <= x <= 867 and 66 <= y <= 73):
            continue
        scores[:, max(0, dx-26):dx+27] = -1
        caption = cv2.matchTemplate(image[90:111, x-32:x+32], label, cv2.TM_CCOEFF_NORMED)
        best = float(caption.max())
        if best < .53:
            continue
        digits = [counter(image[top:top+14, x-16:x+16]) for top in (78, 79, 80)]
        results[name] = [x, y, round(first, 3), round(best, 3), round(float(scores.max()), 3),
                         badge_grade(image, x, y), digits]
    return results


def _value(hit):
    x, y, score, caption, other, grade, digits = hit
    valid = [d for d in digits if d is not None]
    if (366 <= x <= 867 and 66 <= y <= 73 and .80 <= score <= 1 and .64 <= caption <= 1
            and -1 <= other <= score-.10 and grade in ("I", "II")
            and len(digits) == 3 and len(valid) >= 2 and len(set(valid)) == 1
            and type(valid[0]) is int and 0 <= valid[0] <= 999):
        return valid[0]


def pairs(frames, name):
    """Retain only readings repeated in two distinct frames of one round."""
    run = []
    results = []
    last = None
    for t, marks in frames:
        if last is not None and t <= last:
            raise ValueError("Expected ordered, unique frame times")
        last = t
        hit = marks.get(name)
        if not hit or (value := _value(hit)) is None:
            run.clear()
            continue
        x, y, _, _, _, grade, _ = hit
        if run and (run[-1][1:3] != (value, grade) or abs(run[-1][3]-x) > 3 or abs(run[-1][4]-y) > 2):
            run.clear()
        run = [r for r in run if t-r[0] <= .19]
        if run and .059 <= t-run[0][0] and abs(run[0][3]-x) <= 3:
            results.append(dict(times=[run[0][0], t], value=value, grade=grade, x=x))
        run.append((t, value, grade, x, y))
    return results


def span(left, right, interval):
    """Compare readings of the same bond from two bounded windows, never across games.

    Callers select nearby windows, e.g. the tail of one prep phase and
    the beginning of the next. An unseen badge or a reset stays unknown.
    """
    if not left or not right or type(interval) is not int or interval <= 0:
        return
    old, new = left[-1], right[0]
    if old["times"][-1] >= new["times"][0]:
        return
    if any(s["value"] != old["value"] or s["grade"] != old["grade"] for s in left):
        return
    if any(s["value"] != new["value"] or s["grade"] != old["grade"] for s in right):
        return
    a, b = old["value"], new["value"]
    if b >= a:
        return dict(before=old, after=new, interval=interval,
                    crossed=list(range((a//interval+1)*interval, b+1, interval)))


def templates(path, rules):
    """Load local, named badges. No template pixels are saved in a ledger."""
    import numpy as np
    emblems = {}
    with np.load(path, allow_pickle=False) as data:
        for name in rules:
            keys = [f"{name}-{i}" for i in range(2)]
            if not any(key in data for key in keys):
                continue
            if not all(key in data for key in keys):
                raise ValueError("Missing source emblem or caption")
            values = [data[key] for key in keys]
            for v, shape in zip(values, ((19, 26, 3), (14, 58, 3))):
                if v.dtype != np.uint8 or v.shape != shape or v.std() < 5:
                    raise ValueError("Invalid source emblem or caption")
            emblems[name] = values
    if not emblems:
        raise ValueError("No source badges for the selected version")
    return emblems


def edge_frames(row, get_cap, ui, emblems):
    """Sample the beginning and end separately to skip decoding long middle spans."""
    from .board_frames import gray, sparse, standings
    start, end = row["start"], row["t"]
    times = [stamp/30 for tick in range(round(30*start)+8, round(30*end)-3, 47)
             for stamp in (tick, tick+3)]
    frames = {}
    for low, high in ((start, min(end, start+12)), (max(start+12, end-22), end)):
        points = [round(1000*t) for t in times if low <= t < high]
        if not points:
            continue
        for _, t, image in sparse(get_cap(), 0, points, low, high):
            marks = probe(image, emblems)
            if not marks:
                continue
            hud = gray(image)
            if (ui.bank.hit(hud, "rest") and not ui.bank.hit(hud, "battle")
                    and not ui.spectator(image) and not standings(image)):
                frames[round(t, 3)] = marks
    return [[t, marks] for t, marks in sorted(frames.items())]


def cached(cache, signature, row, get_cap, ui, emblems):
    import json
    from .io import field_id, load, save
    key = field_id([signature, row["key"], sorted(emblems)])
    path = cache/(key+".json")
    if path.exists():
        data = json.loads(load(path))
        if data["key"] != key or data["digest"] != field_id(data["frames"]):
            raise ValueError("Stale source badge observations")
        return data["frames"]
    frames = edge_frames(row, get_cap, ui, emblems)
    save(path, json.dumps(dict(key=key, digest=field_id(frames), frames=frames),
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return frames


def boundary(previous, row, before, after, rules):
    """An interval suggests a possible pool, never a named unit or item."""
    if (not previous or previous["game"] != row["game"] or previous["source"] != row["source"]
            or previous["round"]+1 != row["round"] or previous["t"] >= row["start"]):
        return {}
    result = {}
    for name, rule in rules.items():
        left = [p for p in pairs(before, name) if previous["t"]-22 <= p["times"][0]
                and previous["start"] <= p["times"][0] and p["times"][-1] < previous["t"]]
        right = [p for p in pairs(after, name) if row["start"] <= p["times"][0]
                 and p["times"][-1] < min(row["t"], row["start"]+12)]
        if hit := span(left, right, rule["interval"]):
            result[name] = hit
    return result


def profile(sight, path):
    from pathlib import Path
    from .io import field_id
    from .prep_scan import digest
    return field_id([sight, digest(path), [digest(Path(__file__).with_name(name+".py"))
                                         for name in ("prep_source_layers", "prep_bonds", "concealment", "digits")]])
