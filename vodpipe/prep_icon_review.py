"""Inspect local shelf crops, re-run suggestions and prepare exact sample exclusions."""
from __future__ import annotations

from base64 import b64encode
from collections import Counter
import json
from pathlib import Path

import cv2
import numpy as np

from .board_context import index
from .board_end import source_for
from .board_scan import bounded_jobs
from .io import field_id, load, records, save, valid_id
from .prep_index import _href, _read
from .prep_item_icons import Bank, SCHEMA, images, recording
from .scan import video


def thumbnail(pair):
    # Show two original crops. The matcher sees only the centre of each picture.
    ok, image = cv2.imencode(".jpg", np.hstack(pair), [cv2.IMWRITE_JPEG_QUALITY, 94])
    if not ok:
        raise ValueError("Could not encode shelf icons")
    return b64encode(image).decode("ascii")


def catalogue(bank):
    """Keep names out of the query and media identifiers out of the HTML."""
    samples, positions, counts = [], {}, Counter()
    for i, (r, clips) in enumerate(zip(bank.rows, bank.clips)):
        plan = {k: r[k] for k in ("source", "game", "tier", "times", "layout", "index")}
        result = bank.match(plan, clips)
        match = result["name"] if result else None
        status = ("agree" if match == r["name"] else "different") if result else "abstain"
        missing = r["name"] not in bank.pool(r["source"], r["game"], r["tier"])
        counts[status] += 1
        if missing:
            counts["missing"] += 1
        positions[r["source"], r["event"]] = i
        samples.append(dict(id=field_id(r), name=r["name"], game=r["game"], n=r["round"],
                            tier=r["tier"], status=status, missing=missing, match=match,
                            times=r["times"], photo=thumbnail(clips)))
    return samples, positions, dict(counts)


def compare(bank, positions, q, board, cap):
    t = q["track"]
    rack = t["rack"]
    icon = rack["item_icon"]
    if icon["key"] != bank.key or "item_from_icon" not in t["flags"]:
        raise ValueError("Rebuild ledger with this exact item icon bank")
    plan = dict(layout=rack["layout"], tier=rack["tier"], index=int(rack["origin"][1:]),
                times=icon["times"], source=recording(board), game=q["game"])
    clips = images(cap, plan)
    result = bank.match(plan, clips)
    if (not result or result["name"] != t["name"]
            or [v["score"] for v in result["votes"]] != icon["scores"]
            or [v["gap"] for v in result["votes"]] != icon["gaps"]):
        raise ValueError("Could not reproduce local icon suggestion")
    votes = [dict(score=v["score"], rival=v["rival"], gap=v["gap"],
                  refs=[dict(i=positions[m["source"], m["event"]], score=m["score"]) for m in v["refs"]])
             for v in result["votes"]]
    return dict(name=result["name"], game=q["game"], n=q["round"], tier=plan["tier"],
                times=plan["times"], photo=thumbnail(clips), votes=votes, target=t.get("target"),
                kind=rack["kind"], origin=plan["index"], dest=t.get("dest"), applied=t["applied"])


def render(bank, samples, totals, hits):
    data = dict(samples=samples, totals=totals, hits=hits, schema=SCHEMA, version=bank.version,
                disabled=bank.disabled, recordings=len({r["source"] for r in bank.rows}))
    body = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return load(Path(__file__).with_name("prep-icons.html")).replace("__ICON_DATA__", body)


def build(jobs, out, pages, items, path, page):
    """Follow the job list only. Embedded video URLs in review pages are ignored."""
    page = Path(page).resolve()
    pages = [Path(p).resolve() for p in pages]
    if page.suffix.lower() != ".html" or page in pages or not pages:
        raise ValueError("Use a separate local HTML output for the icon review")
    bank = Bank.load(path, items)
    samples, positions, totals = catalogue(bank)
    boards = index(records(Path(out)/"boards.jsonl"))
    tasks = index(list(bounded_jobs(jobs, jobs)))
    hits, seen = [], set()
    for file in pages:
        data, events, _ = _read(file)
        g = data["game"]
        if g in seen:
            raise ValueError("Duplicate review game")
        seen.add(g)
        href = _href(file, page.parent)
        trace = index([t for t in records(file.with_name("prep_trace.jsonl")) if t["game"] == g])
        cap = current = None
        try:
            for q in events:
                key = g, q["round"]
                board, row = boards[key], trace[key]
                if (row["source"] != board["source"] or row["board_key"] != board["key"]
                        or q["trace_key"] != row["key"]):
                    raise ValueError("Review page and board differ")
                url = f'{href}#r{q["round"]}-e-{valid_id(q["id"])}'
                i = positions.get((recording(row), q["id"]))
                if i is not None:
                    if (samples[i]["game"], samples[i]["n"]) != key:
                        raise ValueError("Wrong game or round for an item template")
                    samples[i]["url"] = url
                if not ((q["track"] or {}).get("rack") or {}).get("item_icon"):
                    continue
                src = source_for(board, tasks[key])
                if src != current:
                    if cap is not None:
                        cap.release()
                    cap, current = video(src), src
                hit = compare(bank, positions, q, board, cap)
                hits.append(dict(hit, url=url))
        finally:
            if cap is not None:
                cap.release()
    save(page, render(bank, samples, totals, hits))
    return page
