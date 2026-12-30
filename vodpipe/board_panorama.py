"""Review unresolved boss cells in a continuous overview before the own camera.

A matching formation identifies an area of the overview, never a name. Keep
both pose channels and all disagreements separate from the opening results.
"""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

import cv2
import numpy as np

from .board import consensus
from .board_end import source_for
from .board_flags import snapshots
from .board_frames import sparse
from .board_geometry import ROWS, close_to
from .board_rewind import LockMatcher, decision, dictionary
from .board_scan import bounded_jobs, write_frame
from .concealment import paired
from .io import jsonl, records
from .poses import HEIGHT, WIDTH, X, Y, PoseMatcher, _SCALES, _bank
from .scan import check_jobs, video


# Pitch and blue strip center on the registered 1280 x 720 overview.
_GRID = {9: (73.5, 477), 10: (70.6, 413), 11: (68.45, 353), 12: (66.55, 297)}
_SIDES = ("left", "right")


def project(side, point):
    col, row = point
    pitch, y = _GRID[row]
    return round(675.5 + pitch*(col-10.5 if side == "left" else col+.5)), y


def _center(side, point):
    x, y = project(side, point)
    row = point[1]
    own_pitch = (36+2*(12-row))*20/9
    return x, y-ROWS[row][2], _SCALES[row]*_GRID[row][0]/own_pitch


def _overview(folder):
    with np.load(Path(folder)/"overview.npz", allow_pickle=False) as data:
        ref = data.get("overview")
        if (not isinstance(ref, np.ndarray) or ref.shape != (32, 42)
                or ref.dtype != np.uint8 or not np.ptp(ref)):
            raise ValueError("Expected a nonconstant 32 x 42 grayscale overview template")
        return ref


def _visible(image, ref):
    patch = cv2.cvtColor(image[622:654, 620:662], cv2.COLOR_BGR2GRAY)
    return cv2.matchTemplate(patch, ref, cv2.TM_CCOEFF_NORMED)[0, 0] >= .95


def bars(image):
    """Measure both halves independently. Never count the HUD or broad effects."""
    hsv = cv2.cvtColor(image[270:510], cv2.COLOR_BGR2HSV)
    cyan = cv2.inRange(hsv, (80, 40, 100), (116, 255, 255)) > 0
    found = {side: set() for side in _SIDES}
    for side in _SIDES:
        for row in _GRID:
            for col in range(10):
                x, y = project(side, (col, row))
                if not 190 <= x <= 1110:
                    continue
                y -= 270
                line = cyan[y-8:y+9, x-24:x+24].mean(axis=1) > .70
                if 2 <= line.sum() <= 7 and np.any(line[4:12] & line[5:13]):
                    found[side].add((col, row))
    return found


def _match(points, found):
    """Require an exact, unique footprint. Reflection about x=675.5 maps c to 10-c."""
    direct = [s for s in _SIDES if found[s] == points]
    if not direct:
        return None
    side = direct[0]
    mirror = {(10-x, y) for x, y in points}
    reversed_columns = {(9-x, y) for x, y in points}
    for s in _SIDES:
        if ((s != side and len(points & found[s]) > len(points)-3)
                or len(mirror & found[s]) > len(points)-3
                or len(reversed_columns & found[s]) >= len(points)-1):
            return "ambiguous"
    return side


def locate(points, frames):
    """Require repeated alignment in one uninterrupted overview, before rewinding."""
    if len(points) < 6 or min(len(set(axis)) for axis in zip(*points)) < 2:
        return None, "insufficient_geometry"
    if not frames:
        return None, "no_overview"
    sides, run, proof = set(), [], []
    last = None
    for ms, found in frames:
        if last is not None and not 100 <= ms-last <= 280:
            return None, "overview_cut"
        last = ms
        side = _match(points, found)
        if not side:
            run = []
            continue
        sides.add(side)
        if side == "ambiguous" or len(sides) != 1:
            return None, "ambiguous_layout"
        run.append(ms)
        if len(run) == 3 and not proof:
            proof = run[:]
    if not proof:
        return None, "unconfirmed_layout"
    return dict(side=sides.pop(), times_ms=proof, count=len(points)), None


