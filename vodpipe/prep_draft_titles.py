"""Match the visible labels on the six-card pre-shop panel using a local font."""
from __future__ import annotations

import json
import re

import cv2
import numpy as np

from .io import load


def _glyph(face, char):
    from PIL import Image, ImageDraw

    canvas = Image.new("L", (90, 86))
    ImageDraw.Draw(canvas).text((9, 6), char, font=face, fill=255, stroke_width=0 if char.isascii() else 3)
    raw = np.asarray(canvas)
    x, y, w, h = cv2.boundingRect(raw)
    if not w or not h:
        return None
    # The UI uses a proportional Latin face, even with a fixed pitch CJK font.
    width, height, top = {
        "“": (6, 6, 0), "”": (6, 6, 0), "·": (4, 4, 5), "，": (4, 4, 12),
        "W": (14, 12, 2), "M": (11, 12, 2),
    }.get(char, (9, 12, 2) if char.isascii() else (15, 15, 0))
    return cv2.resize(raw[y:y+h, x:x+w], (width, height), interpolation=cv2.INTER_AREA), top


def _render(name, pitch, glyph, compact=False):
    lines = [[]]
    x = 0.
    for i, c in enumerate(name):
        width = {"·": 9.4, "“": 7, "M": 13, "W": 16, "I": 5.46}.get(c, 10 if c.isascii() else pitch)
        # The card renderer may squeeze closing punctuation at a line break.
        if compact and c == "”":
            width = 6.5
        if x+width > (122 if compact else 120) or (
                not compact and name[i+1:i+2] == "”" and x+width+pitch > 117):
            if len(lines) == 2:
                return None
            lines.append([])
            x = 0.
        if c == "“" and x:
            x += 2
        lines[-1].append((x, c))
        x += width
    result = np.zeros((36, 141), np.uint8)
    for line, parts in enumerate(lines):
        y = 11 if len(lines) == 1 else 1+19*line
        for x, c in parts:
            left = 6+round(x+{"·": 2.5, "I": 1, "，": 3}.get(c, 0))
            if c == "I":
                result[y+2:y+14, left:left+3] = 255
            elif not c.isspace():
                part = glyph(c)
                if part is None:
                    return None
                image, top = part
                result[y+top:y+top+image.shape[0], left:left+image.shape[1]] = image
    return cv2.GaussianBlur(result, (3, 3), .73)


def _detail(gray):
    a = gray.astype(np.float32)
    return a-cv2.GaussianBlur(a, (13, 13), 1.9)


def _ink(gray):
    # Taken cards invert foreground/background. An overlay can shade only half a card.
    if np.median(gray[:, :4]) < 65:
        gray = np.maximum(0, 172-gray.astype(np.float32)*.66)
    bg = np.median(gray, axis=0).astype(np.float32)
    bg = cv2.morphologyEx(bg[None, :], cv2.MORPH_CLOSE, np.ones((1, 29), np.uint8))
    return np.clip(bg-gray.astype(np.float32), 0, 155)


def _numeral(ink):
    # Check the regular spacing of the vertical strokes separately from the name.
    length = ink[14:23, 81:103].mean(axis=0)
    if length.max() < 44:
        return None
    mask = np.pad((length > .57*length.max()).astype(np.int8), 1)
    starts, ends = np.flatnonzero(np.diff(mask) == 1), np.flatnonzero(np.diff(mask) == -1)
    if (1 <= len(starts) <= 3 and starts[0] <= 3 and ends[-1]-starts[0] <= 17
            and all(1 <= x <= 4 for x in ends-starts) and all(4 <= x <= 7 for x in np.diff(starts))):
        return "I"*len(starts)


def _ending(image, bank, ranked):
    """A shared prefix can dominate the score of a short equipment name.

    Compare the differing character at the alignment of the whole word.
    A wide full-word disagreement or an invisible ending is a rejection.
    """
    best, primary = ranked[0]
    if not re.fullmatch(r"[\u4e00-\u9fff]{3,7}", primary):
        return
    family = [(score, name) for score, name in ranked
              if len(name) == len(primary) and name[:-1] == primary[:-1]]
    if len(family) < 2:
        return
    if best < .60:
        return False
    others = [score for score, name in ranked if name[:-1] != primary[:-1]]
    close = []
    for score, name in family:
        peaks = []
        for pitch, p in zip((16., 16.36, 16.53), bank[name]):
            _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(image, p, cv2.TM_CCOEFF_NORMED))
            left = 3+round(pitch*(len(name)-1))
            symbol = p[10:27, left:left+15]
            if symbol.std() < 1:
                continue
            patch = image[y+8:y+29, x+left-2:x+left+17]
            peaks.append(float(cv2.matchTemplate(patch, symbol, cv2.TM_CCOEFF_NORMED).max()))
        if not peaks:
            return False
        close.append((max(peaks), score, name))
    (peak, whole, name), (runner, _, other) = sorted(close, reverse=True)[:2]
    if (peak < .50 or peak-runner < .09 or whole < .60 or best-whole > .06
            or others and whole-max(others) < .03):
        return False
    return dict(name=name, score=round(whole, 3), margin=round(peak-runner, 3), other=other,
                ending=round(peak, 3))


