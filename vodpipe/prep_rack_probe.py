"""Short, bounded second reads of unsettled item drags. No access to the opening."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from . import prep_grid
from .prep_pockets import segments
from .prep_pointer import pointer
from .prep_read import _rank_hits
from .prep_release import compare, patch
from .prep_scan import digest


def profile(contact, cue):
    modules = ("prep_rack_probe", "prep_grid", "prep_pockets", "prep_contacts", "prep_pointer", "prep_release",
               "prep_shelf", "prep_read", "board_frames", "board_prep", "scan")
    return field_id([contact, cue, [digest(Path(__file__).with_name(m+".py")) for m in modules]])


def schedule(q, start, end, fps):
    a, z = window(q)
    times = defaultdict(set)
    for side, anchor, offsets in (
            ("before", a, (-1.10, -.94, -.78, -.62, -.50, -.40, -.30, -.23, -.16, -.10, -.067)),
            ("press", a, (-.33, -.267, -.23, -.20, -.167, -.133, -.10, -.067, -.033)),
            ("after", z, (.10, .16, .20, .233, .267, .30, .33, .40, .467, .533, .60, .667, .733, .867))):
        for offset in offsets:
            t = round((anchor+offset)*fps)/fps
            if start+.04 < t < end-.035 and (t < a-.018 or t > z+.06):
                times[round(t*1000)].add(side)
    return times


def _rack(gray, ranks, boss):
    return _aligned(list(_rank_hits(gray, ranks, 343, 7)), boss)


def _aligned(hits, boss):
    """Check both boss layouts independently, then require one physical shelf."""
    if not hits:
        return None, [None]*5
    candidates = []
    supported = set()
    for x0 in (292, 543) if boss else (506,):
        shelf = [None]*5
        strong, weak, conflict = 0, [], False
        for x, tier, score in hits:
            i = round((x-x0)/74)
            if 0 <= i < 5 and abs(x-x0-i*74) <= 4:
                supported.add(x0)
                if shelf[i] is not None:
                    conflict = True
                shelf[i] = tier
                if score < .72:
                    weak.append((i, score, abs(x-x0-i*74)))
                elif score >= .80:
                    strong += 1
            elif x0-7 <= x <= x0+4*74+7:
                # A hit at 543 is outside the left grid, yet on the right grid.
                conflict = True
        # The leftmost boss plaque sometimes sits on another HUD element.
        # It still needs an aligned peak and two strong neighbours. The
        # caller separately checks repeated, consistent full observations.
        if weak and not (boss and strong >= 2 and len(weak) == 1 and weak[0][0] == 0
                         and weak[0][1] >= .68 and weak[0][2] <= 1):
            continue
        if any(shelf) and not conflict:
            candidates.append((x0, shelf))
    return candidates[0] if len(candidates) == len(supported) == 1 else (None, None)


def _scene(t, image, gray, ui, ranks, boss):
    frame = read_frame(image, ui, ranks, boss, ())
    if frame["mode"] != "shop":
        return dict(t=t, mode=frame["mode"]), None
    if boss and prep_grid.left(frame):
        frame["slots"].update(prep_grid.fill(frame, prep_grid.badges(gray, ranks)))
    layout, shelf = frame["layout"], frame["shelf"]
    if shelf is None:
        layout, shelf = _rack(gray, ranks, boss)
    units, sprites = {}, {}
    for slot, plaque in frame["slots"].items():
        reading = segments(gray, slot, plaque)
        units[slot] = dict(tier=plaque[0], x=plaque[1], high=plaque[3], **reading)
        sprites[slot] = patch(image, slot, plaque)
    # Both mirror layouts are possible on the last two rounds.
    icons = {x0: [cv2.resize(image[357:405, x+4:x+64], (36, 40), interpolation=cv2.INTER_AREA)
                  for x in range(x0, x0+5*74, 74)] for x0 in ((292, 543) if boss else (506,))}
    sample = dict(t=t, mode="shop", layout=layout, shelf=shelf, units=units)
    return sample, (sprites, icons)


def endpoints(frames):
    """Ignore missing plaques while the shelf scrolls into or out of view.

    An entirely empty shelf is meaningful if it stays empty. Otherwise
    compare only complete reads. Conflicting positive tiers are still
    checked on the original samples by the decision step.
    """
    visible = [v for v in frames if v.get("shelf") is not None]
    occupied = {i for v in visible for i, tier in enumerate(v["shelf"]) if tier is not None}
    valid = [v for v in visible if all(v["shelf"][i] is not None for i in occupied)]
    groups = [[]]
    for frame in valid:
        if groups[-1] and frame["t"]-groups[-1][-1]["t"] > .25:
            groups.append([])
        groups[-1].append(frame)
    run = max(groups, key=len)
    return [run[0], run[-1]] if len(run) >= 2 else []


def _pairs(frames, patches):
    sides = {k: endpoints(frames[k]) for k in ("before", "after")}
    a, b = sides["before"], sides["after"]
    if len(a) < 2 or len(b) < 2:
        return []
    offsets = {v["layout"] for v in a+b if v["layout"]}
    if len(offsets) != 1:
        return []
    offset, = offsets
    pairs = []
    for old, new in ((a[0], b[0]), (a[-1], b[-1])):
        left, right = old["t"], new["t"]
        sprites, icons = patches[left]
        later, after = patches[right]
        units = {s: compare(sprites[s], later[s]) for s in sorted(sprites.keys() & later.keys())}
        scores = [[compare(x, y) for y in after[offset]] for x in icons[offset]]
        pairs.append(dict(before=left, after=right, icons=scores, units=units))
    return pairs


def _contiguous(samples, reverse):
    """An unobserved new operation or a camera switch breaks the read."""
    block = []
    for v in reversed(samples) if reverse else samples:
        if v["mode"] != "shop":
            if block:
                break
            continue
        if v["shelf"] is not None:
            block.append(v)
    return block[::-1] if reverse else block


def observe(cap, q, start, end, ranks, ui, cue, boss):
    wanted = schedule(q, start, end, cap.get(cv2.CAP_PROP_FPS))
    result = dict(before=[], after=[], press=[])
    patches = {}
    for dt, ts, image in sparse(cap, 0, sorted(wanted), start, end):
        t = round(ts, 3)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if "press" in wanted[dt]:
            result["press"].append(dict(t=t, **pointer(gray, cue)))
        for side in ("before", "after"):
            if side in wanted[dt]:
                sample, patches[t] = _scene(t, image, gray, ui, ranks, boss)
                result[side].append(sample)
    result["before"] = _contiguous(result["before"], True)
    result["after"] = _contiguous(result["after"], False)
    result["pairs"] = _pairs(result, patches)
    return result


class Reader:
    def __init__(self, cache, signature, get_cap, ranks, ui, cue):
        self.cache = Path(cache)
        self.signature, self.get_cap = signature, get_cap
        self.ranks, self.ui, self.cue = ranks, ui, cue

    def read(self, row, q, start, end):
        a, z = window(q)
        lo, hi = max(start, a-1.18), min(end, z+.95)
        key = field_id([self.signature, row["key"], q["id"], lo, hi, a, z])
        path = self.cache/(key+".json")
        if path.exists():
            obj = json.loads(load(path))
            if obj["key"] != key or obj["digest"] != field_id(obj["frames"]):
                raise ValueError("Stale item rack observation")
            return obj["frames"]
        frames = observe(self.get_cap(), q, lo, hi, self.ranks, self.ui, self.cue, row["round"] >= 14)
        save(path, json.dumps(dict(key=key, digest=field_id(frames), frames=frames),
                              ensure_ascii=False, allow_nan=False, separators=(",", ":")))
        return frames
