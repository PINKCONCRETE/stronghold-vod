"""Extract one uncontaminated view of the current player's opening formation."""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import cv2
import numpy as np

from .board_geometry import anchors, register, same_view, view_signature
from .board_prep import visible_count
from .concealment import Emblems
from .scan import sample
from .vision import canonical


# Logical slots are only an ordering. Decisions and evidence use decoded frame times.
FIXED = (200, 600, 1200)
EARLY = FIXED + (0, 1300, 1467, 1633)
EXTRA = (-300, -600, -800, -933, 367, 833, 1000, 1800, 2000, 2333, 2667, 3067, 3467, 4000)
# When the roster is still fading in, or a drawer cuts off one of the fixed
# slots, allow the nearby frames to corroborate an opening position. Later
# combat frames are deliberately excluded from this set.
NEAR_OPEN = tuple(d for d in EXTRA if -1000 <= d <= 1000)
BLOCKERS = ("range", "synergy", "synergy_arrow", "health", "bounty_title", "enemy_preview")


def gray(image):
    return cv2.cvtColor(canonical(image, "canvas_16x9"), cv2.COLOR_BGR2GRAY)


def _score(patch, template):
    return float(cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED).max())


def standings(image):
    """The four-team table spans the board even when its side icon is covered."""
    strip = cv2.cvtColor(image[169:454, 90:1192], cv2.COLOR_BGR2GRAY)
    dark = (strip < 29).mean(axis=1)
    separators = (173, 242, 311, 379, 449)
    return sum(dark[i:i+9].max() >= .90 for i in (y-169-4 for y in separators)) >= 4


