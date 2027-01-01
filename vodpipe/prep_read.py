"""Independent preparation observations from the local recording, in video time."""
from __future__ import annotations

import cv2
import numpy as np

from .board_frames import BoardUI, standings
from .controls import Controls
from .digits import read_counter
from .vision import ROI, canonical, image_delta, locate, read_roman


def _rank_hits(gray, templates, y, height=5):
    band = gray[y-9-height:y+9+height, 115:1010]
    scores = np.stack([cv2.matchTemplate(band, p, cv2.TM_CCOEFF_NORMED) for p in templates])
    best = scores.max(axis=(0, 1))
    peaks = cv2.dilate(best[None], np.ones((1, 27), np.uint8))[0]
    for x in np.flatnonzero((best >= .68) & (best >= peaks)):
        rank = int(scores[:, :, x].max(1).argmax())+1
        yield int(x)+124, rank, round(float(best[x]), 3)


def positions(image, ranks, boss):
    """Roman cost plaques, never elite status. Returned hand indices are zero based."""
    mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    hits = []
    for j, y in enumerate((132, 180, 235, 292, 410)):
        band = [(x, rank, score, False) for x, rank, score in _rank_hits(mono, ranks, y)]
        if j < 4:
            # A raised tile and a ground tile have the same screen column.
            # Keep the physical height with the badge for later pose matching.
            raised = y-(13, 14, 14, 15)[j]
            band.extend((x, rank, score, True) for x, rank, score in _rank_hits(mono, ranks, raised, 4)
                        if score >= .76)
        hits.append(band)
    # Boss shops center the two maps separately. Score the whole rail and the
    # floor before interpreting an individual badge. Reject unsupported shifts.
    layouts = [(8, 8), (38, 34)] if boss else [(0, 0)]
    fits = []
    for hand, board in layouts:
        slots = {}
        for j, row in enumerate(hits):
            step = (61.4, 64.8, 67.0, 69.8, 76.8)[j]
            origin = 194.5+hand if j == 4 else (586, 584, 583, 581)[j]+board-5*step
            for x, rank, score, high in row:
                i = round((x-origin)/step)
                if not 0 <= i < 10 or abs(x-origin-i*step) > (3 if j == 4 else 6):
                    continue
                key = f"h{i}" if j == 4 else f"{i},{12-j}"
                if key not in slots or score > slots[key][2]:
                    slots[key] = [rank, x, score, high]
        fits.append(slots)
    fits.sort(key=len, reverse=True)
    if len(fits) > 1 and len(fits[0]) <= len(fits[1]):
        return {}
    return fits[0]


def read_cues(file):
    """Locally cropped HUD glyphs, on a 1280 x 720 registered view."""
    with np.load(file, allow_pickle=False) as z:
        expected = {"ranks": (6, 18, 18), "sell": (46, 56)}
        out = {}
        for key, shape in expected.items():
            v = z[key]
            if v.dtype != np.uint8 or v.shape != shape or any(p.std() < 5 for p in v.reshape(-1, *shape[-2:])):
                raise ValueError(f"Bad prep cue {key}")
            out[key] = v
        return out


