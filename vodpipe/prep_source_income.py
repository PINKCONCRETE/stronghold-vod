"""Read an income item's denomination separately from its observed wallet effect."""
from __future__ import annotations

import cv2
import numpy as np

from .prep_contacts import window
from .prep_payment import balance
from .vision import canonical, crop, ROI


def _blue(patch):
    b, g, r = cv2.split(patch.astype(np.float32))
    return np.maximum(np.minimum((b-r)*.8, g-r)-8, 0)


def templates(path):
    """Local arrays of reviewed 305 x 78 BGR effect panels with game attribution."""
    with np.load(path, allow_pickle=False) as data:
        games, amounts, panels = (data[k] for k in ("games", "amounts", "panels"))
        if (not len(games) or games.ndim != 1 or amounts.shape != games.shape
                or games.dtype.kind not in "iu" or amounts.dtype.kind not in "iu"
                or panels.shape != (len(games), 78, 305, 3) or panels.dtype != np.uint8
                or set(amounts.tolist()) != {1, 2}):
            raise ValueError("Invalid coin template bank")
        bank = []
        for game, amount, panel in zip(games, amounts, panels):
            icon, numeral = panel[32:48, 18:39], _blue(panel)[40:60, 162:177]
            if icon.std() < 5 or numeral.std() < 3:
                raise ValueError("Unreadable coin denomination")
            bank.append((int(game), int(amount), icon, numeral))
        return bank


def _vote(patch, bank, index):
    values = [max(float(cv2.matchTemplate(patch, r[index], cv2.TM_CCOEFF_NORMED).max())
                  for r in bank if r[1] == n) for n in (1, 2)]
    return [1+int(values[1] > values[0]), round(max(values), 3), round(abs(values[1]-values[0]), 3)]


def read(game, bank, frames, event):
    start, end = window(event)
    cues = [r for r in bank if r[0] != game]
    if {r[1] for r in cues} != {1, 2}:
        return
    hits = []
    for t, frame in frames:
        if max(start-.018, end-.17) <= t <= end+.01:
            patch = frame[390:468, 90:395]
            hits.append(dict(t=t, digit=_vote(_blue(patch)[38:62, 159:180], cues, 3),
                             icon=_vote(patch[30:50, 15:42], cues, 2)))
    return dict(games=sorted({r[0] for r in cues}), hits=hits)


def denomination(game, event, samples, *, independent=False):
    """Prefer agreement between icon and numeral on at least two frames."""
    if not samples or game in samples["games"] or not samples["games"]:
        return
    start, end = window(event)
    readings = samples["hits"]
    times = [r["t"] for r in readings]
    if (not times or times != sorted(set(times)) or times[0] < max(start-.018, end-.17)
            or times[-1] > end+.01):
        return
    icons, digits = {}, {}
    for r in readings:
        for k, target, minimum, margin in (("icon", icons, .68, .25), ("digit", digits, .86, .09)):
            n, score, diff = r[k]
            if n not in (1, 2) or not -1 <= score <= 1 or not 0 <= diff <= 2:
                return
            if score >= minimum and diff >= margin:
                target[r["t"]] = n
    if not icons or len(set(icons.values()) | set(digits.values())) != 1:
        return
    result = dict(value=next(iter(icons.values())), icons=sorted(icons), digits=sorted(digits))
    if len(icons.keys() & digits.keys()) >= 2 and max(icons)-min(icons) >= .03:
        return result
    if not independent or any(not .012 <= b-a <= .052 for a, b in zip(times, times[1:])):
        return
    # Only for a separately verified bench contact and an exact wallet gain.
    # A strong opposing read from either channel already vetoed the decision.
    strong_icons = [r["t"] for r in readings if r["icon"][1] >= .89 and r["icon"][2] >= .35]
    strong_digits = [r["t"] for r in readings if r["digit"][1] >= .92 and r["digit"][2] >= .13]
    if len(strong_icons) >= 4 and strong_icons[-1]-strong_icons[0] >= .09:
        return dict(result, cue="repeated_icon")
    if len(strong_digits) >= 3 and any(abs(t-u) <= .052 for t in strong_digits for u in icons):
        return dict(result, cue="repeated_digit")


def wallet(frames, event):
    start, end = window(event)
    return [[t, balance(crop(canonical(im), ROI["gold"]))] for t, im in frames
            if start-.48 <= t < start-.04 or end+.285 <= t <= end+.8]


def income(row, q, samples, amount, decisions):
    """Only a separately verified following paid refresh may split the right window."""
    from .prep_effects import income_change
    start, end = window(q)
    times = [t for t, _ in samples]
    if (not times or times != sorted(set(times)) or times[0] < max(row["start"], start-.48)
            or times[-1] > min(end+.8, row["t"]) or any(start-.04 <= t < end+.285 for t in times)):
        return
    follow = None
    for other in row["actions"]+row["automatic"]:
        if other["id"] == q["id"] or other["t_s"] < times[0]:
            continue
        low = min(window(other)[0], other.get("before_s") or other["t_s"])
        if low > times[-1]:
            continue
        record = decisions.get(other["id"], {})
        debit = record.get("debit")
        if (follow or other["action"] != "refresh" or record.get("status") != "active"
                or record.get("payment") != "paid" or not debit or debit["before"]-debit["after"] != 1
                or len(debit["times"]) != 4 or debit["times"] != sorted(set(debit["times"]))
                or not end+.3 <= debit["times"][0] < debit["times"][-1] <= times[-1]):
            return
        follow = dict(event=other["id"], **debit)
    left, right, spent = [], [], []
    for t, v in samples:
        if v is None:
            continue
        if type(v) is not int or v < 0:
            return
        if t < start:
            left.append((t, v))
        elif not follow or t <= follow["times"][1]:
            right.append((t, v))
        elif t >= follow["times"][2]:
            spent.append((t, v))

    def stable(group):
        return (len(group) >= 3 and len({v for _, v in group}) == 1
                and group[-1][0]-group[0][0] >= .055
                and all(.012 <= b[0]-a[0] <= .11 for a, b in zip(group, group[1:])))

    if (not stable(left) or not stable(right) or left[-1][0] < start-.22 or right[0][0] > end+.60
            or follow and (not stable(spent) or spent[0][1] != follow["after"] or right[-1][1] != follow["before"])):
        return
    old, new = left[-1][1], right[0][1]
    if amount:
        if new-old != amount["value"] or not income_change(row, q["name"], old, new):
            return
    elif new != old or follow:
        return
    return dict(before=old, after=new, times=[left[-1][0], right[0][0], right[-1][0]], refresh=follow)