class BoardUI:
    """Local templates, never a roster of likely identities."""
    SHAPES = dict(lit=(22, 28), grey=(22, 28), harmony=(22, 28), boss=(30, 31),
                  own=(22, 36), back=(46, 50), shield=(26, 29))

    def __init__(self, path: Path, bank):
        self.bank = bank
        if not bank or not all(bank.has(k) for k in ("battle", "rest", "folded", "level")):
            raise ValueError("Board scan needs active battle, rest, folded and level controls")
        self.refs = {}
        with np.load(path, allow_pickle=False) as data:
            for key, shape in self.SHAPES.items():
                if key not in data:
                    raise ValueError(f"Missing board template: {key}")
                a = data[key]
                if a.shape != (*shape, 3) or a.dtype != np.uint8 or not np.ptp(a):
                    raise ValueError(f"Invalid board template: {key}, expected {shape} BGR")
                self.refs[key] = a
        self.start = {}
        cues = path.with_name("start.npz")
        if cues.exists():
            with np.load(cues, allow_pickle=False) as data:
                for color in ("red", "yellow", "rest"):
                    a = data.get(color)
                    if (not isinstance(a, np.ndarray) or a.shape != (37, 70, 3)
                            or a.dtype != np.uint8 or not np.ptp(a)):
                        raise ValueError("Expected 37 x 70 BGR start indicators")
                    self.start[color] = a
        self.emblems = Emblems(self.refs["lit"], self.refs["grey"])
        self.shields = {}
        ref = cv2.cvtColor(self.refs["shield"], cv2.COLOR_BGR2GRAY)
        for row, size in {9: 1.13, 10: 1.086, 11: 1.025, 12: .986}.items():
            self.shields[row] = []
            for gain in (.94, 1., 1.06):
                scale = size*gain/1.13
                for flip in (False, True):
                    tpl = cv2.resize(ref[:, ::-1] if flip else ref, None, fx=scale, fy=scale,
                                     interpolation=cv2.INTER_AREA)
                    self.shields[row].append((tpl, round((16 if flip else 13)*scale), round(49*scale)))

    def shield(self, image, xy, row):
        x, y = xy
        scores = []
        for template, dx, dy in self.shields[row]:
            h, w = template.shape
            l, t = x-dx-7, y-dy-8
            local = image[t:t+h+16, l:l+w+14]
            scores.append(_score(cv2.cvtColor(local, cv2.COLOR_BGR2GRAY), template))
        return round(max(scores), 4)

    def start_score(self, image, boss):
        """The top-centre transition is visible even on an empty wide view."""
        if not self.start:
            return 0.
        region = image[1:48, 598:682]
        fit = _score(region, self.start["red" if boss else "yellow"])
        if fit < .70 or _score(region, self.start["rest"]) >= .55:
            return 0.
        return round(fit, 4)

    def spectator(self, image):
        blue, green, red = cv2.split(image[621:650, 515:765].astype(np.int16))
        watching = ((blue > 110) & (green > 100) & (blue-red > 65)
                    & (green-red > 50) & (abs(blue-green) < 35))
        return watching.mean() > .40 or _score(image[162:454, 70:151], self.refs["back"]) >= .70

    def blocked(self, g, keys=BLOCKERS):
        # A moving synergy drawer may lose its arrow while still covering the
        # board. Test both halves of its dark, wide panel in canonical space.
        if ((g[240:327, 459:1257] < 67).mean() > .68 and
                (g[364:441, 459:1257] < 67).mean() > .63):
            return True
        return any(self.bank.has(k) and self.bank.hit(g, k) for k in keys)

    def battle(self, image, boss_only=False, *, covered=False):
        """Require a positive own-view marker at a boss. 'Panorama' is never a board."""
        boss = _score(image[:51, 479:694], self.refs["boss"]) >= .78
        if boss_only and not boss:
            return "no_battle"
        if boss:
            own = _score(image[603:667, 593:687], self.refs["own"])
            if own < .80:
                # The cursor can sit on the second glyph. Never accept a
                # panorama on the strength of a low whole-label score alone.
                if not (covered and boss_only and own >= .70
                        and _score(image[620:650, 617:645], self.refs["own"][:, :18]) >= .94):
                    return "other_view"
        g = gray(image)
        mode = "boss" if boss else "battle"
        if not boss:
            score = self.bank.score(g, "battle")
            threshold = self.bank.threshold["battle"]
            if score < threshold:
                if (score < max(.82, threshold-.07) or self.bank.score(g, "round_label") < .90
                        or self.bank.score(g, "rest") >= .55):
                    return "no_battle"
                # Brief oscillation of the skull icon. This frame cannot vote.
                mode = "weak_battle"
        if self.spectator(image):
            return "spectator"
        if self.blocked(g) or (boss and standings(image)):
            return "overlay"
        return mode

    def prep(self, image, *, covered=False):
        """Only a locked, own-board view can contribute a name across phases."""
        g = gray(image)
        bank = self.bank
        if bank.score(g, "rest") < .90:
            return "gone"
        if (bank.has("round_label") and bank.score(g, "round_label") < .88
                or self.spectator(image) or bank.score(g, "folded") < .92
                or (covered and standings(image))):
            return "skip"
        ready, unready, waiting = (bank.score(g, k) for k in ("ready", "unready", "waiting"))
        if min(unready, waiting) >= .90 and ready < .75:
            if self.blocked(g, BLOCKERS+("sale", "cancel_facing", "bounty_preview", "battle")):
                return "skip"
            return "ready_wait"
        if max(ready, unready, waiting) >= .75:
            return "waiting"
        blue, green, red = cv2.split(image[29:75, 1106:1155].astype(np.int16))
        arrow = (blue > 185) & (green > 127) & (green-red > 17) & (blue-red > 45)
        light = (blue > 200) & (green > 188) & (red > 162)
        if arrow.mean() < .38 or light.mean() < .45:
            # On the boss preparation screen a short information toast can
            # obscure precisely the lower half of the locked blue arrow.
            if not covered or arrow[:20].mean() < .38 or light[:20].mean() < .60:
                return "skip"
            b, g2, r = cv2.split(image[65:120, 940:1008].astype(np.int16))
            info = (g2-r > 45) & (b-r > 36) & (g2 > 100)
            panel = image[55:75, 1106:1155].mean(2) < 85
            if info.mean() < .07 or panel.mean() < .92:
                return "skip"
        if self.blocked(g, BLOCKERS+("sale", "cancel_facing", "bounty_preview", "battle")):
            return "skip"
        return "folded"


@dataclass
class Snapshot:
    slot: int
    t: float
    dt: int
    image: np.ndarray
    mode: str
    bars: dict
    view: bool = False


def sparse(cap, t, slots, lower, upper):
    """Decode once in order, collapsing duplicate requests at modest video FPS."""
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    plan = {}
    for dt in slots:
        n = round((t+dt/1000)*fps)
        if lower <= n/fps < upper:
            plan.setdefault(n, dt)
    if not plan:
        return
    cap.set(cv2.CAP_PROP_POS_FRAMES, min(plan))
    for n in range(min(plan), max(plan)+1):
        if not cap.grab():
            raise ValueError(f"Video ended before frame {n}")
        if n not in plan:
            continue
        ok, image = cap.retrieve()
        if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-n-1) > .1:
            raise ValueError(f"Decode failed at frame {n}")
        yield plan[n], n/fps, register(image)


def guard(shots):
    """Expand from one valid anchor in each direction. Cuts latch on both sides."""
    usable = [i for i, s in enumerate(shots) if s.mode in ("battle", "boss") and s.bars]
    if not usable:
        return None
    i = min(usable, key=lambda j: abs(shots[j].slot-200))
    seed = shots[i]
    seed.view = True
    ref = view_signature(seed.image)
    for step in (-1, 1):
        last = seed
        gap = False
        for j in range(i+step, len(shots) if step > 0 else -1, step):
            shot = shots[j]
            if not same_view(view_signature(shot.image), ref):
                break
            if seed.mode == "battle" and shot.mode == "weak_battle":
                gap = True
                continue
            if shot.mode != seed.mode or (gap and abs(shot.dt-last.dt) > 600):
                break
            shot.view = True
            last, gap = shot, False
    return seed


