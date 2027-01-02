"""Opt-in preparation pass. Reuse calibrated inputs without touching the opening scan."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path

from .board_context import index, pair, track
from .board_end import source_for
from .board_flags import snapshots
from .board_frames import sparse
from .board_rewind import LockMatcher
from .board_scan import bounded_jobs
from .io import field_id, jsonl, load, records, save, valid_id
from .prep_gym import journal
from .prep_levels import probe
from .prep_promotions import counts
from .prep_read import PrepReader, read_cues
from .prep_roster import roster
from .prep_sales import sale_checks
from .prep_trace import summary, trace
from .scan import video
from .templates import Library
from .vision import Studio


def digest(file):
    with Path(file).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(bank, studio, folder, cues, dense):
    modules = ["prep_scan", "prep_levels", "prep_read", "prep_roster", "prep_sales",
               "board_prep", "board_rewind", "board_frames", "board_geometry", "controls",
               "vision", "poses", "digits", "templates", "scan", "rules"]
    paths = [Path(__file__).with_name(m+".py") for m in modules]
    paths.extend([folder/"poses.npz", folder/"emblems.npz"])
    if (folder/"boss_poses.npz").exists():
        paths.append(folder/"boss_poses.npz")
    if cues:
        paths.append(cues)
    return field_id([1, bank.identity, studio.identity(), studio.ocr, dense, [digest(p) for p in paths]])


def observe(cap, job, board, window, reader, model, shop, dense):
    start, end = job["start"], board["t"]
    if not start < end <= job.get("until", float("inf")):
        raise ValueError("Invalid preparation bounds")
    reader.previous.clear()
    rows = []
    for dt, t, image in sparse(cap, start, range(0, round((end-start)*1000), 100), max(0., start-.02), end):
        rows.append(reader.observe(image, t, job["round"] >= 14, plaques=dt % 200 == 0))
    readings = roster(cap, model, rows, start, end, dense=dense) if reader.cues else []
    levels = probe(cap, reader.studio, reader.ui, job, end, shop)
    checks = sale_checks(cap, reader, rows, start, end, model=model)
    return dict(board_key=board["key"], shop_key=window["key"], source=job["source"],
                game=job["game"], round=job["round"], start=start, rows=rows,
                levels=levels, sightings=readings, sale_checks=checks)


def scan(jobs, out, studio, folder, controls, settings, cues, chess, *,
         game=None, shop=None, ocr=True, dense=False, shop_font=None, shop_art=None):
    out, folder = Path(out), Path(folder)
    shop = Path(shop) if shop else out
    original = index(jobs)
    bounded = index(list(bounded_jobs(jobs, jobs)))
    raw = records(out/"boards.jsonl")
    safe = records(out/"board_snapshots.jsonl")
    if not raw or list(snapshots(raw)) != safe:
        raise ValueError("Board and opening snapshots do not agree")
    boards, screened = index(raw), index(safe)
    windows = index(records(shop/"windows.jsonl"))
    candidates = records(shop/"candidates.jsonl")
    groups = defaultdict(list)
    for v in candidates:
        if pair(v) not in windows or windows[pair(v)]["source"] != v["source"]:
            raise ValueError("Unexpected shop source")
        groups[pair(v)].append(v)
    selected = sorted(k for k in boards if game is None or k[0] == game)
    if not selected or any(k not in original or k not in windows for k in selected):
        raise ValueError("No matching preparation, shop and board batch")
    limits = counts(chess)
    bank = Library(controls, settings)
    engine = Studio(studio, ocr=ocr, shop_font=shop_font, shop_art=shop_art)
    engine.labels = bank.labels
    kinds = {k: "item" if v else "chess" for k, v in engine.names.items()}
    reader = PrepReader(bank, engine, folder, read_cues(cues) if cues else None)
    profile = identity(bank, engine, folder, cues, dense)
    model = path = cap = None
    traces = []
    try:
        for key in selected:
            g, n = key
            job, window = original[key], windows[key]
            src = source_for(boards[key], bounded[key])
            if source_for(window, job) != src:
                raise ValueError("Shop and board scans reference different videos")
            offers = records(shop/"cache"/(valid_id(window["key"])+".jsonl"))
            if len(offers) != window["frames"]:
                raise ValueError("Incomplete shop cache")
            events = groups[key]
            code = field_id([profile, boards[key]["key"], window["key"], boards[key]["t"], events])
            target = out/"prep_cache"/(code+".json")
            if target.is_file():
                cached = json.loads(load(target))
                if cached["key"] != code or field_id(cached["data"]) != cached["digest"]:
                    raise ValueError("Inconsistent preparation cache")
                data = cached["data"]
            else:
                if path != src:
                    if cap is not None:
                        cap.release()
                    cap, path = video(src), src
                if cues and model is None:
                    model = LockMatcher(folder)
                data = observe(cap, job, boards[key], window, reader, model, events, dense)
                save(target, json.dumps(dict(key=code, data=data, digest=field_id(data)), ensure_ascii=False,
                                       separators=(",", ":"), allow_nan=False))
            row = trace(screened[key], screened.get((g, n-1)), events, offers, data,
                        kinds, limits, job.get("band") == "band_bonus")
            traces.append(row)
            print(f"G{g:02} R{n:02}", len(row["actions"]), "action observations,",
                  len(row["automatic"]), "promotion hints", flush=True)
    finally:
        if cap is not None:
            cap.release()
    # Per-game runs get their own summaries so they cannot erase a batch.
    destination = out if game is None else out/"prep"/f"game-{game}"
    events = [e for k in selected for e in groups[k]]
    contexts = list(track([boards[k] for k in selected], [screened[k] for k in selected], events, traces))
    jsonl(destination/"prep_trace.jsonl", traces)
    jsonl(destination/"prep_intents.jsonl", journal(traces))
    jsonl(destination/"board_context.jsonl", contexts)
    result = dict(summary(traces), occlusion_hints=sum(len(q["hints"]) for q in contexts))
    save(destination/"prep_summary.json", json.dumps(result, ensure_ascii=False, indent=2))
    return result
