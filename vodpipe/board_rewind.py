"""Registered texture matching before combat effects cover the board.

Only confirmed input-lock images can identify a unit on their own. An optional
local motion bank extends the full dictionary. No per-round labels are inputs.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .board_prep import MIN_TEXTURE, _texture, locked_plate, locked_position
from .poses import HEIGHT, WIDTH, X, Y, PoseMatcher, _bank, load_poses


def dictionary(folder):
    """Return the base poses first, so existing indices remain valid for review."""
    root = Path(folder)
    names, images = load_poses(root/"poses.npz")
    labels = [""]*len(names)
    path = root/"boss_poses.npz"
    if not path.exists():
        return names, images, labels
    extra, frames = load_poses(path)
    if not set(extra).issubset(names):
        raise ValueError("Each motion must refer to a known name, skin and side")
    with np.load(path, allow_pickle=False) as z:
        labels_extra = z.get("motion")
        if (not isinstance(labels_extra, np.ndarray) or labels_extra.shape != (len(extra),)
                or labels_extra.dtype.kind != "U"
                or any(not s.strip() or len(s) > 100 for s in labels_extra)):
            raise ValueError("Expected one nonempty motion label per supplemental pose")
    return names + extra, np.concatenate((images, frames)), labels + labels_extra.tolist()


def local_contrast(bgr, scale):
    """Attenuate broad illumination differences, preserving local detail and colour."""
    source = bgr.astype(np.float32, copy=False)
    return source - .8*cv2.GaussianBlur(source, (0, 0), 4*scale) + 100


def _texture_bank(images):
    # A matte prevents arbitrary RGB hidden in transparent pixels from bleeding
    # into edges. Keep negative residuals until after normalized correlation.
    blocks = []
    for i in range(0, len(images), 48):
        part = images[i:i+48]
        prepared = np.empty(part.shape, dtype=np.float32)
        for target, src in zip(prepared, part):
            alpha = src[:, :, 3:].astype(np.float32)/255
            matte = 125+(src[:, :, :3].astype(np.float32)-125)*alpha
            target[:, :, :3] = local_contrast(matte, 1.)
            target[:, :, 3] = cv2.GaussianBlur(src[:, :, 3], (3, 3), .7)
        blocks.append(_bank(prepared))
    return tuple(np.concatenate(values) for values in zip(*blocks))


def _visibility(cell, centers):
    """Suppress the rank, progress strip, foreground hair and chain marker."""
    x, y, scale = centers[cell]
    sy, sx = np.ogrid[:HEIGHT, :WIDTH]
    v, u = (Y-sy)/scale, (sx-X)/scale
    mask = np.ones((HEIGHT, WIDTH), np.float32)
    mask[(v > 69) & (v < 94) & (u > -43) & (u < -14)] = .01
    mask[(v > 73) & (v < 90) & (u > -17) & (u < 30)] = .03
    mask[(v > 93).ravel()] = .15
    row = int(cell.split(",")[1])
    for other, (cx, cy, s) in centers.items():
        if int(other.split(",")[1]) != row-1 or abs(cx-x) > 48:
            continue
        dx, dy = sx-X+x-cx, sy-Y+y-cy
        mask *= np.clip(1-(dy+100*s-(dx/13)**2)/9, .01, 1)
        mask[(abs(dx) < 16*s) & (abs(dy+104*s) < 10*s)] *= .17
    return mask


def decision(hits):
    """Never promote a singleton, a repeated presentation timestamp or two names."""
    votes = [h for h in hits if h["passed"]]
    if not votes:
        return None, "weak_pose"
    if len({h["top"] for h in votes}) != 1:
        return None, "identity_conflict"
    by_time = {round(h["t"]*1000): h for h in votes}
    times = sorted(by_time)
    # Input is one continuous lock. A temporary occlusion can hide some
    # observations. Require a stable fit before or after that obstruction.
    for start, t in enumerate(times):
        window = [by_time[u] for u in times[start:] if u-t <= 750]
        if len(window) < 3 or round(window[-1]["t"]*1000)-t < 160:
            continue
        if (max(h["score"] for h in window) >= .63
                and sum(h["gap"] >= .10 for h in window) >= 2):
            return votes[0]["top"], "lock_texture"
    return None, "insufficient_evidence"


def combat_only(cell, prep, transition, shots):
    """Flag a persistent bar with no visible counterpart at input lock.

    A review hint only. Even a bare-looking floor cannot prove that the
    object is a summon, that the tile was empty, or that anyone deployed it.
    """
    if (not cell["review"] or cell.get("facing") or cell.get("prep_shield")
            or cell.get("shield_times") or not transition or transition.get("color") != "red"
            or not prep or any(mode != "folded" for _, _, mode in prep)):
        return None
    hits = (cell.get("lock") or {}).get("hits", [])
    times = [t for t, _, _ in prep]
    if (len(set(times)) < 4 or times[-1]-times[0] < .30-1e-6
            or [h["t"] for h in hits] != times
            or not .10 <= transition["t"]-times[0] <= 2.05
            or any(h["texture"] >= MIN_TEXTURE for h in hits)
            or any(locked_plate(im, cell["cell"], cell["high"]) for _, im, _ in prep)):
        return None
    bars = sorted({s.dt for s in shots if s.view and s.mode == "boss"
                   and 0 <= s.dt <= 1000 and cell["cell"] in s.bars})
    if len(bars) < 4 or bars[0] > 50 or bars[-1]-bars[0] < 500:
        return None
    return dict(locked=times, max_texture=max(h["texture"] for h in hits), bars=bars)


class LockMatcher(PoseMatcher):
    def __init__(self, folder):
        self.names, images, self.labels = dictionary(folder)
        self._bank = _texture_bank(images)

    def inspect(self, prep, cell, high, boss):
        if not prep or any(mode != "folded" for _, _, mode in prep):
            return dict(candidate=None, reason="no_lock", hits=[])
        centers = {c: locked_position(c, h, boss) for c, h in high.items()}
        result = self._inspect(prep, cell, centers)
        if not (boss and high[cell] and result["reason"] in ("weak_pose", "insufficient_evidence")):
            return result
        # At the outside of a raised platform the player may be aligned
        # with the regular projection. Retry the complete continuous view,
        # never pooling votes from the two projections.
        alternative = locked_position(cell, True, False)
        if alternative == centers[cell]:
            return result
        other = self._inspect(prep, cell, {**centers, cell: alternative})
        if not other["candidate"]:
            return result
        if any(h["passed"] and h["top"] != other["candidate"] for h in result["hits"]):
            return dict(result, reason="identity_conflict")
        return dict(other, projection="raised")

    def _inspect(self, prep, cell, centers):
        x, y, scale = centers[cell]
        mask = _visibility(cell, centers)
        hits = []
        for t, image, _ in prep:
            if hits and t == hits[-1]["t"]:
                continue
            if hits and not 0 < t-hits[-1]["t"] <= .400001:
                return dict(candidate=None, reason="discontinuous", hits=hits)
            texture = _texture(image, x, y, scale)
            fit = self.abstain()
            if texture >= MIN_TEXTURE:
                roi = image[y-Y:y-Y+HEIGHT, x-X:x-X+WIDTH]
                fit = self.match_patch(local_contrast(roi, scale), mask, scale)
                if fit.get("top"):
                    motion = self.labels[fit["pose_index"]]
                    if motion:
                        fit["motion"] = motion
            fit["passed"] = bool(fit["top"] and fit["score"] >= .60 and fit["gap"] >= .08
                                 and fit["coverage"] >= .35 and abs(fit["dy"]) <= 6)
            hits.append(dict(t=t, xy=[x, y], method="texture", texture=texture, **fit))
        name, reason = decision(hits)
        return dict(candidate=name, reason=reason, hits=hits)


def outline_support(details, evidence, prep, masked, waiting=None):
    """A third, registered contour may resolve flickering back-facing impostors."""
    stable = [d for d in details if d["stable"]]
    if len(stable) != 1 or stable[0]["kind"] != "operator":
        return None
    name = stable[0]["label"]
    if any(bank and bank.get("candidate") not in (None, name) for bank in (prep, masked, waiting)):
        return None
    rivals = [e for e in evidence if e["passed"] and e["top"] != name]
    if (len({e["dt"] for e in rivals}) > 2
            or any(e.get("face") != "back" or e["score"] >= .86 for e in rivals)):
        return None
    for flip in (False, True):
        stamps = {v["dt"] for v in stable[0]["votes"] if v.get("outline", 0.) >= .70
                  and v.get("flip") == flip}
        if len(stamps) >= 4 and max(stamps)-min(stamps) >= 500:
            return name
    return None
