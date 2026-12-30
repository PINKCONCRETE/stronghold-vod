"""Check the last destructive choice against the inventory after the panel closes."""
from __future__ import annotations

from . import prep_replace_check


def _read(frames, field, index=None):
    votes = []
    for v in frames:
        o = v.get(field)
        if o and index is not None:
            o = o[index]
        if o and .75 <= o["score"] <= 1 and .09 <= o["margin"] <= 2:
            votes.append((v["t"], o["name"]))
    if len(votes) >= 3 and votes[-1][0]-votes[0][0] >= .16 and len({k for _, k in votes}) == 1:
        return votes[-1][1]


def decision(data, info, gear, unit):
    frames = data["dialog"]
    target = _read(frames, "target")
    options = [_read(frames, "options", i) for i in (0, 1)]
    dialog = gear.get("dialog") or {}
    if (not target or target != unit["name"] or not all(options)
            or dialog.get("target") not in (None, target)
            or any(a and a != b for a, b in zip(dialog.get("options", []), options))):
        return
    mark = prep_replace_check.marked(frames)
    tail = [f for f in frames if f["t"] >= info["closed"]-.15 and f["score"] >= .55 and f["margin"] >= .12]
    if len(tail) < 3 or tail[-1]["t"]-tail[0]["t"] < .055:
        return
    common = dict(options=options, target=target, mark=mark, pointer=[f["t"] for f in tail])
    # Highlighting a button does not confirm anything. A cursor leaving
    # both buttons and an unchanged rack can establish cancellation.
    if all(f["x"] < 760 or f["y"] < 480 for f in tail):
        return dict(common, cancelled=True)
    if not mark or info["closed"]-mark["times"][-1] > .10:
        return
    idx = mark["idx"]
    if (dialog.get("pointer") not in (None, idx)
            or any(abs(v["x"]-(875+216*idx)) > 85 or not 525 <= v["y"] <= 574 for v in tail)
            or not set(mark["times"]) & set(common["pointer"])):
        return
    old = unit.get("gear") or []
    if len(old) == 2 and any(v and v["name"] != expected for v, expected in zip(old, options)):
        return
    return dict(common, cancelled=False)


def replacement(hit, before):
    dlg = hit["dialog"]
    chosen = dlg["mark"]["idx"]
    return dict(origin=hit["origin"], dest=hit["dest"], target=hit["target"], target_ref=hit["target_ref"],
                incoming=hit["name"], ref=before[hit["origin"]]["ref"], chosen=chosen,
                lost=dlg["options"][chosen], retained=dlg["options"][1-chosen], consumable=False,
                pointer=dlg["pointer"], after=hit["times"][1:], refilled=hit["refill"])
