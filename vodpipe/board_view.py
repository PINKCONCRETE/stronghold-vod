"""Compact offline review page. Never materialize full local media paths."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

import cv2

from .board_flags import alerts, needs_supplement, snapshots
from .io import field_id, jsonl, load, save
from .board_rewind import dictionary


def compact(result):
    row = {k: result[k] for k in ("game", "round", "key", "status", "origin", "t", "tier",
                                   "harmony", "views", "prep_images", "unstable")}
    row["compensate"] = result.get("compensate", True)
    row["prep_stage"] = result.get("prep_stage")
    row["transition"] = result.get("transition")
    if result.get("interrupted"):
        row["interrupted"] = True
        row["resumed"] = result.get("resumed")
    row["frames"] = [{k: f[k] for k in ("image", "dt", "t", "view", "bars", "mode")}
                     for f in result["frames"] if f.get("image")]
    row["cells"] = []
    for c in result["cells"]:
        item = {k: c[k] for k in ("cell", "name", "kind", "reason", "xy", "review", "route",
                                   "facing", "battle_pair", "facing_pair", "fixed")}
        waiting = c.get("waiting")
        item["waiting"] = waiting["candidate"] if waiting else None
        item["challenger"] = c.get("challenger")
        if c.get("prep_shield"):
            item["prep_shield"] = c["prep_shield"]
        item["prep"] = [{k: f.get(k) for k in ("t", "xy", "top", "score", "gap", "method", "passed")}
                        for f in (waiting or c["prep"])["hits"]]
        item["dim"] = c["effect"]["times"]
        item["late"] = c.get("late")
        item["peer"] = c.get("peer")
        item["details"] = [d for d in c.get("details", ()) if d["stable"]]
        item["masked"] = [{k: f.get(k) for k in ("t", "xy", "top", "score", "gap", "method", "passed", "second")}
                          for f in c.get("masked_prep", {}).get("hits", ())]
        lock = c.get("lock") or {}
        if c.get("combat_only"):
            item["combat_only"] = c["combat_only"]
        if lock.get("resampled"):
            item["resampled"] = True
        if lock.get("projection"):
            item["projection"] = lock["projection"]
        item["lock"] = [{k: f.get(k) for k in ("t", "xy", "top", "score", "gap", "method",
                                                "passed", "second", "motion")}
                        for f in lock.get("hits", ())]
        item["facing_source"] = c.get("facing_source", "battle" if c["facing"] else "unknown")
        item["prep_arrows"] = {f'{v["t"]:.3f}'.rstrip("0").rstrip("."): v["direction"]
                               for v in c.get("prep_facing", {}).get("votes", ())
                               if v["direction"]}
        item["hits"] = [{k: h[k] for k in ("dt", "top", "second", "score", "gap", "passed", "method")}
                        for h in c["evidence"] if any(h["dt"] == f["dt"] for f in row["frames"])]
        item["arrows"] = {str(h["dt"]): h["arrow"] for h in c["readings"] if h["arrow"]}
        row["cells"].append(item)
    return row


class PosePreview:
    """Expose only the actual local pose used by a visible fit. Never guess a skin."""
    def __init__(self, folder, out):
        self.names, self.pixels, self.labels = dictionary(folder)
        self.index = defaultdict(list)
        for i, identity in enumerate(self.names):
            self.index[identity].append(i)
        self.dest = Path(out)/"board-poses"
        self.files = {}

    def file(self, i):
        if i not in self.files:
            pixel = self.pixels[i]
            name = hashlib.sha256(pixel.tobytes()).hexdigest()+".png"
            self.dest.mkdir(parents=True, exist_ok=True)
            target = self.dest/name
            if not target.is_file() or not target.stat().st_size:
                ok, data = cv2.imencode(".png", pixel)
                if not ok:
                    raise ValueError("Could not encode pose preview")
                with tempfile.NamedTemporaryFile(dir=self.dest, suffix=".part", delete=False) as f:
                    f.write(data.tobytes())
                os.replace(f.name, target)
            self.files[i] = name
        return self.files[i]

    def attach(self, target, source):
        identity = tuple(source.get(k) for k in ("top", "skin", "face"))
        options = self.index.get(identity, ())
        i = source.get("pose_index")
        if i not in options:
            if len(options) != 1:
                return
            i = options[0]
        target.update(sprite=self.file(i), flip=bool(source.get("flip")), side=self.names[i][2])

    def cell(self, item, raw):
        for h, source in zip(item["prep"], (raw.get("waiting") or raw["prep"])["hits"]):
            self.attach(h, source)
        for h, source in zip(item["masked"], raw.get("masked_prep", {}).get("hits", ())):
            self.attach(h, source)
        for h, source in zip(item.get("lock", ()), (raw.get("lock") or {}).get("hits", ())):
            self.attach(h, source)
        fits = {(h["dt"], h["method"]): h for h in raw["evidence"]}
        for h in item["hits"]:
            self.attach(h, fits[h["dt"], h["method"]])


def build(results, out, neighbors=(), *, folder=None):
    results = list(results)
    warnings = list(alerts(results))
    jsonl(Path(out)/"board_flags.jsonl", warnings)
    jsonl(Path(out)/"board_snapshots.jsonl", list(snapshots(results)))
    flags = {(w["key"], w["cell"]): w["flags"] for w in warnings}
    rows = [compact(r) for r in results]
    batch = field_id(rows)
    # Review-only adornments must not invalidate an existing human correction.
    preview = PosePreview(folder, out) if folder is not None else None
    lookup = {(entry["key"], entry["cell"]): entry["peer"] for entry in neighbors}
    for row, raw in zip(rows, results):
        for c, original in zip(row["cells"], raw["cells"]):
            c["peer"] = lookup.get((row["key"], c["cell"]))
            c["flags"] = flags.get((row["key"], c["cell"]), [])
            c["supplement"] = needs_supplement(original)
            if preview is not None:
                preview.cell(c, original)
    payload = json.dumps(dict(rows=rows, batch=batch), ensure_ascii=False,
                         allow_nan=False, separators=(",", ":"))
    payload = payload.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    page = load(Path(__file__).with_name("board.html")).replace("/*BOARD_JSON*/", payload)
    save(Path(out)/"boards.html", page)
