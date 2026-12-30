"""A forward-only operator ledger. Hints never become observations or actions."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
from pathlib import Path

from .board_flags import snapshots
from .io import field_id, jsonl, records, valid_id


def pair(row):
    return row["game"], row["round"]


def index(rows):
    result = {}
    for r in rows:
        key = pair(r)
        if key in result or not all(type(v) is int and v > 0 for v in key):
            raise ValueError("Duplicate or invalid game/round")
        valid_id(r["source"])
        result[key] = r
    return result


def checked_time(t):
    if type(t) not in (int, float) or not math.isfinite(t) or t < 0:
        raise ValueError("Invalid video timestamp")
    return t


def field(shot):
    """Inventory observations. A missing tile is not evidence of a departure."""
    return [dict(name=c["name"], cell=c["cell"], round=shot["round"], t=shot["t"])
            for c in shot["cells"] if c["kind"] == "operator" and c["name"] and not c["review"]]


def receipts(events, lower, end):
    """Only unambiguous receipts enter the soft pool. Preserve duplicate purchases."""
    buys = []
    ids = set()
    for e in events:
        if e["id"] in ids:
            raise ValueError("Duplicate shop event")
        ids.add(e["id"])
        if e["action"] != "buy" or e.get("kind_of_card") != "chess" or not e.get("name"):
            continue
        a, t, z = (checked_time(e[f]) for f in ("before_s", "t_s", "after_s"))
        if not lower < a <= t <= z <= end or e["flags"]:
            continue
        slot = e["slot"]
        if (type(slot) is not int or not 0 <= slot < len(e["shop"]) == len(e["next_shop"])
                or e["shop"][slot] != e["name"] or e["next_shop"][slot] != "#"):
            continue
        buys.append(dict(name=e["name"], t=z, slot=slot, id=e["id"]))
    return sorted(buys, key=lambda b: b["t"])


def distance(a, b):
    x, y = map(int, a.split(","))
    u, v = map(int, b.split(","))
    return abs(x-u) + abs(y-v)


def suggest(cell, full, previous, free):
    """Rank against the open dictionary *before* consulting the prior roster."""
    if (not cell["review"] or cell.get("combat_only") or cell.get("flags")
            or cell["reason"] not in ("single_vote", "identity_conflict", "weak_pose")
            or full.get("prep_shield") or full.get("shield_times")):
        return None
    evidence = full.get("evidence", [])
    rivals = {p["candidate"] for tag in ("lock", "prep", "waiting", "masked_prep")
              if (p := full.get(tag)) and p.get("candidate")}
    choices = []
    for name in {v["top"] for v in evidence if v["passed"]}:
        if not name or free[name] <= 0 or rivals - {name}:
            continue
        # Never pick the one leftover name by elimination. Separate decoded times
        # must agree; a strongly conflicting fit in the full bank blocks the hint.
        top = [v for v in evidence if v["top"] == name and v["score"] >= .70]
        stamps = {v["dt"] for v in top}
        passed = [v for v in top if v["passed"]]
        good = {v["dt"] for v in passed}
        if len(stamps) < 3 or len(good) < 2 or max(good)-min(good) < 160:
            continue
        others = [v for v in evidence if v["passed"] and v["top"] != name]
        if len({v["dt"] for v in others}) >= len(good) or any(v["score"] >= .84 for v in others):
            continue
        best = max(h["score"] for h in passed)
        sites = [v["cell"] for v in previous if v["name"] == name]
        near = min((distance(cell["cell"], p) for p in sites), default=None)
        if near is not None and near <= 1:
            if best < .80 or len(good) < 3 and best < .90:
                continue
        elif best < .87 or len(good) < 3:
            continue
        choices.append(dict(cell=cell["cell"], name=name, prior_cells=sites, distance=near,
                            votes=len(stamps), passed=len(good), best=best,
                            offsets_ms=sorted(good), conflicts=sorted({v["top"] for v in others}),
                            review=True, basis="roster_and_pose"))
    return choices[0] if len(choices) == 1 else None


def resolve(raw, shot, previous, pool):
    if shot["opening_warning"]:
        return []
    free = Counter(pool)
    free.subtract(v["name"] for v in field(shot))
    cells = {c["cell"]: c for c in raw["cells"]}
    possible = [h for c in shot["cells"] if (h := suggest(c, cells[c["cell"]], previous, free))]
    demand = Counter(v["name"] for v in possible)
    # One unplaced copy cannot explain two occlusions. Abstain on both.
    return [v for v in possible if demand[v["name"]] <= free[v["name"]]]


def track(boards, screened, shop=(), prep=()):
    """Independent records in source time, grouped by game, never by video alone.

    The ledger counts last observed copies, not authoritative instance IDs.
    Optional prep facts supply a later simultaneous hand/board census and
    transactions. A field and a hand observed at different times must not add
    up as two copies of the same unit.
    """
    raw, safe, traces = index(boards), index(screened), index(prep)
    if not raw or index(snapshots(boards)) != safe:
        raise ValueError("Snapshot and board outputs are not from the same scan")
    if traces.keys() - raw.keys():
        raise ValueError("Prep trace without a matching board")
    grouped = defaultdict(list)
    for e in shop:
        if pair(e) not in raw or raw[pair(e)]["source"] != e["source"]:
            raise ValueError("Mismatched shop source or round")
        grouped[pair(e)].append(e)
    last = None
    last_hand = []
    for key in sorted(raw):
        g, n = key
        r, shot = raw[key], safe[key]
        t = checked_time(r["t"])
        consecutive = (last is not None and last["source"] == r["source"]
                       and pair(last) == (g, n-1))
        lower = last["t"] if consecutive else -1
        if t <= lower:
            raise ValueError("Non-increasing opening times")
        previous = field(last) if consecutive and not last["opening_warning"] else []
        carry = last_hand if consecutive and not last["opening_warning"] else []
        # An operator may have moved between the final hand glimpse and the
        # opening. Use the larger count until a simultaneous view says more.
        initial = Counter(v["name"] for v in previous) | Counter(v["name"] for v in carry)
        buys = receipts(grouped[key], lower, t)
        trace = traces.get(key)
        pool = initial + Counter(v["name"] for v in buys)
        reserve, updates = [], []
        if trace:
            if trace["source"] != r["source"] or trace["board_key"] != r["key"] or trace["t"] != t:
                raise ValueError("Stale prep trace")
            reserve, updates = trace["reserve"], trace["changes"]
            if (len({q["slot"] for q in reserve}) != len(reserve)
                    or len({q["id"] for q in updates}) != len(updates)):
                raise ValueError("Duplicate hand slot or roster change")
            for v in reserve+updates:
                if not lower < checked_time(v["t"]) <= t:
                    raise ValueError("Out-of-window roster evidence")
            # Updates are corrections supported by distinct prep evidence.
            # A confirmed purchase must not be credited again as a reward.
            used = {b["id"] for b in buys}
            timeline = [(v["t"], 0, v) for v in buys] + [(v["t"], 1, v) for v in updates]
            pool = initial.copy()
            for _, change, v in sorted(timeline, key=lambda a: a[:2]):
                if change and v["id"] in used:
                    continue
                used.add(v["id"])
                name = v["name"]
                # A promoted copy is observable even if part of its acquisition
                # history is missing. A later sale can still remove that copy.
                minimum = int(change and v.get("reason") == "promote")
                pool[name] = max(minimum, pool[name] + (v["delta"] if change else 1))
            # A snapshot can only corroborate a lower bound. Never add a unit
            # twice when an operator just moved from board to reserve or back.
            removed = defaultdict(lambda: -1)
            for v in updates:
                if v["delta"] < 0:
                    removed[v["name"]] = max(removed[v["name"]], v["t"])
            pool |= Counter(v["name"] for v in reserve if v["t"] > removed[v["name"]])
            scenes = defaultdict(dict)
            for sight in trace.get("sightings", []):
                stamp, pos = checked_time(sight["t"]), sight["slot"]
                if not lower < stamp <= t or pos in scenes[stamp]:
                    raise ValueError("Invalid or overlapping roster observation")
                scenes[stamp][pos] = sight["name"]
            for stamp, scene in scenes.items():
                pool |= Counter(name for name in scene.values() if stamp > removed[name])
        hints = resolve(r, shot, previous, pool)
        if trace:
            for h in hints:
                # A direction prompt can be cancelled. It is a replay link,
                # not evidence that the drop succeeded or a facing was chosen.
                drags = [e for e in trace["actions"] if e["action"] in ("move", "drag")
                         and e.get("dest") == h["cell"] and lower < e["t_s"] <= t]
                if not drags or drags[-1].get("name") != h["name"]:
                    continue
                e = drags[-1]
                proof = e["proof"]
                times = sorted(set(proof.get("name_times", [])) & set(proof.get("aim_times", [])))
                if len(times) >= 2 and lower < times[0] <= times[-1] <= e["t_s"]:
                    h["drag"] = dict(t=times[0], frames=len(times), id=e["id"],
                                     changed=e["action"] == "move" and not e["flags"])
        row = dict(schema=1, game=g, round=n, source=r["source"], t=t, board_key=r["key"],
                   previous=previous, previous_reserve=carry, buys=buys, reserve=reserve, changes=updates,
                   observed=field(shot), pool=dict(+pool), hints=hints,
                   warning=shot["opening_warning"])
        yield dict(row, key=field_id(row))
        last = shot
        last_hand = reserve


def build(out, shop=None, prep=None):
    root = Path(out)
    events = records(Path(shop)/"candidates.jsonl") if shop else []
    traces = records(Path(prep)/"prep_trace.jsonl") if prep else []
    rows = list(track(records(root/"boards.jsonl"), records(root/"board_snapshots.jsonl"),
                      events, traces))
    jsonl(root/"board_context.jsonl", rows)
    return dict(rounds=len(rows), hints=sum(len(r["hints"]) for r in rows),
                buys=sum(len(r["buys"]) for r in rows), with_prep=len(traces))
