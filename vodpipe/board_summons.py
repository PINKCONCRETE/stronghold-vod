"""Optional, evidence-only check for small summons on combat-only boss tiles.

Never revise an opening, identify an owner from a summon, or infer the number
of stacked units. Sampling stops once the tile has enough evidence or the
camera, bar or round boundary makes continuity uncertain.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import math
from pathlib import Path

import cv2
import numpy as np

from .board_end import source_for
from .board_flags import snapshots
from .board_frames import BoardUI, sparse
from .board_geometry import RADII, anchors, close_to, same_view, view_signature
from .board_scan import bounded_jobs, identity, write_frame
from .io import field_id, jsonl, load, records
from .scan import check_jobs, video
from .templates import Library


# Source canvases use the sprite archive foot, before the battle projection.
HEIGHT, WIDTH, X, Y = 140, 160, 80, 119


def _layers(bgr):
    gray = cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (3, 3), .65).astype(np.float32)
    return gray, gray-cv2.GaussianBlur(gray, (0, 0), 2.)


class Summons:
    """Foot-registered small sprites, with identity and required owner per pose."""

    def __init__(self, path):
        with np.load(path, allow_pickle=False) as data:
            names, images = data.get("names"), data.get("bgra")
        if (not isinstance(names, np.ndarray) or names.ndim != 2 or not len(names)
                or names.shape[1] != 3 or names.dtype.kind != "U"
                or any(not v.strip() or len(v) > 100 for v in names.flat)
                or not isinstance(images, np.ndarray) or images.dtype != np.uint8
                or images.shape != (len(names), HEIGHT, WIDTH, 4)):
            raise ValueError("Expected summon, owner, pose and 140 x 160 BGRA images")
        self.owners = {}
        self.bank = {row: [] for row in RADII}
        for i, ((unit, owner, pose), im) in enumerate(zip(names.tolist(), images)):
            if self.owners.setdefault(unit, owner) != owner:
                raise ValueError("Conflicting summon owners")
            x, y, w, h = cv2.boundingRect(im[:, :, 3])
            if (min(w, h) < 8 or x < X-34 or x+w > X+34 or y < Y-62 or y+h > Y+5
                    or cv2.countNonZero(im[:, :, 3]) < 100):
                raise ValueError("Expected a small summon near the registered foot")
            # Neutral matte avoids learning RGB hidden behind transparent pixels.
            alpha = im[:, :, 3:]/255.
            matte = 144+(im[:, :, :3].astype(np.float32)-144)*alpha
            tile = matte[y-3:y+h+3, x-3:x+w+3].astype(np.uint8)
            for row, radius in RADII.items():
                for scale in (.80*radius, .91*radius):
                    resized = cv2.resize(tile, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                    dx, dy = round((x-3-X)*scale), round((y-3-Y)*scale)
                    for mirror in (False, True):
                        gray, local = _layers(resized[:, ::-1].copy() if mirror else resized)
                        if np.ptp(local) < 1:
                            raise ValueError("No texture in summon template")
                        left = -dx-resized.shape[1] if mirror else dx
                        self.bank[row].append((unit, pose, i, mirror, scale, left, dy, gray, local))

    def fit(self, crop, row):
        gray, local = _layers(crop)
        best = {}
        for unit, pose, index, mirror, scale, dx, dy, raw, detail in self.bank[row]:
            # A stack can offset the visible sprite on either side of the bar.
            x0, y0 = 56+dx-19, 93+dy-27
            region = np.s_[y0:y0+43+raw.shape[0], x0:x0+38+raw.shape[1]]
            a = cv2.matchTemplate(gray[region], raw, cv2.TM_CCOEFF_NORMED)
            b = cv2.matchTemplate(local[region], detail, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(.4*a+.6*b)
            if unit not in best or score > best[unit][0]:
                best[unit] = (score, dict(unit=unit, pose=pose, index=index, mirror=mirror,
                    scale=round(scale, 5), offset=[x-19, y-27], score=round(score, 4),
                    gray=round(float(a[y, x]), 4), detail=round(float(b[y, x]), 4)))
        order = sorted(best.values(), key=lambda p: -p[0])
        score, hit = order[0]
        hit["gap"] = round(score-order[1][0], 4) if len(order) > 1 else None
        hit["passed"] = (score >= .47 and hit["gray"] >= .52 and hit["detail"] >= .35
                         and (hit["gap"] is None or hit["gap"] >= .08))
        return hit


def suggest(readings, owners, roster):
    """Require a matching known owner and independent glimpses within the opening."""
    votes = [h for h in readings if h["passed"]]
    if not votes:
        return None, "weak_pose"
    unit = votes[0]["unit"]
    if any(v["unit"] != unit for v in votes):
        return None, "conflict"
    if owners[unit] not in roster:
        return None, "missing_owner"
    unique = {}
    for v in votes:
        unique.setdefault(v["digest"], v)
    times = sorted({q["dt"] for q in unique.values()})
    if (len(times) < 3 or times[0] > 1500 or times[-1]-times[0] < 400
            or max(v["score"] for v in unique.values()) < .55):
        return None, "insufficient_evidence"
    return unit, "summon_template"


def targets(snapshot):
    if (snapshot["round"] not in (14, 15) or snapshot.get("opening_warning")
            or snapshot["t"] is None or snapshot["status"] != "partial"):
        return []
    return [c["cell"] for c in snapshot["cells"] if c.get("combat_only")
            and c["review"] and c["kind"] == "unknown" and not c["name"]]


def _owners(snapshot):
    return {c["name"] for c in snapshot["cells"]
            if not c["review"] and c["kind"] == "operator" and c["reason"] == "lock_texture"}


def observe(cap, job, raw, snapshot, ui, bank, out):
    roster = _owners(snapshot)
    pending = {p: [] for p in targets(snapshot)}
    result = dict(game=raw["game"], round=raw["round"], source=raw["source"],
                  board_key=raw["key"], t=raw["t"], cells=[])
    if not roster.intersection(bank.owners.values()):
        result["cells"] = [dict(cell=p, candidate=None, reason="missing_owner",
                                review=True, readings=[]) for p in pending]
        return result
    folder = out/"summons"/raw["key"]
    folder.mkdir(parents=True, exist_ok=True)
    xy = {c["cell"]: c["xy"] for c in raw["cells"]}
    active, seen, crops = set(pending), {}, {}
    first = raw["t"]
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    upper = min(first+5.01, job.get("until", math.inf), cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps)
    base = None
    # A first inspection at 10 Hz is sufficient for an unobstructed occupant.
    # After 1.5 s only corroborate early sightings, at up to 30 Hz. A token
    # that first appears later must not be attributed to an earlier bar.
    slots = [*range(0, 1501, 100), *(round(1000*i/30) for i in range(46, 151))]
    for _, t, image in sparse(cap, first, slots, job["start"], upper):
        dt = round((t-first)*1000)
        if ui.battle(image, True) != "boss":
            break
        signature = view_signature(image)
        if base is None:
            base = signature
        elif not same_view(signature, base):
            break
        bars = anchors(image)
        for p in sorted(active):
            if (dt-seen.get(p, 0) > 350
                    or (dt > 1500 and not any(h["passed"] for h in pending[p]))):
                active.remove(p)
                continue
            if not close_to(bars.get(p), xy[p]):
                continue
            seen[p] = dt
            x, y = bars[p]
            crop = image[y-93:y+25, x-56:x+56]
            digest = hashlib.sha256(crop.tobytes()).hexdigest()
            if any(v["digest"] == digest for v in pending[p]):
                continue
            hit = bank.fit(crop, int(p.split(",")[1]))
            hit.update(t=round(t, 3), dt=dt, xy=[x, y], digest=digest)
            pending[p].append(hit)
            if hit["passed"]:
                crops[digest] = crop.copy()
                if suggest(pending[p], bank.owners, roster)[0]:
                    active.remove(p)
        if not active:
            break
    for p, readings in pending.items():
        unit, reason = suggest(readings, bank.owners, roster)
        for h in readings:
            if h["passed"]:
                dest = folder/(h["digest"]+".jpg")
                write_frame(dest, crops[h["digest"]])
                h["image"] = dest.relative_to(out).as_posix()
        result["cells"].append(dict(cell=p, candidate=unit, owner=bank.owners.get(unit),
                                    dense=any(h["dt"] > 1500 for h in readings),
                                    reason=reason, review=True, readings=readings))
    return result


def verify_summons(jobs, out, folder, controls, settings, templates, *, compensate=True):
    out = Path(out)
    check_jobs(jobs)
    raw = records(out/"boards.jsonl")
    check_jobs(raw)
    safe = records(out/"board_snapshots.jsonl")
    if safe != list(snapshots(raw)):
        raise ValueError("Opening snapshots do not match this batch")
    library = Library(controls, settings)
    profile = identity(folder, library, compensate)
    model = Summons(templates)
    ui = BoardUI(Path(folder)/"emblems.npz", library)
    fingerprint = field_id([profile, load(__file__), hashlib.sha256(Path(templates).read_bytes()).hexdigest()])
    lookup = {(j["game"], j["round"]): j for j in bounded_jobs(jobs, jobs)}
    selected = []
    for row, snapshot in zip(raw, safe):
        if row["profile"] != profile:
            raise ValueError("Use the same board, settings and controls as the opening scan")
        job = lookup.get((row["game"], row["round"]))
        source = source_for(row, job)
        if targets(snapshot):
            selected.append((row, snapshot, job, source))
    results = []
    for row, snapshot, job, source in selected:
        cap = video(source) if _owners(snapshot).intersection(model.owners.values()) else None
        try:
            entry = observe(cap, job, row, snapshot, ui, model, out)
            results.append(dict(entry, profile=fingerprint))
        finally:
            if cap is not None:
                cap.release()
    jsonl(out/"board_summons.jsonl", results)
    return dict(Counter(c["reason"] for r in results for c in r["cells"]))
