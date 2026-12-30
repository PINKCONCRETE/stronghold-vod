"""Read a boss formation from the transition into combat, without battle labels.

The only video after the start marker used here is the second observation
of that marker. Never use a battle view, a prior roster or outcome cards.
"""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

import cv2

from .board import shield_at_lock
from .board_arrow import prep_pointer
from .board_frames import BLOCKERS, BoardUI, dense_preparation, gray, sparse, standings
from .board_prep import MIN_TEXTURE, _texture, locked_plate, locked_position, visible_count
from .board_rewind import LockMatcher
from .board_scan import bounded_jobs, identity, write_frame
from .io import field_id, jsonl, load
from .scan import check_jobs, video
from .templates import Library


def find_start(cap, ui, job):
    """Locate the red transition by sampling the HUD, then refine locally."""
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    start, end = float(job["start"]), float(job["end"])
    prep_end = float(job.get("prep_end", max(start, end-12)))
    limit = min(cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps, job.get("until", math.inf))
    if not 0 <= start <= prep_end <= end <= limit+.05 or end <= start:
        raise ValueError("Invalid preparation window")
    first, last = max(start, prep_end-5), min(limit, prep_end+180)
    previous = None
    for _, t, image in sparse(cap, first, range(0, math.ceil((last-first)*1000), 200), first, last):
        score = ui.start_score(image, True)
        if previous is not None and score and .066 <= t-previous <= .26:
            return previous
        previous = t if score >= .85 else None
    return None


def covered_arrow(image, ui):
    """A locked arrow flashing behind the same toast is not a new vote.

    All controls except the partially hidden arrow must still confirm the
    locked personal board. This can only preserve a preceding full lock.
    """
    g = gray(image)
    if (ui.spectator(image) or standings(image)
            or ui.bank.score(g, "rest") < .90 or ui.bank.score(g, "folded") < .92
            or (ui.bank.has("round_label") and ui.bank.score(g, "round_label") < .88)
            or max(ui.bank.score(g, k) for k in ("ready", "unready", "waiting")) >= .75
            or ui.blocked(g, BLOCKERS+("sale", "cancel_facing", "bounty_preview", "battle"))):
        return False
    b, g2, r = cv2.split(image[65:120, 940:1008].astype("int16"))
    info = (g2-r > 45) & (b-r > 36) & (g2 > 100)
    if info.mean() < .07 or (image[55:75, 1106:1155].mean(2) < 85).mean() < .92:
        return False
    blue, green, red = cv2.split(image[29:49, 1106:1155].astype("int16"))
    return ((blue > 200) & (green > 188) & (red > 162)).mean() >= .60


def final_lock(frames, ui, notes=None):
    """Return only the latest uninterrupted, own, locked board near the marker."""
    groups, run, recent = [], [], []
    waiting = []
    blocked = set()
    previous = None
    for _, t, image in frames:
        mode = ui.prep(image, covered=True)
        score = ui.start_score(image, True) if mode == "gone" else 0.
        if previous is not None and score and .066 <= t-previous[0] <= .26:
            edge = round(previous[0], 3)
            cue = dict(t=edge, color="red", confirmed=round(t, 3), scores=[previous[1], score])
            if notes is not None:
                notes.update(marker=previous[2], blockers=sorted(blocked))
                if len(recent) >= 3 and edge-recent[-1][0] <= 2.5:
                    notes["waiting"] = recent
            for group in reversed(groups):
                lock = group[:8]
                if len(lock) >= 2 and .10 <= edge-lock[0][0] <= 2.05:
                    return cue, lock
            return cue, []
        previous = (t, score, image) if score >= .85 else None
        if mode == "skip":
            if ui.spectator(image):
                blocked.add("spectator")
                recent = []
            elif standings(image):
                blocked.add("standings")
        if mode == "ready_wait":
            waiting.append((round(t, 3), image, mode))
            recent = waiting[-8:]
        else:
            waiting = []
        if mode == "folded":
            if not run:
                groups.append(run)
            run.append((round(t, 3), image, "folded"))
        else:
            run = []
            if mode in ("ready_wait", "waiting"):
                groups.clear()
            if mode == "skip" and groups:
                # Do not bridge the obstruction or treat the covered
                # observations as votes. Retain the preceding segment only.
                if (t-groups[-1][-1][0] > .50 or ui.spectator(image)
                        or not covered_arrow(image, ui)):
                    groups.clear()
    return None, []


