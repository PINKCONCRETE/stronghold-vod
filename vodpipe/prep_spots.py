"""Prepare paired slot observations, with optional unrestricted appearance checks."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path

from .board_context import checked_time
from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import actions, window
from .prep_roster import _centers, _match
from .prep_scan import digest


def split(row, frames):
    sides = defaultdict(list)
    events = {q["id"]: window(q) for q in actions(row)}
    last = -1
    for frame in frames:
        t = checked_time(frame["t"])
        if not max(last, row["start"]-.05) < t < row["t"]:
            raise ValueError("Repeated or out-of-window roster frame")
        last = t
        for key, side in frame["uses"]:
            if key not in events or side not in ("before", "after"):
                raise ValueError("Unknown preparation window")
            a, z = events[key]
            if not (0 < (a-t if side == "before" else t-z) <= .65):
                raise ValueError("Slot observation on the wrong side of a drag")
            sides[key, side].append(frame)
    return sides


def adjacent(frames, side):
    """Start at the drag. Discard even a strong match beyond a camera cut."""
    result = []
    for f in frames[::-1] if side == "before" else frames:
        mode = f["mode"]
        if mode == "gap" or (result and mode != "shop"):
            break
        if mode == "shop":
            result.append(f)
    return result[::-1] if side == "before" else result


def ranks(frames):
    """Majority of distinct samples, never resolve a tie by slot or rank order."""
    if not frames:
        return {}
    counts = Counter((key, p[0]) for f in frames for key, p in f["slots"].items())
    return {key: tier for (key, tier), n in sorted(counts.items()) if 2*n > len(frames)}


def endpoints(q, before, after):
    """Possible origins, independent of the player's roster or the opening."""
    a, b = ranks(before), ranks(after)
    src, dest = q.get("origin"), q.get("dest")
    if q["action"] in ("buy", "reward"):
        if q.get("kind_of_card") != "chess":
            return set()
        return {s for s in b if s.startswith("h") and s not in a}
    if q["action"] in ("sell", "sale_window"):
        return {src} if src else {s for s in a if s.startswith("h") and s not in b}
    if q["action"] not in ("drag", "move"):
        return set()
    if q["action"] == "move":
        if not q["flags"] and dest not in a:
            return set()
        return {src, dest}
    changed = {s for s in a.keys() | b.keys() if a.get(s) != b.get(s)}
    if a and b and len(changed) == 2:
        return changed | ({dest} if dest else set())
    if dest:
        tier = b.get(dest, a.get(dest))
        return {dest} | {k for k, rank in a.items() if rank == tier}
    # Hand reorders have no facing prompt. Board swaps without an aim
    # require additional geometric evidence.
    return {k for k in a.keys() | b.keys() if k.startswith("h") or k in changed}


def targets(row, frames):
    groups, result = split(row, frames), defaultdict(set)
    for q in actions(row):
        a, b = (adjacent(groups[q["id"], side], side) for side in ("before", "after"))
        if not a and not b:
            continue
        for slot in sorted(endpoints(q, a, b)):
            for span in (a, b):
                valid = [f for f in span if slot in f["slots"]]
                if not valid:
                    continue
                # Wait for the landing to finish where possible, and never
                # use the next operation to name a person in this one.
                last = valid[-1]
                result[last["t"]].add(slot)
                others = [f for f in valid if f["t"] <= last["t"]-.095]
                if others:
                    result[others[-1]["t"]].add(slot)
    return result


def inspect(cap, model, row, frames, plan):
    start = row["start"]
    observed = {f["t"]: f["slots"] for f in frames if f["mode"] == "shop"}
    times = {round((t-start)*1000): t for t in plan}
    votes = []
    for dt, t, image in sparse(cap, start, sorted(times), max(0., start-.04), row["t"]):
        stamp = times[dt]
        if abs(stamp-t) > .002:
            raise ValueError("Slot patch and camera time disagree")
        slots = observed[stamp]
        wall = _centers(slots)
        for key in sorted(plan[stamp]):
            vote = _match(model, image, stamp, key, slots, wall)
            votes.append(dict(vote, slot=key, tier=slots[key][0], high=slots[key][3]))
    if len(votes) != sum(map(len, plan.values())):
        raise ValueError("Incomplete position recheck")
    return votes


def profile(board):
    paths = [Path(__file__).with_name(f+".py") for f in (
        "prep_spots", "prep_roster", "board_rewind", "board_prep", "board_frames",
        "board_geometry", "poses", "vision", "scan")]
    paths.append(Path(board)/"poses.npz")
    extra = Path(board)/"boss_poses.npz"
    if extra.exists():
        paths.append(extra)
    return field_id([digest(p) for p in paths])


def cached(cache, signature, row, frames, get_cap, get_model):
    plan = targets(row, frames)
    if not plan:
        return []
    sites = [[f["t"], sorted(plan[f["t"]]), f["slots"]] for f in frames if f["t"] in plan]
    key = field_id([signature, row["board_key"], row["start"], row["t"], sites])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or data["digest"] != field_id(data["votes"]):
            raise ValueError("Invalid position recheck cache")
        return data["votes"]
    votes = inspect(get_cap(), get_model(), row, frames, plan)
    save(file, json.dumps(dict(key=key, digest=field_id(votes), votes=votes),
                          allow_nan=False, ensure_ascii=False, separators=(",", ":")))
    return votes
