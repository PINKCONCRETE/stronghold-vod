"""Use a recovered receipt exactly once, at its own verified inventory change."""
from __future__ import annotations

import json
from pathlib import Path

from . import prep_contacts, prep_paths
from .board_frames import sparse
from .io import field_id, load, save
from .prep_inventory import new_slot
from .prep_scan import digest


def bounds(row, q, rc):
    if (q["action"] != "uncertain" or not rc or not rc["accepted"] or not rc["recovered"]
            or not rc["name"] or rc["kind"] not in ("item", "chess") or rc["reward_bridge"]
            or not rc["immediate"] or rc["immediate"]["paid"] != rc["price"]
            or not rc["proof"]["covers"] or rc["proof"]["linked"] or rc["proof"]["other"]
            or rc["proof"]["interrupted"] or rc["proof"]["different"]):
        return
    start = rc["proof"]["covers"][0]
    end = q["t_s"]
    if not q["before_s"] < start <= rc["proof"]["covers"][-1] < end <= q["after_s"] or end-start > 1.5:
        return
    events = [e for e in row["actions"]+row["automatic"] if e["id"] != q["id"]]
    if any(e["t_s"] >= q["before_s"] and prep_contacts.window(e)[0] <= end for e in events):
        return
    lo = max([start-.54, row["start"]-.04]+[e["t_s"]+.04 for e in events if e["t_s"] < start])
    hi = min([end+.51, row["t"]]+[prep_contacts.window(e)[0]-.04 for e in events if e["t_s"] > end])
    if start-lo >= .18 and hi-end >= .15:
        return lo, start, end, hi


def gain(rc, v, span):
    """Reject simultaneous losses, landing animations and single-frame vacancies."""
    lo, start, end, hi = span
    a, b = v["before"], v["after"]
    if (min(len(a["times"]), len(b["times"])) < 3
            or not lo <= a["times"][0] < a["times"][-1] < start
            or not end < b["times"][0] < b["times"][-1] <= hi
            or start-a["times"][-1] > .27 or b["times"][0]-end > .21):
        return
    return new_slot(v, rc["kind"] == "item")


def _samples(span):
    lo, start, end, hi = span
    # Fast buy/sell sequences can leave just three real frames between
    # the two dialogs. Oversample only that narrow side of the receipt.
    stamps = set()
    for a, b, edge, gaps in ((lo, start, start, (-.5, -.4, -.31, -.24, -.17, -.11, -.065)),
                             (end, hi, end, (.065, .105, .15, .21, .28, .36, .44))):
        if b-a < .26:
            stamps.update(range(round(a*1000)+1, round(b*1000), 16))
        else:
            stamps.update(round((edge+dt)*1000) for dt in gaps if a < edge+dt < b)
    return sorted(stamps)


def _observe(row, get_cap, ui, ranks, span):
    lo, start, end, hi = span
    stamps = _samples(span)
    before, after = [], []
    for _, stamp, img in sparse(get_cap(), 0, stamps, lo, hi):
        t = round(stamp, 3)
        if not (lo <= t < start or end < t <= hi):
            continue
        view = prep_contacts.read_frame(img, ui, ranks, row["round"] >= 14, ())
        if view["mode"] == "shop":
            (before if t < start else after).append(dict(view, t=t))
    return dict(before=prep_paths._view(before, {}), after=prep_paths._view(after, {}))


def collect(folder, profile, row, receipts, views, get_cap, ui, ranks):
    found = {}
    for q in row["actions"]:
        key = q["id"]
        receipt = receipts.get(key)
        span = bounds(row, q, receipt)
        if not span:
            continue
        signature = field_id([profile, digest(Path(__file__)), row["key"], key, receipt, span])
        file = Path(folder)/(signature+".json")
        if file.is_file():
            d = json.loads(load(file))
            v = d["view"]
            if d.get("check") != field_id([signature, v]):
                raise ValueError("Mismatched receipt landing cache")
        else:
            v = _observe(row, get_cap, ui, ranks, span)
            save(file, json.dumps(dict(view=v, check=field_id([signature, v])), allow_nan=False))
        if dest := gain(receipt, v, span):
            if key in views:
                raise ValueError("Duplicated purchase view")
            found[key] = dest
            views[key] = v
    return found


def apply(row, receipts, views, landings):
    if not landings:
        return row
    actions = []
    for q in row["actions"]:
        key = q["id"]
        if key in landings:
            rc = receipts.get(key)
            span = bounds(row, q, rc)
            if not span or not landings[key] or gain(rc, views[key], span) != landings[key]:
                raise ValueError("Unverified receipt landing")
            q = dict(q, action="buy", slot=rc["slot"], intent="g.buy", kind_of_card=rc["kind"])
        actions.append(q)
    if landings.keys()-{q["id"] for q in actions}:
        raise ValueError("Missing recovered purchase")
    return dict(row, actions=actions)
