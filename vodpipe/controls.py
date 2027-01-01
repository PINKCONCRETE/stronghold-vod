"""Match fixed controls once per frame and reuse one pattern across moving card slots."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from .templates import FREE_LARGE, FREE_SMALL


BLOCKERS = {
    "battle": "battle", "folded": "folded", "unready": "waiting", "waiting": "waiting",
    "bounty_title": "bounty", "bounty_collapse": "bounty", "bounty_preview": "preview",
    "enemy_preview": "preview", "synergy": "synergy", "synergy_arrow": "synergy",
    "sale": "drag", "cancel_facing": "facing", "reserve_full": "full",
    "roster_full": "full", "equipment_full": "full", "range": "detail", "health": "detail",
}


@dataclass
class Reading:
    state: str = "shop"
    tier: int | None = None
    frozen: bool | None = None
    covers: tuple = ()
    capacity: str | None = None


class Controls:
    def __init__(self, bank, roi):
        self.bank = bank
        self.stable = [k for k in ("rest", "refresh", "collapse", "coin") if bank.has(k)]
        self.blockers = [k for k in BLOCKERS if bank.has(k)]
        self.has_alphabet = any(k in bank.geometry for k in FREE_LARGE+FREE_SMALL)
        self.shop = roi["shop"]

    def free_count(self, gray, x, y):
        """Read digits relative to the FREE anchor. Never classify a missing label as zero."""
        bank = self.bank

        def best(keys, left, top, width, height):
            box = (x+left, y+top, x+left+width, y+top+height)
            candidates = sorted(((bank.score(gray,k,box),k) for k in keys), reverse=True)
            score, key = candidates[0]
            if score < bank.threshold[key] or score-candidates[1][0] < .08:
                return None
            return int(key[-1])

        single = best(FREE_LARGE,75,6,13,19)
        tens = best(FREE_SMALL,71,8,9,15)
        ones = best(FREE_SMALL,80,8,9,15)
        if tens and ones is not None:
            return 10*tens+ones if single is None else None
        return single

    def _slot_region(self, key, index, n, dx, dy):
        # A single sample can originate in any column of the reference six-slot strip.
        x, y, right, bottom = self.bank.geometry[key][0]
        l,t,r,b = self.shop
        pitch = (r-l)/6
        offset = ((x+right)/2 - 378) % 177
        cx = round(r-(n-index)*pitch+dx+offset*pitch/177)
        cy = round(t+dy+((y+bottom)/2-798)*(b-t)/222)
        w = (right-x)//2+12
        h = (bottom-y)//2+15
        # The three zero-cost cards rise into the strip independently of LEVEL.
        # Only the zero-cost badge may search below the settled price position.
        travel = round(48*(b-t)/222) if key=="zero_cost" else 0
        return cx-w,cy-h,cx+w,cy+h+travel

    def slot(self, gray, key, index, n, dx, dy):
        return self.bank.has(key) and self.bank.hit(gray, key, self._slot_region(key, index, n, dx, dy))

    def reward_offset(self, gray):
        """Translate the row only when at least two zero-cost markers move together."""
        key = "zero_cost"
        if not self.bank.has(key):
            return None
        x, top, right, _ = self.bank.geometry[key][0]
        shifts = []
        for i in (3, 4, 5):
            left, y, r, bottom = self._slot_region(key, i, 6, 0, 0)
            # When another overlay closes the row can slide sideways. Keep
            # the extra horizontal search local to the aligned three-card read.
            score, point = self.bank.locate(gray, key, (left-12, y, r+12, bottom))
            if point and score >= self.bank.threshold[key]:
                expected = (left + r - (right - x)) / 2
                shifts.append((point[0] - expected, point[1] - top))
        if len(shifts) < 2:
            return None
        if np.ptp(shifts, axis=0).max() > 3:
            return 0, 0
        dx, dy = map(round, np.median(shifts, axis=0))
        return (dx if 3 <= abs(dx) <= 24 else 0, dy if 3 <= dy <= 48 else 0)

    def tier(self, gray, cx, y, n):
        # The same numeral is searched relative to LEVEL, never across all six slots.
        scores = []
        for i in range(1, 7):
            key = f"tier_{i}"
            if self.bank.has(key):
                score = self.bank.score(gray,key,(cx-38,y+18,cx+38,y+65))
                scores.append((score, i, self.bank.threshold[key]))
        if not scores:
            return None
        scores.sort(reverse=True)
        score, value, cutoff = scores[0]
        if score < cutoff or (len(scores)>1 and score-scores[1][0]<.06):
            return None
        return value if (4,5,5,6,6,6)[value-1] == n else None

    def frozen(self, gray):
        bank = self.bank
        a, b = (bank.score(gray,k) for k in ("freeze","unfreeze"))
        if a >= bank.threshold["freeze"] and a-b >= .10:
            return False
        if b >= bank.threshold["unfreeze"] and b-a >= .10:
            return True
        return None

    def inspect(self, frame, gray, cx, y, n, dx, dy):
        bank = self.bank
        # A pointer on one button is common. Do not reject a valid shop on that alone.
        if len(self.stable) >= 2:
            hits = sum(bank.hit(gray,k) for k in self.stable)
            if hits < max(2,len(self.stable)-1):
                return Reading("unstable")
        if bank.has("level") and not bank.hit(gray,"level",(cx-42,y-8,cx+42,y+38)):
            return Reading("unstable")
        # A bright upgrade sparkle outside the panel is not a settled offer.
        if cx >= 78 and y >= 20 and y+143 <= frame.shape[0]:
            rim = frame[y-20:y+143,cx-78:cx-62].astype(np.int16)
            sparks = (rim[:,:,2]>135) & (rim[:,:,2]-rim[:,:,1]>20) & (rim[:,:,0]>105)
            if sparks.mean() > .03 and (rim.min(axis=2)>135).mean() > .01:
                return Reading("upgrade_animation")
        zero = sum(self.slot(gray,"zero_cost",j,n,dx,dy) for j in range(n))
        if zero >= 2:
            return Reading("reward")
        covers = tuple(i for i in range(n) if self.slot(gray,"confirm",i,n,dx,dy)
                       or self.slot(gray,"confirm_text",i,n,dx,dy))
        limits = []
        for key in self.blockers:
            if BLOCKERS[key] == "full":
                score = bank.score(gray,key)
                if score >= bank.threshold[key]:
                    limits.append((score, key))
                continue
            if bank.hit(gray, key):
                # A buy prompt can open the unit detail panel. Retain the prompt as evidence.
                if covers and BLOCKERS[key] == "detail":
                    continue
                return Reading(BLOCKERS[key])
        # The three banners share an icon and much of their text. Do not let
        # dictionary order decide which type of purchase is blocked.
        limits.sort(reverse=True)
        capacity = limits[0][1] if limits else None
        if len(limits)>1 and limits[0][0]-limits[1][0] < .025:
            capacity = "unknown"
        state = "confirm" if covers else "full" if capacity else "shop"
        return Reading(state, self.tier(gray,cx,y,n), self.frozen(gray), covers, capacity)
