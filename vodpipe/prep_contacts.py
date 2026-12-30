"""Independent observations around preparation actions, including the landing animation."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_arrow import _fit
from .board_context import checked_time
from .board_frames import gray, sparse, standings
from .board_prep import locate
from .io import field_id, load, save
from .poses import HEIGHT, WIDTH, X, Y
from .prep_pockets import inventory
from .prep_read import positions
from .prep_scan import digest
from .prep_shelf import decode


def window(q):
    """No use of the end of an interrupted shop action to time the next play."""
    return q.get("proof", {}).get("drag_start", q["t_s"]), q["t_s"]


def actions(row):
    return [q for q in row["actions"] if q["action"] in
            ("move", "drag", "sell", "sale_window", "buy", "reward", "item_drag", "equip")]


def schedule(row):
    """Request only a small neighbourhood. Stop before any other transaction or drag."""
    events = actions(row)
    for i, q in enumerate(events):
        a, z = window(q)
        if not row["start"]-.05 <= checked_time(a) <= checked_time(z) <= row["t"]:
            raise ValueError("Invalid preparation contact")
        left = events[i-1]["t_s"]+.075 if i else row["start"]-.05
        right = window(events[i+1])[0]-.04 if i+1 < len(events) else row["t"]
        path = q["action"] in ("move", "drag")
        places = set()
        if path:
            places.update(s for s in [q.get("dest"), *q["proof"]["right"]] if s and "," in s)
        before = [a-d for d in (.42, .265, .165, .10)]
        # The orange wedge under a unit is visible for only a few frames,
        # particularly when the facing will be hidden by a back pose.
        delays = (.067, .10, .133, .167, .20, .233, .267, .333, .433, .567) if places else (
            .133, .20, .30, .433, .567)
        after = [z+d for d in delays]
        for side, times in (("before", before), ("after", after)):
            for t in times:
                if left < t < right:
                    yield round((t-row["start"])*1000), q["id"], side, sorted(places)


def arrow(image, slot, plaque):
    """Use the actual plaque x. Boss layouts and the shop animation shift the field."""
    _, x, _, high = plaque
    _, y, scale = locate("shop", slot, high)
    x += round(29*scale)
    patch = image[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH]
    vote = _fit(patch, round(.93*scale, 4))
    return {k: vote[k] for k in ("top", "score", "gap", "offset", "arms", "pixels", "passed")}


def read_frame(image, ui, ranks, boss, places):
    bank = ui.bank
    hud = gray(image)
    if (not bank.hit(hud, "rest") or not bank.hit(hud, "ready") or ui.spectator(image)
            or standings(image)):
        return dict(mode="gap")
    if bank.hit(hud, "sale") or bank.hit(hud, "range") or bank.hit(hud, "health"):
        return dict(mode="panel")
    if not bank.hit(hud, "level"):
        return dict(mode="closed")
    slots = {s: v for s, v in positions(image, ranks, boss).items() if v[2] >= .72}
    arrows = {s: arrow(image, s, slots[s]) for s in sorted(places) if s in slots}
    if not bank.hit(hud, "collapse"):
        # A moving camera may support an arrow, never a roster change.
        return dict(mode="zoom", arrows=arrows)
    shelf = inventory(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), ranks, boss)
    layout = decode(shelf, boss)
    temp = list(layout[1]) if layout else [None]*5 if shelf == [] else None
    return dict(mode="shop", slots=slots, arrows=arrows, shelf=temp,
                layout=layout[0] if layout else None)


def observe(cap, row, ui, ranks):
    plan = defaultdict(list)
    start = row["start"]
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not np.isfinite(fps) or not 10 <= fps <= 120:
        raise ValueError("Unsupported recording FPS")
    for dt, key, side, places in schedule(row):
        frame = round((start+dt/1000)*fps)
        plan[frame].append((key, side, places))
    times = [round((n/fps-start)*1000) for n in sorted(plan)]
    result = []
    for _, ts, image in sparse(cap, start, times, max(0., start-.04), row["t"]):
        requests = plan[round(ts*fps)]
        places = set(s for _, _, cells in requests for s in cells)
        info = read_frame(image, ui, ranks, row["round"] >= 14, places)
        result.append(dict(t=round(ts, 3), uses=sorted({(k, side) for k, side, _ in requests}), **info))
    return result


def profile(ui, board, cues):
    paths = [Path(__file__).with_name(f+".py") for f in (
        "prep_contacts", "prep_read", "prep_pockets", "prep_shelf", "board_frames",
        "board_prep", "board_geometry", "board_arrow", "poses", "templates", "scan", "vision")]
    paths.extend([Path(board)/"emblems.npz", cues])
    return field_id([ui.bank.identity, [digest(p) for p in paths]])


def cached(cache, signature, row, get_cap, ui, ranks):
    key = field_id([signature, row["board_key"], row["start"], row["t"], row["round"], list(schedule(row))])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or data["digest"] != field_id(data["frames"]):
            raise ValueError("Invalid contact cache")
        return data["frames"]
    frames = observe(get_cap(), row, ui, ranks)
    save(file, json.dumps(dict(key=key, digest=field_id(frames), frames=frames),
                          allow_nan=False, ensure_ascii=False, separators=(",", ":")))
    return frames
