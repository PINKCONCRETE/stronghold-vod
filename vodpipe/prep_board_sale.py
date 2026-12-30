"""Recover short on-field context-menu sales from stable plaques and a coin gain."""
from __future__ import annotations

import cv2

from .board_frames import gray, sparse
from .io import field_id
from .prep_actions import event
from .prep_obscured import clear, visible
from .prep_payment import balance
from .prep_roster import _centers, _match
from .vision import ROI, canonical, crop


def _grid(r):
    return {k: v[0] for k, v in r["slots"].items()}


def plans(row, samples, initial):
    """Require a unique loss on the board with all other badges, including the hand, unchanged."""
    if not initial:
        return
    rows = [f for f in samples if f.get("mode") == "open" and f.get("slots")
            and not f.get("drag") and f.get("shop")]
    for j in range(3, len(rows)-1):
        new = rows[j:j+2]
        after = _grid(new[0])
        if len(after) < 4 or after != _grid(new[1]) or not .08 <= new[1]["t"]-new[0]["t"] <= .33:
            continue
        for i in range(j-1, max(j-5, 1), -1):
            old = rows[i-2:i+1]
            a, b = old[-1]["t"], new[0]["t"]
            if not .10 <= b-a <= .82 or not .25 <= a-old[0]["t"] <= .55:
                continue
            before = _grid(old[-1])
            if (len(before) != len(after)+1 or not after.items() <= before.items()
                    or any(_grid(f) != before for f in old[:-1])
                    or any(_grid(f) in (before, after) for f in rows[i+1:j])):
                continue
            slot, = before.keys()-after.keys()
            if ("," not in slot or slot not in initial or not initial[slot].get("name")
                    or not clear(row, old[0]["t"], new[-1]["t"])
                    or any(v["t_s"] < a and slot in (v.get("origin"), v.get("dest")) for v in row["actions"])
                    or any(f["slots"][slot][2] < .8 for f in old)):
                continue
            money = old[-1].get("gold")
            span = [f for f in samples if a <= f["t"] <= new[-1]["t"]]
            if (money is None or any(f.get("gold") != money for f in old)
                    or new[-1].get("gold") != money+1 or any(f["mode"] != "open" or f.get("drag") for f in span)
                    or any(f.get("gold") not in (None, money, money+1) for f in span)):
                continue
            yield old, new, slot, initial[slot]["name"]
            break


