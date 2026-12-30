"""Supplement a replacement dialog with its red selection border and tray on exit."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import sparse, gray
from .io import field_id, load, save
from .prep_contacts import window
from .prep_gear import _match
from .prep_pointer import pointer
from .prep_rack_probe import _pairs, _scene
from .prep_scan import digest


def _red(roi):
    b, g, r = cv2.split(roi.astype(np.int16))
    return round(float(((r > 100) & (r-g > 61) & (r-b > 52)).mean()), 3)


def button(image, mono, cue):
    result = []
    for x in (875, 1091):
        score = _match(mono, cue, (x-70, 526, x+70, 574))[2]
        result.append(dict(normal=score, left=_red(image[290:522, x-95:x-85]),
                           right=_red(image[290:522, x+85:x+95]), red=_red(image[525:572, x-92:x+92])))
    return result


def capacity(image, bank):
    # The overflow band is wider and red. The ordinary "equipment full"
    # notice must also match its text over the two other capacity notices.
    strip = [_red(image[532:548, a:b]) for a, b in ((438, 482), (465, 825), (803, 849))]
    if min(strip) > .35:
        return "overflow"
    if max(strip[::2]) >= .07 or not bank.has("equipment_full"):
        return
    screen = gray(image)
    score = bank.score(screen, "equipment_full")
    if (score >= .93 and all(not bank.has(k) or bank.score(screen, k) <= score-.04
                             for k in ("reserve_full", "roster_full"))):
        return "equipment_full"


def observe(cap, q, dialog, boss, bounds, ui, ranks, cues):
    low, high = bounds
    start, release = window(q)
    end = dialog["t"]
    fps = cap.get(cv2.CAP_PROP_FPS)
    times = {}
    for t in (start-d for d in (.72, .56, .45, .36, .30, .267, .23, .20, .167, .133, .10, .067)):
        if low+.04 < t:
            times[round(t*1000)] = "before"
    for k in range(round((end-.17)*fps), round((end+.72)*fps)+1):
        if release+.04 < k/fps < high-.034:
            times[round(k/fps*1000)] = "after"
    for delta in (.8, .9, 1., 1.13, 1.26, 1.4):
        if end+delta < high-.04:
            times[round((end+delta)*1000)] = "after"
    result = dict(before=[], after=[], press=[], controls=[])
    patches = {}
    if not times:
        return result
    for dt, stamp, image in sparse(cap, 0, sorted(times), low, high):
        t = round(stamp, 3)
        mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        side = times[dt]
        if side == "before" and start-.36 <= t < start-.018:
            result["press"].append(dict(t=t, **pointer(mono, cues["pointer"])))
        if side == "after":
            if t <= end+.74:
                buttons = button(image, mono, cues["replace"])
                result["controls"].append(dict(t=t, buttons=buttons))
                if t < end+.34 or max(b["normal"] for b in buttons) > .69:
                    continue
        sample, patch = _scene(t, image, mono, ui, ranks, boss)
        if not patch:
            if side == "after" and t-end < .43:
                continue
            from .prep_folded_tray import scene
            sample, patch = scene(t, image, mono, ui, ranks, boss, cues["pointer"])
        if not patch or not sample["layout"] or sample["shelf"] is None:
            continue
        sample["capacity"] = capacity(image, ui.bank)
        result[side].append(sample)
        patches[t] = patch
    result["pairs"] = _pairs(result, patches)
    if q.get("name") == "拟态物质":
        # The panel can leave the old icon visible during its exit. Compare
        # two full shelf readings only after the overflow notice appears.
        filled = [v for v in result["after"] if v["capacity"] == "overflow" and v["t"] <= end+1.15]
        if len(filled) >= 3:
            result["filled_pairs"] = _pairs(dict(result, after=filled), patches)
    return result


def collect(root, signature, row, views, gear, get_cap, ui, ranks, cues):
    items = {v["id"]: v for v in gear["items"] if v.get("dialog")}
    if not items:
        return
    modules = ("prep_replace_probe", "prep_pointer", "prep_rack_probe", "prep_release",
               "prep_contacts", "prep_gear", "prep_grid", "prep_pockets", "board_frames",
               "prep_folded_tray", "prep_tray_layout", "prep_gaps")
    profile = [digest(Path(__file__).with_name(m+".py")) for m in modules]
    for q in row["actions"]:
        key = q["id"]
        if key not in items or not views[key].get("replacement"):
            continue
        panel = items[key]["dialog"]
        end = views[key]["replacement"]["until"]
        low = max([v["t_s"] for v in row["actions"]+row["automatic"] if v["t_s"] < q["t_s"]]
                  + [row["start"]-.05])
        stamp = field_id([signature, profile, row["key"], key, panel, low, end])
        path = Path(root)/(stamp+".json")
        if path.exists():
            saved = json.loads(load(path))
            data = saved["data"]
            if saved["key"] != stamp or saved["digest"] != field_id(data):
                raise ValueError("Unrelated replacement observations")
        else:
            data = observe(get_cap(), q, panel, row["round"] >= 14, (low, end), ui, ranks, cues)
            save(path, json.dumps(dict(key=stamp, data=data, digest=field_id(data)), separators=(",", ":"),
                                  allow_nan=False))
        views[key]["replacement"]["check"] = data
