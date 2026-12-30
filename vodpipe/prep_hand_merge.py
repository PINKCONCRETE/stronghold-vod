"""Read a hand-only promotion beneath the reward panel, before another choice."""
from __future__ import annotations

import json
from pathlib import Path

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_read import positions
from .prep_roster import _match
from .prep_scan import digest


def _hand(frame):
    return {s: p[0] for s, p in frame.get("slots", {}).items() if s.startswith("h") and p[2] >= .74}


def _plan(row, q, samples):
    p = q["proof"]
    sites = set((p.get("before") or {}).get("slots", []))
    if (q["action"] != "promote" or len(sites) != 2 or p["required"] != 3
            or not all(s.startswith("h") for s in sites) or p.get("source") not in ("buy", "reward")
            or "possible_sale" in q["flags"] or p.get("after") and sites & set(p["after"]["slots"])):
        return
    source = next((e for e in row["actions"] if e["id"] == p["cause"]), None)
    t = q["t_s"]
    if (not source or source["action"] != p["source"] or source.get("name") != q["name"]
            or not 0 <= t-source["t_s"] <= 1.5):
        return
    begin = source["t_s"]
    end = min([row["t"], t+1.4]+[window(e)[0] for e in row["actions"]+row["automatic"] if e["t_s"] > t])
    if end-t < .9:
        return
    leading = [f for f in samples if begin-.95 <= f["t"] < begin and f.get("slots")]
    old = leading[-3:]
    clipped = None
    if (p.get("queued_extra") and len(leading) >= 4 and _hand(old[-2]) != _hand(old[-1])):
        # Preserve the last partial frame. Neither of the two copies can
        # disappear early. The covered bystander must be back after release.
        clipped = dict(t=old[-1]["t"], slots=_hand(old[-1]))
        if old[-1]["mode"] != "open" or old[-1].get("drag") or not old[-1].get("shop"):
            return
        old = leading[-4:-1]
    new = [f for f in samples if t+.18 <= f["t"] < end-.04 and f.get("slots")][:4]
    if (len(old) != 3 or len(new) != 4 or any(f["mode"] != "open" or f.get("drag") or not f.get("shop")
                                            for f in old+new)):
        return
    plan = dict(before=[dict(t=f["t"], slots=_hand(f)) for f in old],
                after=[dict(t=f["t"], slots=_hand(f)) for f in new])
    if clipped:
        plan["clipped"] = clipped
    return plan


def target(row, q, plan):
    p, t = q["proof"], q["t_s"]
    sites = set((p.get("before") or {}).get("slots", []))
    if (q["action"] != "promote" or p["required"] != 3 or len(sites) != 2
            or not all(s.startswith("h") for s in sites)):
        return
    cause = next((v for v in row["actions"] if v["id"] == p["cause"]), None)
    if (not cause or cause["action"] not in ("buy", "reward") or cause["action"] != p["source"]
            or cause.get("name") != q["name"] or not 0 <= t-cause["t_s"] <= 1.5):
        return
    before, after = plan["before"], plan["after"]
    if len(before) != 3 or len(after) != 4:
        return
    for side in (before, after):
        if (any(f["slots"] != side[0]["slots"] for f in side) or any(
                not .095 <= b["t"]-a["t"] <= .26 for a, b in zip(side, side[1:]))):
            return
    events = [v for v in row["actions"]+row["automatic"] if v["id"] not in (q["id"], cause["id"])]
    stop = min([row["t"], t+1.4]+[window(v)[0] for v in events if v["t_s"] > t])
    if (before[0]["t"] < max(row["start"]-.05, cause["t_s"]-.95)
            or not 0 < cause["t_s"]-before[-1]["t"] <= .42
            or not t+.18 <= after[0]["t"] < after[-1]["t"] < stop-.04
            or after[-1]["t"]-after[0]["t"] < .48
            or any(before[0]["t"] <= v["t_s"] <= t for v in events)):
        return
    old, new = before[0]["slots"], after[0]["slots"]
    if partial := plan.get("clipped"):
        lost = old.keys()-partial["slots"].keys()
        if (not p.get("queued_extra") or not .095 <= partial["t"]-before[-1]["t"] <= .26
                or partial["t"] >= cause["t_s"] or len(lost) != 1 or lost & sites
                or not partial["slots"].items() <= old.items() or not lost <= new.keys()):
            return
    if p.get("hand_tier") and any(old.get(s) != p["hand_tier"] for s in sites):
        return
    anchors = {k: v for k, v in old.items() if k not in sites}
    if "edge" in plan:
        edge = plan["edge"]
        # A reward icon can cover the leftmost plaque while the sprite
        # underneath remains visible. Require the same sprite on all frames.
        if (p["source"] != "reward" or "h0" not in anchors or "h0" in new
                or [v["t"] for v in edge] != [f["t"] for f in before+after]
                or len({v["top"] for v in edge}) != 1 or not edge[0]["top"] or edge[0]["top"] == q["name"]
                or any(not v["passed"] or not .8 <= v["score"] <= 1 or v["gap"] < .18 for v in edge)):
            return
        new = dict(new, h0=anchors["h0"])
    if not sites <= old.keys() or len(anchors) < 3 or not anchors.items() <= new.items():
        return
    left = new.keys()-anchors.keys()
    if len(left) != 1:
        return
    slot, = left
    if not all(old[k] == new[slot] for k in sites):
        return
    return slot, new[slot], stop


