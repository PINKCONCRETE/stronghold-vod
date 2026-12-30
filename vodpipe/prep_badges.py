"""Local samples of the portrait panel. These crops stay in the private scan cache."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import os
from pathlib import Path
import tempfile

import cv2
import numpy as np

from .board_context import checked_time
from .board_frames import sparse
from .io import field_id, valid_id
from .prep_contacts import actions, window
from .prep_scan import digest


def plan(row):
    targets = defaultdict(set)
    for q in actions(row):
        if q["action"] not in ("move", "drag", "equip", "item_drag"):
            continue
        a, z = window(q)
        if not row["start"]-.05 <= checked_time(a) <= checked_time(z) <= row["t"]:
            raise ValueError("Out-of-range title panel")
        ident = valid_id(q["id"])
        hits = q["proof"].get("name_times", [])
        if (any(not a-.002 <= checked_time(t) <= z+.002 for t in hits)
                or hits != sorted(set(hits))):
            raise ValueError("Invalid name observations")
        if q.get("name") and len(hits) >= 2:
            # Do not choose a template from a fading panel unless that frame
            # was already independently legible to the original reader.
            times = [hits[k] for k in {0, len(hits)//2, len(hits)-1}]
        else:
            times = np.linspace(a, z, min(8, 1+round((z-a)*30)))
        for t in times:
            targets[round(float(t-row["start"])*1000)].add(ident)
    return targets


def profile():
    return field_id([digest(Path(__file__).with_name(f+".py")) for f in
                     ("prep_badges", "board_frames", "board_geometry", "scan")])


def _digest(keys, stamps, crops):
    return hashlib.sha256(keys.tobytes()+stamps.tobytes()+crops.tobytes()).hexdigest()


def cached(folder, signature, row, get_cap):
    targets = plan(row)
    if not targets:
        return {}
    key = field_id([signature, row["key"], [(t, sorted(ids)) for t, ids in sorted(targets.items())]])
    path = Path(folder)/(key+".npz")
    if path.is_file():
        with np.load(path, allow_pickle=False) as data:
            keys, stamps, crops = data["ids"], data["times"], data["crops"]
            if (data["key"].item() != key or str(data["digest"].item()) != _digest(keys, stamps, crops)
                    or crops.dtype != np.uint8 or crops.shape != (len(keys), 93, 216)):
                raise ValueError("Stale or mismatched name panels")
    else:
        found = {}
        for dt, t, image in sparse(get_cap(), row["start"], sorted(targets), max(0., row["start"]-.05), row["t"]):
            for ident in sorted(targets[dt]):
                crop = cv2.cvtColor(image[148:241, 74:290], cv2.COLOR_BGR2GRAY)
                found[ident, round(t, 3)] = crop
        if not found:
            return {}
        keys = np.array([k for k, _ in found])
        stamps = np.array([t for _, t in found])
        crops = np.stack(list(found.values()))
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, suffix=".part", delete=False) as f:
            np.savez_compressed(f, ids=keys, times=stamps, crops=crops, key=key, digest=_digest(keys, stamps, crops))
        os.replace(f.name, path)
    by_id = defaultdict(list)
    for k, t, image in zip(keys.tolist(), stamps.tolist(), crops, strict=True):
        by_id[k].append((t, image))
    return dict(by_id)
