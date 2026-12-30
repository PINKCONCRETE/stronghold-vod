"""Recheck ambiguous sales at their own dialog, not at the later income update."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import actions, read_frame, window
from .prep_paths import _view
from .prep_read import sale_popup
from .prep_roster import _centers, _match
from .prep_sales import inspect_target
from .prep_scan import digest


def requests(row):
    events = sorted(actions(row)+row["automatic"], key=lambda v: v["t_s"])
    for i, q in enumerate(events):
        if q["action"] not in ("sell", "sale_window") or not q["flags"]:
            continue
        at = q["t_s"]
        panels = q["proof"]["panels"]
        start = min(panels, default=at)
        lower = events[i-1]["t_s"]+.035 if i else row["start"]
        upper = row["t"]
        if i+1 < len(events):
            nxt = events[i+1]
            upper = min(nxt["proof"].get("panels") or [window(nxt)[0]])-.04
        extra = q["proof"].get("slot_times", {})
        for t in panels:
            if lower < t < upper:
                yield t, q, "dialog"
        for t in [*extra.get("before", []), *(start-d for d in (.45, .32, .20, .125, .067))]:
            if max(lower, start-.62) < t < start-.035:
                yield t, q, "before"
        for t in [*extra.get("after", []), *(at+d for d in (.067, .1, .133, .2, .267, .4, .533, .633))]:
            if at+.035 < t < min(upper, at+.65):
                yield t, q, "after"


def _clip(frames, side):
    result = []
    for f in frames[::-1] if side == "before" else frames:
        if f["mode"] == "gap":
            break
        if f["mode"] != "shop" or not f["slots"]:
            if result:
                break
            continue
        if result and abs(result[0]["t"]-f["t"]) > .61:
            break
        result.append(f)
    return result[::-1] if side == "before" else result


def inspect(cap, model, row, ui, cues, plan):
    import cv2
    fps = cap.get(cv2.CAP_PROP_FPS)
    groups, events, dialogs = defaultdict(list), {}, defaultdict(list)
    start = row["start"]
    wanted = defaultdict(set)
    for t, q, phase in plan:
        dt = round((round(t*fps)/fps-start)*1000)
        wanted[dt].add((q["id"], phase))
        events[q["id"]] = q
    poses = defaultdict(list)
    for dt, ts, image in sparse(cap, start, sorted(wanted), max(0., start-.04), row["t"]):
        t = round(ts, 3)
        requests = wanted[dt]
        if any(phase == "dialog" for _, phase in requests):
            pos = sale_popup(image, cues["sell"])
            if pos and not ui.spectator(image):
                hit = inspect_target(image, t, pos, cues, model)
                for key, phase in requests:
                    if phase == "dialog":
                        dialogs[key].append(dict(t=t, **hit))
        samples = [(k, phase) for k, phase in sorted(requests) if phase != "dialog"]
        if not samples:
            continue
        frame = dict(t=t, **read_frame(image, ui, cues["ranks"], row["round"] >= 14, ()))
        required = set()
        for key, phase in samples:
            groups[key, phase].append(frame)
            s = events[key].get("origin")
            if s:
                required.add(s)
            else:
                required.update(k for k in frame.get("slots", {}) if k.startswith("h"))
        if frame["mode"] == "shop":
            slots = frame["slots"]
            for s in sorted(required & slots.keys()):
                vote = _match(model, image, t, s, slots, _centers(slots))
                poses[t].append(dict(vote, slot=s, tier=slots[s][0], high=slots[s][3]))
    result = {}
    for key in events:
        record = dict(dialog=dialogs[key])
        for side in ("before", "after"):
            frames = _clip(groups[key, side], side)
            record[side] = _view(frames, poses)
        result[key] = record
    return result


def cached(cache, signature, row, get_cap, get_model, ui, cues):
    plan = list(requests(row))
    if not plan:
        return {}
    profile = [digest(Path(__file__).with_name(f+".py")) for f in ("prep_exits", "prep_sales", "prep_paths")]
    key = field_id([profile, signature, row["key"]])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or data["digest"] != field_id(data["checks"]):
            raise ValueError("Invalid sale recheck")
        return data["checks"]
    checks = inspect(get_cap(), get_model(), row, ui, cues, plan)
    save(file, json.dumps(dict(key=key, digest=field_id(checks), checks=checks), ensure_ascii=False,
                          allow_nan=False, separators=(",", ":")))
    return checks
