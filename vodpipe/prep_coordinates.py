"""Opt-in screen-to-board mapping for the registered preparation view.

The video grid is a ten-column lattice. Its index is not the nine-column
deployment index. Both use engine row labels increasing towards the top.
Only project a verified landing into a review candidate, never an executable
action or a raw observation.
"""
from __future__ import annotations

import re

from .prep_paths import stable


DIRECTIONS = {"右": "RIGHT", "左": "LEFT", "上": "UP", "下": "DOWN"}
MIRROR = {"RIGHT": "LEFT", "LEFT": "RIGHT"}
LAYOUT = {False: 543, True: 292}


def _flipped(camera, prior):
    """The camera flag is relative to the *previous round*, including R15."""
    if not camera or prior is None or camera.get("mode") not in ("same", "mirror"):
        return None
    stamps = camera.get("times", [])
    if stamps != sorted(set(stamps)) or not stable(stamps):
        return None
    flip = camera["mode"] == "mirror"
    match = camera["mirror" if flip else "direct"]
    rival = camera["direct" if flip else "mirror"]
    if match[0] < 4 or match[1] or match[0] < rival[0]+2:
        return None
    return prior != flip


def _anchors(r):
    seen = {}
    for e in r["entries"]:
        view = (e.get("track") or {}).get("evidence") or {}
        for side in ("before", "after"):
            frame = view.get(side) or {}
            layout, times = frame.get("layout"), frame.get("times", [])
            shelf = frame.get("shelf")
            if (layout not in (292, 506, 543) or not shelf or len(shelf) != 5 or not any(shelf)
                    or times != sorted(set(times)) or not stable(times)
                    or not r["start"]-.05 <= times[0] < times[-1] <= r["end"]):
                continue
            seen.setdefault(layout, []).append(times)
    return {key: min(values, key=lambda times: times[-1]) for key, values in seen.items()}


def register(rounds):
    """Yield only calibrations available by the time of each drag."""
    prior, last = None, None
    for r in rounds:
        n = r["n"]
        camera = r["track"].get("camera")
        if 1 <= n <= 13:
            prior, anchors = False, {}
        elif n in (14, 15) and last == n-1:
            prior = _flipped(camera, prior)
            anchors = _anchors(r)
        else:
            prior, anchors = None, {}
        last = n
        if prior is None:
            continue
        for e in r["entries"]:
            step = e.get("track") or {}
            if (not step.get("applied") or step.get("action") not in ("move", "drag", "token_move")
                    or not step.get("ref") or "," not in (step.get("dest") or "")):
                continue
            if n <= 13:
                yield e, dict(round=n, mirrored=False, basis="registered_grid")
                continue
            t = e.get("proof", {}).get("drag_start", e["t_s"])
            visible = {k for k, stamps in anchors.items() if stamps[-1] < t}
            if visible == {LAYOUT[prior]} and camera["times"][-1] < t:
                yield e, dict(round=n, mirrored=prior, basis="boss_registration", layout=LAYOUT[prior],
                              camera=camera["mode"], camera_times=camera["times"], shelf=anchors[LAYOUT[prior]])
        if n >= 14 and set(anchors) != {LAYOUT[prior]}:
            prior = None


def project(proposal, step, view):
    """Retain the raw destination and direction, even after a safe conversion."""
    if (not view or not proposal or proposal["intent"]["t"] != "g.move" or "to" not in proposal["missing"]
            or not step or not step.get("applied") or not step.get("ref")):
        return proposal
    obs = proposal["observed"]
    slot = obs.get("dest")
    if (slot != step.get("dest") or not re.fullmatch(r"[0-9],(?:9|10|11|12)", slot or "")
            or step.get("after", {}).get(slot, {}).get("ref") != step["ref"]):
        return proposal
    x, row = map(int, slot.split(","))
    col = 9-x if view["mirrored"] else x
    if not 2 <= col <= 10:
        return proposal
    intent = dict(proposal["intent"], to=dict(area="board", row=row, col=col))
    facing = DIRECTIONS.get(obs.get("screen_facing"))
    if facing and "direction_conflict" not in step.get("flags", []):
        intent["dir"] = MIRROR.get(facing, facing) if view["mirrored"] else facing
    return dict(proposal, intent=intent, observed=dict(obs, board_view=view),
                missing=[k for k in proposal["missing"] if k not in intent],
                policy_checks=proposal["policy_checks"]+["check_board_legality"])


def attach(rounds):
    from .prep_timeline import proposal
    for entry, view in register(rounds):
        step = entry["track"]
        updated = project(proposal(entry, step), step, view)
        if updated and "board_view" in updated["observed"]:
            entry["board_view"] = view
            entry["candidate"] = updated
            if "shelf" in view:
                entry["evidence"].extend([["首领战视角校准", view["camera_times"][-1]],
                                          ["复核物品栏位置", view["shelf"][-1]]])
                entry["evidence"].sort(key=lambda e: e[1])
