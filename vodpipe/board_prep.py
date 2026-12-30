"""Late preparation evidence for one occupied board tile on a registered 720p view.

The caller determines phase, perspective and terrain. Only samples from the last
uninterrupted view of this cell can vote. No video decoding or label lookup.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from .poses import HEIGHT, WIDTH, X, Y, load_poses


MIN_TEXTURE = 6.5


def locate(mode: str, cell: str, high: bool = False) -> tuple[int, int, float]:
    """Return the projected foot and sprite scale, including high ground."""
    col, row = map(int, cell.split(","))
    if not (0 <= col <= 9 and 9 <= row <= 12):
        raise ValueError("Expected a board cell in columns 0..9 and rows 9..12")
    j = 12 - row
    if mode == "shop":
        x = 613 - 2.4*j + (col-5)*(61 + 3.4*j)
        y = (204, 255, 309, 369)[j]
        scale = (.735, .77, .80, .84)[j]
    elif mode == "folded":
        x = 640 - .6*j + (col-5)*(74 + 4*j)
        y = (249, 310, 378, 451)[j]
        scale = (.865, .905, .955, 1.01)[j]
    else:
        raise ValueError("Unknown preparation layout")
    return round(x), round(y - (17*scale if high else 0)), scale


class _Band:
    """Alpha-weighted, normalized correlations for a body or head crop."""

    def __init__(self, names, poses, head=False):
        self.head = head
        # Coordinates relative to the template foot at (80, 119).
        if head:
            self.half, self.lo, self.hi, self.size = 23, 52, 80, (24, 17)
        else:
            self.half, self.lo, self.hi, self.size = 30, 17, 90, (17, 24)
        bank = []
        for pose in poses:
            src = pose[119-self.hi:119-self.lo, 80-self.half:80+self.half].astype(np.float32)
            src[:, :, :3] *= src[:, :, 3:] / 255
            bank.append(cv2.resize(src, self.size, interpolation=cv2.INTER_AREA))
        small = np.stack(bank)
        alpha = small[:, :, :, 3] / 255
        colors = small[:, :, :, :3] / np.maximum(.001, alpha[:, :, :, None])
        # Tiny exposed pieces otherwise score highly against unrelated hair or UI.
        usable = (alpha > .65).mean((1, 2)) >= (.45 if head else .25)
        weight = np.maximum(alpha - .45, 0)
        if head:
            weight[:, :5, :6] *= .25  # level badge
            weight[:, -2:] *= .6
        else:
            weight[:, -5:] *= .63  # foreground occlusion
        weight /= np.maximum(.01, weight.sum((1, 2), keepdims=True))
        mu = (colors * weight[:, :, :, None]).sum((1, 2, 3)) / 3
        centered = colors - mu[:, None, None, None]
        norm = np.sqrt((centered**2 * weight[:, :, :, None]).sum((1, 2, 3)))
        usable &= norm > 1
        self.indices = np.flatnonzero(usable)
        self.names = names
        self.mask = weight[usable].reshape(len(self.indices), self.size[0]*self.size[1])
        z = centered[usable] * weight[usable, :, :, None] / norm[usable, None, None, None]
        self.templates = z.reshape(len(self.indices), 3*self.mask.shape[1])

    def rank(self, image, x, y, scale):
        if not len(self.indices):
            return None
        views, params = [], []
        xs = (-6, -3, 0, 3, 6) if self.head else (-4, 0, 4)
        gains = (.96, 1., 1.06) if self.head else (.93, 1., 1.07)
        for gain in gains:
            z = scale*gain
            w = round(self.half*z)
            top, bottom = y-round(self.hi*z), y-round(self.lo*z)
            for dx in xs:
                for dy in (-6, -3, 0, 3, 6):
                    patch = image[top+dy:bottom+dy, x+dx-w:x+dx+w]
                    small = cv2.resize(patch, self.size, interpolation=cv2.INTER_AREA)
                    views.extend((small, small[:, ::-1]))
                    params.extend(((dx, dy, z, False), (dx, dy, z, True)))
        q = np.asarray(views, dtype=np.float32).reshape(len(views), -1, 3)
        # Shared weighted mean and variance across BGR preserve colour differences.
        total, energy = np.split(np.concatenate((q.sum(2), (q*q).sum(2))) @ self.mask.T, 2)
        var = np.maximum(energy - total**2/3, 1)
        scores = (q.reshape(len(q), -1) @ self.templates.T) / np.sqrt(var)
        best = scores.max(0)
        j = int(best.argmax())
        index = int(self.indices[j])
        name, skin, face = self.names[index]
        # Several orientations or costumes of one actor are a single hypothesis.
        other = next((k for k in np.argsort(-best)
                      if self.names[self.indices[k]][0] != name), None)
        score = round(float(best[j]), 4)
        second = round(float(best[other]), 4) if other is not None else 0.
        runner = self.names[self.indices[other]][0] if other is not None else None
        dx, dy, z, flip = params[int(scores[:, j].argmax())]
        return dict(top=name, score=score, runner_up=runner, runner_score=second,
                    gap=round(score-second, 4), method="head" if self.head else "body",
                    pose_index=index, skin=skin, face=face, dx=dx, dy=dy,
                    scale=round(z, 4), flip=flip)


def _descriptor(image, x, y, scale):
    w = round(28*scale)
    patch = image[y-round(85*scale):y+1, x-w:x+w]
    return cv2.resize(patch, (24, 36), interpolation=cv2.INTER_AREA)


def _texture(image, x, y, scale):
    # The floor has horizontal seams with high contrast. Check variation
    # across the actor, above the badge and head of the next row.
    w = round(23*scale)
    patch = image[y-round(83*scale):y-round(21*scale), x-w:x+w]
    core = cv2.resize(patch, (44, 60), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY)
    edges = cv2.absdiff(gray[:, 1:], gray[:, :-1])
    # Preserve a detailed face even if a foreground sprite hides the torso.
    return round(float(max(edges.mean(), .75*edges[3:30, 4:-4].mean())), 3)


def _check_image(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        raise ValueError("Expected registered 1280x720 BGR uint8 frames")


def visible_count(image, mode: str, high_by_cell: dict[str, bool]) -> int:
    """Count textured expected cells to detect the team fading out before a fight.

    This is a transition signal only. Tall props may also contain texture.
    """
    _check_image(image)
    return sum(_texture(image, *locate(mode, cell, high)) >= MIN_TEXTURE
               for cell, high in high_by_cell.items())


def _strong(result, threshold, margin):
    if not result:
        return False
    if result["runner_up"] is None:
        threshold = max(threshold, .9)
    return result["score"] >= threshold and result["gap"] >= margin


class PrepMatcher:
    """Load a local BGRA pose bank once, then reuse it for all requested cells."""

    def __init__(self, path: Path):
        names, poses = load_poses(path)
        self.body = _Band(names, poses)
        self.head = _Band(names, poses, head=True)

    def _identify(self, im, x, y, scale):
        body = self.body.rank(im, x, y, scale)
        if _strong(body, .73, .06):
            return dict(**body, passed=True)
        head = self.head.rank(im, x, y, scale)
        agree = bool(head and body and head["top"] == body["top"])
        if _strong(head, .80, .06 if agree else .08):
            return dict(**head, passed=True)
        best = max((m for m in (body, head) if m), key=lambda m: m["score"], default={})
        return dict(**best, passed=False)

    def match(self, frames, cell: str, high: bool = False) -> dict:
        """Inspect chronological (seconds, 1280x720 BGR, mode) samples.

        Use shop or folded for own-board preparation, skip to break a view.
        Provide at least two observations 0.08 to 0.40 seconds apart. Unstable,
        superseded or unsampled observations remain in hits without a vote.
        """
        positions = {mode: locate(mode, cell, high) for mode in ("shop", "folded")}
        hits, run = [], []
        last = None
        for t, image, mode in frames:
            t = float(t)
            if not math.isfinite(t) or t < 0 or (last is not None and t < last):
                raise ValueError("Expected chronological non-negative timestamps")
            if t == last:
                continue
            last = t
            hit = dict(t=t, mode=mode, xy=None, stable=False, passed=False,
                       top=None, score=0., gap=0., runner_up=None, runner_score=0.,
                       method=None, delta=None)
            hits.append(hit)
            if mode == "skip":
                run.clear()
                continue
            if mode not in positions:
                raise ValueError("Expected shop, folded or skip")
            _check_image(image)
            x, y, scale = positions[mode]
            hit["xy"] = [x, y]
            desc = _descriptor(image, x, y, scale)
            if run:
                prev = run[-1][0]
                hit["delta"] = round(float(cv2.absdiff(desc, run[-1][2]).mean()), 2)
                if mode != prev["mode"] or t-prev["t"] > .400001 or hit["delta"] > 17.5:
                    run.clear()
            run.append((hit, image, desc))

        def result(reason, name=None):
            return dict(cell=cell, candidate=name, reason=reason, hits=hits)

        if not run or run[-1][0]["t"] - run[0][0]["t"] < .079999:
            return result("no_stable_pair")
        # Bound work on dense samples. Endpoints are mandatory to catch late swaps.
        for hit, _, _ in run:
            hit["stable"] = True
        tested = []
        for i in np.linspace(0, len(run)-1, min(4, len(run)), dtype=int):
            hit, image, _ = run[i]
            pos = positions[hit["mode"]]
            hit["texture"] = _texture(image, *pos)
            if hit["texture"] >= MIN_TEXTURE:
                hit.update(self._identify(image, *pos))
            tested.append(hit)
        strong = [h for h in tested if h["passed"]]
        if len({h["top"] for h in strong}) > 1:
            return result("identity_conflict")
        if len(strong) < 2 or strong[-1]["t"]-strong[0]["t"] < .079999:
            return result("insufficient_evidence")
        name = strong[-1]["top"]
        if tested[-1]["top"] != name or sum(h["top"] == name for h in tested) < .7*len(tested):
            return result("identity_conflict")
        return result("stable", name)


def locked_position(cell, high, boss):
    x, y, scale = locate("folded", cell, high)
    # The boss preview compresses the pitch slightly on both sides.
    if boss:
        x += round((5-int(cell.split(",")[0]))*1.3)
    return x, y, scale


def locked_plate(image, cell, high):
    """Check the small, dark-bordered rank strip, only on a locked board.

    A unit may have just one bright half. Both horizontal borders, the
    central line and their contrast must agree. This cannot supply a name.
    """
    x, y, scale = locate("folded", cell, high)
    y -= round(85*scale)
    b, g, r = cv2.split(image[y-10:y+16, x-23:x+25].astype(np.int16))
    light = (r > 145) & (g > 123) & (r+g > 312) & (b <= r+33)
    dark = (r < 83) & (g < 83) & (b < 110)
    for h in (3, 4):
        n = light.shape[0]-h-3
        valid = light[2:2+n] & light[3:3+n]
        valid &= dark[1:1+n] | dark[:n]
        valid &= dark[h+2:h+2+n] | dark[h+3:h+3+n]
        if valid.sum(axis=1).max() >= 11:
            return True
    return False


def locked_pose(model, frames, cell, high_by_cell, boss=False):
    """Independent whole-body check at the instant inputs lock, before units fade.

    Mask the level badge, the small bar above each head and foreground units.
    A later fade or movement cannot lend a vote to the first image.
    """
    centers = {c: locked_position(c, h, boss) for c, h in high_by_cell.items()}
    x, y, scale = centers[cell]
    mask = np.ones((HEIGHT, WIDTH), np.float32)
    sy, sx = np.ogrid[:HEIGHT, :WIDTH]
    v, u = (Y-sy)/scale, (sx-X)/scale
    mask[(v > 72) & (v < 94) & (u > -42) & (u < -12)] *= .02
    mask[(v > 74) & (v < 92) & (u > -14) & (u < 31)] *= .05
    mask[(v > 94).ravel()] *= .15
    row = int(cell.split(",")[1])
    for other, (u1, v1, sc) in centers.items():
        if int(other.split(",")[1]) != row-1 or abs(u1-x) > 50:
            continue
        dx, dy = sx-X+x-u1, sy-Y+y-v1
        depth = dy+100*sc-(dx/12)**2
        mask *= np.clip(1-depth/10, .02, 1)
    votes = []
    prev = None
    for ts, image, mode in frames[:3]:
        if mode != "folded" or _texture(image, x, y, scale) < MIN_TEXTURE:
            break
        descriptor = _descriptor(image, x, y, scale)
        if prev is not None and (not .07999 <= ts-votes[-1]["t"] <= .40001
                                 or cv2.absdiff(descriptor, prev).mean() > 17.5):
            break
        prev = descriptor
        roi = image[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH]
        fit = model.match_patch(roi, mask, scale)
        fit["passed"] = bool(fit["score"] >= .77 and fit["gap"] >= .063 and fit["coverage"] >= .34)
        votes.append(dict(t=ts, xy=[x, y], method="masked", **fit))
    accepted = [v["top"] for v in votes if v["passed"]]
    candidate = accepted[0] if len(accepted) >= 2 and len(set(accepted)) == 1 else None
    return dict(candidate=candidate, hits=votes)