def _eligible(row):
    if (row["round"] not in (14, 15) or row.get("origin") not in ("indexed", "recovered")
            or row.get("interrupted") or row.get("status") != "partial"
            or not any(c["review"] for c in row["cells"])):
        return False
    return row.get("prep_stage") != "folded" or len(set(row.get("prep_times", []))) < 2


def _own(row):
    """Verify the personal footprint without consulting the opening names."""
    centers = {}
    for cell in row["cells"]:
        key = cell["cell"]
        point = tuple(map(int, key.split(",")))
        if (len(point) != 2 or point[1] not in _GRID or point[0] not in range(10)
                or cell.get("high") or point in centers):
            return None
        times = [s["dt"] for s in row["frames"] if s["view"] and s["mode"] == "boss"
                 and 0 <= s["dt"] <= 1000 and close_to(s["bars"].get(key), cell["xy"])]
        if not paired(times):
            return None
        centers[point] = cell
    return centers


def _window(cap, job, row):
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    start = job["start"]
    limit = min(job.get("until", math.inf), cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps)
    t, cue = row.get("t"), row.get("transition")
    if t is None or not 0 <= start <= t < limit:
        raise ValueError("Own camera outside the recording or round")
    if (not cue or cue.get("color") != "red" or not start <= cue["t"] < cue["confirmed"] < t
            or not .066 <= cue["confirmed"]-cue["t"] <= .26):
        return None
    return max(cue["confirmed"], t-12), t


def _slots(frames, side, pending):
    """Densify the first visible instant of each pending bar, keeping the coarse tail."""
    first, last = frames[0][0], frames[-1][0]
    slots = {ms for ms, _ in frames}
    for point in pending:
        entry = next((ms for ms, found in frames if point in found[side]), None)
        if entry is not None:
            slots.update(entry+round(i*1000/30) for i in range(-6, 19))
    return sorted(ms for ms in slots if first <= ms <= last)


class _Battle(PoseMatcher):
    """Use the very same base and motion dictionary as the texture channel."""

    def __init__(self, folder):
        self.names, images, _ = dictionary(folder)
        self._bank = _bank(images)
        self.canvas = np.zeros((720, 1280, 3), np.uint8)

    def fit(self, image, side, point, visible):
        # Restore native row pitch in a patch with a halo for visible_patch.
        # Only the patch is resampled. No pixels from another time are used.
        x, y, scale = _center(side, point)
        factor = _SCALES[point[1]]/scale
        transform = np.float32([[factor, 0, 120-factor*x], [0, factor, 140-factor*y]])
        self.canvas[100:268, 200:440] = cv2.warpAffine(image, transform, (240, 168))
        # visible_patch needs a row and distinct keys. Use patch-local columns
        # so even a zero-based edge column has a valid native pose key.
        offset = 1-min(p[0] for p in visible)
        anchors = {}
        for p in visible:
            cx, cy, _ = _center(side, p)
            anchors[f"{p[0]+offset},{p[1]}"] = (round(320+(cx-x)*factor), round(240+(cy-y)*factor))
        key = f"{point[0]+offset},{point[1]}"
        return self.match(self.canvas, (320, 240), key, anchors, refine=True)


def _channel(hits, texture):
    """Do not join two isolated glimpses across a missing bar or camera cut."""
    names = {h["top"] for h in hits if h["passed"]}
    if len(names) != 1:
        return dict(candidate=None, reason="identity_conflict" if names else "weak_pose")
    groups = []
    for hit in hits:
        if not groups or hit["t"]-groups[-1][-1]["t"] > .400001:
            groups.append([])
        groups[-1].append(hit)
    for group in groups:
        if texture:
            name, _ = decision(group)
            if name:
                return dict(candidate=name, reason="texture")
        else:
            vote = consensus([(round(h["t"]*1000), h["top"]) for h in group if h["passed"]])
            if vote:
                return dict(candidate=vote["name"], reason="pose", pair_ms=vote["pair"])
    return dict(candidate=None, reason="insufficient_evidence")