def resolve(row, q, plan, votes):
    result = target(row, q, plan)
    if not result:
        return
    slot, tier, end = result
    times = [v["t"] for v in votes]
    if (not times or times != sorted(set(times)) or not q["t_s"]+.44 <= times[0] <= times[-1] < end
            or any(v["passed"] and v["top"] != q["name"] for v in votes)):
        return
    hits = [v for v in votes if v["passed"] and v["top"] == q["name"] and v["gap"] >= .10 and v["score"] >= .60]
    if (len(hits) < 3 or hits[-1]["t"]-hits[0]["t"] < .16 or max(v["score"] for v in hits) < .72
            or hits[-1]["t"] < plan["after"][-1]["t"] or any(b["t"]-a["t"] > .32 for a,b in zip(hits,hits[1:]))):
        return
    return dict(slot=slot, tier=tier, times=[v["t"] for v in hits], sites=sorted(q["proof"]["before"]["slots"]),
                hand_match=plan, votes=votes)


def _edge(root, tag, row, q, samples, plan, get_cap, get_model):
    sites = q["proof"]["before"]["slots"]
    if (q["proof"]["source"] != "reward" or "h0" in sites
            or any("h0" not in f["slots"] for f in plan["before"])
            or any("h0" in f["slots"] for f in plan["after"])):
        return plan
    times = [f["t"] for f in plan["before"]+plan["after"]]
    plaques = [f["slots"]["h0"] for f in samples if f["t"] in times[:3]]
    if len(plaques) != 3 or max(v[1] for v in plaques)-min(v[1] for v in plaques) > 3:
        return plan
    key = field_id([tag, row["key"], q["id"], plan, plaques, digest(__file__)])
    file = Path(root)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        votes = data["votes"]
        if data["key"] != field_id([key, votes]):
            raise ValueError("Stale covered hand evidence")
    else:
        # _match uses only the old x coordinate to locate this crop. The
        # covered rank remains absent from all of the actual observations.
        votes = [_match(get_model(), image, round(stamp, 3), "h0", {"h0": plaques[-1]}, {})
                 for _, stamp, image in sparse(get_cap(), 0, [round(t*1000) for t in times],
                                                times[0]-.04, times[-1]+.04)]
        save(file, json.dumps(dict(key=field_id([key, votes]), votes=votes), allow_nan=False))
    return dict(plan, edge=votes)


def collect(root, tag, row, samples, get_cap, ranks, get_model):
    result = {}
    for q in row["automatic"]:
        plan = _plan(row, q, samples)
        if plan:
            plan = _edge(root, tag, row, q, samples, plan, get_cap, get_model)
        if not plan or not (chosen := target(row, q, plan)):
            continue
        slot, tier, stop = chosen
        key = field_id([tag, row["key"], q["id"], plan, stop, digest(__file__)])
        file = Path(root)/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            votes = data["votes"]
            if data["key"] != field_id([key, votes]):
                raise ValueError("Stale hand promotion votes")
        else:
            t = q["t_s"]
            votes = []
            times = [round((t+dt)*1000) for dt in (.50, .57, .67, .74, .82, .93, 1.05, 1.16, 1.26) if t+dt < stop-.04]
            for _, stamp, image in sparse(get_cap(), 0, times, t+.45, stop-.01):
                plaques = positions(image, ranks, row["round"] >= 14)
                if slot in plaques and plaques[slot][0] == tier and plaques[slot][2] >= .74:
                    votes.append(_match(get_model(), image, round(stamp, 3), slot, plaques, {}))
            save(file, json.dumps(dict(key=field_id([key, votes]), votes=votes), allow_nan=False))
        if proof := resolve(row, q, plan, votes):
            result[q["id"]] = proof
    return result
