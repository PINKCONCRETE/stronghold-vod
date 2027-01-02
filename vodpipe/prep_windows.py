"""Use the observed opening time as the exclusive shop boundary."""
from __future__ import annotations

from pathlib import Path

from .board_context import checked_time, index, pair
from .board_scan import bounded_jobs
from .io import field_id, jsonl, records, valid_id


def effective(job, boundary):
    """Bind both the requested window and the adjusted window to the cache."""
    if boundary["manifest"] != field_id(job):
        raise ValueError("Opening belongs to a different shop manifest")
    t = checked_time(boundary["until"])
    if not checked_time(job["start"]) < t <= job.get("until", float("inf")):
        raise ValueError("Invalid opening time for a shop")
    return dict(job, end=t, opening_key=valid_id(boundary["board"]), manifest_key=boundary["manifest"])


def plan(jobs, selected, boards):
    from .board_end import source_for
    original, detected = index(jobs), index(boards)
    for bounded in bounded_jobs(jobs, selected):
        key = pair(bounded)
        board = detected.get(key)
        if not board or key not in original:
            raise ValueError("Missing opening for the selected game and round")
        source_for(board, bounded)
        boundary = dict(until=board["t"], board=board["key"], manifest=field_id(original[key]))
        if boundary["until"] > bounded.get("until", float("inf")):
            raise ValueError("Shop interval extends through another round")
        yield effective(original[key], boundary), boundary


def verify(window, board):
    boundary = window.get("through")
    if boundary is not None and (not board or pair(window) != pair(board) or window["source"] != board["source"]
                                 or boundary["board"] != board["key"] or boundary["until"] != board["t"]):
        raise ValueError("Extended shop does not match the current opening")


def verify_batch(out, shop, game):
    windows = [w for w in records(Path(shop)/"windows.jsonl") if w.get("through")
               and (game is None or w["game"] == game)]
    if windows:
        boards = index(records(Path(out)/"boards.jsonl"))
        for window in windows:
            verify(window, boards.get(pair(window)))


def scan(jobs, selected, openings, out, studio, hz, ocr, roi, controls, settings, *, shop_font=None, shop_art=None):
    """Leave the input jobs and any previous board scans unchanged."""
    from .scan import scan as read_shops
    planned = list(plan(jobs, selected, records(Path(openings)/"boards.jsonl")))
    work = [job for job, _ in planned]
    rows = read_shops(work, studio, out, hz, ocr, roi, controls, settings, shop_font=shop_font, shop_art=shop_art)
    result = []
    for row, (job, boundary) in zip(rows, planned, strict=True):
        if pair(row) != pair(job) or row["source"] != job["source"]:
            raise ValueError("Inconsistent extended shop scan")
        result.append(dict(row, through=boundary))
    jsonl(Path(out)/"windows.jsonl", result)
    return result