def face_prompt(image, bank):
    """Locate the moving red direction-cancel button, not the cursor."""
    if not bank.has("cancel_facing"):
        return None
    x, y, right, bottom = bank.geometry["cancel_facing"][1]
    best = None
    for template in bank.active["cancel_facing"]:
        scores = cv2.matchTemplate(image[y:bottom, x:right], template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (u, v) = cv2.minMaxLoc(scores)
        if best is None or score > best[0]:
            best = (score, round((u+x+template.shape[1]/2)/1.35),
                    round((v+y+template.shape[0]/2-54)/1.35))
    if best and best[0] >= bank.threshold["cancel_facing"]-.025:
        return list(best[1:])
    return None


def sale_popup(image, template):
    """Context-menu sale above one unit, independent of the global drag target."""
    panel = cv2.cvtColor(image[82:435, 127:1130], cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(panel, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score >= .85:
        return [x+155, y+105]


def mode_of(own, waiting, active):
    return "waiting" if own and waiting else "open" if own and active else "other"


class PrepReader:
    def __init__(self, bank, reader, board, cues):
        self.bank = bank
        self.studio = reader
        self.ui = BoardUI(board/"emblems.npz", bank)
        self.cues = cues
        self.controls = Controls(bank, ROI)
        self.previous = {}

    def _reward(self, hd, gray, t):
        # All slot indices below are local to the rightmost three cards.
        offset = self.controls.reward_offset(gray)
        if offset is None:
            return None
        dx, dy = offset
        offers = []
        for i in range(3):
            x = 909+i*177+dx
            large = hd[798+dy:1020+dy, x:x+174]
            small = cv2.resize(large, (58, 74), interpolation=cv2.INTER_AREA)
            if (self.studio.sf.is_confirmation(small)
                    or self.controls.slot(gray, "confirm", i+3, 6, dx, dy)
                    or self.controls.slot(gray, "confirm_text", i+3, 6, dx, dy)):
                offers.append("#")
                continue
            # Cache the body of the card. Never reuse a name after a new offer.
            body = cv2.cvtColor(small[10:67, 4:54], cv2.COLOR_BGR2GRAY)
            prev = self.previous.get(i)
            if prev and t-prev[0] < .65 and image_delta(body, prev[1]) < 5 and prev[2]:
                name = prev[2]
            else:
                name, _ = self.studio.cards([large], [small])[0]
                self.previous[i] = (t, body, name)
            offers.append(name)
        return offers

    def observe(self, image, t, boss=False, *, plaques=True):
        hd = canonical(image, "canvas_16x9")
        g = cv2.cvtColor(hd, cv2.COLOR_BGR2GRAY)
        b = self.bank
        row = dict(t=round(t, 3), mode="other")
        if not b.hit(g, "rest") or self.ui.spectator(image):
            return row
        waiting = b.hit(g, "unready") and b.hit(g, "waiting")
        row["mode"] = mode_of(True, waiting, b.hit(g, "ready"))
        if row["mode"] != "open":
            return row
        if b.hit(g, "coin"):
            row["gold"] = read_counter(hd[798:834, 1536:1575])
        drag = b.hit(g, "sale")
        detail = b.hit(g, "range") or b.hit(g, "health")
        if drag or detail:
            if drag:
                # Red equipment bin and gold operator sale zone share an outline.
                _, green, red = image[653:674, 1095:1195].mean((0, 1))
                row["drag"] = "item" if red > 2.2*green else "chess"
                if row["drag"] == "chess":
                    row["direction"] = face_prompt(g, b)
            elif self.cues:
                popup = sale_popup(image, self.cues["sell"])
                if popup:
                    row["popup"] = popup
            if drag or row.get("popup"):
                row["panel"] = True
                if self.studio.ocr:
                    (label, score), = self.studio.read([image[215:241, 75:302]])
                    name = self.studio.sf.canonical_name(label)
                    if score >= .89 and name in self.studio.names:
                        row["name"] = name
                        row["name_score"] = round(float(score), 3)
        if drag or not b.hit(g, "collapse") or not b.hit(g, "level"):
            return row
        row["shop"] = True
        reward = self._reward(hd, g, t)
        if reward:
            row["reward"] = reward
        elif self.controls.slot(g, "zero_cost", 5, 6, 0, 0):
            row["last_free"] = True
        if detail or standings(image) or self.ui.blocked(g):
            return row
        x, y, score = locate(g, self.studio.level, ROI["anchor"])
        cx = x+self.studio.level.shape[1]//2
        count = round((1440-cx)/177-.39)
        if score >= .85 and 4 <= count <= 6:
            level = self.controls.tier(g, cx, y, count) or read_roman(g, cx, y, self.studio.templates)
            if level and level <= 6 and (4, 5, 5, 6, 6, 6)[level-1] == count:
                row.update(level=level, width=count)
        if self.cues and plaques:
            row["slots"] = positions(image, self.cues["ranks"], boss)
        return row