def find_battle(cap, ui, start, end, boss_only, *, covered=False):
    """Bounded recovery for old manifests or a blocked / missing capture."""
    previous = None
    if end <= start:
        return None
    for ts, raw in sample(cap, start, end, 2.):
        image = register(raw)
        mode = ui.battle(image, boss_only, covered=covered)
        if mode not in ("battle", "boss"):
            previous = None
            continue
        bars = anchors(image)
        if not bars:
            previous = None
            continue
        sig = view_signature(image)
        if previous:
            pt, pmode, psig, cells = previous
            if pmode == mode and cells.intersection(bars) and same_view(sig, psig):
                return pt
        previous = ts, mode, sig, set(bars)
    return None


def opening(cap, ui, job):
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    start, end = float(job["start"]), float(job["end"])
    prep = float(job.get("prep_end", max(start, end-12)))
    limit = min(float(job.get("until", math.inf)), cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps)
    indexed = job.get("battle")
    if not 0 <= start <= prep <= end <= limit+.05 or end <= start:
        raise ValueError("Invalid board window")
    if indexed is not None and not start <= indexed < limit:
        raise ValueError("Invalid battle timestamp")
    boss_only = job["round"] in (14, 15)

    def capture(t, *, covered=False):
        shots = []
        for slot, time, image in sparse(cap, t, EARLY+EXTRA, start, limit):
            mode = ui.battle(image, boss_only, covered=covered)
            bars = anchors(image) if mode in ("battle", "boss") else {}
            shots.append(Snapshot(slot, round(time, 3), round(1000*(time-t)), image, mode, bars))
        seed = guard(shots)
        return shots, seed

    original = []
    if indexed is not None:
        original, seed = capture(indexed)
        if seed and sum(s.view and bool(s.bars) and s.slot in EARLY+NEAR_OPEN and s.slot >= 0
                        for s in original) >= 2:
            return indexed, original, "indexed"
        low, high = max(start, indexed-4), min(limit, indexed+20)
    else:
        low, high = prep, min(limit, prep+180)
    found = find_battle(cap, ui, low, high, boss_only)
    if found is not None:
        shots, _ = capture(found)
        late = indexed is not None and found-indexed > 4
        return found, shots, "late_view" if late else "recovered"
    if boss_only:
        # Rescue a consistently obscured label only after the strict search
        # failed. The caller also checks every position against input lock.
        found = find_battle(cap, ui, low, high, True, covered=True)
        if found is not None:
            shots, _ = capture(found, covered=True)
            late = indexed is not None and found-indexed > 4
            return found, shots, "late_view" if late else "covered_own"
    if not original:
        # Keep a diagnostic snapshot of even a failed search. It cannot vote.
        for slot, t, image in sparse(cap, min(high-.2, low+12), (0,), start, limit):
            original.append(Snapshot(slot, round(t, 3), 0, image, "missing_view", {}))
    return indexed, original, "unconfirmed"


def preparation(cap, ui, start, t, high, *, boss=False, transition=None):
    """Prefer an input lock. Keep ready-only observations explicitly separate."""
    first = max(start, t-(26 if boss else 20))
    if first >= t:
        return []
    groups, run, waiting = [], [], []
    continuous = False
    last_rest = None
    previous = boundary = None
    # Boss cameras may spend most of this interval on an empty panorama.
    # Retain the beginning of the lock, before the actors disappear in waves.
    hz = min(10., cap.get(cv2.CAP_PROP_FPS)) if boss else 5.
    for ts, raw in sample(cap, first, t, hz):
        image = register(raw)
        mode = ui.prep(image, covered=True) if boss else ui.prep(image)
        if transition is not None and mode == "gone" and last_rest is not None:
            strength = ui.start_score(image, boss)
            if strength and previous and .066 <= ts-previous[0] <= .26:
                boundary = previous[0]
                transition.update(t=round(boundary, 3), color="red" if boss else "yellow",
                                  confirmed=round(ts, 3), scores=[previous[1], strength])
                # Only the preceding lock has a personal roster. The start
                # emblem often persists on an entirely empty field.
                break
            previous = (ts, strength) if strength >= .85 else None
        else:
            previous = None
        if mode != "gone":
            last_rest = ts
        if mode == "waiting":
            # No longer certain that the player is waiting: discard older evidence.
            waiting.clear()
        if mode in ("waiting", "ready_wait"):
            groups.clear()
        if mode == "ready_wait" and visible_count(image, "folded", high) >= max(1, .75*len(high)):
            if not continuous:
                waiting.clear()
            waiting.append((round(ts, 3), image, mode))
            waiting = waiting[-4:]
            continuous = True
        else:
            continuous = False
        if mode == "folded" and visible_count(image, mode, high) >= max(1, .60*len(high)):
            if not run:
                groups.append(run)
            if len(run) < (8 if boss else 4):
                run.append((round(ts, 3), image, mode))
        else:
            run = []
    for group in reversed(groups):
        if boundary is not None and not .10 <= boundary-group[0][0] <= 2.05:
            continue
        if len(group) >= 2 and last_rest-group[0][0] <= 1.95:
            return group
    if len(waiting) >= 3 and last_rest-waiting[-1][0] <= 7:
        return waiting
    return []