def diagnose(cell, readings):
    """An opening vote may veto a suggestion, never provide or complete one."""
    channels = {}
    own = {h["top"] for h in cell["evidence"] if h["passed"]}
    votes = set()
    for key in ("pose", "texture"):
        hits = [dict(r[key], t=r["t"]) for r in readings]
        channels[key] = _channel(hits, key == "texture")
        votes.update(h["top"] for h in hits if h["passed"])
    candidates = [key for key in channels if channels[key]["candidate"]]
    suggestion = None
    if len(votes) > 1:
        reason = "template_conflict"
    elif len(own | votes) > 1 or cell["reason"] == "identity_conflict":
        reason = "opening_conflict"
    elif candidates:
        suggestion = channels[candidates[0]]["candidate"]
        reason = "both" if len(candidates) == 2 else candidates[0]
    else:
        reason = "insufficient_evidence" if votes else "weak_pose"
    return dict(cell=cell["cell"], candidate=suggestion, reason=reason, review=True,
                own_votes=sorted(own), readings=readings, **channels)


def observe(cap, job, row, ref, models, out):
    item = dict(game=row["game"], round=row["round"], board_key=row["key"],
                source=row["source"], t=row["t"], cells=[])
    own = _own(row)
    if not own:
        return dict(item, status="unconfirmed_own")
    window = _window(cap, job, row)
    if not window:
        return dict(item, status="missing_transition")
    lower, t = window
    frames = [(round((ts-t)*1000), bars(im))
              for _, ts, im in sparse(cap, t, range(-12000, 0, 200), lower, t)
              if _visible(im, ref)]
    proof, reason = locate(set(own), frames)
    if reason or frames[-1][0] < -1000:
        return dict(item, status=reason or "distant_overview")
    side = proof["side"]
    pending = {p: [] for p, c in own.items() if c["review"]}
    centers = {c["cell"]: _center(side, p) for p, c in own.items()}
    texture, pose = models
    path = out/"panorama"/row["key"]
    path.mkdir(parents=True, exist_ok=True)
    slots = _slots(frames, side, pending)
    for _, ts, im in sparse(cap, t, slots, lower, t):
        if not _visible(im, ref):
            return dict(item, status="overview_cut")
        observed = bars(im)
        if _match(set(own), observed) not in (None, side):
            return dict(item, status="ambiguous_layout")
        dt = round((ts-t)*1000)
        if dt == proof["times_ms"][0]:
            write_frame(path/"overview.jpg", im[175:515, 175:1145])
            proof["image"] = (path/"overview.jpg").relative_to(out).as_posix()
        for point, readings in pending.items():
            if point not in observed[side]:
                continue
            cell = own[point]["cell"]
            time = round(ts, 3)
            fit = texture._inspect([(time, im, "overview")], cell, centers)["hits"][0]
            battle = pose.fit(im, side, point, observed[side])
            x, y, _ = centers[cell]
            file = path/f"{point[0]}-{point[1]}-{dt}.jpg"
            write_frame(file, im[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH])
            readings.append(dict(t=time, dt=dt, pose=battle, texture=fit,
                                 image=file.relative_to(out).as_posix()))
    cells = [diagnose(own[p], readings) for p, readings in pending.items()]
    return dict(item, geometry=proof, cells=cells,
                status="suggestions" if any(c["candidate"] for c in cells) else "unresolved")


def verify_panorama(jobs, out, folder):
    """Validate the entire batch before opening a recording or writing evidence."""
    out = Path(out)
    rows = records(out/"boards.jsonl")
    check_jobs(jobs)
    check_jobs(rows)
    safe = out/"board_snapshots.jsonl"
    if (len({(row["profile"], row["schema"]) for row in rows}) != 1
            or (safe.exists() and records(safe) != list(snapshots(rows)))):
        raise ValueError("Boards do not belong to the same scan batch")
    lookup = {(j["game"], j["round"]): j for j in bounded_jobs(jobs, jobs)}
    selected = []
    for row in rows:
        job = lookup.get((row["game"], row["round"]))
        source = source_for(row, job)
        if _eligible(row):
            selected.append((row, job, source))
    result = []
    if selected:
        ref = _overview(folder)
        models = LockMatcher(folder), _Battle(folder)
        for row, job, source in selected:
            cap = video(source)
            try:
                result.append(observe(cap, job, row, ref, models, out))
            finally:
                cap.release()
    jsonl(out/"board_panorama.jsonl", result)
    return dict(Counter(r["status"] for r in result))
