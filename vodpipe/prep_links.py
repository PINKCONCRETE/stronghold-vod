"""Separate retrospective motion evidence. Never feed the opening back into the trace."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from .board_context import index, pair
from .board_flags import snapshots
from .io import field_id, jsonl, records
from .prep_motion import candidates, collect


def votes(frames, times):
    """Keep a dissenting match visible instead of taking a majority over a swap."""
    groups = defaultdict(list)
    for t in times:
        for slot, hit in frames[t].items():
            if hit["t"] != t:
                raise ValueError("Mismatched motion timestamp")
            if hit["passed"] and hit["score"] >= .64 and hit["gap"] >= .10:
                groups[slot].append(hit)
    stable = {}
    for slot, hits in groups.items():
        if len({(h["top"], h["tier"], h["high"]) for h in hits}) != 1:
            continue
        stable[slot] = dict(name=hits[0]["top"], tier=hits[0]["tier"],
                            best=max(h["score"] for h in hits), times=[h["t"] for h in hits])
    return stable


def _strong(q):
    return bool(q and len(q["times"]) >= 2 and q["times"][-1]-q["times"][0] >= .12 and q["best"] >= .70)


def _name(v):
    return v.get("name") if v else None


def _unique(votes, name):
    slots = [k for k, v in votes.items() if v["name"] == name]
    return slots[0] if len(slots) == 1 else None


def _matching(a, b):
    return a and b and (a["name"], a["tier"]) == (b["name"], b["tier"]) and max(a["best"], b["best"]) >= .70


def _result(q, kind, before, after, origin, name, other=None, opening=None):
    slots = {origin, q["dest"]}
    return dict(id=q["id"], kind=kind, name=name, origin=origin, dest=q["dest"], other=other,
                before={k: v for k, v in before.items() if k in slots},
                after={k: v for k, v in after.items() if k in slots}, opening=opening)


def explain(q, before, after, final=None, later=()):
    """Compare unrestricted matches, keeping late opening checks as a separate grade."""
    src, dest, name = q.get("origin"), q["dest"], q.get("name")
    initial, result = before.get(dest), after.get(dest)
    if q["action"] == "move":
        start = before.get(src)
        names = {v for v in [name, _name(start), _name(result)] if v}
        if len(names) > 1 or start and result and start["tier"] != result["tier"]:
            return _result(q, "conflict", before, after, src, name)
        if _matching(start, result):
            return _result(q, "matched", before, after, src, start["name"])
        if _strong(start) or _strong(result):
            return _result(q, "origin" if _strong(start) else "destination", before, after,
                           src, next(iter(names)))
        return None

    if not q["proof"]["aim_frames"] or not name:
        return None
    src = _unique(before, name)
    if q.get("origin") and src != q["origin"]:
        # There can be another copy in the hand. A match on an unrelated
        # slot must never override a plaque change or a known starting slot.
        return None
    point = before.get(src)
    counterpart = _name(initial)
    if src == dest or counterpart == name:
        # A direction prompt can also be a cancelled drag or a turn in place.
        return None
    if src and name == _name(after.get(src)) and name != _name(result):
        if _matching(point, after[src]) and counterpart and counterpart == _name(result):
            return _result(q, "unchanged", before, after, src, name, counterpart)
        return None
    if result and name != _name(result):
        return None
    if src and result and _matching(point, result) and _unique(after, name) == dest:
        if counterpart and _matching(initial, after.get(src)):
            return _result(q, "swap", before, after, src, name, counterpart)
        if q["proof"]["name_frames"] >= 2 or _strong(point) or _strong(result):
            return _result(q, "path", before, after, src, name, counterpart)
    if not final or not final.get(dest) or final[dest]["name"] != name:
        return None
    # Only an endpoint comparison, not proof of what happened during a gap.
    for e in later:
        if e["action"] not in ("drag", "move", "sell", "sale_window"):
            continue
        if (not e.get("name") or e["name"] in (name, counterpart)
                or any(e.get(k) in (src, dest) for k in ("origin", "dest") if e.get(k))):
            return None
    last = final[dest]
    if (src and counterpart and _strong(point) and _strong(initial)
            and _name(final.get(src)) == counterpart and _name(after.get(src)) in (None, counterpart)):
        return _result(q, "end_swap", before, after, src, name, counterpart, last)
    if q["proof"]["name_frames"] >= 2 or q["proof"]["aim_frames"] >= 2:
        return _result(q, "end_match", before, after, src, name, None, last)
    return None


def links(row, samples, shot):
    if (pair(shot) != pair(row) or shot["source"] != row["source"]
            or shot["key"] != row["board_key"] or shot["t"] != row["t"]):
        raise ValueError("Mismatched opening for motion evidence")
    frames = {q["t"]: q["hits"] for q in samples}
    if len(samples) != len(frames):
        raise ValueError("Repeated motion frame")
    final = {} if shot["opening_warning"] else {
        c["cell"]: dict(name=c["name"], t=shot["t"], facing=c.get("facing"))
        for c in shot["cells"] if c["kind"] == "operator" and c["name"]
        and not c["review"] and not c.get("combat_only") and not c.get("flags")}
    for q in candidates(row):
        times = q["proof"]["slot_times"]
        before = votes(frames, times["before"])
        after = votes(frames, times["after"])
        later = [v for v in row["actions"] if v["t_s"] > q["t_s"]]
        result = explain(q, before, after, final, later)
        if result:
            yield result


def scan(jobs, root, board, cues, *, game=None):
    if not cues:
        raise ValueError("Supply --cues for surrounding placement checks")
    root = Path(root)
    output = root if game is None else root/"prep"/f"game-{game}"
    shots = index(snapshots(records(root/"boards.jsonl")))
    results, stats = [], Counter()
    for row, frames in collect(jobs, root, board, cues, game=game):
        checks = list(links(row, frames, shots[pair(row)]))
        stats.update(q["kind"] for q in checks)
        data = dict(schema=1, source=row["source"], game=row["game"], round=row["round"],
                    trace_key=row["key"], links=checks)
        results.append(dict(data, key=field_id(data)))
    jsonl(output/"prep_moves.jsonl", results)
    return dict(stats)
