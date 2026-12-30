"""Optional small silhouette or accessory templates for crowded cells.

Templates live beside the private pose bank. The detector cannot look up a
video, round number, grid position or past guess when selecting a template.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

import cv2
import numpy as np

from .concealment import paired
from .poses import _SCALES


def feature(image, channel):
    if channel == "gray":
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    b, g, r = cv2.split(image.astype(np.float32))
    if channel == "red":
        return (np.clip((r-g)*.47+(r-b)*.53, 20, 80)-20).astype(np.uint8)
    if channel == "contrast":
        dark = np.clip((120-(b+g+r)/3)/70, 0, 1)
        red = np.clip((r-np.maximum(b, g)-18)/80, 0, 1)
        blue = np.clip((np.minimum(b, g)-r-20)/75, 0, 1)
        return cv2.GaussianBlur(cv2.merge((dark, red, blue)), (3, 3), .65)
    if channel == "weights":
        dark = np.clip((110-(b+g+r)/3)/57, 0, 1)
        red = np.clip((r-np.maximum(b, g)-14)/70, 0, 1)
        blue = np.clip((b-r-10)/75, 0, 1)*np.clip((g-r)/40, 0, 1)
        return cv2.GaussianBlur(cv2.merge((dark, red, blue)), (3, 3), .60)
    raise ValueError("Unknown detail channel")


@dataclass(frozen=True)
class Detail:
    label: str
    kind: str
    channel: str
    offset: tuple
    search: tuple
    scale: float
    cutoff: float


def _parse(row, image, names):
    spec = Detail(**row)
    if (not isinstance(spec.label, str) or not spec.label.strip() or len(spec.label) > 100
            or spec.kind not in ("operator", "review")
            or (spec.kind == "operator" and spec.label not in names)
            or len(spec.search) != 2 or len(spec.offset) != 2
            or not all(type(v) is int and 0 <= v <= 24 for v in spec.search)
            or not all(type(v) is int and -110 <= v <= 80 for v in spec.offset)
            or not (.55 if spec.kind == "operator" else .65) <= spec.cutoff <= 1
            or not .7 <= spec.scale <= 1.3 or image.ndim not in (2, 3)
            or not 8 <= image.shape[0] <= 110 or not 8 <= image.shape[1] <= 110):
        raise ValueError("Invalid detail definition")
    if spec.channel in ("contrast", "weights"):
        good = image.ndim == 3 and image.shape[2] == 3 and image.dtype == np.float32
    else:
        good = spec.channel in ("gray", "red") and image.ndim == 2 and image.dtype == np.uint8
    if not good or not np.isfinite(image).all() or image.std() < 1e-6:
        raise ValueError("Invalid detail template")
    return spec


def _variants(spec, template, row):
    for gain in (.94, 1., 1.06):
        scale = _SCALES[row]*gain/spec.scale
        interpolation = cv2.INTER_LINEAR if spec.channel in ("contrast", "weights") else cv2.INTER_AREA
        stamp = cv2.resize(template, None, fx=scale, fy=scale, interpolation=interpolation)
        if spec.channel == "weights":
            stamp /= scale**2
        left, top = (round(v*scale) for v in spec.offset)
        yield left, top, stamp, False
        yield -left-stamp.shape[1], top, stamp[:, ::-1].copy(), True


class Details:
    def __init__(self, path, names):
        self.refs = []
        self.groups = {}
        self.outlines = {}
        outlines = path.with_name("silhouettes.npz")
        if not path.exists():
            if outlines.exists():
                raise ValueError("Silhouettes require a matching detail bank")
            return
        with np.load(path, allow_pickle=False) as z:
            rows = json.loads(str(z["manifest"].item()))
            if not isinstance(rows, list) or len(rows) > 64:
                raise ValueError("Invalid detail manifest")
            for i, row in enumerate(rows):
                image = z[f"template{i}"]
                spec = _parse(row, image, names)
                self.refs.append((spec, {r: list(_variants(spec, image, r)) for r in _SCALES}))
                self.groups.setdefault((spec.label, spec.kind), []).append(i)
        for (_, kind), indices in self.groups.items():
            if kind == "operator" and {self.refs[i][0].channel for i in indices} != {"contrast", "weights"}:
                raise ValueError("An operator detail requires both contrast and weights")
        if outlines.exists():
            with np.load(outlines, allow_pickle=False) as z:
                rows = json.loads(str(z["manifest"].item()))
                if not isinstance(rows, list) or len(rows) > len(self.groups):
                    raise ValueError("Invalid silhouette manifest")
                for i, row in enumerate(rows):
                    image = z[f"template{i}"]
                    spec = _parse(row, image, names)
                    key = (spec.label, spec.kind)
                    if (spec.kind != "operator" or spec.channel != "gray" or spec.cutoff < .70
                            or key in self.outlines or key not in self.groups):
                        raise ValueError("Silhouette must supplement one known two-channel operator")
                    self.outlines[key] = spec, {r: list(_variants(spec, image, r)) for r in _SCALES}

    @staticmethod
    def _fit(layer, spec, variants):
        rx, ry = spec.search
        best = (-1., False, 0, 0)
        for u, v, stamp, flip in variants:
            w, h = stamp.shape[1]+2*rx, stamp.shape[0]+2*ry
            l, t = 110+u-rx, 136+v-ry
            if l < 0 or t < 0 or l+w > layer.shape[1] or t+h > layer.shape[0]:
                continue
            method = cv2.TM_CCORR if spec.channel == "weights" else cv2.TM_CCOEFF_NORMED
            scores = cv2.matchTemplate(layer[t:t+h, l:l+w], stamp, method)
            _, score, _, (a, b) = cv2.minMaxLoc(scores)
            best = max(best, (score, flip, a-rx, b-ry))
        return best if math.isfinite(best[0]) and best[0] >= spec.cutoff else None

    def match(self, shots, cell):
        if not self.refs:
            return []
        row = int(cell.split(",")[1])
        votes = {k: [] for k in self.groups}
        for shot in shots:
            x, y = shot.bars[cell]
            crops, hits = {}, {}
            for i, (spec, variants) in enumerate(self.refs):
                if spec.channel not in crops:
                    crops[spec.channel] = feature(shot.image[y-136:y+50, x-110:x+110], spec.channel)
                best = self._fit(crops[spec.channel], spec, variants[row])
                if best:
                    hits[i] = best
            for key, indices in self.groups.items():
                if not all(i in hits for i in indices):
                    continue
                # Separate cues must agree on the mirror image and translation.
                results = [hits[i] for i in indices]
                if any(max(v)-min(v) > limit for v, limit in
                       zip(list(zip(*results))[1:], (0, 4, 4))):
                    continue
                vote = dict(dt=shot.dt, scores=[round(v[0], 4) for v in results])
                if key in self.outlines:
                    spec, variants = self.outlines[key]
                    if "gray" not in crops:
                        crops["gray"] = feature(shot.image[y-136:y+50, x-110:x+110], "gray")
                    check = self._fit(crops["gray"], spec, variants[row])
                    if check and all(check[1] == flip and abs(check[2]-dx) <= 5 and abs(check[3]-dy) <= 5
                                     for _, flip, dx, dy in results):
                        vote.update(outline=round(check[0], 4), flip=check[1], offset=list(check[2:]))
                votes[key].append(vote)
        return [dict(label=label, kind=kind, votes=hits, stable=paired([v["dt"] for v in hits]))
                for (label, kind), hits in votes.items() if hits]
