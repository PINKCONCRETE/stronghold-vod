"""Use the exposed top of a shield behind the front row, paired with its owner."""
from __future__ import annotations

import cv2

from . import prep_grid
from .board_frames import sparse
from .prep_contacts import read_frame, window
from .prep_paths import stable
from .prep_release import compare


def outline(q, view, src, dest):
    """The diamond and the landing arrow must point back towards the shield."""
    press, aim = view.get("press") or {}, view["compass"]
    border, arrows = aim.get("outline", []), aim.get("arrows", [])
    if (q.get("action") != "drag" or q.get("name") != "涤火杰西卡" or q.get("dest")
            or q.get("origin") not in (None, src) or q["proof"].get("name_frames", 0) < 3
            or press.get("slot") != src or len(press["times"]) < 3 or not stable(press["times"])
            or not src.endswith(",12") or not dest.endswith(",12")
            or view["before"]["slots"] != view["after"]["slots"]
            or src in view["after"]["names"] or dest in view["before"]["names"]
            or view["before"]["names"].get(src, {}).get("name") not in (None, q["name"])
            or view["after"]["names"].get(dest, {}).get("name") not in (None, q["name"])
            or aim["dest"] != dest or aim.get("conflict") or not aim["facing"]
            or len(border) < 4 or not stable(border) or len(arrows) < 3
            or not stable([t for t, _ in arrows]) or any(x != aim["facing"] for t, x in arrows)
            or aim["landed"] != aim["facing"] or aim.get("selected") not in (None, aim["facing"])):
        return False
    dx = int(src.split(",")[0])-int(dest.split(",")[0])
    return (dx == {"左": -1, "右": 1}.get(aim["facing"])
            and all(view["changes"].get(k, {}).get("same", [1])[0] < .55 for k in (src, dest)))


def crop(image, mono, slot, plaque):
    # Fixed ROI relative to the IV badge, before the next row's health
    # and cost bars. The horizontal health strip exists only on the owner.
    x, y = plaque[1], 132-14*int(plaque[3])
    strip = mono[y-8:y+2, x+21:x+53]
    top = image[y+3:y+43, x+6:x+42]
    reading = dict(slot=slot, x=x, high=plaque[3], score=plaque[2], rank=plaque[0],
                   dark=round(float((strip < 65).mean()), 3), texture=round(float(top.std()), 1))
    return reading, top


def capture(cap, ui, ranks, q, p, low, high, boss):
    start, stop = window(q)
    times = [start-d for d in (.73, .60, .50, .40, .30, .20)]
    times += [stop+d for d in (.30, .40, .47, .53, .60, .67, .73)]
    plan = sorted(round(t*1000) for t in times if low+.04 < t < high-.04)
    obs = dict(before=[], after=[], cross=[])
    first = []
    for _, ts, image in sparse(cap, 0, plan, low, high):
        if start <= ts <= stop:
            continue
        frame = read_frame(image, ui, ranks, boss, ())
        if frame["mode"] != "shop":
            if ts > stop and obs["after"]:
                break
            continue
        mono = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if boss and prep_grid.left(frame):
            frame["slots"].update(prep_grid.fill(frame, prep_grid.badges(mono, ranks)))
        src, dest = p["owner"], p["source"]
        if any(k not in frame["slots"] for k in (src, dest)):
            continue
        owner, shield = (src, dest) if ts < start else (dest, src)
        r, top = crop(image, mono, shield, frame["slots"][shield])
        person, head = crop(image, mono, owner, frame["slots"][owner])
        t = round(ts, 3)
        side = "before" if ts < start else "after"
        obs[side].append(dict(r, owner=person, t=t))
        if ts < start:
            first.append((t, top, head))
        else:
            for earlier, old, other in first:
                obs["cross"].append(dict(before=earlier, after=t, shield=compare(old, top),
                                         owner=compare(other, head), same=[compare(old, head), compare(other, top)]))
    return obs


def consistent(p, data):
    for key, pair in (("before", (p["source"], p["owner"])), ("after", (p["owner"], p["source"]))):
        samples = data[key]
        if (len(samples) < 3 or not stable([s["t"] for s in samples])
                or any(s["dark"] > .06 or s["owner"]["dark"] < .26
                       or (s["slot"], s["owner"]["slot"]) != pair
                       or any(h["score"] < .8 or h["rank"] != 4 or h["texture"] < 15
                              for h in (s, s["owner"])) for s in samples)):
            return False
    for site in (p["source"], p["owner"]):
        patches = [hit for s in data["before"]+data["after"] for hit in (s, s["owner"]) if hit["slot"] == site]
        if (len({v["high"] for v in patches}) != 1
                or max(v["x"] for v in patches)-min(v["x"] for v in patches) > 3):
            return False
    matrix = data.get("cross", [])
    if ([(v["before"], v["after"]) for v in matrix] !=
            [(a["t"], b["t"]) for b in data["after"] for a in data["before"]]):
        return False
    good = [v for v in matrix if v["shield"][0] >= .9 and v["shield"][1] <= 17
            and v["owner"][0] >= .82 and v["owner"][1] <= 18
            and all(c < .55 and error > 25 for c, error in v["same"])]
    return all(stable(sorted({v[k] for v in good})) for k in ("before", "after"))