def _hit(region, template, offset, scale):
    part = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(region, part, cv2.TM_CCOEFF_NORMED))
    return (round(score, 3), offset[0]+x+part.shape[1]//2, offset[1]+y+part.shape[0]//2)


def menu(image, template, center, t):
    """Check both the context button and its label. The pointer can cover the icon."""
    cx, cy = center
    x0, y0 = max(0, cx-90), max(0, cy-157)
    region = cv2.cvtColor(image[y0:cy+134, x0:cx+203], cv2.COLOR_BGR2GRAY)
    scales = (.84, .88, .90, .92, .96, 1., 1.04)
    score, x, y = max(_hit(region, template[27:45, 4:49], (x0, y0), s) for s in scales)
    if score < .79:
        return
    patch = image[y-7:y+7, x-17:x+17]
    b, g, r = patch.mean(axis=(0, 1))
    if r-b < 88 or g-b < 49 or r-g < 20:
        return
    full, u, v = max(_hit(region, template, (x0, y0), s) for s in scales)
    aligned = abs(u-x) <= 5 and 6 <= y-v <= 16
    return dict(t=t, x=x, y=y, label=score, icon=full if aligned else 0., gold=round(r-b))


def _button(boxes, center):
    if not boxes or len(boxes) > 8:
        return False
    x, y = center
    return (all(v["label"] >= .79 and v["gold"] >= 88 and -65 <= v["x"]-x <= 170
                and -125 <= v["y"]-y <= 108 for v in boxes)
            and any(v["icon"] >= .80 for v in boxes)
            and (len(boxes) > 1 or boxes[0]["icon"] >= .88 and boxes[0]["label"] >= .86)
            and all(0 < b["t"]-a["t"] <= .075 for a, b in zip(boxes, boxes[1:])))


def _identity(votes, name):
    # The previous opening already names this cell. A single weak hit cannot
    # confirm it. Check at least two independent poses and reject other names.
    strong = [p for p in votes if p["passed"] and p["score"] >= .61 and p["gap"] >= .11]
    return (len(strong) >= 2 and strong[-1]["t"]-strong[0]["t"] >= .08
            and all(p["top"] == name for p in votes if p["passed"]))


def _gain(samples, panels):
    # Read the settled balance after the flash. A single partially lit digit
    # can be seen during the flash, so keep the original readings as evidence.
    left = [v for v in samples if v["t"] <= panels[0] and v["gold"] is not None][-4:]
    right = [v for v in samples if v["t"] >= panels[-1]+.24 and v["gold"] is not None]
    if (len(left) < 3 or len(right) < 4 or left[-1]["t"] < panels[0]-.12
            or right[0]["t"] > panels[-1]+.52 or right[-1]["t"]-right[0]["t"] < .10
            or any(b["t"]-a["t"] > .125 for part in (left, right) for a, b in zip(part, part[1:]))
            or len({v["gold"] for v in left}) != 1 or len({v["gold"] for v in right}) != 1
            or left[0]["gold"]+1 != right[0]["gold"]):
        return
    return dict(before=left[0]["gold"], after=right[0]["gold"],
                times=[v["t"] for v in left[-2:]+right])


def recover(row, plan, get_cap, ui, template, get_model):
    old, new, slot, name = plan
    start, end = old[0]["t"], new[-1]["t"]
    a, b = old[-1]["t"], new[0]["t"]
    center = list(_centers(old[-1]["slots"])[slot][:2])
    ticks = {round(f["t"]*1000) for f in old+new}
    ticks.update(range(round(a*1000)-110, round(end*1000), 14))
    anchors = {v["t"]: v for v in old}
    votes, boxes, samples = [], [], []
    for _, t, image in sparse(get_cap(), 0, sorted(ticks), start-.003, end+.003):
        t = round(t, 3)
        if t in anchors:
            slots = anchors[t]["slots"]
            votes.append(_match(get_model(), image, t, slot, slots, _centers(slots)))
        if t in anchors or t in (b, end):
            hud = gray(image)
            if not visible(image, ui, hud) or not ui.bank.hit(hud, "ready"):
                return
        if a < t < b and (hit := menu(image, template, center, t)):
            boxes.append(hit)
        samples.append(dict(t=t, gold=balance(crop(canonical(image), ROI["gold"]))))
    if (not _button(boxes, center) or not _identity(votes, name)
            or [v["t"] for v in votes] != list(anchors)):
        return
    panels = [v["t"] for v in boxes]
    gain = _gain(samples, panels)
    if not gain or gain["before"] != old[-1]["gold"] or gain["after"] != new[-1]["gold"]:
        return
    times = dict(before=list(anchors), after=[v["t"] for v in new])
    detail = dict(rows=samples, gain=gain, boxes=boxes, center=center, votes=votes,
                  reward=None, field=True)
    proof = dict(old_gold=gain["before"], gold=gain["after"], income=1, panels=panels, grouped=1,
                 left=[slot], right=[], slot_times=times, gain_at=gain["times"][2], seller_seen=a, quick=detail)
    q = event("sell", start, panels[-1], end, name=name, origin=slot, flags=["quick_sale", "field_sale"],
              proof=proof)
    pre = dict(times=times["before"], slots=_grid(old[-1]), shelf=None, layout=None,
               names={slot: dict(name=name, times=[v["t"] for v in votes if v["passed"]])})
    post = dict(times=times["after"], slots=_grid(new[0]), shelf=None, layout=None, names={})
    return q, dict(before=pre, after=post)


def validate(q, row, view, initial):
    proof, s = q["proof"], q["origin"]
    d, stamps = proof["quick"], proof["panels"]
    a, b = view["before"], view["after"]
    left, right = a["times"], b["times"]
    gain = _gain(d["rows"], stamps) if stamps else None
    times = [v["t"] for v in d["rows"]]
    if (q["action"] != "sell" or q["intent"] != "g.sell" or q["flags"] != ["quick_sale", "field_sale"]
            or field_id({k: v for k, v in q.items() if k != "id"})[:20] != q["id"]
            or not d["field"] or d["reward"] or "," not in s or not q["name"]
            or (initial or {}).get(s, {}).get("name") != q["name"]
            or any(v["t_s"] < q["t_s"] and s in (v.get("origin"), v.get("dest")) for v in row["actions"])
            or not clear(row, q["before_s"], q["after_s"])
            or len(left) != 3 or len(right) != 2 or len(b["slots"]) < 4 or s not in a["slots"]
            or a["slots"] != {**b["slots"], s: a["slots"][s]} or s in b["slots"]
            or not .25 <= left[-1]-left[0] <= .55 or not .08 <= right[-1]-right[0] <= .33
            or not .1 <= right[0]-left[-1] <= .82 or not stamps
            or not row["start"]-.05 <= q["before_s"] == left[0] < left[-1] < stamps[0]
            or not stamps[-1] == q["t_s"] < right[0] < right[-1] == q["after_s"] <= row["t"]
            or times != sorted(set(times)) or times[0] != left[0] or times[-1] != right[-1]
            or any(k not in times for k in left+stamps+right) or not _button(d["boxes"], d["center"])
            or [v["t"] for v in d["boxes"]] != stamps or proof["slot_times"] != dict(before=left, after=right)
            or [v["t"] for v in d["votes"]] != left or not _identity(d["votes"], q["name"])
            or a["names"].get(s) != dict(name=q["name"], times=[v["t"] for v in d["votes"] if v["passed"]])
            or proof["left"] != [s] or proof["right"] or proof["seller_seen"] != left[-1]
            or not gain or gain != d["gain"] or proof["gain_at"] != gain["times"][2]
            or (proof["old_gold"], proof["gold"], proof["income"]) != (gain["before"], gain["after"], 1)):
        raise ValueError("Unverified on-field sale")
