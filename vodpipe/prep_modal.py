"""Rejoin a three-card panel split by the map preview in a preparation phase."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from .board_frames import sparse


@lru_cache(maxsize=1)
def _cross():
    mask = np.zeros((34, 34), np.uint8)
    for a, b in ((6, 27), (27, 6)):
        cv2.line(mask, (a, 6), (b, 27), 255, 6, cv2.LINE_AA)
    return mask


def control(im, t):
    """Match only the close button in a registered 1280 × 720 frame."""
    region = cv2.cvtColor(im[14:58, 1131:1176], cv2.COLOR_BGR2GRAY)
    mask = _cross()
    scores = cv2.matchTemplate(region, mask, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    patch = region[y:y+34, x:x+34]
    contrast = patch[mask > 240].mean()-patch[mask < 5].mean()
    return dict(t=round(t, 3), score=round(score, 3), contrast=round(contrast), x=x, y=y)


def _pairs(row):
    offers = sorted((v for v in row["actions"] if v["action"] in ("reward", "reward_window")),
                    key=lambda v: v["before_s"])
    for a, b in zip(offers, offers[1:]):
        if (a["action"] == "reward_window" and b["action"] == "reward"
                and a.get("kind_of_card") == b.get("kind_of_card") == "chess"
                and a.get("options") == b.get("options") and len(a.get("options", ())) == 3
                and all(a["options"]) and len(set(a["options"])) == 3
                and not a.get("name") and a.get("slot") is None
                and set(a["flags"]) == {"selection_unseen", "offer_not_cleared"}
                and not a["proof"].get("covers") and not a["proof"].get("cleared")
                and not b.get("parent") and not b["flags"] and b["proof"].get("cleared")
                and b["proof"].get("covers") and b["proof"]["covers"][-1] == b["t_s"]
                and b.get("slot") in range(3) and b["name"] == b["options"][b["slot"]]
                and b.get("reason") in ("unbound_chess_offer", "insufficient_copies")
                and all(v["proof"].get("frames", 0) >= 3 for v in (a, b))
                and 1.2 < b["before_s"]-a["t_s"] <= 25.
                and not any(a["t_s"] < e["t_s"] <= b["before_s"] for e in row["actions"]+row["automatic"])):
            yield a, b


def _continuous(times):
    return len(times) >= 3 and all(.03 <= b-a <= .17 for a, b in zip(times, times[1:]))


def _valid(a, b, reading):
    start, end = a["t_s"], b["before_s"]
    old, new = reading["old"], reading["new"]
    checks = reading["controls"]
    if (reading["left"] != a["id"] or not _continuous(old) or not _continuous(new)
            or not a["before_s"] <= old[0] < old[-1] == start
            or not end == new[0] < new[-1] < b["proof"]["covers"][0]
            or not _continuous([start, *reading["hidden"], end]) or len(checks) < 5
            or abs(checks[0]["t"]-old[-2]) > .025 or abs(checks[-1]["t"]-new[1]) > .025
            or any(v["score"] > .49 for v in (checks[0], checks[-1]))):
        return False
    # Both edges fade and the cursor can cover the button just before it closes.
    inside = checks[1:-1]
    return (.21 <= inside[0]["t"]-start <= .32 and .55 <= end-inside[-1]["t"] <= .86
            and all(.12 <= y["t"]-x["t"] <= .30 for x, y in zip(inside, inside[1:]))
            and all(.74 <= v["score"] <= 1. and v["contrast"] >= 70
                    and abs(v["x"]-6) <= 2 and abs(v["y"]-5) <= 2 for v in inside))


def collect(row, rows, get_cap):
    result = {}
    for a, b in _pairs(row):
        start, end = a["t_s"], b["before_s"]
        previous = [v for v in rows if a["before_s"] <= v["t"] <= start][-3:]
        returning = [v for v in rows if end <= v["t"] < b["proof"]["covers"][0]][:3]
        gap = [v for v in rows if start < v["t"] < end]
        if (len(previous) != 3 or len(returning) != 3
                or any(v.get("reward") != a["options"] or v.get("mode") != "open" for v in previous+returning)
                or any(v.get("mode") != "other" or v.get("reward") or v.get("drag") for v in gap)):
            continue
        old = [v["t"] for v in previous]
        new = [v["t"] for v in returning]
        offsets = [round((old[-2]-start)*1000), *range(260, round((end-start)*1000)-580, 240),
                   round((new[1]-start)*1000)]
        checks = [control(im, t) for _, t, im in sparse(get_cap(), start, offsets, old[0], new[-1])]
        reading = dict(left=a["id"], old=old, new=new, hidden=[v["t"] for v in gap], controls=checks)
        if _valid(a, b, reading):
            result[b["id"]] = reading
    return result


def validate(row, readings):
    eligible = {b["id"]: (a, b) for a, b in _pairs(row)}
    for ident, reading in readings.items():
        if ident not in eligible or not _valid(*eligible[ident], reading):
            raise ValueError("Unverified three-card offer after a map preview")