def grid(ui, model, prep, refine):
    """Identify near rows first, so only verified sprites can mask the row behind."""
    confirmed, cells, uncertain = {}, [], []
    for row in range(9, 13):
        for col in range(10):
            cell = f"{col},{row}"
            shield = shield_at_lock(ui, prep, cell, False, True)
            resampled = False
            if not shield and refine:
                at = locked_position(cell, False, True)[:2]
                # A hat in the row in front can cover part of the emblem.
                # Search between the weak fits without lowering the cutoff.
                if sum(ui.shield(im, at, row) >= .61 for _, im, _ in prep) >= 2:
                    extra = refine({**confirmed, cell: False})
                    if extra:
                        shield = shield_at_lock(ui, extra, cell, False, True)
                        resampled = bool(shield)
            if shield:
                confirmed[cell] = False
                cells.append(dict(cell=cell, high=False, kind="shield", name=None, facing=None,
                                  votes=shield, resampled=resampled))
                continue
            guesses, possible, conflict = [], False, False
            for high in (False, True):
                xy = locked_position(cell, high, True)
                if sum(_texture(im, *xy) >= MIN_TEXTURE for _, im, _ in prep) < 2:
                    continue
                possible |= sum(locked_plate(im, cell, high) for _, im, _ in prep) >= 2
                positions = {**confirmed, cell: high}
                frames = prep
                match = model.inspect(frames, cell, positions, True)
                if match["reason"] == "insufficient_evidence":
                    possible = True
                    extra = refine(positions) if refine else None
                    if extra:
                        frames = extra
                        match = model.inspect(frames, cell, positions, True)
                conflict |= match["reason"] == "identity_conflict"
                if match["candidate"]:
                    votes = [h for h in match["hits"] if h["passed"]]
                    guesses.append(dict(cell=cell, high=high, kind="operator", name=match["candidate"],
                                        facing=prep_pointer(frames, cell, high)["facing"],
                                        votes=votes, resampled=frames is not prep))
            if not conflict and len(guesses) == 1:
                cells.extend(guesses)
                confirmed[cell] = guesses[0]["high"]
            elif possible or conflict or guesses:
                uncertain.append(dict(cell=cell, reason="conflict" if conflict or guesses else "weak"))
    return cells, uncertain


def observe(cap, ui, model, job, target):
    t = find_start(cap, ui, job)
    if t is None:
        return dict(status="no_start", transition=None, cells=[], uncertain=[], images=[])
    # The coarse search has seen the marker twice. Only refine this cut.
    notes = {}
    limit = min(t+.401, job.get("until", math.inf),
                cap.get(cv2.CAP_PROP_FRAME_COUNT)/cap.get(cv2.CAP_PROP_FPS))
    cue, prep = final_lock(sparse(cap, t, range(-3000, 401, 100), job["start"], limit), ui, notes)
    if cue:
        target.mkdir(parents=True, exist_ok=True)
        write_frame(target/"start.jpg", notes["marker"])
        cue.update(image="start.jpg", blockers=notes["blockers"])
    if not prep:
        hints, images = [], []
        if notes.get("waiting"):
            # Same geometry as folded, but the player could still cancel.
            # No votes or facings from these frames may enter cells.
            waiting = [(ts, im, "folded") for ts, im, _ in notes["waiting"]]
            suggestions, _ = grid(ui, model, waiting, None)
            for suggestion in suggestions:
                hints.append({k: suggestion[k] for k in ("cell", "kind", "name", "votes")})
            for i, (ts, im, _) in enumerate(waiting):
                name = f"w{i}.jpg"
                write_frame(target/name, im)
                images.append(dict(t=ts, image=name, mode="ready_wait"))
        return dict(status="no_lock" if cue else "no_start", transition=cue,
                    cells=[], uncertain=[], images=images, waiting_hints=hints)
    dense = {}
    evidence = {t: im for t, im, _ in prep}

    def refine(positions):
        # The last coarse observation may already be fading out. End the
        # search on the visible side of the fade, never cross a covered frame.
        visible = prep[:]
        while visible and visible_count(visible[-1][1], "folded", positions) < .60*len(positions):
            visible.pop()
        if len(visible) < 2:
            return []
        key = tuple(sorted(positions.items()))
        if key not in dense:
            extra = dense_preparation(cap, ui, job["start"], visible, positions, cue)
            dense[key] = [ts for ts, _, _ in extra]
            evidence.update((ts, im) for ts, im, _ in extra)
        return [(ts, evidence[ts], "folded") for ts in dense[key]]

    cells, uncertain = grid(ui, model, prep, refine)
    stamps = {ts for ts, _, _ in prep}
    stamps.update(h["t"] for c in cells for h in c["votes"])
    images = []
    target.mkdir(parents=True, exist_ok=True)
    for i, ts in enumerate(sorted(stamps)):
        name = f"p{i}.jpg"
        write_frame(target/name, evidence[ts])
        images.append(dict(t=ts, image=name, mode="folded"))
    return dict(status="observed" if cells else "unresolved", transition=cue,
                cells=cells, uncertain=uncertain, images=images)


def scan_locks(jobs, out, folder, controls, settings=None):
    """Scan the specified boss windows independently of other scanner outputs."""
    check_jobs(jobs)
    selected = [j for j in jobs if j["round"] in (14, 15)]
    if not selected:
        raise ValueError("Expected at least one boss round")
    bank = Library(controls, settings)
    ui = BoardUI(Path(folder)/"emblems.npz", bank)
    if not ui.start:
        raise ValueError("board-lock requires start.npz")
    model = LockMatcher(folder)
    profile = field_id([identity(folder, bank), load(__file__)])
    out = Path(out)
    rows = []
    path = cap = None
    try:
        for job in bounded_jobs(jobs, selected):
            source = Path(job["video"]).resolve()
            info = source.stat()
            key = field_id([profile, job, info.st_size, info.st_mtime_ns])
            if source != path:
                if cap is not None:
                    cap.release()
                cap = video(source)
                path = source
            row = observe(cap, ui, model, job, out/"lock"/key)
            row.update(schema=1, profile=profile, key=key, game=job["game"],
                       round=job["round"], source=job["source"])
            rows.append(row)
            print("G%02d R%02d" % (row["game"], row["round"]), row["status"],
                  len(row["cells"]), "resolved,", len(row["uncertain"]), "to inspect", flush=True)
    finally:
        if cap is not None:
            cap.release()
    jsonl(out/"board_locks.jsonl", rows)
    return dict(Counter(r["status"] for r in rows))
