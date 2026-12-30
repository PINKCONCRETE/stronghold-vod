"""Verify that a drag ended with the same visible occupants.

An unchanged pair is an observation. It does not assign a release cell or
change heading, promote an instance or assert which input cancelled the drag.
"""
from __future__ import annotations

from .prep_contacts import window
from .prep_paths import stable


def plan(q, view, slots):
    if (q["action"] != "drag" or {"aim_conflict", "conflicting_name", "concurrent_change"} & set(q["flags"])
            or view.get("press_glow")):
        return
    pre, post = view["before"], view["after"]
    aim = view["compass"]
    a = pre["slots"]
    if (not a or a != post["slots"] or aim.get("conflict") or pre.get("camera") != post.get("camera")
            or not all(stable(v["times"]) for v in (pre, post))):
        return
    press = view.get("press") or {}
    dest = q.get("dest") or aim.get("dest")
    src = press.get("slot") or dest
    if (not src or src not in a or q.get("origin") not in (None, src)
            or dest and (dest not in a or aim.get("dest") not in (None, dest))):
        return
    if press and (len(press["times"]) < 3 or not stable(press["times"])):
        return
    actor = slots.get(src, {})
    name = actor.get("name")
    if (not name or actor.get("tier") != a[src] or not actor.get("ref")
            or q.get("name") not in (None, name)
            or any((view.get(k) or {}).get("name") not in (None, name) for k in ("title", "letter"))):
        return
    for k, card in slots.items():
        if k == src or card.get("name") != name:
            continue
        patch = view["changes"].get(k, {}).get("same")
        if (not patch or patch[0] < .92 or patch[1] > 15 or card.get("tier") != a.get(k)
                or any(f["names"].get(k, {}).get("name") not in (None, name) for f in (pre, post))):
            return
    # Without a press, the target of the prompt alone is not an origin.
    # Keep it as a same-position observation only if the named occupant,
    # both poses and a previously known heading all agree.
    heading = aim.get("previous") or actor.get("facing")
    if not press and (not dest or q.get("name") != name or not heading or aim.get("facing") != heading):
        return
    if src == dest and heading and aim.get("facing") not in (None, heading):
        return
    sites = [src] if not dest or src == dest else [src, dest]
    for s in sites:
        card = slots.get(s, {})
        if (not card.get("ref") or not card.get("name") or card.get("tier") != a[s]
                or any(f["names"].get(s, {}).get("name") not in (None, card["name"]) for f in (pre, post))):
            return
        same = view["changes"].get(s, {}).get("same")
        if not same:
            return
        if len(sites) == 2 or not press or dest == src:
            if same[0] < .85 or same[1] > 19:
                return
        elif same[0] < .63 or same[1] > 26:
            return
    if len(sites) == 2 and (name == slots[dest]["name"] or actor["ref"] == slots[dest]["ref"]):
        return
    return dict(kind="swap" if len(sites) == 2 else "stay", stationary=True,
                src=src, dest=dest or src, aimed=dest, pressed=bool(press),
                units={s: [slots[s]["ref"], slots[s]["name"], a[s]] for s in sites})


def _votes(frames, slot, unit, threshold=.68, *, peer=False):
    _, name, tier = unit
    hits = []
    for f in frames:
        if slot in f["ranks"] and f["ranks"][slot] != tier:
            return
        h = f["poses"].get(slot)
        if not h or not h["passed"]:
            continue
        if h["top"] != name:
            return
        if h["score"] >= .60 and h["gap"] >= .09:
            hits.append(h)
    if (len(hits) >= 2 and hits[-1]["t"]-hits[0]["t"] >= .06
            and max(h["score"] for h in hits) >= threshold):
        return [h["t"] for h in hits]
    # A dim target can corroborate an unchanged pair only with a clear
    # dragged unit beside it. Keep the usual threshold on that unit.
    if (peer and len(hits) == len(frames) and len(hits) >= 5
            and hits[-1]["t"]-hits[0]["t"] >= .18
            and all(h["score"] >= .63 and h["gap"] >= .16 for h in hits)
            and all(.014 <= b["t"]-a["t"] <= .135 for a, b in zip(hits, hits[1:]))):
        return [h["t"] for h in hits]


def confirm(p, data, lower, start, end, upper):
    for side, lo, hi in (("before", max(lower, start-.46), start), ("after", end+.36, min(upper, end+1.44))):
        frames = data[side]
        times = [f["t"] for f in frames]
        if (times != sorted(set(times)) or any(not lo < t < hi for t in times)
                or any(set(f["poses"])-p["units"].keys() or set(f["poses"])-f["ranks"].keys()
                       or any(h["t"] != f["t"] for h in f["poses"].values()) for f in frames)):
            return
    src, dest = p["src"], p["dest"]
    old = _votes(data["before"], src, p["units"][src], .63)
    now = {s: _votes(data["after"], s, u, peer=s != src and p["pressed"]) for s, u in p["units"].items()}
    if not old or not all(now.values()) or not set(now[src]).intersection(now[dest]):
        return
    basis = "same_position" if src == p["aimed"] else "held"
    return dict(basis=basis, slot=src, name=p["units"][src][1], previous=old, current=now)


def inspect(reader, row, q, view, slots, path, low, high):
    if (path["applied"] or path.get("reorient") or path["basis"] not in (
            "unconfirmed_swap", "missing_name", "missing_destination", "ambiguous_origin", "missing_view")):
        return path
    p = plan(q, view, slots)
    if not p:
        return path
    frames = reader.read(row, q, p, low, high)
    proof = confirm(p, frames, low, *window(q), high)
    if not proof:
        return path
    return dict(path, basis=proof["basis"], name=proof["name"], origin=p["src"] if p["pressed"] else None,
                dest=p["aimed"], facing=None, flags=path["flags"]+["occupants_checked"],
                stationary=dict(plan=p, data=frames, result=proof))


def validate(q, step, lower, upper):
    check = step.get("stationary")
    if not check or "occupants_checked" not in step["flags"]:
        raise ValueError("Missing unchanged occupancy proof")
    p = plan(q, step["evidence"], step["before"])
    result = p and confirm(p, check["data"], lower, *window(q), upper)
    if (not result or check["plan"] != p or check["result"] != result or step["applied"]
            or step.get("facing") or step.get("verb") or step.get("ref") or step.get("reorient")
            or step.get("origin") != (p["src"] if p["pressed"] else None) or step.get("dest") != p["aimed"]
            or step.get("name") != result["name"] or step["basis"] != result["basis"]
            or any(step["after"].get(s, {}).get("ref") != ref for s, (ref, _, _) in p["units"].items())):
        raise ValueError("Inconsistent unchanged occupants")
    return [["拖动前小人", result["previous"][-1]]] + [
        ["原位复核 · "+p["units"][s][1], hits[-1]] for s, hits in result["current"].items()]
