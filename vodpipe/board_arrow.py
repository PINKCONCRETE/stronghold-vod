"""Optional facing evidence from an already locked, folded preparation view."""

from __future__ import annotations

import math

import cv2
import numpy as np

from .board_geometry import _wedge
from .board_prep import MIN_TEXTURE, _check_image, _descriptor, _texture, locate
from .poses import HEIGHT, WIDTH, X, Y


def _badge(patch, dx, dy, scale, direction):
    # An orange VI on the next unit's black square can occupy the same area
    # as a partial side arrow. Look for the dark interior around the fit.
    side = -1 if direction == "左" else 1
    cx = round(X + dx + side*30*scale)
    cy = round(Y + dy - 15*scale)
    local = patch[cy-15:cy+15, cx-15:cx+15]
    dark = (cv2.cvtColor(local, cv2.COLOR_BGR2GRAY) < 55).astype(np.float32)
    box = cv2.boxFilter(dark, cv2.CV_32F, (15, 15))[7:-7, 7:-7]
    return float(box.max()) >= .47


def _fit(patch, scale):
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    ink = cv2.inRange(hsv, (12, 154, 94), (23, 255, 255)).astype(np.float32)/255
    fits = []
    for side in ("右", "左", "上", "下"):
        (l, t, r, b), kernel, xx, yy = _wedge(scale, side)
        # The kernel has a three-pixel surround. Search another seven
        # pixels because the projected foot drifts towards the board edges.
        scores = cv2.matchTemplate(ink[t-10:b+10, l-10:r+10], kernel, cv2.TM_CCORR)
        _, peak, _, (u, v) = cv2.minMaxLoc(scores)
        dx, dy = u-7, v-7
        on = ink[yy+dy, xx+dx] > 0
        axis = xx-X if side in ("上", "下") else yy-Y+15*scale
        arms = [int(((axis < -5*scale) & on).sum()), int(((axis > 5*scale) & on).sum())]
        fits.append(dict(top=side, score=round(max(0., peak), 3), offset=[dx, dy],
                         arms=arms, pixels=int(on.sum()),
                         extent=int(np.ptp(axis[on])) if on.any() else 0))
    fits.sort(key=lambda q: -q["score"])
    best, other = fits[:2]
    side, score = best["top"], best["score"]
    gap = round(score-other["score"], 3)
    dx, dy = best["offset"]
    arms = min(best["arms"])
    if side == "上":
        # Usually hidden by the actor. Never infer up from an absent side arrow.
        valid = (score >= .48 and gap >= .16 and abs(dx) <= 4
                 and arms >= max(8, 12*scale**2))
    elif side == "下":
        valid = score >= .36 and gap >= .14 and arms >= max(7, 10*scale**2)
    else:
        valid = (score >= .45 and gap >= .16 and arms >= 8*scale**2
                 and best["pixels"] >= 50*scale**2 and best["extent"] >= 14*scale
                 and not _badge(patch, dx, dy, scale, side))
    passed = bool(valid and abs(dy) <= 5)
    return dict(**best, gap=gap, runner_up=other["top"], passed=passed,
                direction=side if passed else None)


def prep_pointer(prep_frames, cell: str, high: bool = False) -> dict:
    """Read the local arrow on a registered cell, without consulting battle votes.

    Use the same ordered (absolute seconds, BGR frame, mode) inputs as PrepMatcher.
    Only a pair in the last continuous folded view counts. Every frame in that
    pair must retain actor texture. A later team fade cannot cast a vote.
    """
    x, y, z = locate("folded", cell, high)
    scale = round(.93*z, 4)
    votes = []
    previous = None
    start = 0
    for t, image, mode in prep_frames:
        t = float(t)
        if not math.isfinite(t) or t < 0 or (votes and votes[-1]["t"] > t):
            raise ValueError("Expected chronological non-negative timestamps")
        if votes and votes[-1]["t"] == t:
            continue
        vote = dict(t=t, mode=mode, xy=None, texture=None, delta=None, direction=None,
                    passed=False, top=None, score=0., gap=0.)
        if mode not in ("shop", "folded", "skip"):
            raise ValueError("Expected shop, folded or skip")
        if mode != "folded":
            votes.append(vote)
            start, previous = len(votes), None
            continue
        _check_image(image)
        if votes and t-votes[-1]["t"] > .400001:
            start, previous = len(votes), None
        vote["xy"] = [x, y]
        vote["texture"] = _texture(image, x, y, z)
        desc = _descriptor(image, x, y, z)
        if previous is not None:
            vote["delta"] = round(float(cv2.absdiff(desc, previous).mean()), 2)
        previous = desc
        if vote["texture"] >= MIN_TEXTURE:
            vote.update(_fit(image[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH], scale))
        votes.append(vote)

    def result(reason, facing=None, pair=None):
        return dict(facing=facing, pair=pair or [], votes=votes, reason=reason)

    active = votes[start:]
    if len({v["direction"] for v in active if v["passed"]}) > 1:
        return result("direction_conflict")
    first = None
    for vote in active:
        if not vote["passed"]:
            first = None
            continue
        if (first is None or vote["delta"] > 17.5 or vote["t"]-first["t"] > .400001
                or max(abs(i-j) for i, j in zip(first["offset"], vote["offset"])) > 4):
            first = vote
        elif vote["t"]-first["t"] >= .099999:
            return result("stable", first["direction"], [first["t"], vote["t"]])
    return result("insufficient_evidence" if active else "no_folded_view")
