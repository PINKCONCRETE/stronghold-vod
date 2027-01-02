"""Six-frame promotion templates. The matcher knows neither names nor expected cells."""
from __future__ import annotations

from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np

from .board_context import checked_time, index, pair
from .board_frames import sparse, standings
from .board_geometry import same_view, view_signature
from .prep_read import positions
from .prep_roster import _centers
from .scan import video


OFFSETS = tuple(1000*n/30 for n in (2, 4, 7, 10, 15, 21))
SHAPES = {"trace": (2, 2, 6*12*11*3), "glint": (2, 2, 12*11*2), "foot": (2, 3)}


def crops(images, slots):
    """Use one geometry for the whole burst. Tracking a moving flash biases the match."""
    wall = _centers(slots)
    patches = []
    for slot, data in slots.items():
        x, y, scale = (data[1]+23, 487, .94) if slot.startswith("h") else wall[slot]
        w, h = round(88*scale), round(120*scale)
        l, t = round(x-w/2), round(y-106*scale)
        if l < 0 or t < 0 or t+h > 720 or l+w > 1280:
            raise ValueError("Promotion crop outside registered view")
        patches.append([cv2.resize(a[t:t+h, l:l+w], (44, 60), interpolation=cv2.INTER_AREA)
                        for a in images])
    return np.asarray(patches)


def encode(pixels):
    if pixels.shape[1:] != (6, 60, 44, 3) or pixels.dtype != np.uint8 or not len(pixels):
        raise ValueError("Expected six registered BGR crops per cell")
    n = len(pixels)
    a = pixels.reshape(n, 6, 12, 5, 11, 4, 3).mean((3, 5), dtype=np.float32)
    trace = np.concatenate([a.std(1)[:, None], np.abs(np.diff(a, axis=1))], axis=1)
    gold = np.minimum(a[..., 1], a[..., 2])-.5*a[..., 0]
    cyan = np.minimum(a[..., 1], a[..., 0])-.5*a[..., 2]
    glint = np.stack([gold.std(1), cyan.std(1)], axis=-1)
    # A receipt can have a cyan swirl. Look for a broad yellow-white band
    # on two instants, ignoring the absolute brightness of the sprite.
    lower = pixels[:, :, 32:55, 5:39]
    lit = (np.minimum(lower[..., 1], lower[..., 2]) > 200).mean((2, 3), dtype=np.float32)
    ordered = np.sort(lit, axis=1)
    peak = ordered[:, -2:].mean(1)
    foot = np.stack([peak, ordered[:, -2], peak-ordered[:, 0]], axis=1)
    return dict(trace=trace.reshape(n, -1), glint=glint.reshape(n, -1),
                foot=foot)


def validate(bank):
    if set(bank) != set(SHAPES):
        raise ValueError("Expected promotion motion, color and receipt templates")
    for key, shape in SHAPES.items():
        a = bank[key]
        if (a.shape != shape or a.dtype != np.float32 or not np.isfinite(a).all()
                or a.max() > (1 if key == "foot" else 255) or a.min() < 0
                or np.any(np.linalg.norm(a[..., 1, :]-a[..., 0, :], axis=-1) < .001)):
            raise ValueError(f"Invalid promotion template: {key}")
    return bank


def load(path):
    with np.load(path, allow_pickle=False) as data:
        if set(data.files) != {*SHAPES, "schema"} or data["schema"].shape != () or data["schema"].item() != 1:
            raise ValueError("Unsupported promotion templates")
        return validate({key: data[key] for key in SHAPES})


def build(examples):
    """Each labeled burst contains one known promotion or an ordinary hand receipt."""
    groups = {(area, label): [] for area in ("board", "hand") for label in (False, True)}
    receipts = []
    for kind, target, slots, features in examples:
        if target not in slots or kind not in ("receipt", "promote"):
            raise ValueError("Expected a labeled, visible cell")
        if kind == "receipt":
            if not target.startswith("h"):
                raise ValueError("Ordinary receipt must be in hand")
            receipts.append(features["foot"][list(slots).index(target)])
            continue
        for i, s in enumerate(slots):
            group = "hand" if s.startswith("h") else "board"
            groups[group, s == target].append({k: v[i] for k, v in features.items()})
    if min(len(receipts), *(len(values) for values in groups.values())) < 2:
        raise ValueError("Need multiple promotion examples in both areas, neighbors and ordinary hand receipts")

    def median(key, area, label):
        return np.median([v[key] for v in groups[area, label]], axis=0)

    bank = {k: np.array([[median(k, area, label) for label in (False, True)] for area in ("board", "hand")])
            for k in ("trace", "glint")}
    bank["foot"] = np.stack([np.median(receipts, axis=0), median("foot", "hand", True)])
    return validate(bank)


