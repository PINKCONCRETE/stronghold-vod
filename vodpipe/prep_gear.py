"""Optional local inspection of equipment hovers and the replacement dialog.

A cursor over an option, even on the last visible frame, is not a click. Keep
the observations independent of the shop, inventory and promotion decisions.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from .board_context import index, pair
from .board_end import source_for
from .board_frames import sparse
from .board_prep import locate
from .board_scan import bounded_jobs
from .io import field_id, jsonl, records
from .prep_gym import journal
from .scan import video
from .vision import Studio


def templates(path):
    expected = dict(active=(42, 42), full=(28, 84), replace=(36, 128), pointer=(46, 46))
    cues = {}
    with np.load(path, allow_pickle=False) as bank:
        for key, shape in expected.items():
            if key not in bank:
                raise ValueError(f"Missing equipment cue {key}")
            img = bank[key]
            if img.dtype != np.uint8 or img.shape != shape or img.std() < 5:
                raise ValueError(f"Invalid equipment cue {key}")
            cues[key] = img
    return cues


def _match(gray, cue, rect):
    x, y, x1, y1 = rect
    result = cv2.matchTemplate(gray[y:y1, x:x1], cue, cv2.TM_CCOEFF_NORMED)
    _, best, _, (u, v) = cv2.minMaxLoc(result)
    return (x+u+cue.shape[1]//2, y+v+cue.shape[0]//2, round(float(best), 3))


def from_prompt(x, y, full):
    """The empty pocket may be on either side. Require one fitting unit center."""
    spots = [(f"h{i}", 174+93.35*i, 506) for i in range(10)]
    for row, top in ((12, 155), (11, 215), (10, 281), (9, 353)):
        for col in range(10):
            slot = f"{col},{row}"
            spots.append((slot, locate("folded", slot)[0], top))
    hits = [(slot, pocket) for slot, cx, cy in spots if abs(cy-y) <= 5
            for offset, pocket in ([(0, None)] if full else [(-23.5, 0), (23.5, 1)])
            if abs(cx+offset-x) <= 9]
    if len(hits) == 1:
        return hits[0]


def _hover(gray, cues):
    for kind, threshold in (("full", .82), ("active", .80)):
        x, y, score = _match(gray, cues[kind], (85, 120, 1170, 552))
        if score < threshold:
            continue
        hit = from_prompt(x, y, kind == "full")
        if hit:
            return dict(slot=hit[0], pocket=hit[1], full=kind == "full", score=score)


def _read_dialog(image, gray, cues, reader):
    # Both buttons must be in the same settled panel. Ignore sliding edges.
    if any(_match(gray, cues["replace"], (x-70, 526, x+70, 574))[2] < .77 for x in (875, 1091)):
        return None
    x, y, score = _match(gray, cues["pointer"], (758, 488, 1215, 638))
    x, y = x-21, y-24
    pointer = None
    if score >= .76 and 529 <= y <= 573:
        pointer = next((i for i, cx in enumerate((875, 1091)) if abs(x-cx) <= 88), None)
    result = dict(pointer=pointer)
    if reader.ocr:
        crops = [image[205:232, 847:1138], image[315:348, 854:968], image[315:348, 1070:1188]]
        for i, (raw, conf) in enumerate(reader.read(crops)):
            name = reader.sf.canonical_name(raw)
            if conf >= .90 and reader.names.get(name) is (i != 0):
                result[("target", "first", "second")[i]] = name
    return result


def _same(samples, key):
    values = [s[key] for s in samples if s.get(key) is not None]
    return values[0] if len(values) >= 2 and len(set(values)) == 1 else None


def _last_run(samples, key):
    result = []
    for q in reversed(samples):
        if not q.get(key):
            if result:
                break
            continue
        if result and result[-1]["t"]-q["t"] > .24:
            break
        result.append(q)
    return result[::-1]


def resolve(samples, drag, sightings, actions):
    """Corroborate the endpoint, never promote an unproven drop to an intent."""
    if any(a["t"] >= b["t"] for a, b in zip(samples, samples[1:])):
        raise ValueError("Equipment observations out of order")
    hover, dialog = None, None
    hits = _last_run([s for s in samples if s["t"] <= drag["t_s"]+.04], "hover")
    if len(hits) >= 2 and drag["t_s"]-hits[-1]["t"] <= .19:
        targets = [s["hover"] for s in hits[-2:]]
        slot = _same(targets, "slot")
        if slot and hits[-1]["t"]-hits[-2]["t"] >= .035:
            hover = dict(slot=slot, t=hits[-1]["t"], start=hits[-2]["t"],
                         full=all(v["full"] for v in targets), pocket=_same(targets, "pocket"))
            a = drag["before_s"]
            seen = [s for s in sightings if s["slot"] == slot and 0 < a-s["t"] <= 2.]
            if seen and len({s["name"] for s in seen}) == 1 and not any(
                    seen[-1]["t"] < q["t_s"] < a and q["action"] in ("move", "drag", "sell", "sale_window")
                    for q in actions):
                hover.update(prior_name=seen[-1]["name"], prior_t=seen[-1]["t"])
    panel = _last_run([s for s in samples if s["t"] > drag["t_s"]], "dialog")
    if len(panel) >= 2 and panel[-1]["t"]-panel[0]["t"] >= .12:
        opts = [s["dialog"] for s in panel]
        dialog = dict(start=panel[0]["t"], t=panel[-1]["t"], frames=len(panel),
                      target=_same(opts, "target"), options=[_same(opts, k) for k in ("first", "second")],
                      pointer=_same(opts[-2:], "pointer"))
    flags = []
    known = {v for v in (drag.get("target_name"), (hover or {}).get("prior_name"),
                         (dialog or {}).get("target")) if v}
    if len(known) > 1:
        flags.append("target_conflict")
    if dialog:
        flags.append("replacement_unconfirmed")
    if drag["action"] == "item_drag":
        flags.append("item_result_unseen")
    return dict(id=drag["id"], action=drag["action"], name=drag.get("name"), t_s=drag["t_s"],
                hover=hover, dialog=dialog, flags=flags, reviewed=False)


def inspect(cap, row, cues, reader):
    drags = [q for q in row["actions"] if q["action"] in ("item_drag", "equip")]
    for i, drag in enumerate(drags):
        t = drag["t_s"]
        start = max(drag["before_s"], t-.55)
        end = min(row["t"], t+3., drags[i+1]["before_s"] if i+1 < len(drags) else row["t"])
        times = list(range(-530, 1, 66)) + [0] + list(range(240, 3000, 150))
        samples = []
        for dt, stamp, frame in sparse(cap, t, times, start-.001, end):
            if dt > 0 and stamp-t >= 1.65 and not any(s.get("dialog") for s in samples):
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            sample = dict(t=round(stamp, 3))
            if dt <= 0:
                sample["hover"] = _hover(gray, cues)
            else:
                sample["dialog"] = _read_dialog(frame, gray, cues, reader)
            samples.append(sample)
        yield resolve(samples, drag, row["sightings"], row["actions"])


def link_loadouts(items):
    """A later panel can show the net change, not the exact instant of a click."""
    last = {}
    for v in items:
        dialog, hover = v["dialog"], v["hover"]
        if not dialog or not hover or not dialog["target"] or "target_conflict" in v["flags"]:
            continue
        key = (dialog["target"], hover["slot"])
        prior = last.get(key)
        last[key] = v
        if not prior or not prior["name"] or dialog["start"]-prior["dialog"]["t"] > 45:
            continue
        old = prior["dialog"]["options"]
        new = dialog["options"]
        if not all(old+new) or len(set(old)) < 2 or prior["name"] in old:
            continue
        removed, added = Counter(old)-Counter(new), Counter(new)-Counter(old)
        if removed.total() != 1 or added != Counter([prior["name"]]):
            continue
        i = old.index(next(iter(removed)))
        prior["later"] = dict(id=v["id"], t=dialog["start"], options=new,
                              lost=old[i], gained=prior["name"], pointer_agrees=prior["dialog"]["pointer"] == i)


def scan(jobs, out, studio, path, *, game=None, ocr=True, rules=None, board=None, plaques=None):
    root = Path(out)
    directory = root if game is None else root/"prep"/f"game-{game}"
    traces = records(directory/"prep_trace.jsonl")
    boards = index(records(root/"boards.jsonl"))
    tasks = index(list(bounded_jobs(jobs, jobs)))
    cues = templates(path)
    reader = Studio(studio, ocr=ocr)
    if rules:
        if not board or not plaques:
            raise ValueError("Supply the board poses and plaques for equipment checks")
        from .board_rewind import LockMatcher
        from .prep_loadout import attach, item_rules
        from .prep_pockets import check, profile
        from .prep_read import read_cues
        from .prep_shelf import inspect as inspect_shelf
        table = item_rules(rules)
        signature = profile(board, plaques)
        model = LockMatcher(Path(board))
        ranks = read_cues(plaques)["ranks"]
    stats = Counter()
    cap = current = None
    result = []
    try:
        for row in traces:
            ident = pair(row)
            raw = boards[ident]
            key = field_id({k: v for k, v in row.items() if k != "key"})
            if (row["key"] != key or row["board_key"] != raw["key"] or row["source"] != raw["source"]
                    or game is not None and row["game"] != game):
                raise ValueError("Stale preparation evidence")
            src = source_for(raw, tasks[ident])
            if current != src:
                if cap is not None:
                    cap.release()
                cap = video(src)
                current = src
            items = list(inspect(cap, row, cues, reader))
            link_loadouts(items)
            if rules:
                samples = check(cap, row, items, ranks, model, root/"pocket_cache", signature)
                attach(row, items, samples, table)
                inspect_shelf(cap, row, items, ranks, table)
                stats.update(checked_targets=sum(bool(v.get("loadout")) for v in items),
                             item_moves=sum(bool(v.get("reorder")) for v in items),
                             supported=sum(bool(v.get("loadout", {}).get("supported")) for v in items))
            result.append(dict(schema=1, game=row["game"], round=row["round"], source=row["source"],
                               trace_key=key, items=items))
            stats.update(drags=len(items), hovered=sum(bool(v["hover"]) for v in items),
                         replacements=sum(bool(v["dialog"]) for v in items),
                         targets=sum(bool(v["dialog"] and v["dialog"]["target"]) for v in items),
                         later_checks=sum("later" in v for v in items))
    finally:
        if cap is not None:
            cap.release()
    jsonl(directory/"prep_items.jsonl", result)
    jsonl(directory/"prep_intents.jsonl", journal(traces, result))
    return dict(stats)