class DraftTitles:
    """Only compare names in the relevant panel. No user images are training targets."""

    def __init__(self, font, choices, items=None):
        from functools import lru_cache

        try:
            from PIL import ImageFont
        except ImportError as e:
            raise ValueError("Install the 'labels' extra to render --panel-font") from e
        cards = json.loads(load(choices))["cards"]
        pools = {k: cards[k] for k in ("bounty", "tactic")}
        if items:
            pools["store"] = json.loads(load(items)).values()
        face = ImageFont.truetype(str(font), 72)
        glyph = lru_cache(maxsize=None)(lambda c: _glyph(face, c))
        self.patterns = {}
        for key, rows in pools.items():
            bank = {}
            for name in sorted({v["name"] for v in rows if v.get("name")}):
                variants = [_render(name, pitch, glyph) for pitch in (16., 16.36, 16.53)]
                if "”·" in name:
                    variants.extend(_render(name, p, glyph, True) for p in (16., 16.36, 16.53))
                patterns = [_detail(v)[:, 3:124] for v in variants if v is not None and v.std() > 5]
                if patterns:
                    bank[name] = patterns
            if len(bank) < 2:
                raise ValueError(f"Need competing draft titles for {key}")
            self.patterns[key] = bank

    def read(self, panel, gray):
        bank = self.patterns.get(panel)
        if not bank or gray.shape != (36, 141) or gray.dtype != np.uint8:
            return None
        ink = _ink(gray)
        image = _detail(cv2.copyMakeBorder(ink, 2, 2, 0, 0, cv2.BORDER_CONSTANT))[:, :127]
        scores = []
        for name, patterns in bank.items():
            peak = max(float(cv2.matchTemplate(image, p, cv2.TM_CCOEFF_NORMED).max()) for p in patterns)
            scores.append((peak, name))
        ranked = sorted(scores, reverse=True)
        if panel == "store":
            refined = _ending(image, bank, ranked)
            if refined is not None:
                return refined or None
        (score, title), (second, other) = ranked[:2]
        margin = score-second
        numeral = re.fullmatch(r"悬赏·[\u4e00-\u9fff]{2}(I{1,3})", title) if panel == "bounty" else None
        if numeral:
            if score < .63 or margin < .016 or _numeral(ink) != numeral[1]:
                return None
        elif not ((score >= .60 and margin >= .03) or (score >= .54 and margin >= .13)):
            return None
        return dict(name=title, score=round(score, 3), margin=round(margin, 3), other=other)


def consensus(hits):
    """Do not vote through conflicts, duplicate frames, or a single glimpse."""
    good = [(t, v) for t, v in hits if v is not None]
    if (len({v["name"] for _, v in good}) != 1 or len(good) < 2 or good[-1][0]-good[0][0] < .13
            or any(a[0] >= b[0] for a, b in zip(good, good[1:]))):
        return None
    result = dict(name=good[0][1]["name"], times=[t for t, _ in good],
                  score=min(v["score"] for _, v in good), margin=min(v["margin"] for _, v in good))
    if all("ending" in v for _, v in good):
        result["ending"] = min(v["ending"] for _, v in good)
    return result


def panel_crops(image, hover):
    """A highlighted card rises by 16 px. Slots stay in screen order, including duplicates."""
    result = []
    for i in range(6):
        x = 453+277*(i%3)
        y = 173+240*(i//3)-(16 if i == hover else 0)
        result.append(cv2.cvtColor(image[y:y+36, x-105:x+36], cv2.COLOR_BGR2GRAY))
    return result


def before_pick(reader, panel, snapshots, rows, press):
    """Use only the continuous unmarked panel at or before the final confirm frame."""
    times = []
    for row in reversed(rows):
        t = row["t"]
        if t > press:
            continue
        if (row["panel"] != panel or row["marked"] or t not in snapshots
                or times and times[-1]-t > .22):
            break
        times.append(t)
    times.reverse()
    if len(times) < 2:
        return [None]*6
    recent = times[-4:]
    # An overlay can cover a card shortly before confirmation. Check the same
    # screen position earlier in the same panel, never a post-selection frame.
    earlier = times[:-4]
    if len(earlier) > 5:
        earlier = [earlier[round(x*(len(earlier)-1)/4)] for x in range(5)]
    choices = []
    for i in range(6):
        hits = [(t, reader.read(panel, snapshots[t][i])) for t in recent]
        match = consensus(hits)
        if not match and earlier:
            match = consensus([(t, reader.read(panel, snapshots[t][i])) for t in earlier]+hits)
        choices.append(match)
    return choices
