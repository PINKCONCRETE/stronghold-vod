"""Local, reusable shop crops. Visual similarity is never a human name label."""
from __future__ import annotations

import base64
from collections import Counter
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from .io import load, records, valid_id


def feature(card):
    """Keep art and lettering, excluding the slot border, price and frost badge."""
    crop = cv2.resize(card[12:64, 9:53], (18, 20), interpolation=cv2.INTER_AREA).astype(np.float32)
    crop -= crop.mean(axis=(0, 1), keepdims=True)
    return crop.ravel() / max(float(np.linalg.norm(crop)), 1e-6)


def encode_card(image):
    return base64.b64encode(cv2.imencode(".png", image)[1]).decode("ascii")


def decode_card(png):
    if not isinstance(png, str) or len(png) > 40000:
        raise ValueError("Expected a 58 x 74 PNG card")
    data = base64.b64decode(png, validate=True)
    if (data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:24] != b"IHDR\x00\x00\x00:\x00\x00\x00J"):
        raise ValueError("Expected a 58 x 74 PNG card")
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if im is None or im.shape != (74, 58, 3) or im.std() < 2:
        raise ValueError("Unreadable card")
    return im


def card_key(image):
    return hashlib.sha256(image.tobytes()).hexdigest()[:24]


def informative(image):
    # A dim empty slot, a featureless tint or a card in a white flash has no identity.
    return (image.shape == (74,58,3) and image.std() >= 2
            and image[12:64,9:53].std(axis=(0,1)).max() >= 4)


class Labels:
    """Only explicitly labelled examples can supplement the reader, and only on a miss."""
    def __init__(self, rows):
        if not isinstance(rows, list) or len(rows) > 4096:
            raise ValueError("Invalid reviewed cards")
        self.rows = {}
        vectors = []
        names = []
        for row in rows:
            image = decode_card(row["png"])
            key = card_key(image)
            name = row["name"]
            if (not informative(image) or key != row["id"] or key in self.rows
                    or not isinstance(name,str) or not 1 <= len(name.strip()) <= 120):
                raise ValueError("Invalid or duplicate card label")
            names.append(name.strip())
            vectors.append(feature(image))
            self.rows[key] = dict(id=key, name=names[-1], png=row["png"])
        self.names = np.array(names, dtype=str)
        self.vectors = np.array(vectors, np.float32)

    def lookup(self, image):
        if not self.rows:
            return None
        scores = self.vectors @ feature(image)
        i = scores.argmax()
        other = scores[self.names != self.names[i]].max(initial=-1.)
        if scores[i] >= .94 and scores[i] - other >= .05:
            return str(self.names[i])
        return None


class Unidentified:
    """A short-lived visual id allows tracking card changes without guessing their names."""
    def __init__(self):
        self.entries = []
        self.seen = Counter()

    def observe(self, image, t, slot, count=1):
        if not informative(image):
            return None
        v = feature(image)
        score, index = max(((float(v @ u), i) for i, (u, _) in enumerate(self.entries)),
                           default=(-1., -1))
        if score >= .94:
            row = self.entries[index][1]
        else:
            key = card_key(image)
            row = dict(id=key, png=encode_card(image), t=t, slot=slot)
            self.entries.append((v, row))
        self.seen[row["id"]] += count
        return row["id"]

    def repeated(self):
        return [dict(row, count=self.seen[row["id"]]) for _, row in self.entries
                if self.seen[row["id"]] >= 2]


def unresolved(batch):
    """Merge near duplicates across windows. Only expose crops from the selected batch."""
    if not batch:
        return []
    batch = Path(batch)
    bank = Unidentified()
    provenance = {}
    for window in records(batch / "windows.jsonl"):
        file = batch / "cache" / (valid_id(window["key"]) + ".faces.json")
        if not file.is_file():
            continue  # Pre-library scan.
        for row in json.loads(load(file)):
            im = decode_card(row["png"])
            if card_key(im) != row["id"]:
                raise ValueError("Corrupt unidentified card")
            key = bank.observe(im, row["t"], row["slot"], row["count"])
            provenance.setdefault(key, dict(game=window["game"], round=window["round"]))
    return sorted([dict(r, **provenance[r["id"]]) for r in bank.repeated()], key=lambda r: -r["count"])