def dense_preparation(cap, ui, start, prep, high, transition):
    """Refine only the final continuous personal lock, at decoded frame times.

    A denser pass may expose a popup between two coarse observations. Never
    stitch across it, or take evidence from before the lock or after the cue.
    """
    if (not transition or transition.get("color") != "red" or not prep
            or any(mode != "folded" for _, _, mode in prep)):
        return []
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 10 or fps > 120:
        return []
    first, last = prep[0][0], prep[-1][0]
    if not 0 < last-first <= .95 or not .10 <= transition["t"]-first <= 2.05:
        return []
    lower, upper = max(start, first-.105), min(transition["t"], last+.105)
    # One request per source frame. sparse() also bounds and deduplicates.
    slots = [round((i/fps-first)*1000)
             for i in range(math.floor(lower*fps), math.ceil(upper*fps)+1)]
    result = []
    for _, ts, image in sparse(cap, first, slots, lower, upper):
        if (ui.prep(image, covered=True) != "folded"
                or visible_count(image, "folded", high) < max(1, .60*len(high))):
            if ts < first-.001:
                result.clear()
                continue
            if ts > last+.001:
                break
            return []
        result.append((round(ts, 3), image, "folded"))
    old = {round(t*1000) for t, _, _ in prep}
    if not old < {round(t*1000) for t, _, _ in result}:
        return []
    return result


def truncated(shots):
    """An increasing count just before a cut suggests an unfinished rollout."""
    visible = [s for s in shots if s.view and s.slot >= 0 and s.bars]
    if (len(visible) < 2 or visible[0].mode != "battle" or visible[-1].slot > 1200
            or len(visible[-1].bars) <= len(visible[0].bars)):
        return False
    return any(not s.view and visible[-1].slot < s.slot <= 1800 for s in shots)


def after_panel(cap, ui, job, t, shots):
    """Look for a fresh, contiguous short clip after an early UI interruption.

    The caller must verify the original cells and, for a long interruption,
    the locked preparation strips. No votes are pooled across the gap.
    """
    last = max((s for s in shots if s.view and s.bars), key=lambda s: s.dt)
    ref = view_signature(last.image)
    start = (last.slot//200+1)*200
    limit = min(float(job.get("until", math.inf)),
                cap.get(cv2.CAP_PROP_FRAME_COUNT)/cap.get(cv2.CAP_PROP_FPS))
    # Do not miss a camera change observed by the original, denser pass.
    stop = min((s.slot for s in shots if s.slot > last.slot and
                s.mode in ("spectator", "other_view", "boss")), default=8200)
    out = []
    gap = False
    begin = None
    for slot, ts, image in sparse(cap, t, range(start, stop, 200), job["start"], limit):
        mode = ui.battle(image)
        # A drawer can cover the bench and portrait strip used by same_view.
        # Ignore the covered frames, then require a fresh match on every vote.
        if mode == "overlay" and begin is None:
            gap = True
            continue
        bars = anchors(image) if mode == "battle" else {}
        if gap and begin is None and mode == "battle" and not bars:
            continue
        if not same_view(ref, view_signature(image)):
            break
        if mode != "battle":
            if mode == "weak_battle" and begin is not None and slot-begin-out[-1].slot <= 400:
                continue
            if begin is not None:
                break
            if mode == "weak_battle":
                gap = True
                continue
            # A single unclassified frame can occur around the animated skull.
            # Require an unchanged battle HUD and no return to preparation.
            if mode == "no_battle" and not gap and not ui.spectator(image):
                g = gray(image)
                if ui.bank.score(g, "round_label") >= .90 and ui.bank.score(g, "rest") < .55:
                    gap = True
                    continue
            break
        if not gap:
            continue
        if not bars:
            if begin is not None:
                break
            continue
        if begin is None:
            begin = slot
        relative = slot-begin
        if relative in (0, 200, 600, 1000, 1200):
            out.append(Snapshot(relative, round(ts, 3), round(1000*(ts-t)), image, mode, bars, True))
        if relative >= 1200:
            break
    return out
