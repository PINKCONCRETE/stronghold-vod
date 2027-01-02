"""Private confirmation-card probes. Only re-open ambiguous or unnamed sales."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

import cv2
import numpy as np

from .board_context import index, pair
from .board_frames import sparse
from .digits import read_counter
from .io import field_id, load, records, save, valid_id
from .prep_icons import CardBank
from . import prep_payment
from .prep_receipts import describe, plan, validate, wanted
from .prep_scan import digest
from .rules import detect
from .vision import canonical, locate, ROI, Studio


def price(card):
    """The small numeral in the top-right badge, independent of the Roman tier."""
    b, g, r = cv2.split(card[7:31, 118:139].astype(np.int16))
    votes = Counter()
    for threshold in (102, 116, 130, 140, 152, 166, 180):
        # The same badge can be grey if a card has just become unaffordable.
        ink = ((r > threshold) & (g > .68*threshold) & (r-b > 35) |
               (np.minimum(np.minimum(b, g), r) > threshold+22) |
               (g > threshold) & (g-r > 15) & (b > r))
        number = read_counter(cv2.cvtColor(ink.astype(np.uint8)*255, cv2.COLOR_GRAY2BGR), free=True)
        if number and 1 <= number <= 9:
            votes[number] += 1
    if votes and 2*max(votes.values()) > sum(votes.values()):
        return votes.most_common(1)[0][0]
    return None


def _cos(a, b):
    x, y = a-a.mean(), b-b.mean()
    return float((x*y).sum()/max(1., np.linalg.norm(x)*np.linalg.norm(y)))


def _icon(card):
    gray = cv2.cvtColor(card[42:144, 18:156], cv2.COLOR_BGR2GRAY)
    patch = cv2.resize(gray, (46, 34), interpolation=cv2.INTER_AREA).astype(np.float32)
    return patch, patch-cv2.GaussianBlur(patch, (9, 9), 2)


def _title(card):
    gray = cv2.cvtColor(card[163:194, 10:164], cv2.COLOR_BGR2GRAY).astype(np.float32)
    letters = gray-cv2.GaussianBlur(gray, (13, 13), 2.)
    return letters[:, 31:], letters[:, :27]


def compare(slot, left, right):
    """Require distinct samples on both sides. A repeated frame cannot vote twice."""
    pre, post = [[(*_icon(c), *_title(c)) for c in cards] for cards in (left, right)]
    scores = []
    for i, (p, a, title, symbol) in enumerate(pre):
        if p.std() < 9:
            continue
        for j, (q, b, name, icon) in enumerate(post):
            if q.std() >= 9:
                scores.append((i, j, [_cos(p, q), _cos(a, b), _cos(title, name), _cos(symbol, icon)]))
    matches = [[min(x, y) for x, y in zip(u, v)] for i, j, u in scores for k, m, v in scores
               if i < k and j != m]
    def strength(t):
        return max(min(t[0]/.84, t[1]/.69), min(t[2]/.94, t[3]/.92))
    result = max(matches, key=strength, default=[0.]*4)
    return dict(slot=slot, matches=2 if matches else 0,
                **{k: round(v, 4) for k, v in zip(("art", "detail", "title", "symbol"), result)})


def strip(frame, n, studio):
    hd = canonical(frame)
    l, top, right, bottom = ROI["shop"]
    pitch = (right-l)/6
    dx, dy = 0, 0
    if studio is not None:
        x, y, score = locate(cv2.cvtColor(hd, cv2.COLOR_BGR2GRAY), studio.level, ROI["anchor"])
        dx = round(x+studio.level.shape[1]//2-(right-pitch*(n+.39)))
        dy = round(y-top-43)
        if score < .80 or abs(dx) > 13 or abs(dy) > 7:
            return None
        dx, dy = (dx if abs(dx) > 3 else 0), (dy if abs(dy) > 2 else 0)
    return [hd[top+dy:bottom+dy, x:x+174].copy()
            for x in (round(right-(n-i)*pitch)+dx for i in range(n))]


def _read(before, cards, slot, studio, bank=None):
    missing = [i for i, s in enumerate(before) if not s["cards"][slot].get("name")]
    result = [dict(price=price(p), name=None, via=None, kind=None) for p in cards]
    if bank:
        for i in missing:
            match = bank.match(cards[i])
            if match:
                result[i].update(match)
        missing = [i for i in missing if not result[i]["name"]]
    if studio and missing:
        large = [cards[i] for i in missing]
        small = [cv2.resize(p, (58, 74), interpolation=cv2.INTER_AREA) for p in large]
        for i, (name, via) in zip(missing, studio.cards(large, small), strict=True):
            if name:
                result[i].update(name=name, via=via, kind="item" if studio.names[name] else "chess")
    return result


def _changed(before, after, slot):
    for k, (a, b) in enumerate(zip(before[-1]["cards"], after[0]["cards"])):
        if k == slot or a["status"] != "offer" or b["status"] != "offer":
            continue
        if a.get("name") and a["name"] == b.get("name") or a.get("face") and a["face"] == b.get("face"):
            continue
        yield k


def observe(q, row, planned, get_cap, studio, bank=None):
    slot, before, after, middle = planned
    count = len(before[-1]["cards"])
    suspects = list(_changed(before, after, slot))
    observed = []
    for part in (before, after if suspects else []):
        if not part:
            continue
        offsets = [round(s["t"]*1000) for s in part]
        samples = []
        for ms, t, image in sparse(get_cap(), 0, offsets, row["start"]-.05, row["t"]+.001):
            cards = strip(image, count, studio)
            if cards is None or abs(t-ms/1000) > .002:
                return None
            samples.append(cards)
        if len(samples) != len(offsets):
            return None
        observed.append(samples)
    checks = [compare(k, [s[k] for s in observed[0]], [s[k] for s in observed[1]]) for k in suspects]
    data = _read(before, [s[slot] for s in observed[0]], slot, studio, bank)
    covers = [v["t"] for v in middle if len(v["cards"]) == count and v["cards"][slot]["status"] == "cover"]
    payment = []
    if ("interrupted_view" in q["flags"] or q["action"] == "uncertain" or
            any(sum(v["gold"] is not None for v in side[-4:]) < 2 for side in (before, after))):
        payment = prep_payment.sample(get_cap, row, q, covers)
    return describe(q, row, planned, data, checks, payment=payment)


class Reader:
    def __init__(self, shop, studio, controls, folder, *, ocr=True, cards=None, shop_font=None, shop_art=None):
        self.shop, self.folder = Path(shop), Path(folder)
        self.windows = index(records(self.shop/"windows.jsonl"))
        self.studio = Studio(studio, ocr=ocr, shop_font=shop_font, shop_art=shop_art) if studio else None
        if self.studio:
            self.studio.labels = controls.labels
            if any(v["name"] not in self.studio.names for v in controls.labels.rows.values()):
                raise ValueError("Unrecognized reviewed shop label")
        if cards and not self.studio:
            raise ValueError("A card bank requires a local dictionary via --studio")
        self.bank = CardBank(json.loads(load(cards))["cards"], self.studio.names) if cards else None
        modules = ("prep_counter", "prep_receipts", "prep_icons", "prep_payment", "rules", "board_frames", "board_geometry",
                   "vision", "digits", "faces")
        self.tag = field_id([controls.identity, self.studio.identity() if self.studio else None, ocr,
                             self.bank.identity if self.bank else None,
                             [digest(Path(__file__).with_name(k+".py")) for k in modules]])

    def read(self, row, get_cap):
        win = self.windows.get(pair(row))
        if not win or win["source"] != row["source"] or win["key"] != row["shop_key"]:
            raise ValueError("Shop and preparation receipts are from different passes")
        events = {q["id"]: q for q in row["actions"] if wanted(q, row)}
        if not events:
            return {}
        file = self.shop/"cache"/(valid_id(win["key"])+".jsonl")
        key = field_id([self.tag, row["key"], win, digest(file)])
        path = self.folder/(key+".json")
        if path.is_file():
            payload = json.loads(load(path))
            results = payload["receipts"]
            if (payload.get("key") != field_id([key, results]) or results.keys()-events.keys()):
                raise ValueError("Invalid receipt cache")
            return {k: validate(events[k], v, row) for k, v in results.items()}
        samples = records(file)
        if len(samples) != win["frames"]:
            raise ValueError("Incomplete shop window")
        raw = {q["id"]: q for q in detect(samples, win)}
        results = {}
        for k, q in events.items():
            if (k not in raw or any(raw[k].get(f) != q.get(f) for f in
                    ("action", "before_s", "t_s", "after_s", "before", "after", "slot", "name", "proof"))):
                raise ValueError("Receipt does not match raw shop evidence")
            planned = plan(q, samples)
            if not planned or planned[1][0]["t"] < row["start"]-.05 or planned[2][-1]["t"] > row["t"]:
                continue
            result = observe(q, row, planned, get_cap, self.studio, self.bank)
            if result:
                results[k] = result
        save(path, json.dumps(dict(key=field_id([key, results]), receipts=results), allow_nan=False))
        return results
