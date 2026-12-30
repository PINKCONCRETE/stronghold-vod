"""Revisit isolated operator bin flashes to verify very short hand drags."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_grid, prep_wide_hand
from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_actions import event
from .prep_contacts import read_frame, window
from .prep_obscured import clear
from .prep_paths import _permutations, compass, stable
from .prep_pointer import pointer
from .prep_roster import sessions
from .prep_scan import digest
from .prep_spots import adjacent, ranks
from .prep_token_moves import _press


def isolated(row, rows):
    for batch in sessions(rows, "drag"):
        if len(batch) == 1 and batch[0]["drag"] == "chess":
            t = batch[0]["t"]
            if clear(row, t-.035, t+.035):
                yield t


def _side(frames):
    side = dict(times=[f["t"] for f in frames], slots=ranks(frames), names={}, shelf=None, layout=None)
    if frames and all(f.get("camera") == "folded" for f in frames):
        side["camera"] = "folded"
    return side


def recover(probe):
    panels = probe["panels"]
    times = [p["t"] for p in panels]
    if (len(times) < 2 or probe["anchor"] not in times or times != sorted(set(times))
            or times[-1]-times[0] > .44 or any(v-u > .075 for u, v in zip(times, times[1:]))
            or not panels[0]["local"] or not panels[-1]["local"]
            or sum(p["local"] and p["detail"] for p in panels) < 2):
        return
    a, z = times[0], times[-1]
    pre, post = probe["before"], probe["after"]
    left, right = _side(pre), _side(post)
    if any(f.get("camera") == "folded" for f in pre+post):
        if (left.get("camera") != "folded" or right.get("camera") != "folded"
                or not any(p["local"] and p["detail"] and not p.get("light") for p in panels)
                or any(not prep_wide_hand.valid_light(p["light"]) for p in panels if "light" in p)):
            return
    if (any(not stable(v["times"]) or len(v["times"]) < 3 or v["times"] != sorted(set(v["times"]))
            for v in (left, right))
            or not a-.65 <= left["times"][0] < left["times"][-1] < a
            or not z < right["times"][0] < right["times"][-1] <= z+.65):
        return
    hits = probe["hits"]
    stamps = [v["t"] for v in hits]
    if stamps != sorted(set(stamps)) or any(not .03 <= a-t <= .36 for t in stamps):
        return
    press = _press(hits, pre, a)
    if not press:
        return
    s = press["slot"]
    if left.get("camera") == "folded" and len(press["times"]) < 3:
        return
    b, f = left["slots"], right["slots"]
    targets = [d for k, d in _permutations(b, f) if k == s and d.startswith("h")]
    if not s.startswith("h") or len(targets) != 1:
        return
    dest = targets[0]
    # No inferred empty cell from a flicker, and no third changing hand tile.
    for frames, expected in ((pre, b), (post, f)):
        for cell in (s, dest):
            seen = [v["slots"][cell] for v in frames if cell in v["slots"]]
            if cell not in expected:
                if seen:
                    return
            elif (3*len(seen) < 2*len(frames) or any(p[0] != expected[cell] for p in seen)
                  or max(p[2] for p in seen) < .77):
                return
    if "hits" not in press:
        press["hits"] = [p for p in hits if p["t"] in press["times"]]
    proof = dict(brief_hand=probe, drag_start=a, name_frames=0, aim_frames=0, left=[s], right=[dest],
                 slot_times=dict(before=left["times"], after=right["times"]))
    q = event("drag", left["times"][0], z, right["times"][-1], name=None, origin=s, dest=dest,
              verb="reorder", proof=proof, flags=["brief_hand"])
    view = dict(before=left, after=right, press=press, changes={}, compass=compass(q, (), (), {}))
    return q, view


def validate(q, row, view):
    hit = recover(q["proof"]["brief_hand"])
    if (not hit or hit[0] != q or not clear(row, q["before_s"], q["after_s"])
            or not row["start"]-.05 <= q["before_s"] < q["after_s"] <= row["t"]
            or any(hit[1][k] != view.get(k) for k in ("press", "before", "after"))):
        raise ValueError("Invalid brief hand drag")


def _collect(row, t, get_cap, ui, ranks_bank, cue):
    edges = [window(q) for q in row["actions"]+row["automatic"]]
    low = max([row["start"]-.05, t-.74]+[z+.035 for _, z in edges if z < t])
    high = min([row["t"], t+.85]+[a-.035 for a, _ in edges if a > t])
    if min(t-low, high-t) < .15:
        return
    base = round(t*1000)
    frames = []
    for _, stamp, img in sparse(get_cap(), 0, range(base-22*33, base+25*33, 33), low, high):
        stamp = round(stamp, 3)
        mono = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        hud = gray(img)
        if ui.bank.hit(hud, "sale"):
            _, green, red = img[653:674, 1095:1195].mean((0, 1))
            local = ui.bank.hit(hud, "rest") and ui.bank.hit(hud, "ready") and not ui.spectator(img)
            detail = ui.bank.hit(hud, "range") or ui.bank.hit(hud, "health")
            f = dict(mode="panel", t=stamp)
            if red <= 2.2*green:
                f["bin"] = dict(t=stamp, local=bool(local), detail=bool(detail))
                if not local and detail and ui.bank.hit(hud, "ready"):
                    if levels := prep_wide_hand.hand_light(img, hud, ui):
                        f["bin"].update(local=True, light=levels)
        else:
            f = read_frame(img, ui, ranks_bank, row["round"] >= 14, ())
            if f["mode"] == "closed" and (hand := prep_wide_hand.folded(img, hud, ui, ranks_bank)):
                f = dict(mode="shop", slots=hand, camera="folded")
            elif (f["mode"] == "gap" and ui.bank.hit(hud, "range") and ui.bank.hit(hud, "ready")
                  and ui.bank.score(hud, "folded") >= .94 and prep_wide_hand.hand_light(img, hud, ui)):
                f = dict(mode="panel")
            elif row["round"] >= 14 and prep_grid.left(f):
                f["slots"].update(prep_grid.fill(f, prep_grid.badges(mono, ranks_bank)))
            f["t"] = stamp
        if t-.7 < stamp < t:
            mark = prep_wide_hand.cursor(mono, cue) if f.get("camera") == "folded" else pointer(mono, cue)
            f["pointer"] = dict(t=stamp, **mark)
        frames.append(f)
    i = next((i for i, v in enumerate(frames) if v["t"] == t and v.get("bin")), None)
    if i is None:
        return
    j = i
    while i and frames[i-1].get("bin"):
        i -= 1
    while j+1 < len(frames) and frames[j+1].get("bin"):
        j += 1
    a = frames[i]["t"]
    def tiles(part):
        return [{k: f[k] for k in ("t", "slots", "camera") if k in f} for f in part]
    return dict(anchor=t, panels=[v["bin"] for v in frames[i:j+1]],
                hits=[f["pointer"] for f in frames[:i] if f.get("pointer") and .03 <= a-f["t"] <= .36],
                before=tiles(adjacent(frames[:i], "before")[-9:]),
                after=tiles(adjacent(frames[j+1:], "after")[:12]))


def collect(cache, signature, row, rows, get_cap, ui, ranks_bank, cue):
    seeds = list(isolated(row, rows))
    if not seeds:
        return []
    key = field_id([signature, digest(__file__), digest(prep_wide_hand.__file__), row["key"], seeds,
                    [window(q) for q in row["actions"]+row["automatic"]]])
    path = Path(cache)/(key+".json")
    if path.is_file():
        data = json.loads(load(path))
        probes = data["probes"]
        if data["key"] != key or field_id(probes) != data["digest"]:
            raise ValueError("Stale hand drag evidence")
    else:
        probes = [p for t in seeds if (p := _collect(row, t, get_cap, ui, ranks_bank, cue))]
        save(path, json.dumps(dict(key=key, digest=field_id(probes), probes=probes), allow_nan=False))
    output = []
    for probe in probes:
        if hit := recover(probe):
            q, view = hit
            if clear(dict(actions=[x for x, _ in output], automatic=[]), q["before_s"], q["after_s"]):
                validate(q, row, view)
                output.append(hit)
    return output
