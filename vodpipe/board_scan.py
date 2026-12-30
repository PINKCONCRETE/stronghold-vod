"""Batch runner and isolated, content-keyed local evidence for the board pass."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

import cv2
import numpy as np

from .board import BoardScanner
from .io import field_id, jsonl, load, save
from .scan import check_jobs, video
from .templates import Library


SCHEMA = 6
MODULES = ("board_scan.py", "board.py", "board_agreement.py", "board_frames.py", "board_geometry.py", "board_prep.py",
           "board_details.py", "board_arrow.py", "board_rewind.py", "board_flags.py", "concealment.py", "poses.py",
           "templates.py", "vision.py", "scan.py")


def identity(folder, bank, compensate=True):
    assets = []
    for file in ("poses.npz", "emblems.npz", "details.npz", "boss_poses.npz", "silhouettes.npz", "start.npz"):
        if file not in ("poses.npz", "emblems.npz") and not (Path(folder)/file).exists():
            continue
        with (Path(folder)/file).open("rb") as handle:
            assets.append([file, hashlib.file_digest(handle, "sha256").hexdigest()])
    code = [field_id(load(Path(__file__).parent/f)) for f in MODULES]
    return field_id([SCHEMA, code, assets, bank.identity, cv2.__version__, np.__version__, compensate])


def bounded_jobs(jobs, selected):
    """Never search through the next known round, including unselected rounds."""
    by_source = {}
    for job in jobs:
        by_source.setdefault(job["source"], set()).add(job["start"])
    for w in selected:
        ends = [s for s in by_source[w["source"]] if s > w["start"]]
        if ends:
            yield dict(w, until=min(min(ends), w.get("until", float("inf"))))
        else:
            yield w


def write_frame(path, image):
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94])
    if not ok:
        raise ValueError("Could not encode board evidence")
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as f:
        f.write(data.tobytes())
    os.replace(f.name, path)


def evidence(target, record, shots, prep):
    """Use relative paths under this cache key. Retain the actual voting frames."""
    target.mkdir(parents=True, exist_ok=True)
    chosen = set()
    for c in record["cells"]:
        chosen.update(c["battle_pair"] + c["facing_pair"] + c["shield_times"])
        for detail in c["details"]:
            chosen.update(h["dt"] for h in detail["votes"] if detail["stable"])
        fits = sorted(c["evidence"], key=lambda e: (e["passed"], e["score"]), reverse=True)
        chosen.update(e["dt"] for e in fits[:2])
        if c["review"] or c["reason"] in ("waiting_match", "cross_checked"):
            chosen.update(e["dt"] for e in fits if e["passed"])
    visible = [s for s in shots if s.view]
    if record.get("resumed"):
        before = [s for s in shots if s.dt < record["resumed"]["delay"]]
        if before:
            chosen.add(max(before, key=lambda s: len(s.bars)).dt)
            cover = next((s for s in before if s.mode == "overlay"), None)
            if cover:
                chosen.add(cover.dt)
    if visible:
        chosen.add(max(visible, key=lambda s: (len(s.bars), -abs(200-s.dt))).dt)
        chosen.add(visible[0].dt)
        chosen.add(visible[-1].dt)
    elif shots:
        chosen.add(min(shots, key=lambda s: abs(200-s.dt)).dt)
    for i, (s, info) in enumerate(zip(shots, record["frames"])):
        if s.dt in chosen:
            filename = f"f{i}.jpg"
            write_frame(target/filename, s.image)
            info["image"] = filename
    record["prep_images"] = []
    for i, (t, image, _) in enumerate(prep):
        filename = f"p{i}.jpg"
        write_frame(target/filename, image)
        record["prep_images"].append(dict(t=t, image=filename))


def cached(target, key):
    path = target/"result.json"
    if not path.is_file():
        return None
    try:
        result = json.loads(load(path))
        if result["key"] != key or result["schema"] != SCHEMA:
            return None
        for item in result["frames"] + result["prep_images"]:
            if "image" in item:
                file = item["image"]
                if (Path(file).name != file or not file.endswith(".jpg")
                        or not (target/file).is_file() or (target/file).stat().st_size == 0):
                    return None
        return result
    except (ValueError, KeyError, OSError, TypeError):
        return None


def scan_boards(jobs, folder, out, controls, settings=None, *, compensate=True):
    check_jobs(jobs)
    if controls is None:
        raise ValueError("--board requires --controls")
    bank = Library(controls, settings)
    profile = identity(folder, bank, compensate)
    out = Path(out)
    model, cap, path = None, None, None
    results = []
    start = time.perf_counter()
    try:
        for job in jobs:
            source = Path(job["video"]).resolve()
            info = source.stat()
            key = field_id([profile, job, info.st_size, info.st_mtime_ns])
            target = out/"board"/key
            row = cached(target, key)
            if row is None:
                if model is None:
                    model = BoardScanner(folder, bank, compensate=compensate)
                if path != source:
                    if cap is not None:
                        cap.release()
                    cap = video(source)
                    path = source
                row, shots, prep = model.read(cap, job)
                row.update(schema=SCHEMA, key=key, profile=profile)
                evidence(target, row, shots, prep)
                save(target/"result.json", json.dumps(row, ensure_ascii=False, allow_nan=False,
                                                       separators=(",", ":")))
                del shots, prep
            results.append(row)
            cells = row["cells"]
            print("G%02d R%02d" % (job["game"], job["round"]), row["origin"], row["status"],
                  len(cells), "stable cells,", sum(c["review"] for c in cells), "pending,",
                  round(time.perf_counter()-start, 1), "s", flush=True)
    finally:
        if cap is not None:
            cap.release()
    jsonl(out/"boards.jsonl", results)
    return results
