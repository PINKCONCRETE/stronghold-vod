"""Optional local card templates for shop receipts. Never score price or availability."""
from __future__ import annotations

import cv2
import numpy as np

from .faces import Labels, decode_card
from .io import field_id


def _unit(a):
    centered = a.ravel()-a.mean()
    return centered/max(1., np.linalg.norm(centered))


def _feature(card):
    if card.shape != (222, 174, 3) or card.dtype != np.uint8:
        raise ValueError("Expected an upright 174 x 222 card")
    gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
    art = cv2.resize(gray[42:144, 18:156], (46, 34), interpolation=cv2.INTER_AREA).astype(np.float32)
    text = cv2.resize(gray[165:195, 40:160], (40, 10), interpolation=cv2.INTER_AREA).astype(np.float32)
    detail = art-cv2.GaussianBlur(art, (9, 9), 2)
    return np.concatenate([.72**.5*_unit(art), .28**.5*_unit(detail)]), _unit(text)


def supported(hit):
    # An isolated icon or a long, shared suffix can be misleading. Require both.
    return (hit["art"] >= .77 and hit["text"] >= .43 and hit["margin"] >= .16
            and (hit["art"] >= .84 or hit["text"] >= .60))


def _portrait(card):
    """Avoid the price, lower-right pointer trail and the bottom frost badge."""
    image = cv2.resize(card, (58, 74), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # Upper portrait, bond labels, class icon and the leading name characters.
    return tuple(_unit(m) for m in (gray[10:31, 19:51], gray[40:54, 3:21],
                                    gray[56:64, 3:13], gray[56:65, 14:27]))


def _portrait_supported(hit):
    return (hit["art"] >= .86 and hit["bonds"] >= .78 and hit["symbol"] >= .8
            and hit["text"] >= .76 and hit["margin"] >= .12
            and .52*hit["art"]+.18*hit["bonds"]+.14*hit["symbol"]+.16*hit["text"] >= .90)


def valid_label(row):
    """Revalidate visual evidence when reading a saved receipt or a split shop action."""
    category = row.get("via")
    if category not in ("icon", "portrait"):
        return True
    hit = row.get(category) or {}
    kind, check = ("item", supported) if category == "icon" else ("chess", _portrait_supported)
    try:
        return bool(row.get("name") and row.get("kind") == kind and hit.get("template") and check(hit))
    except (KeyError, TypeError, AttributeError):
        return False


class CardBank:
    """Use explicitly named local crops in the existing settings format.

    There is no self-enrolment. No names are inherited from adjacent cards,
    simulator pull rates, future frames or the current card's price.
    """
    def __init__(self, rows, names):
        bank = Labels(rows)
        if any(r["name"] not in names for r in bank.rows.values()):
            raise ValueError("Unknown label in item bank")
        items = [r for r in bank.rows.values() if names[r["name"]]]
        units = [r for r in bank.rows.values() if not names[r["name"]]]
        if not (items or units) or any(group and len({v["name"] for v in group}) < 2 for group in (items, units)):
            raise ValueError("Each included shop category needs at least two distinct labels")
        self.identity = field_id([items, units])
        self.names = np.array([v["name"] for v in items], dtype=str)
        self.keys = [v["id"] for v in items]
        if items:
            vectors = [_feature(cv2.resize(decode_card(v["png"]), (174, 222))) for v in items]
            self.art, self.text = [np.stack(v) for v in zip(*vectors)]
        self.units = np.array([v["name"] for v in units], dtype=str)
        self.portraits = [v["id"] for v in units]
        if units:
            vectors = [_portrait(decode_card(v["png"])) for v in units]
            self.descriptors = [np.stack(v) for v in zip(*vectors)]

    def match(self, card):
        if card.shape != (222, 174, 3) or card.dtype != np.uint8:
            raise ValueError("Expected an upright 174 x 222 card")
        item = self._item(card) if self.keys else None
        unit = self._unit(card) if self.portraits else None
        if not (item and unit):
            return item or unit

    def _unit(self, card):
        parts = np.stack([matrix @ vec for matrix, vec in zip(self.descriptors, _portrait(card))], axis=1)
        score = parts @ np.array([.52, .18, .14, .16], dtype=np.float32)
        i = int(score.argmax())
        name = str(self.units[i])
        margin = float(score[i]-score[self.units != name].max())
        hit = {k: round(float(v), 4) for k, v in zip(("art", "bonds", "symbol", "text"), parts[i])}
        hit.update(margin=round(margin, 4), template=self.portraits[i])
        if _portrait_supported(hit):
            return dict(name=name, kind="chess", via="portrait", portrait=hit)

    def _item(self, card):
        art, name = _feature(card)
        scores = self.art @ art
        index = int(np.argmax(scores))
        candidate = str(self.names[index])
        other = scores[self.names != candidate].max()
        hit = dict(art=round(float(scores[index]), 4), text=round(float(self.text[index] @ name), 4),
                   margin=round(float(scores[index]-other), 4), template=self.keys[index])
        if supported(hit):
            return dict(name=candidate, kind="item", via="icon", icon=hit)
        return None
