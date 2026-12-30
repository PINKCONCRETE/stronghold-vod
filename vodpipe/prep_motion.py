"""Optional template rechecks on both sides of difficult drags."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from .board_context import checked_time, index, pair
from .board_end import source_for
from .board_frames import sparse
from .board_rewind import LockMatcher
from .board_scan import bounded_jobs
from .io import field_id, load, records, save
from .prep_read import positions, read_cues
from .prep_roster import _centers, _match
from .prep_scan import digest
from .scan import video


def candidates(row):
    return [q for q in row["actions"] if q["action"] in ("move", "drag")
            and q.get("dest") and q["flags"] and "aim_conflict" not in q["flags"]]


def inspect(cap, model, row, cues):
    """Inspect the complete dictionary. No hints, final placements or teacher labels."""
    plan = defaultdict(set)
    for q in candidates(row):
        for side, times in q["proof"]["slot_times"].items():
            for t in times:
                if not row["start"]-.04 <= checked_time(t) < row["t"]:
                    raise ValueError("Position check outside preparation")
                if q["action"] == "drag":
                    # Same-tier exchanges leave both plaques unchanged. Read
                    # all possible origins and the other side of the exchange.
                    plan[t].add("*")
                else:
                    plan[t].add(q["origin"] if side == "before" else q["dest"])
    if not plan:
        return []
    begin = row["start"]
    targets = {round((t-begin)*1000): t for t in plan}
    frames = []
    for dt, t, image in sparse(cap, begin, sorted(targets), max(0., begin-.04), row["t"]):
        stamp = targets[dt]
        if abs(stamp-t) > .002:
            raise ValueError("Motion sample and preparation frame disagree")
        slots = positions(image, cues["ranks"], row["round"] >= 14)
        wall = _centers(slots)
        hits = {}
        for k in sorted(slots):
            plaque = slots[k]
            if plaque[2] < .72 or k not in plan[stamp] and "*" not in plan[stamp]:
                continue
            hit = _match(model, image, stamp, k, slots, wall)
            if hit["passed"]:
                hits[k] = dict(hit, tier=plaque[0], high=plaque[3])
        frames.append(dict(t=stamp, hits=hits))
    if len(frames) != len(plan):
        raise ValueError("Missing preparation frame")
    return frames


def collect(jobs, root, folder, cues, *, game=None):
    root, folder = Path(root), Path(folder)
    output = root if game is None else root/"prep"/f"game-{game}"
    rows = records(output/"prep_trace.jsonl")
    index(rows)
    boards = index(records(root/"boards.jsonl"))
    tasks = index(list(bounded_jobs(jobs, jobs)))
    paths = [Path(__file__).with_name(f+".py") for f in (
        "prep_motion", "prep_read", "prep_roster", "board_rewind", "board_prep", "board_geometry",
        "board_frames", "poses", "scan", "vision")]
    paths.extend([folder/"poses.npz", folder/"emblems.npz", cues])
    if (folder/"boss_poses.npz").is_file():
        paths.append(folder/"boss_poses.npz")
    profile = field_id([digest(p) for p in paths])
    cues = read_cues(cues)
    cap = current = model = None
    try:
        for row in rows:
            k = pair(row)
            raw = boards[k]
            if (row["key"] != field_id({s: v for s, v in row.items() if s != "key"})
                    or row["board_key"] != raw["key"] or row["source"] != raw["source"]
                    or game is not None and game != row["game"]):
                raise ValueError("Stale trace for movement verification")
            src = source_for(raw, tasks[k])
            # A change in an unrelated reward or button should not re-decode a game.
            plan = [(q["action"], q["origin"], q["dest"], q["proof"]["slot_times"]) for q in candidates(row)]
            code = field_id([profile, k, raw["key"], row["start"], row["t"], plan])
            target = root/"motion_cache"/(code+".json")
            if target.is_file():
                cached = json.loads(load(target))
                if cached["key"] != code or field_id(cached["frames"]) != cached["digest"]:
                    raise ValueError("Inconsistent motion evidence cache")
                frames = cached["frames"]
            else:
                if current != src:
                    if cap is not None:
                        cap.release()
                    current, cap = src, video(src)
                if model is None:
                    model = LockMatcher(folder)
                frames = inspect(cap, model, row, cues)
                save(target, json.dumps(dict(key=code, digest=field_id(frames), frames=frames),
                                        ensure_ascii=False, separators=(",", ":"), allow_nan=False))
            print(f"G{k[0]:02} R{k[1]:02} {len(frames)} motion checks", flush=True)
            yield row, frames
    finally:
        if cap is not None:
            cap.release()
