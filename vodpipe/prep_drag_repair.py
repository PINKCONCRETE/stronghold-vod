"""Recover local drag panels when bright terrain overlaps the spectator color test.

The first pass and its cache stay immutable. Only re-read bounded holes
between two open HUD observations. Require the local drag-only bin and a
detail panel, reject the back glyph, and do not change the board reader.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_context import index, pair, track
from .board_end import source_for
from .board_flags import snapshots
from .board_frames import _score, sparse
from .board_scan import bounded_jobs
from .io import field_id, jsonl, load, records, save, valid_id
from .prep_gym import journal
from .prep_promotions import counts
from .prep_read import PrepReader, face_prompt, read_cues
from .prep_scan import identity, digest
from .prep_trace import trace, summary
from .scan import video
from .templates import Library
from .vision import Studio, canonical


def holes(rows):
    start = None
    for i, sample in enumerate(rows):
        if sample["mode"] == "other":
            if start is None:
                start = i
            continue
        if start is not None and start > 0:
            previous = rows[start-1]
            if (previous["mode"] == sample["mode"] == "open" and sample["t"]-previous["t"] <= 6.
                    and all(.015 < b["t"]-a["t"] <= .16
                            for a, b in zip(rows[start-1:i], rows[start:i+1]))):
                yield previous, rows[start:i], sample
        start = None


def plan(rows):
    gaps = list(holes(rows))
    adjacent = [(a, part, b) for a, part, b in gaps if a.get("drag") or b.get("drag")]
    # A single cursor occlusion should not trigger a search through unrelated menus.
    many = len(adjacent) >= 2
    for a, part, b in gaps:
        if a.get("drag") or b.get("drag") or many and len(part) >= 2:
            yield [f["t"] for f in part]


def _positive(v):
    controls = min(v["rest"], v["ready"], v["sale"])
    return (v["back"] < .63 and v["cyan"] > .40 and v["rest"] >= .89
            and v["ready"] >= .89 and v["sale"] >= .86 and
            (v["range"] >= .80 or v["range"] >= .66 and controls >= .97 and v["back"] < .50))


def _connected(rows, i):
    # Moving a piece can tint the range label. A run of such frames
    # cannot start a new drag: follow the same pointer gesture to a
    # fully visible label or an original positive, at most 0.65 s away.
    for direction in (-1, 1):
        previous = rows[i]
        for j in range(i+direction, len(rows) if direction > 0 else -1, direction):
            v = rows[j]
            if (v.get("drag") != previous["drag"] or abs(v["t"]-previous["t"]) > .16
                    or abs(v["t"]-rows[i]["t"]) > .65):
                break
            if v.get("panel_scores", {}).get("range", 1.) >= .80:
                return True
            previous = v
    return False


def inspect(image, ts, reader):
    ui, bank = reader.ui, reader.bank
    b, g, r = cv2.split(image[621:650, 515:765].astype(np.int16))
    cyan = (b > 110) & (g > 100) & (b-r > 65) & (g-r > 50) & (abs(b-g) < 35)
    if cyan.mean() <= .40:
        return None
    canvas = cv2.cvtColor(canonical(image, "canvas_16x9"), cv2.COLOR_BGR2GRAY)
    v = {k: round(float(bank.score(canvas, k)), 4) for k in ("rest", "ready", "sale", "range")}
    v.update(cyan=round(float(cyan.mean()), 4), back=round(_score(image[162:454, 70:151], ui.refs["back"]), 4))
    if not _positive(v):
        return None
    _, green, red = image[653:674, 1095:1195].mean((0, 1))
    kind = "item" if red > 2.2*green else "chess"
    hit = dict(t=ts, mode="open", drag=kind, panel=True, panel_scores=v)
    if kind == "chess":
        hit["direction"] = face_prompt(canvas, bank)
    return hit


def _name(records, studio):
    if not records or not studio.ocr:
        return
    hits = studio.read([tile for _, tile in records])
    for (sample, _), (text, score) in zip(records, hits, strict=True):
        name = studio.sf.canonical_name(text)
        if name in studio.names and score >= .89:
            sample.update(name=name, name_score=round(float(score), 3))


def observe(cap, reader, times):
    targets = {round(t*1000): t for t in times}
    pending, hits = [], []
    for tick, t, frame in sparse(cap, 0, sorted(targets), times[0]-.04, times[-1]+.04):
        if abs(t-targets[tick]) > .002:
            raise ValueError("Unexpected panel frame time")
        item = inspect(frame, targets[tick], reader)
        if item:
            hits.append(item)
            pending.append((item, frame[215:241, 75:302].copy()))
            if len(pending) >= 16:
                _name(pending, reader.studio)
                pending.clear()
    _name(pending, reader.studio)
    return hits


def restore(raw, hits):
    """Replace a gap only with locally corroborated, contiguous drag observations."""
    original = raw["rows"]
    allowed = {t for group in plan(original) for t in group}
    patches = {}
    for v in hits:
        if (not v.get("panel") or v["mode"] != "open" or v["drag"] not in ("item", "chess")
                or not _positive(v["panel_scores"]) or v["t"] not in allowed or v["t"] in patches
                or set(v)-{"mode", "t", "drag", "panel", "panel_scores", "name", "name_score", "direction"}):
            raise ValueError("Invalid local panel evidence")
        patches[v["t"]] = v
    rows = [patches.get(r["t"], r) for r in original]
    rejected = set()
    for i, old in enumerate(original):
        q = patches.get(old["t"])
        if q and q["panel_scores"]["range"] < .80 and not _connected(rows, i):
            rejected.add(i)
    for i in rejected:
        rows[i] = original[i]
    for i, old in enumerate(original):
        q = rows[i]
        if q.get("panel_scores") and not any(rows[j].get("drag") == q["drag"]
                                             and abs(rows[j]["t"]-old["t"]) <= .16 for j in (i-1, i+1)):
            rows[i] = old
    return dict(raw, rows=rows)


def _read(root, row, events, profile):
    key = field_id([profile, row["board_key"], row["shop_key"], row["t"], events])
    entry = json.loads(load(root/"prep_cache"/(key+".json")))
    data = entry["data"]
    if (entry["key"] != key or entry["digest"] != field_id(data)
            or any(data[k] != row[k] for k in ("game", "round", "board_key", "shop_key", "source", "start"))):
        raise ValueError("Stale local panel source")
    return data


def recover(jobs, out, studio, folder, controls, settings, cues, chess, *,
            game=None, shop=None, ocr=True, dense=False, shop_font=None, shop_art=None, panel_font=None, repair=True):
    """Run between the unmodified preparation pass and the optional gear and motion passes."""
    root, folder = Path(out), Path(folder)
    dest = root if game is None else root/"prep"/f"game-{game}"
    shop = Path(shop) if shop else root
    traces = records(dest/"prep_trace.jsonl")
    tasks = index(list(bounded_jobs(jobs, jobs)))
    boards = index(records(root/"boards.jsonl"))
    screened = index(snapshots(boards.values()))
    groups = defaultdict(list)
    for q in records(shop/"candidates.jsonl"):
        groups[pair(q)].append(q)
    bank = Library(controls, settings)
    engine = Studio(studio, ocr=ocr, shop_font=shop_font, shop_art=shop_art)
    engine.labels = bank.labels
    if panel_font:
        from . import prep_drag_names
        glyphs = prep_drag_names.Glyphs(engine.names, panel_font)
    kinds = {k: "item" if value else "chess" for k, value in engine.names.items()}
    reader = PrepReader(bank, engine, folder, read_cues(cues) if cues else None)
    profile = identity(bank, engine, folder, cues, dense)
    limits = counts(chess)
    total = Counter()
    cap = current = None
    version = digest(__file__)

    def get_cap():
        nonlocal cap, current
        path = source_for(boards[key], tasks[key])
        if path != current:
            if cap is not None:
                cap.release()
            cap, current = video(path), path
        return cap

    try:
        for j, row in enumerate(traces):
            key = pair(row)
            g, n = key
            if (row["key"] != field_id({k: v for k, v in row.items() if k != "key"})
                    or row["board_key"] != boards[key]["key"] or game is not None and g != game):
                raise ValueError("Mismatched base trace")
            data = _read(root, row, groups[key], profile)
            stamps = [t for span in plan(data["rows"]) for t in span] if repair else []
            tag = field_id([version, profile, row["key"], stamps])
            file = root/"panel_cache"/(tag+".json")
            if not stamps:
                hits = []
            elif file.exists():
                cached = json.loads(load(file))
                hits = cached["hits"]
                if cached["key"] != tag or cached["digest"] != field_id(hits):
                    raise ValueError("Invalid panel repair cache")
            else:
                hits = observe(get_cap(), reader, stamps)
                save(file, json.dumps(dict(key=tag, hits=hits, digest=field_id(hits)),
                                      allow_nan=False, ensure_ascii=False, separators=(",", ":")))
            corrected = restore(data, hits) if hits else data
            recovered = [r for r in corrected["rows"] if r.get("panel_scores")]
            labels = (prep_drag_names.collect(root, profile, row, corrected, glyphs, engine.names, get_cap)
                      if panel_font else [])
            if labels:
                corrected = prep_drag_names.restore(corrected, labels, engine.names)
            if not recovered and not labels:
                continue
            offers = records(shop/"cache"/(valid_id(row["shop_key"])+".jsonl"))
            revised = trace(screened[key], screened.get((g, n-1)), groups[key], offers, corrected,
                            kinds, limits, row["reprise"])
            if recovered:
                revised["panel_reads"] = recovered
            if labels:
                revised["drag_names"] = labels
                total.update(named_drags=len(labels))
            revised["key"] = field_id({k: v for k, v in revised.items() if k != "key"})
            traces[j] = revised
            total.update(rounds=1, recovered_frames=len(recovered))
            print(f"G{g:02} R{n:02} recovered {len(recovered)} panel frames, {len(labels)} drag names", flush=True)
    finally:
        if cap is not None:
            cap.release()
    if total:
        events = [q for r in traces for q in groups[pair(r)]]
        contexts = list(track([boards[pair(r)] for r in traces], [screened[pair(r)] for r in traces],
                              events, traces))
        jsonl(dest/"prep_trace.jsonl", traces)
        jsonl(dest/"prep_intents.jsonl", journal(traces))
        jsonl(dest/"board_context.jsonl", contexts)
        counts_out = dict(summary(traces), occlusion_hints=sum(len(q["hints"]) for q in contexts),
                          panel_recheck=dict(total))
        save(dest/"prep_summary.json", json.dumps(counts_out, ensure_ascii=False, indent=2))
    return dict(total)
