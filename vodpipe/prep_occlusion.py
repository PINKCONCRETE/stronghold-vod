"""Recheck a single missing plaque when the queue and a move disagree by one cell."""
from __future__ import annotations

import json
from pathlib import Path

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_paths import resolve, stable
from .prep_roster import _centers, _match
from .prep_scan import digest


def plan(q, view, slots, path):
    if (path["basis"] != "concurrent" or q["action"] != "move" or not path.get("name")
            or path["applied"] or set(path["flags"])-{"name_from_queue"}
            or view.get("letter") or view.get("title") or view["compass"]["conflict"]):
        return
    pre, post = view["before"], view["after"]
    a, b = pre["slots"], post["slots"]
    src, dest = path["origin"], path["dest"]
    old, other = slots.get(src, {}), slots.get(dest, {})
    press = view.get("press") or {}
    if (not all(stable(side["times"]) and len(side["times"]) >= 3 and not side.get("camera")
                for side in (pre, post))
            or not src or not dest or src == dest or src != q.get("origin") or dest != q.get("dest")
            or press.get("slot") != src or len(press.get("times", [])) < 3 or not stable(press["times"])
            or any(v["times"] != sorted(set(v["times"])) for v in (pre, post, press))
            or not window(q)[0]-.50 <= press["times"][0] < press["times"][-1] < window(q)[0]
            or not old.get("ref") or old["name"] != path["name"] or not old.get("tier")
            or a.get(src) != old["tier"] or b.get(dest) != old["tier"] or src in b
            or q.get("name") not in (None, old["name"]) or view["compass"]["dest"] not in (None, dest)
            or not dest.startswith("h") and q["proof"].get("aim_frames", 0) < 2):
        return
    diff = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    if dest not in a and dest not in slots and len(diff) == 3:
        slot, = diff-{src, dest}
        prior = slots.get(slot, {})
        if (slot not in a and prior.get("ref") and prior.get("tier") == b.get(slot)
                and prior.get("name") and prior["name"] != old["name"]):
            return dict(mode="covered", slot=slot, tier=b[slot], name=prior["name"], ref=prior["ref"])
    if (diff == {src, dest} and dest in a and src.startswith("h") and "," in dest
            and other.get("name") and other.get("ref") and other["ref"] != old["ref"]
            and other["name"] != old["name"] and a[dest] == other.get("tier")
            and q.get("name") == old["name"] and q["proof"].get("name_frames", 0) >= 3
            and view["compass"].get("agreed") and pre["names"].get(src, {}).get("name") == old["name"]
            and pre["names"].get(dest, {}).get("name") == other["name"]):
        return dict(mode="returned", slot=src, tier=a[dest], name=other["name"], ref=other["ref"])


def observe(reader, row, view, spec):
    k = spec["slot"]
    sides = ["before", "after"] if spec["mode"] == "covered" else ["after"]
    stamps = [t for side in sides for t in view[side]["times"]]
    frames = {}
    for _, ts, image in sparse(reader.get_cap(), 0, [round(t*1000) for t in stamps],
                               stamps[0]-.035, stamps[-1]+.035):
        f = read_frame(image, reader.ui, reader.ranks, row["round"] >= 14, ())
        if f["mode"] == "shop" and f["slots"]:
            frames[round(ts, 3)] = (image, f["slots"])
    anchors = [p[k] for im, p in frames.values() if k in p]
    if not anchors or sorted(frames) != stamps:
        return []
    # Only the crop centre is carried across the occlusion. The original
    # per-frame rank stays absent when its badge was covered.
    observations = []
    for t, (im, places) in frames.items():
        seen = places.get(k)
        positions = {**places, k: seen or anchors[-1]}
        vote = _match(reader.get_model(), im, t, k, positions, _centers(positions))
        observations.append(dict(vote, plaque=seen))
    return observations


