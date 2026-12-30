"""Read short, faded titles against earlier, independent anchors in this recording."""
from __future__ import annotations

from collections import defaultdict

import cv2
import numpy as np

from .prep_contacts import actions, window


def _stroke(image):
    image = image.astype(np.float32)
    return np.clip(image-cv2.GaussianBlur(image, (13, 13), 2.3)-4, 0, 100)


def _unit(x):
    return x.ravel()/max(1., float(np.linalg.norm(x)))


def signature(crop):
    if crop.dtype != np.uint8 or crop.shape != (93, 216):
        raise ValueError("Unexpected details panel")
    text = _stroke(crop[68:92, :193])
    return _unit(text), _unit(_stroke(crop[8:61, 9:60])), _unit(text[:, :39])


def supported(hit, item):
    # Many item upgrades share an icon and a long suffix. The leading
    # characters have to agree separately, even with no rival in the bank.
    return (hit["text"] >= (.93 if item else .84) and hit["icon"] >= .80
            and hit["first"] >= (.90 if item else .80) and hit["margin"] >= .10)


def complete(q, view, slots):
    """Resolve a single clipped suffix only if the independent title, sprite and hand agree."""
    from .prep_paths import stable
    if (q["action"] != "move" or q.get("verb") != "reorder" or q["proof"].get("name_frames") != 1
            or "brief_name" not in q["flags"] or len(q.get("name") or "") != 1 or not view.get("title")
            or view.get("letter")):
        return
    src, dst = q.get("origin"), q.get("dest")
    pre, post = view["before"], view["after"]
    press = view.get("press") or {}
    title = view["title"]
    name, hits = title["name"], title["hits"]
    pose, old = pre["names"].get(src, {}), slots.get(src, {})
    if (not src or not dst or not src.startswith("h") or not dst.startswith("h")
            or len(name) < 3 or not name.endswith(q["name"]) or len(hits) < 3
            or any(min(h["text"], h["icon"], h["first"]) < .87 or h["margin"] < .25 for h in hits)
            or press.get("slot") != src or len(press["times"]) < 3
            or not all(stable(side["times"]) for side in (pre, post, press))
            or pose.get("name") != name or not stable(pose["times"]) or old.get("name") != name
            or src in post["slots"] or dst in pre["slots"] or dst in slots
            or not old["tier"] or old["tier"] != pre["slots"].get(src) or old["tier"] != post["slots"].get(dst)
            or post["names"].get(dst, {}).get("name") not in (None, name)
            or q["proof"]["left"] != [src] or q["proof"]["right"] != [dst]):
        return
    return name


def category(q):
    return q["action"] in ("item_drag", "equip")


def _votes(bank, samples, item):
    templates = [(name, source, vectors) for name in sorted(bank) for source, vectors in bank[name]]
    if not templates or len(samples) < 2:
        return
    scores = [np.stack([v[i] for _, v in samples]) @ np.stack([v[i] for _, _, v in templates]).T
              for i in range(3)]
    combined = scores[0]+.24*scores[1]
    for i, (t, _) in enumerate(samples):
        j = int(combined[i].argmax())
        name, source, _ = templates[j]
        rival = max((float(combined[i, k]) for k, (other, _, _) in enumerate(templates)
                     if other != name), default=0.)
        match = dict(t=t, anchor=source, text=round(float(scores[0][i, j]), 4),
                     icon=round(float(scores[1][i, j]), 4), first=round(float(scores[2][i, j]), 4),
                     margin=round(float(combined[i, j])-rival, 4))
        if supported(match, item):
            yield name, match


def read(bank, samples, item):
    votes = list(_votes(bank, samples, item))
    if len(votes) < 2 or len({name for name, _ in votes}) != 1:
        return None
    hits = [hit for _, hit in votes]
    if not any(.045 <= b["t"]-a["t"] <= .23 for i, a in enumerate(hits) for b in hits[i+1:]):
        return None
    return dict(name=votes[0][0], hits=hits)


class PanelBook:
    """Only original, multi-frame reads become anchors. Never learn from an inferred title."""
    def __init__(self):
        self.last = None
        self.banks = [defaultdict(list), defaultdict(list)]

    def match(self, row, panels):
        current = row["source"], row["game"], row["round"]
        if self.last and (self.last[:2] != current[:2] or self.last[2]+1 != current[2]):
            self.banks = [defaultdict(list), defaultdict(list)]
        self.last = current
        events = [q for q in actions(row) if q["action"] in ("move", "drag", "item_drag", "equip")]
        if panels.keys()-{v["id"] for v in events}:
            raise ValueError("Unexpected title observation")
        result = {}
        last = row["start"]-.05
        for q in sorted(events, key=lambda v: v["t_s"]):
            ident = q["id"]
            a, z = window(q)
            if a < last-.002:
                raise ValueError("Overlapping title panels")
            last = z
            patches = panels.get(ident, [])
            times = [t for t, _ in patches]
            if times != sorted(set(times)) or any(not a-.05 <= t <= z+.05 for t in times):
                raise ValueError("Unexpected title timestamps")
            samples = [(t, signature(crop)) for t, crop in patches]
            item = category(q)
            bank = self.banks[item]
            known = q.get("name")
            if not known or q["proof"].get("name_frames", 0) < 2:
                check = read(bank, samples, item)
                if check and all(hit["anchor"]["t"] < a for hit in check["hits"]):
                    result[ident] = check
                continue
            hits = q["proof"].get("name_times", [])
            if len(hits) < 2:
                continue
            # Require another independently read frame with a matching badge.
            stable = []
            for t, vectors in samples:
                if not any(abs(t-h) <= .05 for h in hits):
                    continue
                if any(.06 <= abs(t-u) and float(vectors[0]@other[0]) >= .87 and
                       float(vectors[1]@other[1]) >= .84 for u, other in samples):
                    stable.append((dict(round=row["round"], id=ident, t=t), vectors))
            if len(stable) >= 2:
                bank[known] = (bank[known]+stable)[-6:]
        return result
