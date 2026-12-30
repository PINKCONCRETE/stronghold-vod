"""Re-read shop tier changes at native video rate, independently of the offers."""
from __future__ import annotations

from collections import Counter
import math

import cv2

from .board_frames import sparse
from .controls import Controls
from .digits import read_counter
from .vision import canonical, ROI, locate, read_roman

WIDTH = (4, 5, 5, 6, 6, 6)


def read_level(studio, ctrl, ui, image, t):
    hd = canonical(image, "canvas_16x9")
    gray = cv2.cvtColor(hd, cv2.COLOR_BGR2GRAY)
    bank = ctrl.bank
    if (not bank.hit(gray, "rest") or bank.hit(gray, "waiting") or bank.hit(gray, "unready")
            or not bank.hit(gray, "collapse") or ui.spectator(image)
            or not (bank.hit(gray, "ready") or bank.hit(gray, "refresh") and bank.hit(gray, "coin"))):
        return None
    x, y, score = locate(gray, studio.level, ROI["anchor"])
    cx = x+studio.level.shape[1]//2
    count = round((1440-cx)/177-.39)
    if (score < .87 or not 4 <= count <= 6 or abs(cx-(1440-(count+.39)*177)) > 13
            or abs(y-841) > 7):
        return None
    lv = ctrl.tier(gray, cx, y, count) or read_roman(gray, cx, y, studio.templates)
    button = bank.hit(gray, "upgrade") or bank.hit(gray, "max_level")
    value = read_counter(hd[798:834, 1536:1575]) if bank.hit(gray, "coin") else None
    if not lv or lv > 6 or WIDTH[lv-1] != count:
        lv = None
    return dict(t=round(t, 3), level=lv, width=count, gold=value, button=button)


def probe(cap, studio, ui, job, end, events):
    """Seek only near actual changes, and keep the observation stream untouched."""
    ctrl = Controls(ui.bank, ROI)
    hz = float(cap.get(cv2.CAP_PROP_FPS))
    if not math.isfinite(hz) or hz <= 0:
        raise ValueError("Video FPS unavailable")
    result = {}
    for event in events:
        if not event.get("from_level"):
            continue
        if not job["start"]-.05 <= event["before_s"] < event["after_s"] <= end+.05:
            raise ValueError("Upgrade evidence lies outside this preparation")
        a, z = event["before_s"], event["after_s"]
        reads = []
        # A visible upgrade confirmation can be left open for several seconds.
        intervals = [(a-1, z+3.7)] if z-a <= 8 else [(a-1, a+6.), (z-2., z+3.7)]
        for l, r in intervals:
            times = (round(i*1000/hz) for i in range(math.ceil((r-l)*hz)))
            for _, t, image in sparse(cap, l, times, job["start"], end):
                q = read_level(studio, ctrl, ui, image, t)
                if q:
                    reads.append(q)
        result[event["id"]] = reads
    return result


def _funds(rows):
    values = Counter(v["gold"] for v in rows if v.get("gold") is not None)
    return next((x for x, n in values.most_common(1) if n >= 2 and n*2 > sum(values.values())), None)


def _spans(rows):
    group = []
    for row in rows:
        if (type(row.get("level")) is not int or not 1 <= row["level"] <= len(WIDTH)
                or row["width"] != WIDTH[row["level"]-1]):
            continue
        if group and (group[-1]["level"] != row["level"] or row["t"]-group[-1]["t"] > .48):
            if len(group) >= 2 and group[-1]["t"]-group[0]["t"] >= .055:
                yield group
            group = []
        group.append(row)
    if len(group) >= 2 and group[-1]["t"]-group[0]["t"] >= .055:
        yield group


def resolve(event, rows):
    """Do not fill in levels on arithmetic alone, or trust the confirmation preview."""
    if any(x["t"] >= y["t"] for x, y in zip(rows, rows[1:])):
        raise ValueError("Upgrade checks need distinct increasing times")
    low, high = event["from_level"], event["to_level"]
    if not 1 <= low < high <= 6:
        return []
    spans = list(_spans(rows))
    result = []
    for level in range(low+1, high+1):
        options = []
        for a, z in zip(spans, spans[1:]):
            if (a[0]["level"] != level-1 or z[0]["level"] != level
                    or z[0]["t"]-a[-1]["t"] > 1.6
                    or z[0]["t"] < event["before_s"]-.9 or z[0]["t"] > event["after_s"]+.9):
                continue
            old = _funds(a[-6:])
            # The level numeral can change while the confirmation panel is
            # still visible. Wait for either a payment or the settled control.
            committed = []
            for i, v in enumerate(z):
                if v["t"]-z[0]["t"] > 3.55:
                    break
                stable = [q for q in z[i:i+6] if q["t"]-v["t"] <= .27]
                value = _funds(stable)
                paid = old is not None and value is not None and value < old
                if ((paid and value == v.get("gold")) or
                        (v.get("button") and sum(bool(m.get("button")) for m in stable) >= 2)):
                    committed.append((v, value, paid))
            if not committed:
                continue
            # Do not charge a later, unrelated purchase to an already settled
            # upgrade. The cash digit can trail the button by a few frames.
            paid = [m for m in committed if m[-1] and m[0]["t"]-committed[0][0]["t"] <= .35]
            v, gold, spent = (paid or committed)[0]
            # Returning to the old level is a cancelled confirmation.
            if any(s[0]["level"] < level and v["t"] < s[0]["t"] <= v["t"]+.85 for s in spans):
                continue
            options.append(dict(from_level=level-1, to_level=level,
                                before_s=a[-1]["t"], after_s=v["t"], t_s=v["t"],
                                old_width=WIDTH[level-2], width=WIDTH[level-1],
                                old_gold=old, gold=gold, paid=spent,
                                before_frames=len(a), after_frames=len(z)))
        if len(options) != 1 or (result and options[0]["t_s"] <= result[-1]["t_s"]):
            return []
        result.extend(options)
    return result
