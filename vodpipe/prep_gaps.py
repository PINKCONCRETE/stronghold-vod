"""Local fallback when an operator was moved with the shop closed."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import _score, gray, sparse, standings
from .board_prep import locked_position
from .io import field_id, load, save
from .prep_contacts import actions, arrow, window
from .prep_read import _rank_hits, positions
from .prep_release import changes
from .prep_roster import _centers, _match
from .prep_scan import digest
from .prep_spots import adjacent, endpoints, split


def folded_slots(image, ranks):
    """Screen columns in the wide view. The item rack at y=439 is excluded."""
    mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    result = {}
    for j, y in enumerate((174, 235, 302, 374, 527)):
        pitch = (73., 76.6, 79.8, 83.3, 93.35)[j]
        base = 150 if j == 4 else 616-5*pitch
        for high in ((False,) if j == 4 else (False, True)):
            line = y-round(15+j*.8) if high else y
            for x, tier, score in _rank_hits(mono, ranks, line, 5):
                i = round((x-base)/pitch)
                if score < .74 or not 0 <= i <= 9 or abs(x-base-i*pitch) > 6:
                    continue
                s = f"h{i}" if j == 4 else f"{i},{12-j}"
                if s not in result or score > result[s][2]:
                    result[s] = [tier, x, score, high]
    return result


def _frame(image, ui, ranks, boss):
    hud, bank = gray(image), ui.bank
    if not bank.hit(hud, "rest") or ui.spectator(image) or standings(image) or bank.hit(hud, "battle"):
        return "cut", {}
    if any(bank.hit(hud, k) for k in ("range", "health", "sale")):
        return None
    if bank.hit(hud, "folded"):
        return "folded", folded_slots(image, ranks)
    if bank.hit(hud, "level") and bank.hit(hud, "collapse"):
        return "shop", {k: v for k, v in positions(image, ranks, boss).items() if v[2] >= .74}


def press_glow(image, ui, q, t):
    """The active hand can illuminate the spectator detector's entire strip.

    Never use that frame to read occupants. Only the last sample at pickup
    can be set aside, with independent owner controls and a full hand rail.
    """
    if (q["action"] != "drag" or not q.get("name") or q["proof"].get("name_frames", 0) < 2
            or not .085 <= window(q)[0]-t <= .16):
        return
    hud = gray(image)
    if (not all(ui.bank.hit(hud, key) for key in ("rest", "ready", "folded"))
            or ui.bank.hit(hud, "battle") or standings(image)
            or _score(image[162:454, 70:151], ui.refs["back"]) >= .65):
        return
    b, g, r = cv2.split(image[570:638, 140:1090].astype(np.int16))
    bright = (b >= 145) & (g >= 155) & (g-r > 40) & (b-r > 35) & (abs(g-b) < 35)
    levels = [int(100*v.mean()) for v in np.split(bright, 10, axis=1)]
    if sum(v >= 35 for v in levels) >= 4 and max(levels[7:9]) >= 80 and min(levels[:2]) <= 10:
        return dict(t=t, levels=levels)


def plan(row, frames):
    groups = split(row, frames)
    events = actions(row)
    for i, q in enumerate(events):
        if q["action"] != "drag":
            continue
        a, z = window(q)
        left = events[i-1]["t_s"]+.10 if i else row["start"]
        right = window(events[i+1])[0]-.04 if i+1 < len(events) else row["t"]
        for side in ("before", "after"):
            visible = adjacent(groups[q["id"], side], side)
            if len(visible) >= 2 and all(x["slots"] for x in visible):
                continue
            samples = ([a-x for x in (.50, .33, .20, .12)] if side == "before"
                       else [z+x for x in (.20, .28, .37, .47, .56)])
            for t in samples:
                if left < t < right:
                    yield round((t-row["start"])*1000), q["id"], side


def _wide_pose(model, image, t, slot, slots, boss):
    if slot.startswith("h"):
        key = "0,9"
        centers = {key: (slots[slot][1]+24, 605, 1.06)}
    else:
        key = slot
        centers = {k: locked_position(k, p[3], boss) for k, p in slots.items() if "," in k}
    vote = model._inspect([(t, image, "folded")], key, centers)["hits"][0]
    return {k: vote[k] for k in ("t", "top", "score", "gap", "passed")}


def _wide_changes(a, b, images, boss):
    if not a or not b or not all(v.get("camera") == "folded" for v in a+b):
        return {}
    crops = {}
    for frame in a+b:
        t = frame["t"]
        for slot, plaque in frame["slots"].items():
            if slot.startswith("h"):
                x, y, scale = plaque[1]+24, 605, 1.06
            else:
                x, y, scale = locked_position(slot, plaque[3], boss)
            w = round(26*scale)
            image = images[t][y-round(77*scale):y-round(20*scale), x-w:x+w]
            crops[t, slot] = cv2.resize(image, (36, 40), interpolation=cv2.INTER_AREA)
    return changes(a, b, crops)


def inspect(cap, model, row, frames, todo, ui, ranks):
    start, boss = row["start"], row["round"] >= 14
    grouped, wanted, images = defaultdict(list), defaultdict(set), {}
    pickups = {}
    raw = {q["id"]: q for q in actions(row)}
    for dt, key, side in todo:
        wanted[dt].add((key, side))
    for dt, ts, image in sparse(cap, start, sorted(wanted), start, row["t"]):
        stamp = round(ts, 3)
        result = _frame(image, ui, ranks, boss)
        for key, side in sorted(wanted[dt]):
            if result and result[0] == "cut":
                glow = press_glow(image, ui, raw[key], stamp) if side == "before" else None
                if glow:
                    pickups[key] = glow
                grouped[key, side].append(None if glow else "cut")
                continue
            if not result or not result[1]:
                grouped[key, side].append(None)
                continue
            mode, slots = result
            images[stamp] = image
            dest = raw[key].get("dest")
            marks = {}
            if mode == "shop" and dest and "," in dest and dest in slots:
                marks[dest] = arrow(image, dest, slots[dest])
            grouped[key, side].append(dict(t=stamp, slots=slots, arrows=marks, layout=None,
                                           shelf=None, mode="shop", camera=mode))
    observed = split(row, frames)
    good = {}
    for k, samples in grouped.items():
        current = []
        for v in samples if k[1] == "after" else samples[::-1]:
            if v == "cut":
                break
            if not v or current and v["camera"] != current[-1]["camera"]:
                if current:
                    break
                continue
            current.append(v)
        if len(current) >= 2:
            good[k] = sorted(current, key=lambda x: x["t"])
    output = []
    for key in pickups:
        first, last = good.get((key, "before"), []), good.get((key, "after"), [])
        if (min(len(first), len(last)) < 3 or any(v["camera"] != "folded" for v in first+last)
                or pickups[key]["t"]-first[-1]["t"] > .16
                or any({k: p[0] for k, p in f["slots"].items()} !=
                       {k: p[0] for k, p in first[0]["slots"].items()} for f in first[1:])):
            good.pop((key, "before"), None)
    for (key, side), values in good.items():
        pair = [good.get((key, s)) or adjacent(observed[key, s], s) for s in ("before", "after")]
        needed = endpoints(raw[key], *pair)
        dest = raw[key].get("dest")
        if dest:
            needed.add(dest)
        checks = []
        for f in values[-2:]:
            slots, t = f["slots"], f["t"]
            for slot in sorted(needed & slots.keys()):
                if f["camera"] == "folded":
                    hit = _wide_pose(model, images[t], t, slot, slots, boss)
                else:
                    hit = _match(model, images[t], t, slot, slots, _centers(slots))
                checks.append(dict(hit, slot=slot, tier=slots[slot][0], high=slots[slot][3]))
        delta = _wide_changes(*pair, images, boss) if side == "after" else {}
        entry = dict(id=key, side=side, frames=values, votes=checks, changes=delta)
        if side == "before" and key in pickups:
            entry["press_glow"] = pickups[key]
        output.append(entry)
    return output


def cached(cache, signature, row, frames, get_cap, get_model, ui, ranks):
    todo = list(plan(row, frames))
    if not todo:
        return []
    key = field_id([signature, digest(__file__), digest(Path(__file__).with_name("prep_release.py")),
                    row["board_key"], row["round"],
                    row["start"], row["t"], todo, frames])
    file = Path(cache)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        if data["key"] != key or field_id(data["readings"]) != data["digest"]:
            raise ValueError("Invalid supplementary roster cache")
        return data["readings"]
    readings = inspect(get_cap(), get_model(), row, frames, todo, ui, ranks)
    save(file, json.dumps(dict(key=key, digest=field_id(readings), readings=readings),
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return readings
