"""Measure burst corroboration of *existing* queue landings without changing the queue.

Run from the project root after installing stronghold-vod-pipeline. No ArkHarness
runtime or external model is involved. The ledger is a reference, not a human label.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

import cv2

from vodpipe import prep_elite, prep_pick, prep_receipt_slots
from vodpipe.board_context import index, pair
from vodpipe.board_end import source_for
from vodpipe.board_frames import BoardUI
from vodpipe.board_rewind import LockMatcher
from vodpipe.board_scan import bounded_jobs
from vodpipe.io import records
from vodpipe.prep_ledger import _key, _ordered
from vodpipe.prep_read import read_cues
from vodpipe.scan import video
from vodpipe.templates import Library


def events(row, book):
    if (pair(row) != pair(book) or row["source"] != book["source"] or row["board_key"] != book["board_key"]
            or _key(book) != book["key"] or _key(row) != row["key"] or row["key"] != book["trace_key"]):
        raise ValueError("Different preparation evidence")
    updates = sorted(row["actions"] + book.get("extra_actions", []), key=lambda q: q["t_s"])
    updated = dict(row, actions=updates)
    if book.get("picks"):
        updated = prep_pick.apply(updated, book["picks"])
    updated["automatic"] = row["automatic"] + book.get("extra_automatic", [])
    views = {s["id"]: s["evidence"] for s in book["steps"]}
    ordered = _ordered(prep_receipt_slots.apply(updated, book.get("receipts", {}), views, book.get("receipt_slots", {})))
    if [q["id"] for q in ordered] != [s["id"] for s in book["steps"]]:
        raise ValueError("Unpaired event IDs")
    return ordered


def measure(reader, row, book):
    ordered = events(row, book)
    landings = {v["promotion"]: v for v in book["landings"]}
    contacts = book.get("token_contacts", ())
    counts = Counter(rounds=1)
    for i, original in enumerate(book["steps"]):
        if original["action"] != "promote":
            continue
        if "elite_visual" in original:
            raise ValueError("Supply a reference ledger without visual promotion matching")
        counts["promotions"] += 1
        landing = landings.get(original["id"])
        if not landing or not original["applied"] or original["basis"] != "merge":
            counts["unpaired"] += 1
            continue
        start, end = prep_elite.interval(row, ordered, i, contacts)
        visual = reader.read(row, start, end)
        step = dict(original, elite_visual=visual)
        prep_elite.finish(reader, row, ordered, i, contacts, step, landing)
        prep_elite.validate(step, visual, landing, start, end, prep_elite.shifts(row, ordered, i, contacts))
        area = "hand" if landing["slot"].startswith("h") else "board"
        counts[area] += 1
        counts["status_" + visual["status"]] += 1
        counts["confirmed_" + area] += visual["status"] == "confirmed"
        counts["confirmed_on_retry"] += bool(visual.get("support"))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("jobs", "input", "board", "banks", "controls", "cues"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--games", nargs="+", type=int, required=True)
    args = parser.parse_args()
    if len(set(args.games)) != len(args.games):
        parser.error("Duplicate game")
    cv2.setNumThreads(1)
    raw = records(args.jobs)
    jobs = index(list(bounded_jobs(raw, raw)))
    boards = index(records(args.input / "boards.jsonl"))
    ranks = read_cues(args.cues)["ranks"]
    ui = BoardUI(args.board / "emblems.npz", Library(args.controls, args.settings))
    model = LockMatcher(args.board)
    total = Counter()
    for game in args.games:
        folder = args.input / "prep" / f"game-{game}"
        rows = records(folder / "prep_trace.jsonl")
        books = records(folder / "prep_ledger.jsonl")
        if not rows or len(index(rows)) != len(rows) or any(q["game"] != game for q in rows):
            raise ValueError("Mismatched reference games")
        paths = {source_for(boards[pair(q)], jobs[pair(q)]) for q in rows}
        if len(paths) != 1 or any(q["board_key"] != boards[pair(q)]["key"] for q in rows):
            raise ValueError("Mismatched source recording")
        path = paths.pop()
        labels = records(args.banks / f"{game}.jsonl")
        if not labels or path in {Path(jobs[pair(lab)]["video"]).resolve() for lab in labels}:
            raise ValueError("Build the reference bank from other recordings")
        cap = video(path)
        try:
            reader = prep_elite.Reader(args.banks / f"{game}.npz", lambda: cap, lambda: model, ranks, ui)
            for row, book in zip(rows, books, strict=True):
                total.update(measure(reader, row, book))
        finally:
            cap.release()
    print(json.dumps(dict(games=len(args.games), **total), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
