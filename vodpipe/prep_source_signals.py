"""Deterministic checks for a held item, independent of the grant tables."""
from __future__ import annotations

from . import prep_gear, prep_rack_probe, prep_source_probe, prep_targets
from .prep_shelf_drop import CENTRE, WIDE_PITCH


def _continuous(times):
    return bool(times) and all(.012 <= b-a <= .052 for a, b in zip(times, times[1:]))


def _shelf(rows):
    if len(rows) < 4 or rows[-1]["t"]-rows[0]["t"] < .09:
        return
    result = []
    for col in range(5):
        positive = [v["shelf"][col] for v in rows if v["shelf"][col] is not None]
        if len(set(positive)) > 1 or positive and len(positive) < 4:
            return
        result.append(positive[0] if positive else None)
    return result


def window(data, events, low, high):
    panel = prep_source_probe.panel(data["panel"], events)
    if not panel:
        return
    start, end = panel
    times = [t for t, _ in data["panel"]]
    if times[0] < low-.001 or times[-1] > high+.001 or times[-1]-times[0] > 8:
        return
    for key, lo, hi in (("before", start-.60, start-.001), ("after", end+.001, end+.62),
                        ("press", start-.44, start+.045), ("release", end-.25, end+.11),
                        ("prompts", max(start, end-.25), end)):
        stamps = [v["t"] for v in data[key]]
        if (not _continuous(stamps) or stamps[0] < lo or stamps[-1] > hi
                or not set(stamps) <= set(times)):
            return
        if key in ("press", "release", "prompts") and stamps != [t for t in times if lo <= t <= hi]:
            return
    before, after = data["before"], data["after"]
    if start-before[-1]["t"] > .21 or after[0]["t"]-end > .28:
        return
    occupied = {t for t, active in data["panel"] if active}
    if any(before[0]["t"] <= t < start or end < t <= after[-1]["t"] for t in occupied):
        return
    layout = before[0]["layout"]
    if (layout not in (292, 506, 543) or any(v["mode"] != "shop" or v["layout"] != layout
            or len(v["shelf"]) != 5 for v in before+after)):
        return
    left, right = _shelf(before), _shelf(after)
    bounds = [prep_rack_probe.endpoints(v) for v in (before, after)]
    if (not left or not right or len(data["pairs"]) != 2
            or [(p["before"], p["after"]) for p in data["pairs"]]
            != [(a["t"], b["t"]) for a, b in zip(*bounds)]):
        return
    return dict(layout=layout, left=left, right=right, held=[start, end],
                times=[before[-1]["t"], after[0]["t"], after[-1]["t"]])


def covered(rows):
    """A masked first plaque needs repeated agreement and a clear winning numeral."""
    hits = [v["covered"] for v in rows if v.get("covered")]
    if (len(hits) >= 4 and len(hits) >= .75*len(rows) and len({h[0] for h in hits}) == 1
            and all(1 <= rank <= 6 and .60 <= score <= 1 and .20 <= margin <= 2 for rank, score, margin in hits)):
        return hits[0][0]


def pickup(data, info):
    start = info["held"][0]
    votes = []
    for f in data["press"]:
        if (start-.32 <= f["t"] < start and 350 <= f["y"] <= 428 and f["score"] >= .55
                and f["margin"] >= .10 and f["gray"] >= .25):
            sites = [i for i in range(5) if abs(f["x"]-info["layout"]-35-74*i) < 37]
            if len(sites) == 1:
                votes.append((sites[0], f))
    for end in range(len(votes), 2, -1):
        cell = votes[end-1][0]
        hits = [v for i, v in votes[end-3:end] if i == cell]
        if (len(hits) == 3 and hits[-1]["t"] >= start-.15 and hits[-1]["t"]-hits[0]["t"] >= .054
                and _continuous([f["t"] for f in hits]) and max(f["score"] for f in hits) >= .62
                and all(max(f[k] for f in hits)-min(f[k] for f in hits) <= 28 for k in ("x", "y"))):
            return cell, [v["t"] for v in hits]


def drop(data, info):
    """Require a lit tray fading directly under the same pointer, including after the fade."""
    end = info["held"][1]
    rows = data["release"]
    for i in range(2, len(rows)-1):
        group = rows[i-2:i+2]
        if (abs(rows[i]["t"]-end) > .085 or any(sum(v["active"]) < 110 or
                sum(c >= 14 for c in v["active"]) < 3 for v in group[:2])
                or any(sum(v["active"]) > 26 for v in group[2:])):
            continue
        if (any(v["score"] < .49 or v["margin"] < .12 or v["gray"] < .30
                or not 447 <= v["y"] <= 550 for v in group)
                or max(v["score"] for v in group[2:]) < .60
                or any(max(v[k] for v in group)-min(v[k] for v in group) > 18 for k in ("x", "y"))):
            continue
        matches = [j for j in range(5) if all(abs(v["x"]-CENTRE[info["layout"]]-WIDE_PITCH*j) < 42
                                               for v in group)]
        if len(matches) == 1:
            return matches[0], [v["t"] for v in group]


def _prompt(sample):
    x, y, score = sample["full"]
    if score >= .82:
        read = prep_gear.from_prompt(x, y, True)
        if read:
            return (*read, False, True), score, False
    x, y, score = sample["active"]
    if score < .80:
        return
    direct = prep_targets.locate(x, y)
    if direct:
        return (*direct, False), score, False
    # Only an independent board pocket gain may use this wider horizontal tolerance.
    near = {p for offset in (-5, 5) if (p := prep_targets.locate(x+offset, y))}
    if len(near) == 1:
        hit, = near
        if "," in hit[0]:
            return (*hit, False), score, True


def prompt(data, info):
    tail = []
    for v in reversed(data["prompts"]):
        hit = _prompt(v)
        if not hit:
            if tail:
                break
            continue
        if tail and tail[0][1][0] != hit[0]:
            break
        tail.append((v["t"], hit))
    if not tail or info["held"][1]-tail[0][0] > .15:
        return
    slot, pocket, high, full = tail[0][1][0]
    return dict(slot=slot, pocket=pocket, high=high, full=full,
                score=max(h[1] for _, h in tail), wide=any(h[2] for _, h in tail),
                times=[t for t, _ in reversed(tail)])


def bars(side, slot):
    plaques = [v["units"][slot] for v in side if slot in v["units"]]
    visible = [v for v in plaques if v["count"] is not None]
    if (len(visible) < 4 or len({(v["tier"], v["high"]) for v in plaques}) != 1
            or len({v["count"] for v in visible}) != 1):
        return
    v = visible[0]
    return dict(tier=v["tier"], high=v["high"], count=v["count"], hits=len(visible))


def competing_gain(data, before, target=None):
    for slot in {k for v in data["after"] for k in v["units"]}:
        if slot == target:
            continue
        new, old = (bars(data[k], slot) for k in ("after", "before"))
        if not new or not new["count"]:
            continue
        if old and old["count"] < new["count"]:
            return True
        if not old and len(before.get(slot, {}).get("gear", [])) < new["count"]:
            return True
    return False
