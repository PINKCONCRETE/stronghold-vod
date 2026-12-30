"""Recover a bench landing hidden under the next item's pointer, within one preparation."""
from __future__ import annotations

import cv2

from . import prep_bench, prep_release
from .board_frames import sparse
from .prep_contacts import window
from .prep_paths import stable
from .prep_pockets import segments


def _hand(side):
    return {k: v for k, v in side["slots"].items() if k.startswith("h")}


def candidate(row, events, index, view, following, before):
    if not view or not following or index+1 >= len(events):
        return
    q, item = events[index:index+2]
    start, end = window(q)
    pickup, release = window(item)
    limit = window(events[index+2])[0] if index+2 < len(events) else row["t"]
    press = view.get("press") or {}
    src = press.get("slot")
    name = q.get("name")
    if (q["action"] != "drag" or q.get("dest") or not name or not src or not src.startswith("h")
            or q.get("origin") not in (None, src) or q["proof"].get("left") != [src] or q["proof"].get("right")
            or item["action"] != "item_drag" or not item.get("name") or not .25 < pickup-end < 2.
            or not stable(press["times"]) or len(press["times"]) < 3 or press["times"][-1] >= start
            or any(v["score"] < .55 or v["margin"] < .10 for v in press["hits"])):
        return
    sides = [view["before"], view["after"], following["before"], following["after"]]
    if any(not stable(s["times"]) for s in sides):
        return
    old, gone, hidden, new = map(_hand, sides)
    empty = {f"h{i}" for i in range(10)}-old.keys()
    pose = sides[0]["names"].get(src)
    unit = before.get(src, {})
    if (len(old) != 9 or len(empty) != 1 or src not in old or not pose or not stable(pose["times"])
            or pose["name"] != name or unit.get("name") != name or unit.get("tier") != old[src]
            or gone != hidden or gone != {s: v for s, v in old.items() if s != src}):
        return
    dst, = empty
    if dst in before or new != {**gone, dst: old[src]}:
        return
    pre, mid, post = pose["times"][-1], sides[2]["times"][-2:], sides[3]["times"][:2]
    if not (pre < start < end < sides[1]["times"][0] <= sides[1]["times"][-1] < mid[0]
            < mid[1] < pickup <= release < post[0] < post[1] < sides[3]["times"][-1] < limit):
        return
    sights = [v for v in row.get("sightings", []) if v["slot"] in (src, dst) and end < v["t"] < limit]
    if (any(v["slot"] != dst or v["name"] != name or v["tier"] != old[src] for v in sights)
            or not any(v["start"] > release and v["hits"] >= 2 and v["best"] >= .74 for v in sights)):
        return
    return dict(origin=src, dest=dst, name=name, item=item["id"], times=[pre, *mid, *post])


def _matches(plan, reads):
    if (not reads or len(reads) != 4 or [r[0] for r in reads] != plan["times"][1:]
            or any(not -1 <= score <= 1 or not 0 <= diff <= 255 for _, score, diff in reads)):
        return False
    # Compare the old sprite first while the plaque is hidden, then after release.
    return (all(score >= .70 and diff <= 21 for _, score, diff in reads[:2])
            and all(score >= .90 and diff <= 11 for _, score, diff in reads[2:]))


def _pockets(image, scene, slot, tier):
    # Anchor to the entire visible hand. A pointer can obscure the cost badge
    # without touching the thin gear bars next to it.
    x = prep_bench._grid(scene["camera"], scene["offset"])[slot][0]-23
    h = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return [segments(h, slot, (tier, x+d, None, False))["count"] for d in (-1, 0, 1)]


def gain(proof):
    readings = proof.get("pockets", [])
    return (len(readings) == 5 and all(v == [0, 0, 0] for v in readings[:3])
            and all(v == [1, 1, 1] for v in readings[3:]))


def recover(rack, history, row, events, index, view, following, before, path):
    if path["basis"] != "missing_destination":
        return path
    plan = candidate(row, events, index, view, following, before)
    if not plan:
        return path
    item = events[index+1]
    if not history.options(item, item["name"], before, following.get("item_rule")):
        return path
    times = plan["times"]
    frames = sparse(rack.get_cap(), 0, [round(t*1000) for t in times], times[0]-.02, times[-1]+.02)
    reads, pockets = [], []
    reference = offset = None
    for i, (_, stamp, image) in enumerate(frames):
        scene = prep_bench._scene(image, rack, row, stamp)
        if not scene or scene["camera"] != "shop" or i and scene["offset"] != offset:
            return path
        slot = plan["dest"] if i else plan["origin"]
        patch = prep_bench._crop(image, scene, slot)
        pockets.append(_pockets(image, scene, slot, before[plan["origin"]]["tier"]))
        if i:
            reads.append([round(stamp, 3), *prep_release.compare(reference, patch)])
        else:
            reference, offset = patch, scene["offset"]
    if not _matches(plan, reads):
        return path
    return dict(path, applied=True, verb="reorder", basis="bench_before_item", name=plan["name"],
                origin=plan["origin"], dest=plan["dest"],
                item_landing=dict(plan=plan, reads=reads, pockets=pockets))


def validate(row, events, steps, index):
    step = steps[index]
    proof = step.get("item_landing")
    if not proof and step.get("basis") != "bench_before_item":
        return
    following = steps[index+1] if index+1 < len(steps) else {}
    plan = candidate(row, events, index, step["evidence"], following.get("evidence"), step["before"])
    if (not proof or not plan or proof["plan"] != plan or not _matches(plan, proof["reads"])
            or len(proof.get("pockets", [])) != 5
            or any(len(v) != 3 or any(c not in (None, 0, 1, 2) for c in v) for v in proof["pockets"])
            or not following.get("item_source") or not step["applied"] or step["basis"] != "bench_before_item"
            or step.get("verb") != "reorder" or any(step[k] != plan[k] for k in ("origin", "dest", "name"))
            or step["ref"] != step["before"][plan["origin"]]["ref"] or plan["origin"] in step["after"]
            or any(side.get(plan["dest"], {}).get("ref") != step["ref"]
                   for side in (step["after"], following["before"]))):
        raise ValueError("Unverified bench landing behind an item drag")
