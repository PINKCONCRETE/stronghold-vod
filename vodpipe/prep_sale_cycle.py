"""Track a newly acquired card that is sold to fund the very next shop action."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_cashout, prep_pointer, prep_refund
from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_actions import event
from .prep_inventory import new_slot
from .prep_obscured import visible
from .prep_payment import balance
from .prep_read import positions, sale_popup
from .prep_scan import digest
from .vision import canonical, crop, ROI


def pairs(row):
    events = sorted(row["actions"]+row["automatic"], key=lambda e: e["t_s"])
    for a, b in zip(events, events[1:]):
        proof = a.get("proof") or {}
        if (a["action"] in ("buy", "reward") and a.get("kind_of_card") == "chess" and a.get("name")
                and (a["action"] == "reward" or proof.get("confirm_frames")
                     or min(proof.get("before_frames", 0), proof.get("after_frames", 0)) >= 3)
                and "order_unknown" not in a["flags"] and b["action"] in ("buy", "refresh", "uncertain")
                and .5 < b["t_s"]-a["t_s"] <= 4. and b["before_s"] > a["t_s"]+.2):
            yield a, b


def _hand(v):
    return {k: rank for k, rank in v["slots"].items() if k.startswith("h")}


def plans(row, samples, views):
    for a, b in pairs(row):
        v = views.get(a["id"])
        if not v:
            continue
        slot = new_slot(v, False)
        if not slot:
            continue
        old = _hand(v["before"])
        if len(old) < 3:
            continue
        for f in samples:
            if not a["t_s"]+.22 < f["t"] <= b["t_s"] or not f.get("slots") or f["mode"] != "open":
                continue
            h = {k: p[0] for k, p in f["slots"].items() if k.startswith("h") and p[2] >= .73}
            if h == old:
                yield a, b, slot
                break


def observe(row, a, b, get_cap, ui, ranks, sell, arrow):
    start, end = a["t_s"]+.02, min(row["t"], b["t_s"])
    frames, images = [], {}
    stamps = range(round(start*1000), round(end*1000), 19)
    for _, stamp, image in sparse(get_cap(), 0, stamps, start, end):
        t = round(stamp, 3)
        locations = positions(image, ranks, row["round"] >= 14)
        frames.append(dict(t=t, visible=visible(image, ui, gray(image)),
                           hand={k: v for k, v in locations.items() if k.startswith("h")},
                           gold=balance(crop(canonical(image), ROI["gold"])), box=sale_popup(image, sell)))
        images[t] = image
    for f in frames:
        if f["box"]:
            f["refund"] = prep_refund.amount(images[f["t"]], f["box"])
    boxes = [f["t"] for f in frames if f["box"]]
    if not boxes:
        return []
    for f in frames:
        if boxes[0]-.27 < f["t"] < boxes[-1]+.19:
            hud = cv2.cvtColor(images[f["t"]], cv2.COLOR_BGR2GRAY)
            f["pointer"] = dict(t=f["t"], **prep_pointer.pointer(hud, arrow))
    return frames


def _income(rows, panels, amount):
    """The signed amount on the unit must equal one uninterrupted increase."""
    before = [r for r in rows if panels[0]-.24 <= r["t"] <= panels[0] and r["gold"] is not None]
    if len(before) < 3 or before[-1]["t"]-before[-3]["t"] < .055:
        return
    old = before[-1]["gold"]
    if not all(v["gold"] == old for v in before[-3:]):
        return
    after = [v for v in rows if panels[0] < v["t"] and v["gold"] is not None]
    incoming = next((v for v in after if v["gold"] != old), None)
    if (not incoming or incoming["gold"] != old+amount
            or not .025 <= incoming["t"]-panels[-1] <= .34):
        return
    hits = [v for v in after if v["t"] >= incoming["t"]]
    cutoff = next((i for i, r in enumerate(hits) if r["gold"] != old+amount), len(hits))
    new = [v["t"] for v in hits[:cutoff] if v["t"] <= incoming["t"]+.34]
    if len(new) < 3 or new[-1]-new[0] < .10 or new[1]-new[0] > .19:
        return
    tail = hits[cutoff:]
    spent = tail[0]["t"] if tail and all(v["gold"] == old+amount-1 for v in tail) and len(tail) >= 2 else None
    return dict(t=incoming["t"], before=old, after=old+amount, old=[v["t"] for v in before[-3:]],
                new=new, spent=spent)


def confirm(a, b, v, data):
    """Read the popup at its first position. It then follows the sliding hand."""
    from .prep_press import dwell
    slot = new_slot(v, False)
    stamps = [f["t"] for f in data]
    popup = [f for f in data if f["box"]]
    panels = [f["t"] for f in popup]
    numbers = {f["refund"] for f in popup if f.get("refund")}
    if (not slot or len(_hand(v["before"])) < 3 or not popup or len(numbers) != 1
            or stamps != sorted(set(stamps)) or stamps[0] <= a["t_s"] or stamps[-1] > b["t_s"]
            or any(not f["visible"] or f.get("pointer") and f["pointer"]["t"] != f["t"]
                   or f["gold"] is not None and (type(f["gold"]) is not int or f["gold"] < 0)
                   for f in data)):
        return
    first, last = panels[0], panels[-1]
    amount, = numbers
    if (not v["before"]["times"][-1] < a["t_s"] < v["after"]["times"][0]
            or not a["t_s"]+.22 <= first <= last < b["before_s"] or last-first > .26
            or any(abs(f["box"][1]-343) > 4 for f in popup)
            or any(y-x > .075 for x, y in zip(panels, panels[1:]))
            or type(amount) is not int or not 1 <= amount <= 9):
        return
    gain = _income(data, panels, amount)
    if not gain:
        return
    before = prep_cashout._stable_hand([f for f in data if first-.27 < f["t"] < first])
    after = prep_cashout._stable_hand([f for f in data if last+.23 <= f["t"] <= last+.51 and f["t"] < b["t_s"]])
    if (not before or not after or before["slots"] != _hand(v["after"]) or after["slots"] != _hand(v["before"])
            or min(len(u["times"]) for u in (before, after)) < 4
            or first-before["times"][-1] > .085 or after["times"][0]-gain["t"] > .21):
        return
    hands = [f["hand"] for f in data if f["t"] in before["times"]]
    xs = [h[slot][1] for h in hands]
    wall = {k: (hands[-1][k][1]+23, 487) for k in before["slots"]}
    if max(xs)-min(xs) > 4 or abs(popup[0]["box"][0]-wall[slot][0]) > 64:
        return
    touch = dwell([f["pointer"] for f in data if f.get("pointer")], wall, last+.05)
    if (not touch or touch["slot"] != slot or len(touch["times"]) < 4
            or touch["times"][0] >= first or touch["times"][-1] < first-.085):
        return
    end = max(gain["new"][-1], after["times"][-1])
    if end >= b["t_s"]:
        return
    return dict(before=before, after=after, panels=panels, slot=slot, name=a["name"], move=None, votes=[],
                gain=gain, source=b["id"], purchased=a["id"], rapid=False, next_shop=True, cycle=True,
                refund=amount, touch=touch, effective_s=end)


def sale(proof):
    gain = proof["gain"]
    p = dict(cycle_buy=proof["purchased"], sale_funds=proof["source"], panels=proof["panels"],
             old_gold=gain["before"], gold=gain["after"], income=proof["refund"], grouped=1,
             gain_at=gain["t"], left=[proof["slot"]], right=[])
    return event("sale_window", proof["before"]["times"][0], proof["panels"][-1], proof["effective_s"],
                 name=proof["name"], origin=proof["slot"], flags=["sale_before_shop"], proof=p)


def collect(folder, profile, row, samples, views, get_cap, ui, ranks, sell, arrow):
    results = {}
    for a, b, slot in plans(row, samples, views):
        key = field_id([profile, row["key"], a["id"], b["id"], slot, digest(Path(__file__)),
                        digest(prep_refund.__file__), digest(prep_pointer.__file__)])
        file = Path(folder)/(key+".json")
        if file.is_file():
            payload = json.loads(load(file))
            data = payload["data"]
            if payload["check"] != field_id([key, data]):
                raise ValueError("Mismatched sale between shop actions")
        else:
            data = observe(row, a, b, get_cap, ui, ranks, sell, arrow)
            save(file, json.dumps(dict(data=data, check=field_id([key, data])), allow_nan=False))
        old = views[a["id"]]
        if proof := confirm(a, b, old, data):
            # A coarse purchase view can run past the sale. Replace only its
            # landing with the same verified hand layout from before the popup.
            if old["after"]["times"][-1] >= proof["panels"][0]:
                views[a["id"]] = dict(old, after=proof["before"])
            results[a["id"]] = data
    return results


def resolve(row, views, readings):
    results, additions = {}, []
    remaining = set(readings)
    for a, b in pairs(row):
        key = a["id"]
        if key not in remaining:
            continue
        proof = confirm(a, b, views[key], readings[key])
        if not proof or views[key]["after"]["times"][-1] >= proof["panels"][0]:
            raise ValueError("Unverified card or sale before the next shop click")
        q = sale(proof)
        results[q["id"]] = proof
        additions.append((q, dict(before=proof["before"], after=proof["after"], cashout=proof)))
        remaining.remove(key)
    if remaining:
        raise ValueError("Nonconsecutive sale and shop actions")
    return results, additions


def link_roll(state, ident, proof):
    gain = proof["gain"]
    if (state["status"] not in ("active", "uncertain") or len(state["changed"]) < 2 or state["sold"]
            or state.get("buy") or not gain["spent"] or state.get("payment") not in (None, "paid")
            or not state["before_s"]-.07 <= gain["spent"] <= state["after_s"]+.06):
        return state
    if state.get("debit"):
        if state["debit"]["before"] != gain["after"] or abs(state["debit"]["times"][2]-gain["spent"]) > .06:
            return state
        return dict(state, sale=ident)
    return dict(state, status="active", payment="paid", sale=ident,
                debit=dict(before=gain["after"], after=gain["after"]-1, times=gain["new"][-2:]+[gain["spent"]]))