def confirm(q, view, slots, path, votes, lower, upper):
    spec = plan(q, view, slots, path)
    if not spec or not votes:
        return
    pre, post = view["before"], view["after"]
    start, t = window(q)
    swap = spec["mode"] == "returned"
    slot, tier, name = spec["slot"], spec["tier"], spec["name"]
    expected = ([] if swap else pre["times"])+post["times"]
    if ([v["t"] for v in votes] != expected or not lower < pre["times"][0] < pre["times"][-1] < start
            or not t < post["times"][0] < post["times"][-1] < upper
            or post["times"][-1]-t > .8 or start-pre["times"][0] > .65):
        return
    anchors = [v["plaque"] for v in votes if v.get("plaque")]
    if (len(anchors) < 2 or any(p[0] != tier or p[2] < .72 for p in anchors)
            or max(p[1] for p in anchors)-min(p[1] for p in anchors) > 3
            or any(p[3:] != anchors[0][3:] for p in anchors)):
        return
    for side in ([post] if swap else [pre, post]):
        sample = [v for v in votes if v["t"] in side["times"]]
        hits = [v for v in sample if v["passed"] and v["top"] == name and v["gap"] >= .12 and v["score"] >= .60]
        if (not stable([v["t"] for v in hits]) or max(v["score"] for v in hits) < .70
                or any(v["passed"] and v["top"] != name for v in sample)
                or side["names"].get(slot, {}).get("name") not in (None, name)):
            return
        if side is post and sum(bool(v.get("plaque")) for v in sample) < 2:
            return
    side = "after" if swap else "before"
    restored = dict(view)
    restored[side] = dict(view[side], slots={**view[side]["slots"], slot: tier})
    result = resolve(q, restored, slots)
    if (not result["applied"] or result["basis"] != ("reciprocal" if swap else "transfer")
            or (result["origin"], result["dest"], result["name"]) != (path["origin"], path["dest"], path["name"])
            or swap and result.get("other") != name):
        return
    return dict(result, basis="covered_plaque", flags=result["flags"]+["plaque_recheck"],
                plaque_check=dict(plan=spec, votes=votes))


def inspect(reader, row, q, view, slots, path, lower, upper):
    spec = plan(q, view, slots, path)
    if not spec:
        return path
    key = field_id([reader.signature, digest(__file__), row["key"], q["id"], spec,
                    view["before"]["times"], view["after"]["times"]])
    file = Path(reader.cache)/("plaque-"+key+".json")
    if file.is_file():
        data = json.loads(load(file))
        votes = data["votes"]
        if data.get("check") != field_id([key, votes]):
            raise ValueError("Stale plaque observations")
    else:
        votes = observe(reader, row, view, spec)
        save(file, json.dumps(dict(votes=votes, check=field_id([key, votes])), allow_nan=False))
    return confirm(q, view, slots, path, votes, lower, upper) or path


def validate(q, step, lower, upper):
    check, view = step.get("plaque_check"), step["evidence"]
    if not check or not view:
        raise ValueError("Missing occluded plaque evidence")
    before, after = step["before"], step["after"]
    path = resolve(q, view, before)
    result = confirm(q, view, before, path, check["votes"], lower, upper)
    if not result or any(step.get(k) != result[k] for k in
                         ("applied", "basis", "origin", "dest", "verb", "name", "other", "facing", "plaque_check")):
        raise ValueError("Inconsistent occluded plaque evidence")
    spec = check["plan"]
    if (before[step["origin"]]["ref"] != step["ref"] or after[step["dest"]]["ref"] != step["ref"]
            or after.get(spec["slot"], {}).get("ref") != spec["ref"] or "plaque_recheck" not in step["flags"]):
        raise ValueError("Roster conflicts with occluded plaque")
    good = [v["t"] for v in check["votes"] if v["passed"] and v["top"] == spec["name"]]
    return [[spec["name"]+" · 遮挡复核", good[0]], [spec["name"]+" · 再次确认", good[-1]]]
