"""Optional pre-shop six-card decisions. Physical layout does not prove protocol order."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

import cv2
import numpy as np

from .board_context import checked_time, index, pair
from .board_end import source_for
from .board_frames import sparse
from .board_scan import bounded_jobs
from .io import field_id, jsonl, records
from .prep_actions import event
from .prep_band import read_band, scan_band
from .prep_draft_titles import DraftTitles, before_pick, consensus, panel_crops
from .prep_gym import decision
from .scan import video
from .vision import Studio


HEADERS = {"bounty": "悬赏决策", "tactic": "战术决策", "store": "机密商店"}
_Y, _X = np.ogrid[-18:19, -18:19]
_RING = ((15.4**2 <= _X**2+_Y**2) & (_X**2+_Y**2 <= 17.7**2)).astype(np.float32)


def read_templates(path):
    shapes = {**dict.fromkeys(HEADERS, (38, 141)), "confirm": (32, 88)}
    with np.load(path, allow_pickle=False) as data:
        if set(data.files) != set(shapes):
            raise ValueError("Expected bounty, tactic, store and confirm templates")
        pack = {k: data[k] for k in shapes}
    if any(im.shape != shapes[k] or im.dtype != np.uint8 or im.std() < 5 for k, im in pack.items()):
        raise ValueError("Invalid draft template. See docs/PREP.md for calibration.")
    return pack


def _peak(src, needle):
    return cv2.minMaxLoc(cv2.matchTemplate(src, needle, cv2.TM_CCOEFF_NORMED))[1]


def _badge(im, x, offset):
    """The local portrait has a turquoise rim. The other players' portraits do not."""
    b, g, r = cv2.split(im[118+offset:208+offset, x-21:x+22].astype(np.int16))
    teal = ((b > 115) & (g > 144) & (g-r > 45) & (b-r > 40) & (g-b > -15) & (g-b < 55))
    mask = teal.astype(np.float32)
    corr = cv2.matchTemplate(mask, _RING, cv2.TM_CCORR)
    _, v, _, (dx, dy) = cv2.minMaxLoc(corr)
    # A solid cyan patch is not a ring.
    if mask[dy+8:dy+29, dx+8:dx+29].mean() > .40:
        return 0., 0
    return round(v/float(_RING.sum()), 3), 136+offset+dy


