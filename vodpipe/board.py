"""Turn registered combat observations into conservative per-cell candidates.

The detector never reads an existing board label, a prior round or shop events.
A result is a snapshot, not a deployment, withdrawal or time of an action.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from itertools import combinations
from pathlib import Path

import numpy as np

from .board_agreement import crosscheck
from .board_arrow import prep_pointer
from .board_details import Details
from .board_frames import (BoardUI, EARLY, EXTRA, FIXED, NEAR_OPEN, after_panel,
                           dense_preparation, opening, preparation, truncated)
from .board_geometry import close_to, pointer, shield_bars
from .board_flags import risks
from .board_prep import PrepMatcher, locked_plate, locked_pose, locked_position
from .board_rewind import LockMatcher, combat_only, outline_support
from .concealment import dim_observation, effect_route, measured, paired, stable_state
from .poses import PoseMatcher, visible_patch


def consensus(votes):
    """No majority override, and no double counting two fits on one frame."""
    if len({name for dt, name in votes}) != 1:
        return None
    for (a, name), (b, _) in combinations(sorted(votes), 2):
        if 100 <= b-a <= 1200:
            return dict(name=name, pair=[a, b])
    return None


def positions(shots):
    """Require two direct, geometrically consistent observations near the opening."""
    early = [s for s in shots if s.view and s.slot in EARLY]
    window = early + [s for s in shots if s.view and s.slot in NEAR_OPEN]
    cells = sorted({c for s in window if s.slot >= 0 for c in s.bars},
                   key=lambda c: tuple(map(int, c.split(",")))[::-1])
    fixed, weak = {}, []
    for c in cells:
        for sample in (early, window):
            points = [s.bars[c] for s in sample if c in s.bars]
            if not points:
                continue
            xy = np.rint(np.median(points, axis=0)).astype(int).tolist()
            times = sorted(s.dt for s in sample if close_to(s.bars.get(c), xy))
            # At least one member of the actual pair must be at or after zero.
            # Two fleeting bars before the anchor cannot make a new cell.
            if any(b >= 0 and 100 <= b-a <= 1200 for a, b in combinations(times, 2)):
                fixed[c] = xy
                break
        else:
            weak.append(dict(cell=c, xy=xy, times=times))
    return fixed, weak


def choose(votes, prep, *, shield=False, late=False):
    """Provenance stays explicit even when preparation supplies the only name."""
    names = {name for _, name in votes}
    battle = consensus(votes)
    candidate = prep.get("candidate")
    if len(names) > 1 or (candidate and names and candidate not in names):
        return None, "identity_conflict"
    if shield:
        return None, "identity_conflict" if names or candidate else "shield"
    if late and not candidate:
        return None, "late_bar"
    if battle:
        return battle["name"], "corroborated" if candidate else "battle"
    if candidate:
        return candidate, "prep_only"
    return None, "single_vote" if names else "weak_pose"


def badges(shots, ui):
    observations, harmony = {}, []
    for s in shots:
        if not s.view:
            continue
        observations[s.dt] = ui.emblems.read(s.image)
        if s.slot in EARLY:
            score, x, y = ui.emblems.locate(s.image, ui.refs["harmony"])
            if score >= .83:
                harmony.append((s.dt, x, y))
    tier = stable_state([(s.dt, observations[s.dt]) for s in shots if s.view and s.slot in EARLY])
    active = any(100 <= b-a <= 1200 and abs(x-u) <= 3 and abs(y-v) <= 3
                 for (a, x, y), (b, u, v) in combinations(harmony, 2))
    return observations, tier, active


def _usable(shots, cell, center):
    return {s.slot: s for s in shots if s.view and close_to(s.bars.get(cell), center)}


def raised(centers):
    threshold = {9: 480, 10: 399, 11: 322, 12: 253}
    return {c: pt[1] < threshold[int(c.split(",")[1])]-9 for c, pt in centers.items()}


def shield_at_lock(ui, prep, cell, high, boss):
    """Require two locked observations including a strong emblem match."""
    at = locked_position(cell, high, boss)[:2]
    row = int(cell.split(",")[1])
    scores = [(t, ui.shield(image, at, row)) for t, image, _ in prep]
    hits = [(t, score) for t, score in scores if score >= .61]
    if any(max(a, b) >= .79 and 100 <= round((v-u)*1000) <= 1200
           for (u, a), (v, b) in combinations(hits, 2)):
        return [dict(t=t, score=score, xy=list(at)) for t, score in hits]
    return []


def recover_shields(ui, shots, prep, centers):
    """Only a repeated shield in preparation may unlock a blurred lower rail."""
    if not prep or any(mode != "folded" for _, _, mode in prep):
        return False
    candidates = {}
    for s in shots:
        if s.view and s.mode == "boss" and s.slot in EARLY+NEAR_OPEN:
            for cell, xy in shield_bars(s.image):
                if cell not in centers and cell not in s.bars:
                    candidates.setdefault(cell, []).append((s, xy))
    updated = False
    for cell, samples in candidates.items():
        for s, xy in samples:
            s.bars[cell] = xy
        proposed, _ = positions(shots)
        if cell in proposed and shield_at_lock(ui, prep, cell, raised(proposed)[cell], True):
            updated = True
        else:
            for s, _ in samples:
                del s.bars[cell]
    return updated


def validate_resume(centers, new, delay, prep):
    """Do not infer missing positions from surviving units in an old fight."""
    if not centers or not all(close_to(new.get(c), p) for c, p in centers.items()):
        return None
    proof = {}
    if delay > 4000:
        if not prep or any(mode != "folded" for _, _, mode in prep):
            return None
        for c, high in raised(new).items():
            if c not in centers:
                times = [t for t, im, _ in prep if locked_plate(im, c, high)]
                if not paired([round(t*1000) for t in times]):
                    return None
                proof[c] = times
    return dict(delay=delay, original=sorted(centers), locked=proof)


def merge_facing(directions, prep):
    battle = consensus(directions)
    labels = {label for _, label in directions}
    if prep["facing"]:
        labels.add(prep["facing"])
    if len(labels) > 1 or prep["reason"] == "direction_conflict":
        return None, "conflict"
    if battle:
        return battle["name"], "both" if prep["facing"] else "battle"
    return (prep["facing"], "prep") if prep["facing"] else (None, "unknown")


def merge_identity(votes, prep, masked, details, shield, late):
    """Independent evidence can veto a name. Suspect objects stay in review."""
    same = [d for d in details if d["stable"]]
    if any(d["kind"] == "review" for d in same):
        return None, "appearance_check"
    labels = {name for name in (prep.get("candidate"), masked.get("candidate")) if name}
    labels.update(d["label"] for d in same)
    if len(labels) > 1:
        return None, "identity_conflict"
    if labels:
        candidate = next(iter(labels))
        if late and not (prep.get("candidate") or masked.get("candidate")):
            return None, "late_bar"
        name, reason = choose(votes, {"candidate": candidate}, shield=shield, late=late)
        if name and not prep.get("candidate") and not masked.get("candidate"):
            return name, "detail"
        return name, reason
    return choose(votes, prep, shield=shield, late=late)


class BoardScanner:
    def __init__(self, folder, bank, *, compensate=True):
        path = Path(folder)
        self.compensate = compensate
        self.ui = BoardUI(path/"emblems.npz", bank)
        self.model = PoseMatcher(path/"poses.npz")
        self.prep = PrepMatcher(path/"poses.npz")
        self.details = Details(path/"details.npz", {n for n, _, _ in self.model.names})
        self.folder = path
        self.lock_matcher = None

    def locked(self, prep, cell, high, boss):
        if not prep or prep[0][2] != "folded":
            return None
        if self.lock_matcher is None:
            self.lock_matcher = LockMatcher(self.folder)
        return self.lock_matcher.inspect(prep, cell, high, boss)

    def locked_additions(self, prep, cells, high):
        """Recover units clearly present at lock but absent from the HP pass.

        No virtual battle coordinates or votes are created. Require three
        other registered identities and a rank strip on the same observations
        as the actual matched pose. The extra position is a lock observation.
        """
        if (len(prep) < 3 or any(mode != "folded" for _, _, mode in prep)
                or sum(c["reason"] == "lock_texture" for c in cells) < 3):
            return []
        occupied = dict(high)
        additions = []
        for row in range(9, 13):
            for col in range(10):
                cell = f"{col},{row}"
                if cell in occupied:
                    continue
                candidates = []
                for raised_tile in (False, True):
                    plates = {t for t, im, _ in prep if locked_plate(im, cell, raised_tile)}
                    if len(plates) < 3:
                        continue
                    fit = self.locked(prep, cell, {**occupied, cell: raised_tile}, True)
                    if not fit["candidate"]:
                        continue
                    votes = [v for v in fit["hits"] if v["passed"]]
                    times = sorted({v["t"] for v in votes} & plates)
                    if (len(times) < 3 or round(1000*(times[-1]-times[0])) < 160
                            or len({v["skin"] for v in votes}) != 1):
                        continue
                    candidates.append((raised_tile, fit, times))
                if len(candidates) != 1:
                    continue
                elevated, lock, proof = candidates[0]
                occupied[cell] = elevated
                arrow = prep_pointer(prep, cell, elevated)
                additions.append(dict(
                    cell=cell, xy=None, high=elevated, kind="operator", name=lock["candidate"],
                    reason="lock_only", review=False, rank_times=proof, facing=arrow["facing"],
                    facing_source="prep" if arrow["facing"] else "unknown", prep_facing=arrow,
                    masked_prep=dict(candidate=None, hits=[]), details=[], facing_pair=[],
                    route="lock_only", effect=dict(times=[]), battle_pair=[], fixed=False,
                    readings=[], evidence=[], prep=dict(candidate=None, reason="no_battle", hits=[]),
                    waiting=None, lock=lock, challenger=None, shield_times=[], prep_shield=[]))
        return additions

    def read_cell(self, shots, cell, xy, observations, tier, prep_frames, high_by_cell, *,
                  offset=0, refine=None):
        high = high_by_cell[cell]
        near = _usable(shots, cell, xy)
        row = int(cell.split(",")[1])
        base = [near[d] for d in EARLY if d in near]
        if not paired([s.dt for s in base]):
            base.extend(near[d] for d in NEAR_OPEN if d in near)
        readings, shield_times, directions = [], [], []
        for s in base:
            foot = s.bars[cell]
            stats = measured(*visible_patch(s.image, foot, cell, s.bars))
            arrow = pointer(s.image, foot, row)
            shield_score = self.ui.shield(s.image, foot, row)
            if shield_score >= .65:
                shield_times.append(s.dt)
            if arrow:
                directions.append((s.dt, arrow))
            readings.append(dict(dt=s.dt, view=True, hp=True, metrics=stats,
                                 arrow=arrow, shield=shield_score))
        if not paired(shield_times):
            for d in EXTRA:
                if d not in near:
                    continue
                s = near[d]
                if self.ui.shield(s.image, s.bars[cell], row) >= .65:
                    shield_times.append(s.dt)
                    if paired(shield_times):
                        break
        shield = paired(shield_times)
        prep_shield = []
        if not shield and prep_frames and prep_frames[0][2] == "folded":
            # A foreground hat may hide the shield emblem during combat.
            # Demand a stable locked silhouette with at least one strong fit.
            prep_shield = shield_at_lock(self.ui, prep_frames, cell, high, base[0].mode == "boss")
            shield = bool(prep_shield)
        route = effect_route(tier, readings)
        boss = base[0].mode == "boss"
        # A locked formation is easier to read than the subsequent spell
        # animation. Never run the battle pose search on a resolved boss cell.
        lock = self.locked(prep_frames, cell, high_by_cell, boss) if boss and not shield else None
        if refine and lock and lock["reason"] == "insufficient_evidence":
            dense = refine()
            if dense:
                lock = self.locked(dense, cell, high_by_cell, boss)
                lock["resampled"] = True
        primary = lock and lock["candidate"]
        votes, evidence = [], []
        initial = False
        if not shield and not primary:
            for d in EARLY+EXTRA:
                if d not in near:
                    continue
                s = near[d]
                foot = s.bars[cell]
                dim = (self.compensate and route["mode"] == "bond_dim" and observations[s.dt].state == "II"
                       and (s.dt in route["times"] if d in EARLY else
                            dim_observation(measured(*visible_patch(s.image, foot, cell, s.bars)))))
                for adjust in ((False, True) if dim else (False,)):
                    fit = self.model.match(s.image, foot, cell, s.bars, dim=adjust, refine=True)
                    evidence.append(dict(dt=s.dt, t=s.t, xy=foot, method="dim" if adjust else "pose", **fit))
                    if fit["passed"]:
                        votes.append((s.dt, fit["top"]))
                if d not in FIXED or d == FIXED[-1]:
                    if consensus(votes):
                        initial = not offset and d in FIXED
                        break
                    # Two early labels may include a single flash. Retain the
                    # following frames until a conflict is itself repeated.
                    if len({n for _, n in votes}) > 1:
                        competing = {n for _, n in votes if paired([t for t, label in votes if label == n])}
                        if len(competing) > 1:
                            break

        prep = dict(candidate=None, reason="no_lock", hits=[])
        masked = dict(candidate=None, hits=[])
        prep_face = dict(facing=None, pair=[], reason="no_lock", votes=[])
        waiting = None
        if prep_frames and not shield and prep_frames[0][2] == "ready_wait":
            # Same camera projection, different evidentiary weight. No arrows,
            # locked-only decisions or votes from an unconfirmed ready screen.
            waiting = self.prep.match([(t, im, "folded") for t, im, _ in prep_frames], cell, high)
        elif prep_frames and not shield:
            prep_face = prep_pointer(prep_frames, cell, high)
            if not primary:
                prep = self.prep.match(prep_frames, cell, high)
                if boss or route["mode"] == "bond_dim" or not consensus(votes):
                    masked = locked_pose(self.model, prep_frames, cell, high_by_cell, boss)
        details = [] if shield or primary else self.details.match(list(near.values()), cell)
        late = min(s.dt for s in base)-offset > 650
        if primary:
            name, reason, challenger = primary, "lock_texture", None
        else:
            name, reason = merge_identity(votes, prep, masked, details, shield, late)
            name, reason, challenger = crosscheck(name, reason, prep, masked, details, evidence,
                                                 waiting=waiting)
            if not shield and not late and reason == "identity_conflict":
                outline = outline_support(details, evidence, prep, masked, waiting)
                if outline:
                    name, reason = outline, "registered_outline"
            if lock and lock["reason"] == "identity_conflict":
                name, reason = None, "identity_conflict"
        if not boss and not shield and not any(d["stable"] for d in details):
            # Ordinary rounds keep their usual fast path. Revisit an uncertain
            # cell only when the final input lock is available, never a wait.
            suspect = risks(dict(name=name, reason=reason, evidence=evidence, prep=prep, masked_prep=masked))
            if not name or suspect:
                lock = self.locked(prep_frames, cell, high_by_cell, boss)
                if lock and lock["candidate"]:
                    alt = lock["candidate"]
                    rivals = [h for h in evidence if h["passed"] and h["top"] != alt]
                    opposing = {q["candidate"] for q in (prep, masked) if q.get("candidate")} - {alt}
                    if not opposing and not any(h["score"] >= .86 for h in rivals):
                        if name and name != alt:
                            challenger = name
                        name, reason = alt, "lock_texture"
        kind = "shield" if reason == "shield" else "operator" if name else "unknown"
        face = consensus(directions) if not shield else None
        facing, source = merge_facing(directions if not shield else [], prep_face)
        pair = consensus(votes)
        return dict(cell=cell, xy=xy, high=high, kind=kind, name=name, reason=reason,
                    review=kind == "unknown", facing=facing, facing_source=source,
                    prep_facing=prep_face, masked_prep=masked, details=details,
                    facing_pair=face["pair"] if face else [], route=route["mode"], effect=route,
                    battle_pair=pair["pair"] if pair else [], fixed=initial, readings=readings,
                    evidence=evidence, prep=prep, waiting=waiting, lock=lock, challenger=challenger,
                    shield_times=shield_times, prep_shield=prep_shield)

    def read(self, cap, job):
        t, shots, origin = opening(cap, self.ui, job)
        centers, weak = positions(shots)
        if origin == "unconfirmed":
            centers = {}
        high = raised(centers)
        boss = any(s.view and s.mode == "boss" for s in shots)
        transition = {}
        prep = preparation(cap, self.ui, job["start"], t, high, boss=boss,
                           transition=transition) if centers else []
        if boss and recover_shields(self.ui, shots, prep, centers):
            centers, weak = positions(shots)
            high = raised(centers)
        interrupted = bool(centers and origin != "late_view" and truncated(shots))
        resumed = None
        if interrupted:
            other = after_panel(cap, self.ui, job, t, shots)
            new, uncertain = positions(other)
            if len(other) >= 3 and len(new) >= len(centers):
                resumed = validate_resume(centers, new, other[0].dt, prep)
                if resumed:
                    # Keep the scout frames for review, never as identity votes.
                    shots = [s for s in shots if s.dt < other[0].dt]
                    for s in shots:
                        s.view = False
                    shots.extend(other)
                    centers, weak, high = new, uncertain, raised(new)
        dense = None

        def refine():
            nonlocal dense
            if dense is None:
                dense = dense_preparation(cap, self.ui, job["start"], prep, high, transition)
            return dense

        observations, tier, harmony = badges(shots, self.ui)
        cells = [self.read_cell(shots, c, xy, observations, tier, prep, high,
                                refine=refine if boss and origin != "late_view" else None,
                                offset=resumed["delay"] if resumed else 0)
                 for c, xy in centers.items()]
        if origin == "covered_own":
            # Do not treat a late cut to surviving units as an opening. With
            # only part of the personal marker, require prior lock at every site.
            for c in cells:
                if c["kind"] == "shield" and not c["prep_shield"] and prep and prep[0][2] == "folded":
                    c["prep_shield"] = shield_at_lock(self.ui, prep, c["cell"], c["high"], True)
            if not cells or any(not ((c["lock"] or {}).get("candidate") or c["prep_shield"])
                                for c in cells):
                origin = "late_view"
        if origin == "late_view":
            # A surviving unit is useful evidence, not proof of the opening roster.
            for c in cells:
                c["late"] = dict(name=c["name"], kind=c["kind"], facing=c["facing"],
                                 reason=c["reason"])
                c.update(name=None, kind="unknown", facing=None, review=True, reason="late_view")
        elif boss:
            for c in cells:
                frames = dense if (c.get("lock") or {}).get("resampled") else prep
                hint = combat_only(c, frames, transition, shots)
                if hint:
                    c["combat_only"] = hint
            if transition.get("color") == "red":
                additions = self.locked_additions(prep, cells, high)
                if additions:
                    cells.extend(additions)
                    cells.sort(key=lambda c: tuple(map(int, c["cell"].split(",")))[::-1])
                    known = {c["cell"] for c in additions}
                    weak = [w for w in weak if w["cell"] not in known]
        if dense:
            prep = dense
        if origin == "unconfirmed" or not any(s.view for s in shots):
            status = "missing_view"
        elif not cells:
            status = "no_stable_bars"
        else:
            status = "partial" if any(c["review"] for c in cells) else "ok"
        frames = [dict(t=s.t, dt=s.dt, mode=s.mode, view=s.view, bars=s.bars,
                       emblem=asdict(observations[s.dt]) if s.view else None) for s in shots]
        result = dict(game=job["game"], round=job["round"], source=job["source"],
                      t=round(t, 3) if t is not None else None, indexed=job.get("battle"),
                      origin=origin, status=status, tier=tier, harmony=harmony,
                      compensate=self.compensate,
                      views=dict(Counter(s.mode for s in shots)), frames=frames,
                      prep_stage=prep[0][2] if prep else None, interrupted=interrupted, resumed=resumed,
                      transition=transition or None,
                      prep_times=[time for time, _, _ in prep], cells=cells, unstable=weak)
        return result, shots, prep
