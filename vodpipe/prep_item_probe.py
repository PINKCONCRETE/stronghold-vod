"""Read the release and its settled result in one bounded interval."""
from __future__ import annotations

import cv2

from . import prep_labels, prep_rack_probe as rack, prep_replace_probe, prep_source_income as income
from . import prep_source_probe as probe
from .board_frames import sparse
from .prep_pointer import pointer
from .prep_tray_layout import WIDE_X


def limits(row, events, index, gear):
    full = gear.get("dialog") or (gear.get("hover") or {}).get("full")
    return probe.limits(row, events, index, index, post=3.4 if full else 1.30)


def _label(mono, titles, x, y):
    if not titles:
        return
    if not hasattr(titles, "dialog_patterns"):
        # The dialog uses a smaller font than the item detail header.
        titles.dialog_patterns = {
            name: [cv2.resize(p, (round(p.shape[1]*.93), 17)) for p in versions]
            for name, versions in titles.patterns.items() if len(name) <= 7}
    if len(titles.dialog_patterns) >= 2:
        return prep_labels.label(mono[y:y+25, x:x+121], titles.dialog_patterns)


def _dialog(reader, frames, release, close):
    out = []
    for t, image in frames:
        if not release+.10 <= t <= close:
            continue
        mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        buttons = prep_replace_probe.button(image, mono, reader.source_cues["replace"])
        row = dict(t=t, buttons=buttons, **pointer(mono, reader.cue))
        if max(v["normal"] for v in buttons) >= .77 and len(out) % 3 == 0:
            row["options"] = [_label(mono, reader.item_labels, x, 318) for x in (853, 1069)]
            row["target"] = _label(mono, reader.unit_labels, 846, 206)
        out.append(row)
    return out


def settled_until(row, q, end):
    # Buttons like refresh may have no inventory step. Their earlier balance
    # sample bounds the tray read, even when we can isolate the later debit.
    return min([end+.98]+[v.get("before_s") or v["t_s"] for v in row["actions"]+row["automatic"]
                          if v["t_s"] > q["t_s"] and v["action"] in ("refresh", "buy")])


def _coin_prompts(frames, data, active):
    # The bench prompt scales into place over just a few frames. Read the
    # entire bench at each scale so a neighbour can win independently.
    from .prep_gear import _match
    images = dict(frames)
    sizes = (38, 40, 41, 42)
    templates = [cv2.resize(active, (size, size)) for size in sizes]
    for row in data["prompts"]:
        mono = cv2.cvtColor(images[row["t"]], cv2.COLOR_BGR2GRAY)
        row["bench"] = list(max(((*_match(mono, tile, (85, 449, 1176, 549)), size)
                                  for tile, size in zip(templates, sizes)), key=lambda hit: hit[2]))


def observe(reader, row, q, frames):
    readings = [[t, probe._held(im, reader.ui)] for t, im in frames]
    region = probe.panel(readings, [q], tail=2.55)
    if not region:
        return
    start, end = region
    active = {t for t, yes in readings if yes}
    boss = row["round"] >= 14
    prior = [(t, im) for t, im in frames if start-.60 <= t < start]
    until = settled_until(row, q, end)
    later = [(t, im) for t, im in frames if end < t < until]
    left, old = probe._side(prior, active, reader, boss, before=True)
    folded = not left
    if folded:
        left, old = probe._side(prior, active, reader, boss, before=True, folded=True)
    if not left:
        return
    right, new = probe._side(later, active, reader, boss, before=False, count=24, folded=folded)
    if not right:
        return
    layout = left[-1]["layout"]
    data = dict(panel=readings, before=left, after=right, press=[], release=[], prompts=[])
    data["pairs"] = rack._pairs(data, {**old, **new})
    if not data["pairs"]:
        return
    if layout != WIDE_X:
        probe._detail(frames, data, layout, reader.ranks)
    release = q["t_s"] if end-q["t_s"] > .18 else end
    probe.contacts(reader, frames, data, layout, start, release)
    if release < end:
        data["dialog"] = _dialog(reader, frames, release, end)
    if q["name"] == "盟约之币":
        _coin_prompts(frames, data, reader.source_cues["active"])
        data["wallet"] = income.wallet(frames, dict(q, t_s=end) if release < end else q)
        data["denomination"] = income.read(row["game"], reader.sources.coins, frames, q)
    return data


def capture(reader, row, events, index, gear, q):
    low, high = limits(row, events, index, gear)
    if high <= low or high-low > 8:
        return
    times = [round(1000*i/30) for i in range(round(low*30), round(high*30)+1)]
    frames = [(round(t, 3), im) for _, t, im in sparse(reader.get_cap(), 0, times, low, high)]
    return observe(reader, row, q, frames)
