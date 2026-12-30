"""Sparse visual checks. Match unrestricted sprite poses, never the expected name."""
from __future__ import annotations

from collections import defaultdict

from .board_frames import sparse
from .board_prep import locate
from .rules import stable


def gain_windows(rows):
    """Use income as a search signal only. It can have several other causes."""
    spans = stable(rows, lambda q: q.get("gold"))
    for (old, left), (new, right) in zip(spans, spans[1:]):
        a, z = left[-1]["t"], right[0]["t"]
        if new > old and z-a <= 2:
            yield a, z, old, new


def sessions(rows, key):
    """Keep short interruptions of a dialog separate from a second payment."""
    session = []
    for r in rows:
        if not r.get(key):
            continue
        if session and r["t"]-session[-1]["t"] > .26:
            yield session
            session = []
        session.append(r)
    if session:
        yield session


def sample_plan(rows, dense=False):
    """A representative per stable hand run, and full censuses around transactions."""
    seen = [r for r in rows if "slots" in r]
    plan = defaultdict(set)
    if not seen:
        return plan
    hand = defaultdict(list)
    for i, row in enumerate(seen):
        for slot, data in row["slots"].items():
            if slot.startswith("h") and data[2] >= .72:
                hand[slot].append((i, data[0]))
    for slot, values in hand.items():
        group = []
        for i, rank in values+[(None, None)]:
            if group and (i is None or i-group[-1] > 2 or rank != prior or
                          seen[i]["t"]-seen[group[-1]]["t"] > 1.65):
                if len(group) >= 2:
                    for j in group[:4]:
                        plan[seen[j]["t"]].add(slot)
                group = []
            group.append(i)
            prior = rank

    def census(t, after, only_hand=False, limit=1.65):
        candidates = [r for r in seen if 0 <= (r["t"]-t)*(1 if after else -1) <= limit]
        if not after:
            candidates.reverse()
        if not candidates:
            return
        for r in candidates[:4]:
            if abs(r["t"]-candidates[0]["t"]) <= .71:
                plan[r["t"]].update(k for k in r["slots"] if not only_hand or k.startswith("h"))

    census(seen[0]["t"], True, True)
    census(seen[-1]["t"], False, True)
    for a, z, _, _ in gain_windows(rows):
        census(a, False, True)
        census(z+.2, True, True)
    for group in sessions(rows, "reward"):
        if dense or group[0]["t"] - seen[0]["t"] >= .2:
            census(group[0]["t"]-.12, False, limit=5.5)
        census(group[0]["t"]+.78, True)
        # Gold promotion flashes and concealing effects often outlive the
        # initial reward banner. Take a second separate reading after the flash.
        census(group[0]["t"]+2.35, True)
    if dense:
        for g in sessions(rows, "drag"):
            if any(q.get("direction") for q in g):
                census(g[-1]["t"]+.10, True)
    return plan


def _centers(slots):
    wall = {}
    for slot, data in slots.items():
        if not slot.startswith("h"):
            high = len(data) > 3 and data[3]
            _, y, scale = locate("shop", slot, high)
            wall[slot] = (data[1]+round(32*scale), y, scale)
    return wall


def _match(model, image, t, slot, slots, wall):
    if slot.startswith("h"):
        x = slots[slot][1]+23
        key = "0,9"
        centers = {key: (x, 487, .94)}
    else:
        key, centers = slot, wall
    hit = model._inspect([(t, image, "shop")], key, centers)["hits"][0]
    return {k: hit[k] for k in ("t", "top", "score", "gap", "passed")}


def _votes(hits):
    """Require at least two separate, high-margin observations of the same name."""
    good = [v for v in hits if v["passed"]]
    if len({v["t"] for v in good}) < 2 or good[-1]["t"]-good[0]["t"] < .13:
        return None
    if len({v["top"] for v in good}) != 1:
        return None
    if (max(v["score"] for v in good) < .70 or
            sum(v["gap"] >= .12 for v in good) < 2):
        return None
    return dict(name=good[0]["top"], start=good[0]["t"], t=good[-1]["t"],
                hits=len(good), best=max(v["score"] for v in good))


def roster(cap, model, rows, start, end, *, offset=0., dense=False):
    """Only simultaneous observations prove duplicates. Do not extrapolate over gaps."""
    plan = sample_plan(rows, dense)
    source = {q["t"]: q for q in rows}
    readings = defaultdict(list)
    if not plan:
        return []
    targets = {round((t-start)*1000): t for t in plan}
    for dt, t, image in sparse(cap, start-offset, sorted(targets), max(0., start-offset-.02), end-offset):
        stamp = targets[dt]
        if abs(t+offset-stamp) > .002:
            raise ValueError("Prep sample and source frame disagree")
        slots = source[stamp]["slots"]
        wall = _centers(slots)
        for slot in sorted(plan[stamp]):
            hit = _match(model, image, stamp, slot, slots, wall)
            data = slots[slot]
            readings[slot].append(dict(hit, rank=data[0], high=len(data) > 3 and data[3]))
    accepted = []
    for slot, samples in readings.items():
        for i, q in enumerate(samples):
            if not q["passed"]:
                continue
            group = [v for v in samples[max(i-3, 0):i+1] if q["t"]-v["t"] <= .76
                     and v["rank"] == q["rank"] and v["high"] == q["high"]]
            vote = _votes(group)
            if vote:
                accepted.append(dict(vote, slot=slot, tier=q["rank"], high=q["high"]))
    return sorted(accepted, key=lambda v: (v["t"], v["slot"]))


def last_hand(rows, sightings):
    visible = [r for r in rows if "slots" in r]
    if not visible:
        return []
    last = visible[-1]
    found = {}
    for v in sightings:
        k = v["slot"]
        if not k.startswith("h") or not 0 <= last["t"]-v["t"] <= .65:
            continue
        if all(k in q["slots"] and q["slots"][k][0] == v["tier"] for q in visible if q["t"] >= v["t"]):
            found[k] = v
    return list(found.values())