def _projection(a, pair):
    # Attenuate a large but poorly aligned change. These scores are not probabilities.
    bg, effect = pair
    diff = a-bg
    pattern = effect-bg
    norm = np.linalg.norm(pattern)
    dot = np.sum(diff*pattern, axis=1)
    cosine = dot/norm/np.maximum(np.linalg.norm(diff, axis=1), .001)
    return np.maximum(dot, 0)/norm**2 * np.maximum(cosine, 0)**2


def rank(bank, slots, features):
    """Rank all visible plaques before consulting any roster information."""
    hand = np.array([s.startswith("h") for s in slots])
    scores = np.zeros(len(slots))
    for group in (0, 1):
        keep = hand == group
        if keep.any():
            motion = _projection(features["trace"][keep], bank["trace"][group])
            color = _projection(features["glint"][keep], bank["glint"][group])
            scores[keep] = np.sqrt(motion*color)
    receipt, effect = bank["foot"]
    rows = []
    for i, (s, badge) in enumerate(slots.items()):
        entry = dict(slot=s, tier=badge[0], score=round(float(scores[i]), 6))
        if hand[i]:
            f = features["foot"][i]
            entry["band"] = [round(float(n), 5) for n in f]
            entry["receipt_delta"] = round(float(np.linalg.norm(f-receipt)-np.linalg.norm(f-effect)), 4)
        rows.append(entry)
    return sorted(rows, key=lambda v: -v["score"])


def decision(top):
    if len(top) < 2:
        return "few_cells"
    best, runner = top[:2]
    if best["score"] < .20:
        return "weak"
    if best["score"]-runner["score"] < .12:
        return "close"
    if best["slot"].startswith("h"):
        bright, second, change = best["band"]
        if best["receipt_delta"] <= 0 or bright < .50 or second < .25 or change < .25:
            return "receipt"
    return "match"


def burst(cap, start, limit, ranks, boss, ui=None):
    """A cut, duplicate frame number or missing neighbor cancels the comparison."""
    shots = list(sparse(cap, start, OFFSETS, start, limit))
    times = [round(t, 4) for _, t, _ in shots if start <= round(t, 4) < limit]
    images = [im for _, _, im in shots]
    if len(set(times)) != len(OFFSETS):
        return "short", times, {}, []
    end = view_signature(images[-1])
    if (any(standings(im) or ui and ui.spectator(im) for im in images)
            or any(not same_view(view_signature(im), end) for im in images[:-1])):
        return "cut", times, {}, []
    slots = positions(images[-1], ranks, boss)
    if boss and ui:
        from . import prep_contacts, prep_grid
        # Use the same independently registered rear edge as the queue.
        frame = prep_contacts.read_frame(images[-1], ui, ranks, True, ())
        if frame["mode"] == "shop" and prep_grid.left(frame):
            mono = cv2.cvtColor(images[-1], cv2.COLOR_BGR2GRAY)
            slots.update(prep_grid.fill(frame, prep_grid.badges(mono, ranks)))
    if len(slots) < 2:
        return "few_cells", times, {}, []
    return None, times, slots, images


def examples(jobs, labels, ranks):
    jobs = index(jobs)
    seen = set()
    src = cap = None
    try:
        for label in labels:
            job = jobs.get(pair(label))
            start = checked_time(label["t_s"])
            if not job or not job["start"] <= start < job["end"]:
                raise ValueError("Promotion sample outside the labeled round")
            path = Path(job["video"]).resolve()
            if path != src:
                if cap is not None:
                    cap.release()
                cap = video(path)
                src = path
            reason, times, slots, images = burst(cap, start, job["end"], ranks, job["round"] >= 14)
            if reason:
                raise ValueError(f"Unusable promotion sample at {start}: {reason}")
            if (src, times[-1]) in seen:
                raise ValueError("Duplicate promotion sample")
            seen.add((src, times[-1]))
            yield label["kind"], label["slot"], slots, encode(crops(images, slots))
    finally:
        if cap is not None:
            cap.release()


def save(bank, path):
    path = Path(path)
    if path.suffix.lower() != ".npz":
        raise ValueError("Use a local .npz file for promotion templates")
    validate(bank)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        np.savez_compressed(f, schema=1, **bank)
    Path(f.name).replace(path)
    return path