def observe(image, t, pack):
    head = cv2.cvtColor(image[14:72, 195:356], cv2.COLOR_BGR2GRAY)
    matches = sorted(((_peak(head, pack[k]), k) for k in HEADERS), reverse=True)
    score, key = matches[0]
    if score < .87 or score-matches[1][0] < .07:
        return None
    confirm, marked = [], []
    for i in range(6):
        x, y = 453+277*(i%3), 240*(i//3)
        patch = cv2.cvtColor(image[300+y:404+y, x-140:x-34], cv2.COLOR_BGR2GRAY)
        prob = _peak(patch, pack["confirm"])
        if prob >= .80:
            confirm.append([i, round(prob, 3)])
        rim, center = _badge(image, x, y)
        if rim >= .55:
            marked.append([i, rim, center])
    return dict(t=t, panel=key, header=round(score, 3), confirm=confirm, marked=marked)


def _bounty_suffix(im):
    """Count narrow vertical strokes independently of OCR on I/II/III labels."""
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    parts = cv2.connectedComponentsWithStats((gray < 83).astype(np.uint8))[2][1:]
    bars = sorted(x for x, y, w, h, area in parts
                  if x >= 80 and 2 <= w <= 4 and 10 <= h <= 14 and 9 <= y <= 16 and area >= .8*w*h)
    if (not 1 <= len(bars) <= 3 or any(not 4 <= b-a <= 7 for a, b in zip(bars, bars[1:]))
            or any(x > bars[-1]+3 and area > 8 for x, _, _, _, area in parts)):
        return None
    return int(bars[0])-1, "I"*len(bars)


def title(visible, reader, panel):
    if not reader or not visible:
        return None, []
    parts = [_bounty_suffix(im) if panel == "bounty" else None for _, im in visible]
    crops = [im[:, :suffix[0]] if suffix else im for (_, im), suffix in zip(visible, parts)]
    names, times = [], []
    for (s, score), (t, _), suffix in zip(reader.read(crops), visible, parts):
        if score < .85 or not s.strip():
            continue
        value = s.strip()
        if suffix:
            if not re.fullmatch(r"悬赏[·•.]?[\u4e00-\u9fff]{2,5}", value):
                continue
            value += suffix[1]
        elif panel == "bounty" and value.startswith("悬赏"):
            # No independent evidence for the numeral. Keep the position only.
            continue
        names.append(value)
        times.append(t)
    if len(set(names)) == 1 and len(set(times)) >= 2 and times[-1]-times[0] >= .13:
        return names[0], times
    return None, []


def _run(rows, i, key):
    """Require consecutive observations. Stale hovers do not add to a new choice."""
    group = []
    for q in rows:
        if (len(q[key]) != 1 or q[key][0][0] != i or group and abs(group[-1]-q["t"]) > .22):
            break
        group.append(q["t"])
    return sorted(group)


def resolve(rows, crops=None, reader=None, *, titles=None, snapshots=None):
    """Return at most one local selection per opening, ignoring earlier browsing."""
    if any(a["t"] >= b["t"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected increasing choice timestamps")
    if len(rows) < 3 or rows[-1]["t"]-rows[0]["t"] < .19:
        return None
    keys = {q["panel"] for q in rows}
    key = next(iter(keys)) if len(keys) == 1 else None
    marks = {hit[0] for q in rows for hit in q["marked"]}
    idx = next(iter(marks)) if len(marks) == 1 else None
    flags = ["verify_draft_order"]
    confirm, picked = [], []
    if key is None or len(marks) > 1:
        flags.append("draft_conflict")
    elif idx is not None:
        # The first badge must follow the *last* active confirmation on that card.
        # A timeout can place a badge on a card without a manual decision.
        pos = next(i for i, q in enumerate(rows) if q["marked"])
        picked = _run(rows[pos:], idx, "marked")
        if len(picked) < 2 or picked[-1]-picked[0] < .075:
            flags.append("draft_badge_unseen")
        j = next((j for j in range(pos-1, -1, -1) if rows[j]["confirm"]), None)
        if j is not None and rows[pos]["t"]-rows[j]["t"] <= .65:
            confirm = _run(reversed(rows[:j+1]), idx, "confirm")
        if len(confirm) < 2 or confirm[-1]-confirm[0] < .075:
            flags.append("draft_confirm_unseen")
        if any(v[0] != idx for q in rows[pos:] for v in q["confirm"]):
            flags.append("draft_conflict")
    else:
        flags.append("draft_badge_unseen")
    action = "choice" if len(flags) == 1 else "choice_window"
    press = confirm[-1] if confirm else picked[0] if picked else rows[-1]["t"]
    details, checks = {}, {}
    visible = (crops or {}).get(idx, ()) if key and idx is not None else ()
    selected = None
    if titles and key in titles.patterns and action == "choice":
        before = before_pick(titles, key, snapshots or {}, rows, press)
        details["screen_names"] = [v["name"] if v else None for v in before]
        checks["screen_reads"] = before
        selected = consensus([(t, titles.read(key, cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)))
                              for t, im in visible if t in picked])
    if selected:
        name, read_at = selected["name"], selected["times"]
        checks["title_template"] = selected
    else:
        name, read_at = title(visible, reader, key)
    if name and details and details["screen_names"][idx] not in (None, name):
        # A strong disagreement invalidates the name, not the observed click.
        flags.append("draft_title_conflict")
        name, read_at = None, []
    seen = [q["t"] for q in rows if q["confirm"]]
    proof = dict(panel=key, frames=len(rows), opened=rows[0]["t"], last=rows[-1]["t"],
                 confirm=confirm, marked=picked[:4], read_at=read_at,
                 browsed=sorted({v[0] for q in rows for v in q["confirm"]}), **checks)
    return event(action, min([press]+seen), press, max([press]+picked[:4]+read_at),
                 flags=flags, name=name, panel=HEADERS.get(key), screen_slot=idx, proof=proof, **details)


def scan_round(cap, first, end, pack, reader, titles=None):
    rows, crops, snapshots = [], {}, {}
    for _, time, image in sparse(cap, end, range(-42000, 0, 100), first, end):
        t = round(time, 3)
        if not first <= t < end:
            continue
        q = observe(image, t, pack)
        if not q:
            continue
        rows.append(q)
        if titles and not q["marked"] and len(q["confirm"]) <= 1:
            hover = q["confirm"][0][0] if q["confirm"] else None
            snapshots[t] = panel_crops(image, hover)
        if (reader or titles) and len(q["marked"]) == 1 and not q["confirm"]:
            idx, _, y = q["marked"][0]
            x = 453+277*(idx%3)
            save = crops.setdefault(idx, [])
            if len(save) < 5:
                save.append((t, image[y+26:y+62, x-105:x+36].copy()))
    return resolve(rows, crops, reader, titles=titles, snapshots=snapshots)


def scan(jobs, out, studio, templates, game, *, batch=False, rounds=None, ocr=True, band=None,
         panel_font=None, choices_db=None, items=None):
    """Store separately. The next shop's first frame remains the preparation start."""
    out = Path(out)
    folder = out if batch else out/"prep"/f"game-{game}"
    rows = index([r for r in records(folder/"prep_trace.jsonl") if r["game"] == game])
    boards = index(records(out/"boards.jsonl"))
    tasks = index(list(bounded_jobs(jobs, jobs)))
    pack = read_templates(templates) if templates else None
    strategy = read_band(band) if band else None
    selected = sorted(k for k in rows if (strategy if k[1] == 1 else pack)
                      and (rounds is None or k[1] in rounds))
    if not selected or rounds is not None and {k[1] for k in selected} != set(rounds):
        raise ValueError("Select matching rounds. Use --band for round 1 and --templates for later rounds")
    if bool(panel_font) != bool(choices_db) or (items and not choices_db) or (choices_db and not pack):
        raise ValueError("Use --templates, --panel-font and --choices-db together. --items is optional")
    titles = DraftTitles(panel_font, choices_db, items) if panel_font else None
    reader = Studio(studio, ocr=True) if ocr and pack else None
    results = []
    cap = path = None
    try:
        for key in selected:
            row, board = rows[key], boards[key]
            previous = rows.get((game, key[1]-1))
            if (board["source"] != row["source"] or board["key"] != row["board_key"]
                    or any(r["key"] != field_id({k: v for k, v in r.items() if k != "key"})
                           for r in (previous, row) if r)):
                raise ValueError("Pre-shop scan requires consecutive verified openings")
            src = source_for(board, tasks[key])
            end = checked_time(row["start"])
            if key[1] == 1:
                prior_ends = [job["end"] for job in jobs if job["source"] == row["source"]
                              and job["game"] != game and job["start"] < end]
                first = max([0., end-165]+prior_ends)
            else:
                if (not previous or previous["source"] != row["source"]
                        or previous["board_key"] != boards[pair(previous)]["key"]
                        or source_for(boards[pair(previous)], tasks[pair(previous)]) != src):
                    raise ValueError("Cannot scan across missing rounds or recordings")
                first = max(checked_time(previous["t"])+.001, end-42)
            if path != src:
                if cap is not None:
                    cap.release()
                path, cap = src, video(src)
            if first >= end:
                raise ValueError("No interval before this preparation")
            if key[1] == 1:
                q = scan_band(cap, first, end, strategy, tasks[key].get("band"))
            else:
                q = scan_round(cap, first, end, pack, reader, titles)
            data = dict(schema=1, source=row["source"], game=game, round=row["round"],
                        trace_key=row["key"], previous_key=previous["key"] if previous else None,
                        start=first, end=end,
                        event=q, projection=decision(q) if q else None)
            results.append(dict(data, key=field_id(data)))
    finally:
        if cap is not None:
            cap.release()
    jsonl(folder/(f"prep_choices-{game}.jsonl" if batch else "prep_choices.jsonl"), results)
    return dict(scanned=len(results), **Counter(v["event"]["action"] for v in results if v["event"]))
