"""Recheck the same hand unit across a brief zoom, independently of the item name."""
from __future__ import annotations

import cv2

from . import prep_rack as rack, prep_rack_probe
from .board_frames import sparse
from .prep_contacts import window
from .prep_release import compare


def _plan(q, view, slots, data):
    from .prep_item_detail import tail
    start, end = window(q)
    if not 0 < end-start <= .23 or view.get("hover"):
        return
    a, b = ([x for x in data[k] if x.get("shelf") is not None] for k in ("before", "after"))
    left, right = rack._stable(a), rack._stable(b)
    if not left or not right or left[0] == right[0]:
        return
    gains = list(rack._gains(a, b, None))
    if view.get("activation"):
        hover = tail(view.get("brief_target", []), q)
        if gains or not hover or not view["activation"].get("settled_cash"):
            return
        slot = hover["slot"]
        old, new = rack._bar(a, slot), rack._bar(b, slot)
        if not old or not new or old["count"] != hover["pocket"] or new["count"] != hover["pocket"]:
            return
    elif len(gains) == 1:
        slot, old, new = gains[0]
    else:
        return
    card = slots.get(slot) or {}
    if (not slot.startswith("h") or not card.get("name") or not card.get("ref")
            or rack._same_unit(data["pairs"], slot, True)
            or any(bar["tier"] != card["tier"] or bar["high"] != old["high"]
                   or view[k]["slots"].get(slot) != card["tier"] or abs(bar["x"]-old["x"]) > 5
                   for k, bar in (("before", old), ("after", new)))):
        return
    return slot, ((left[0], old), (right[0], new))


def read(reader, row, q, view, slots, data, low, high):
    plan = _plan(q, view, slots, data)
    if not plan:
        return
    slot, _ = plan
    start, end = window(q)
    times = [start-i/30 for i in range(12, 1, -1)]+[end+i/30 for i in range(3, 14)]
    when = sorted({round(t*1000) for t in times if low+.035 < t < high-.035})
    if not when:
        return
    frames = [[], []]
    for _, stamp, image in sparse(reader.get_cap(), 0, when, low+.012, high-.012):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        f, patches = prep_rack_probe._scene(round(stamp, 3), image, gray, reader.ui, reader.ranks,
                                            row["round"] >= 14)
        unit = f.get("units", {}).get(slot)
        if not unit or unit["count"] is None or f["shelf"] is None:
            continue
        # Take the nearest readable frames, without using the similarity scores to choose them.
        frames[int(stamp > start)].append((dict(t=f["t"], shelf=f["shelf"], unit=unit), patches[0][slot]))
    before, after = frames[0][-4:], frames[1][:4]
    if len(before) == len(after) == 4:
        return dict(slot=slot, before=[f for f, _ in before], after=[f for f, _ in after],
                    scores=[[compare(a, b) for _, b in after] for _, a in before])


def confirm(q, view, slots, data):
    plan = _plan(q, view, slots, data)
    strip = data["hand_strip"]
    if not plan or plan[0] != strip["slot"]:
        return
    slot, sides = plan
    start, end = window(q)
    for key, (shelf, bar), lo, hi in zip(("before", "after"), sides, (start-.42, end+.07), (start-.04, end+.46)):
        rows = strip[key]
        times = [f["t"] for f in rows]
        if (len(rows) != 4 or not lo <= times[0] < times[-1] <= hi
                or any(not .012 <= y-x <= .052 for x, y in zip(times, times[1:]))
                or any(f["shelf"] != shelf or abs(f["unit"]["x"]-bar["x"]) > 5
                       or any(f["unit"][k] != bar[k] for k in ("tier", "high", "count")) for f in rows)):
            return
    # A cursor or the zoom can obscure an edge. Require a complete block
    # of at least three consecutive frames on each side, with no holes.
    scores = strip["scores"]
    if len(scores) != 4 or any(len(row) != 4 for row in scores):
        return
    spans = (range(4), range(3), range(1, 4))
    for a, b in sorted(((a, b) for a in spans for b in spans), key=lambda ab: -len(ab[0])*len(ab[1])):
        early = [strip["before"][i]["t"] for i in a]
        late = [strip["after"][j]["t"] for j in b]
        if (early[-1]-early[0] >= .06 and late[-1]-late[0] >= .06
                and all(.80 <= scores[i][j][0] <= 1 and 0 <= scores[i][j][1] <= 19 for i in a for j in b)):
            return dict(slot=slot, before=early, after=late)
