"""Evidence for moving a temporary item to an empty slot.

The cyan strip expands while an item is held. The stationary shelf has
different geometry, including two independent boss layouts.
"""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import sparse
from .prep_contacts import window
from .prep_pointer import pointer
from .prep_shelf import change
from .prep_tray_layout import WIDE_PITCH, WIDE_X


# Approximate centre of the first cell of the active strip, in the registered view.
CENTRE = {292: 280, 506: 545, WIDE_X: 545, 543: 555}
ALLOWED = {"unknown_name", "brief_name", "item_result_unseen"}


def eligible(q, gear):
    return (q["action"] == "item_drag" and gear and gear["id"] == q["id"]
            and not gear.get("dialog") and not gear.get("reorder") and not q["proof"].get("result")
            and not set(q["flags"])-ALLOWED and not set(gear["flags"])-ALLOWED)


def plan(q, gear, view, slots, data):
    from .prep_rack import _gains, _pickup, _stable

    if not eligible(q, gear) or view.get("activation") or len(data["pairs"]) != 2:
        return
    a, b = ([f for f in data[k] if f.get("shelf") is not None] for k in ("before", "after"))
    left, right = _stable(a), _stable(b, duration=.028)
    layouts = {f.get("layout") for f in a+b if any(f["shelf"])}
    if not left or not right or len(layouts) != 1:
        return
    layout, = layouts
    old, pre = left
    new, post = right
    at, end = window(q)
    if (layout not in CENTRE or len(pre) < 3 or len(post) < 2 or at-pre[-1] > .4
            or post[0]-end > .68 or any(sum(v["shelf"] == values for v in side) < 2
                                        for side, values in ((a, old), (b, new)))):
        return
    lost = [i for i in range(5) if old[i] and not new[i]]
    if len(lost) != 1:
        return
    i, = lost
    tier = old[i]
    shift = change((layout, old), (layout, new), tier)
    if not shift or shift["swapped"]:
        return
    src, dest = shift["origin"], shift["dest"]
    j = int(dest[1:])
    card = slots.get(src) or {}
    if dest in slots or not card.get("ref") or card.get("tier") != tier:
        return
    hit = _pickup(layout, data["press"], at, old, tier)
    if not hit or hit[0] != i or len(hit[1]) < 4:
        return
    if list(_gains(a, b, gear.get("hover") or view.get("hover"))):
        return
    title = view.get("title") or {}
    identities = {n for n in (q.get("name"), gear.get("name"), card.get("name"), title.get("name")) if n}
    if len(identities) > 1 or view.get("item_rule") and view["item_rule"][0] != tier:
        return
    seen = (q.get("name") and q["proof"].get("name_frames", 0) >= 2
            or title.get("name") and len(title.get("hits", [])) >= 2)
    name = next(iter(identities), None)
    if not seen and name and name != card.get("name"):
        return
    # Do not override a competing positive badge. A missing neighbouring
    # plaque is acceptable only if the two dense reads both recover it.
    for side, expected in ((view["before"], old), (view["after"], new)):
        other = side.get("shelf")
        if (side.get("layout") not in (None, layout) or other and
                (len(other) != 5 or any(x != expected[k] and (x or k in (i, j)) for k, x in enumerate(other)))):
            return
    for pair in data["pairs"]:
        if pair["before"] not in pre or pair["after"] not in post:
            return
        score, error = pair["icons"][i][j]
        if (not seen and (score < .90 or error > 14)
                or seen and (score < .52 or error > 50)
                or len(post) < 4 and score < .75 and sum(bool(x) for x in old) > 1):
            return
    return dict(kind="order", origin=src, dest=dest, tier=tier, name=name, left=old, right=new,
                layout=layout, before=pre, after=post, press=hit[1], title=bool(seen),
                sole=bool(seen and card.get("received") and card.get("name") == name
                          and sum(bool(x) for x in old) == 1),
                brief=post[-1]-post[0] < .06)


def _strip(img, layout):
    cells = []
    for j in range(5):
        x = round(CENTRE[layout]+j*WIDE_PITCH)
        b, g, r = cv2.split(img[467:530, x-39:x+39].astype(np.int16))
        cyan = (b > 142) & (g > 140) & (r <= 212) & (g-r > 25) & (b-r > 18) & (abs(b-g) < 54)
        cells.append(round(100*float(cyan.mean())))
    return cells


def capture(reader, q, info, low, high):
    start, t = window(q)
    lo, hi = max(low, start-.016), min(high-.018, t+.15)
    points = sorted({round((t+k/30)*1000) for k in range(-6, 5)})
    return [dict(t=round(ts, 3), active=_strip(im, info["layout"]),
                 **pointer(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), reader.cue))
            for _, ts, im in sparse(reader.get_cap(), 0, points, lo, hi)]


def release(q, info, frames):
    """A lit row goes dark near release, with repeated pointer hits at the new cell."""
    start, end = window(q)
    times = [f["t"] for f in frames]
    if (len(times) < 4 or times != sorted(set(times)) or times[0] < max(start-.02, end-.22)
            or times[-1] > end+.15 or any(b-a > .055 for a, b in zip(times, times[1:]))
            or any(len(f["active"]) != 5 or not all(0 <= c <= 100 for c in f["active"]) for f in frames)):
        return
    fades = []
    for i in range(2, len(frames)-1):
        # The camera can zoom onto blue floor tiles one frame after the
        # release. Only accept that short gap for a single receipted item
        # with the pointer stationary on both sides of the transition.
        pulse = (info.get("sole") and sum(frames[i]["active"]) <= 10
                 and all(sum(f["active"]) >= 350 for f in frames[i-2:i])
                 and all(f["score"] >= .55 and f["margin"] >= .10
                         and max(abs(f[k]-frames[i][k]) for k in ("x", "y")) <= 8
                         for f in frames[i-2:i+2]))
        if (abs(times[i]-end) <= .085 and all(sum(f["active"]) >= 120 and
                sum(c >= 14 for c in f["active"]) >= 3 for f in frames[i-2:i])
                and (pulse or all(sum(f["active"]) < 55 for f in frames[i:i+2]))):
            fades.append(times[i])
    if len(fades) != 1:
        return
    edge, = fades
    x = CENTRE[info["layout"]]+int(info["dest"][1:])*WIDE_PITCH
    hits = [f for f in frames if -.12 < f["t"]-edge < .077 and f["score"] >= .56 and f["margin"] >= .05
            and f["gray"] >= .27 and 455 <= f["y"] <= 545 and abs(x-f["x"]) <= 40]
    for i, a in enumerate(hits):
        for b in hits[i+1:]:
            if (.025 <= b["t"]-a["t"] <= .08 and max(abs(a[k]-b[k]) for k in ("x", "y")) <= 12
                    and min(abs(a["t"]-edge), abs(b["t"]-edge)) <= .04):
                return dict(edge=edge, times=[a["t"], b["t"]])


def confirm(q, gear, view, slots, data):
    if info := plan(q, gear, view, slots, data):
        if proof := release(q, info, data.get("drop", [])):
            return dict(info, drop=proof)
