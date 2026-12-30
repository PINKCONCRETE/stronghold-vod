"""Bounded second pass for an unresolved item with independent source evidence."""
from __future__ import annotations

import cv2
import numpy as np

from . import prep_rack_probe as rack, prep_shelf_drop as drop, prep_source_income as income
from .board_frames import gray, sparse
from .prep_contacts import window
from .prep_gear import _match
from .prep_pointer import pointer


def limits(row, events, first, last, *, post=1.30):
    a, z = window(events[first])[0], events[last]["t_s"]
    low = events[first-1]["t_s"]+.045 if first else row["start"]
    high = window(events[last+1])[0]-.04 if last+1 < len(events) else row["t"]
    return max(low, row["start"], a-1.17), min(high, row["t"], z+post)


def panel(readings, events, *, tail=.72):
    """All joined title fragments must belong to one uninterrupted held item."""
    start, end = window(events[0])[0], events[-1]["t_s"]
    times = [t for t, active in readings]
    if (len(times) < 8 or any(not .012 <= b-a <= .052 for a, b in zip(times, times[1:]))
            or any(type(active) is not bool for _, active in readings)):
        return
    clusters = []
    for i, (t, active) in enumerate(readings):
        if active:
            if i == 0 or not readings[i-1][1]:
                clusters.append([])
            clusters[-1].append(i)
    matches = [(g[0], g[-1]) for g in clusters
               if start-.72 <= times[g[0]] <= start+.04 and end-.08 <= times[g[-1]] <= end+tail]
    if len(matches) != 1:
        return
    i, k = matches[0]
    if i < 3 or k+3 >= len(times) or k-i < 3:
        return
    return times[i], times[k]


def _held(image, ui):
    h = gray(image)
    return bool(ui.bank.hit(h, "rest") and (ui.bank.hit(h, "sale") or ui.bank.hit(h, "range"))
                and not ui.bank.hit(h, "level") and not ui.bank.hit(h, "collapse"))


def _side(frames, active, reader, boss, *, before, count=10, folded=False):
    out, patches = [], {}
    for t, image in (reversed(frames) if before else frames):
        if t in active:
            break
        raw = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if folded:
            from .prep_folded_tray import scene as folded_scene
            scene, detail = folded_scene(t, image, raw, reader.ui, reader.ranks, boss, reader.cue)
        else:
            scene, detail = rack._scene(t, image, raw, reader.ui, reader.ranks, boss)
        if scene["mode"] != "shop":
            if out:
                break
            continue
        # A row without a single visible rank cannot anchor either shop layout.
        if scene["layout"] is not None and scene["shelf"] is not None:
            out.append(scene)
            patches[t] = detail
            if len(out) >= count:
                break
    return (out[::-1] if before else out), patches


def observe(reader, row, events, frames, *, cash=False):
    readings = [[t, _held(im, reader.ui)] for t, im in frames]
    held = panel(readings, events)
    if not held:
        return
    start, end = held
    active = {t for t, yes in readings if yes}
    boss = row["round"] >= 14
    left, old = _side([(t, im) for t, im in frames if start-.60 <= t < start], active, reader, boss, before=True)
    right, new = _side([(t, im) for t, im in frames if end < t <= end+.62], active, reader, boss, before=False)
    if not left or not right or not left[-1]["layout"]:
        return
    layout = left[-1]["layout"]
    result = dict(panel=readings, before=left, after=right, press=[], release=[], prompts=[])
    result["pairs"] = rack._pairs(result, {**old, **new})
    _detail(frames, result, layout, reader.ranks)
    contacts(reader, frames, result, layout, start, end)
    if cash:
        q = events[-1]
        result["wallet"] = income.wallet(frames, q)
        if q.get("name") == "盟约之币":
            result["denomination"] = income.read(row["game"], reader.sources.coins, frames, q)
    return result


def capture(reader, row, events, first, last, *, cash=False):
    low, high = limits(row, events, first, last)
    if high <= low or high-low > 8:
        return
    cap = reader.get_cap()
    times = [round(1000*i/30) for i in range(round(low*30), round(high*30)+1)]
    frames = [(round(t, 3), im) for _, t, im in sparse(cap, 0, times, low, high)]
    return observe(reader, row, events[first:last+1], frames, cash=cash)


def contacts(reader, frames, result, layout, start, end):
    cues = reader.source_cues
    for t, image in frames:
        if start-.44 <= t <= start+.045:
            result["press"].append(dict(t=t, **pointer(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), reader.cue)))
        if end-.25 <= t <= end+.11:
            h = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            result["release"].append(dict(t=t, active=drop._strip(image, layout), **pointer(h, reader.cue)))
            if start <= t <= end:
                result["prompts"].append(dict(t=t, **{
                    k: list(_match(h, cues[k], (85, 110, 1176, 574))) for k in ("active", "full")}))


def _covered_rank(im, x, ranks):
    """Suppress the horizontal boss HP line without painting in missing pixels."""
    tile = im[329:355, x-12:x+12]
    b, g, r = cv2.split(tile.astype(np.int16))
    if np.count_nonzero(((r-g > 65) & (r-b > 65)).sum(axis=1) >= 17) < 2:
        return

    def normalize(stack):
        centered = stack.astype(np.float32)-stack.mean(axis=2, keepdims=True)
        core = centered[:, 2:-2, 2:-2].reshape(len(stack), -1)
        return core/(np.linalg.norm(core, axis=1, keepdims=True)+.001)

    h = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    shifts = np.lib.stride_tricks.sliding_window_view(h, (18, 18)).reshape(-1, 18, 18)
    scores = (normalize(shifts) @ normalize(np.asarray(ranks)).T).max(axis=0)
    best, runner = scores.argsort()[-2:][::-1]
    return [int(best)+1, round(float(scores[best]), 3), round(float(scores[best]-scores[runner]), 3)]


def _shapes(image, layout):
    for x in range(layout, layout+74*5, 74):
        patch = cv2.cvtColor(image[345:419, x-7:x+71], cv2.COLOR_BGR2GRAY)
        h = cv2.GaussianBlur(patch.astype(np.float32), (3, 3), .8)
        yield h-cv2.GaussianBlur(h, (0, 0), 2.)


def _similarity(old, new):
    # Compare the top of the icon, above the moving pointer and its shadow.
    region = cv2.matchTemplate(new[13:46, 6:71], old[17:42, 15:62], cv2.TM_CCOEFF_NORMED)
    return round(float(region.max()), 3)


def _light(image, layout):
    colors = []
    for x in range(layout, layout+74*5, 74):
        b, g, r = cv2.split(image[357:408, x+2:x+60].astype(np.int16))
        colors.append([round(float(mask.mean()), 3) for mask in
                       ((b > 170) & (b-r > 40) & (g > 100), (r > 170) & (r-b > 30))])
    return colors


def _detail(frames, result, layout, ranks):
    images = dict(frames)
    for v in result["before"]+result["after"]:
        im = images[v["t"]]
        v["light"] = _light(im, layout)
        if layout == 292 and v["shelf"][0] is None:
            v["covered"] = _covered_rank(im, layout, ranks)
    for pair in result["pairs"]:
        old = list(_shapes(images[pair["before"]], layout))
        new = list(_shapes(images[pair["after"]], layout))
        pair["shapes"] = [[_similarity(x, y) for y in new] for x in old]
