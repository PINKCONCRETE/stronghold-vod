"""Read a confirmed final-results portrait grid from registered BGR frames.

The local NPZ contains names (N x 2 Unicode, name and variant) and portraits
(N x 95 x 66 x 3 uint8 BGR aligned to the top left of a card). Results retain
duplicates and slot order. They provide no map coordinates or facing evidence.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile

import cv2
import numpy as np


# The two rows are staggered. Ignore the equipment strip below the portrait.
_SLOTS = tuple((round(left + 800*col/9), top)
               for left, top in ((781, 109), (767, 274)) for col in range(5))
_OFFSETS = tuple((u, v) for u in range(-3, 4) for v in range(-3, 4))
# Skip the upper-right promotion badge. Each position uses the same translation.
_PARTS = tuple((8+18*j, 5+30*i) for i in range(3) for j in range(3) if (i, j) != (0, 2))


def _load(path):
    try:
        data = np.load(path, allow_pickle=False)
        if not isinstance(data, np.lib.npyio.NpzFile):
            raise ValueError("Expected a portrait NPZ")
        with data:
            names, images = data["names"], data["portraits"]
    except (KeyError, EOFError, BadZipFile) as exc:
        raise ValueError("Invalid card archive") from exc
    if (names.ndim != 2 or names.shape[1] != 2 or names.dtype.kind != "U"
            or not len(names) or any(not label.strip() for label in names.flat)
            or images.shape != (len(names), 95, 66, 3) or images.dtype != np.uint8):
        raise ValueError("Expected N x 2 Unicode names and N x 95 x 66 x 3 uint8 BGR portraits")
    return np.char.strip(names), images


def _features(patches, size):
    data = np.stack([cv2.resize(p, size, interpolation=cv2.INTER_AREA) for p in patches])
    values = data.astype(np.float32)
    values -= values.mean(axis=(1, 2), keepdims=True)
    vectors = values.reshape(len(values), -1)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1.e-6)


def _empty(frame, x, y):
    """An empty slot has a dim diagonal slash. A blank frame cannot pass."""
    patch = frame[y+16:y+79, x+11:x+60]
    mean = patch.mean()
    if not (38 < mean < 78 and 1 < patch.std() < 15):
        return False
    dy = np.arange(26, 59)
    dx = 74-dy
    slash = np.stack([frame[y+dy, x+dx+d].mean(1) for d in range(-5, 6)])
    return bool((slash.max(0) > mean+9).mean() > .65)


def _combine(slot, votes):
    usable = [v for v in votes if not v["duplicate"]]
    empty = len(usable) >= 2 and all(v["empty"] for v in usable)
    accepted = [v for v in usable if v["accepted"]]
    names = {v["accepted"] for v in accepted}
    name, reason = None, "insufficient"
    if empty:
        reason = "empty"
    elif len(names) > 1 or (accepted and any(v["empty"] for v in usable)):
        reason = "conflict"
    elif len(accepted) >= 2 and any(v["method"] == "portrait" for v in accepted):
        name = accepted[0]["accepted"]
        reason = "confirmed"
    return dict(slot=slot, name=name, empty=empty, reason=reason, votes=votes)


class CardReader:
    """A local portrait bank reused across result screens, independent of gameplay."""

    def __init__(self, path: Path):
        self.names, self.images = _load(path)
        self.templates = _features(self.images[:, 23:77, 10:61], (24, 25))
        self.parts = None

    def _rank(self, scores):
        # Keep the best registration of each variant, then find a *different*
        # identity. A costume of the winner is not its runner-up.
        peaks = scores.max(0)
        i = int(peaks.argmax())
        name, skin = self.names[i].tolist()
        others = np.flatnonzero(self.names[:, 0] != name)
        j = int(others[peaks[others].argmax()]) if others.size else None
        offset = int(scores[:, i].argmax())
        score = float(peaks[i])
        second = str(self.names[j, 0]) if j is not None else None
        gap = score-float(peaks[j]) if j is not None else 0.
        return dict(top=name, skin=skin, second=second, score=round(score, 5),
                    gap=round(gap, 5), offset=list(_OFFSETS[offset])), i, offset

    def _blocks(self, frame, x, y):
        """Check visible fragments when a cursor covers part of the face."""
        if self.parts is None:
            self.parts = [_features(self.images[:, t:t+27, l:l+18], (9, 13)) for l, t in _PARTS]
        layers = []
        for (l, t), templates in zip(_PARTS, self.parts):
            patches = (frame[y+t+v:y+t+v+27, x+l+u:x+l+u+18] for u, v in _OFFSETS)
            layers.append(_features(patches, (9, 13)) @ templates.T)
        scores = np.stack(layers)
        result, i, offset = self._rank(np.sort(scores, axis=0)[-5:].mean(0))
        good = [xy for xy, score in zip(_PARTS, scores[:, offset, i]) if score >= .70]
        spread = min(len({xy[axis] for xy in good}) for axis in (0, 1))
        return dict(**result, count=len(good), spread=spread)

    def _vote(self, frame, x, y):
        if _empty(frame, x, y):
            return dict(empty=True, top=None, second=None, score=None, gap=None,
                        method="empty", accepted=None)
        patches = (frame[y+23+v:y+77+v, x+10+u:x+61+u] for u, v in _OFFSETS)
        fit, _, _ = self._rank(_features(patches, (24, 25)) @ self.templates.T)
        passed = fit["score"] >= .77 and fit["gap"] >= .12
        method = "portrait"
        if not passed and fit["score"] >= .50:
            parts = self._blocks(frame, x, y)
            fit["blocks"] = parts
            method = "blocks"
            passed = (parts["top"] == fit["top"] and parts["skin"] == fit["skin"]
                      and parts["score"] >= .85 and parts["gap"] >= .15
                      and parts["count"] >= 5 and parts["spread"] >= 2)
        return dict(**fit, empty=False, method=method, accepted=fit["top"] if passed else None)

    def read(self, frames):
        """Read one result screen. Provide at least two independently decoded times.

        Each vote is indexed in input order. Repeated identical frames contribute
        once. A block match alone never labels a slot, even on several frames.
        """
        if len(frames) < 2:
            raise ValueError("Need at least two result frames")
        seen = {}
        columns = [[] for _ in _SLOTS]
        for index, frame in enumerate(frames):
            if (not isinstance(frame, np.ndarray) or frame.shape != (720, 1280, 3)
                    or frame.dtype != np.uint8):
                raise ValueError("Expected registered 1280 x 720 uint8 BGR frames")
            signature = sha256(np.ascontiguousarray(frame)).digest()
            duplicate = signature in seen
            if not duplicate:
                seen[signature] = [self._vote(frame, x, y) for x, y in _SLOTS]
            for column, vote in zip(columns, seen[signature]):
                column.append(dict(**vote, index=index, duplicate=duplicate))
        return [_combine(slot, column) for slot, column in enumerate(columns, 1)]
