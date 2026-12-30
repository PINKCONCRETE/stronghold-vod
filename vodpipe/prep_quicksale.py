"""Detect short hand sales when the income flash ends in another transaction."""
from __future__ import annotations

import json
from pathlib import Path

from .board_context import checked_time
from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_actions import event
from .prep_obscured import clear, visible
from .prep_payment import balance
from .prep_read import sale_popup
from .prep_roster import _match
from .prep_scan import digest
from .vision import ROI, canonical, crop


def plans(row, samples):
    """Only re-open the video on an isolated disappearance with a missing balance."""
    seen = [p for p in samples if p.get("slots") and p["mode"] == "open" and not p.get("drag")]
    for i in range(2, len(seen)-1):
        left, right = seen[i-2:i], seen[i:i+2]
        a, b = left[-1]["t"], right[0]["t"]
        if (not .06 <= b-a <= 1.25 or not .06 <= a-left[0]["t"] <= .34
                or not .06 <= right[1]["t"]-b <= .34 or not clear(row, left[0]["t"], right[1]["t"])):
            continue
        s, t, u, v = [{k: f[0] for k, f in j["slots"].items() if k.startswith("h")} for j in left+right]
        if s != t or u != v or len(t) < 2 or len(t) != len(u)+1 or not u.items() <= t.items():
            continue
        slot, = t.keys()-u.keys()
        middle = [j for j in samples if a <= j["t"] <= right[-1]["t"]]
        if (any(j["mode"] != "open" or j.get("drag") for j in middle)
                or all(j.get("gold") is not None for j in middle)
                or any(j["slots"][slot][2] < .76 for j in left)
                or abs(left[0]["slots"][slot][1]-left[1]["slots"][slot][1]) > 3):
            continue
        yield left, right, slot


def income(samples, panels):
    """Use a short stable positive step, even if the next refresh cancels the gain."""
    if not panels:
        return None
    valid = [s for s in samples if s["gold"] is not None]
    before = [v for v in valid if v["t"] <= panels[0]][-2:]
    if (len(before) < 2 or before[0]["gold"] != before[1]["gold"]
            or before[-1]["t"]-before[0]["t"] < .025 or panels[0]-before[-1]["t"] > .22):
        return None
    old = before[0]["gold"]
    diff = [v for v in valid if v["t"] > panels[0] and v["gold"] != old]
    if not diff or not panels[-1] < diff[0]["t"] <= panels[-1]+.48 or diff[0]["gold"] != old+1:
        return None
    after = []
    for v in valid:
        if v["t"] < diff[0]["t"]:
            continue
        if v["gold"] != old+1:
            break
        after.append(v)
        # The peak of the gold flash can hide three consecutive 30 Hz
        # samples. Require four real reads with no intervening other value.
        if len(after) >= 4 and v["t"]-after[0]["t"] >= .09:
            if all(b["t"]-a["t"] <= .16 for a, b in zip(after, after[1:])):
                return dict(before=old, after=old+1, times=[v["t"] for v in before+after])
            return None
    return None


def _seller(hits):
    accepted = [v for v in hits if v["passed"] and v["gap"] >= .12 and v["score"] >= .70]
    if len(accepted) == 2 and accepted[0]["top"] == accepted[1]["top"]:
        return accepted[0]["top"]
    return None


def _reward(row, start, t):
    previous = [v for v in row["actions"] if v["t_s"] <= start]
    if previous:
        q = max(previous, key=lambda v: v["t_s"])
        if (q["action"] == "reward" and q.get("name") and q.get("kind_of_card") == "chess"
                and not q.get("flags") and 0 < t-q["t_s"] <= 1.0):
            return q


def _side(frames):
    return dict(times=[r["t"] for r in frames], names={}, shelf=None, layout=None,
                slots={k: p[0] for k, p in frames[0]["slots"].items() if k.startswith("h")})


def recover(row, plan, get_cap, ui, template, get_model):
    left, right, slot = plan
    start, end = left[0]["t"], right[-1]["t"]
    a, b = left[-1]["t"], right[0]["t"]
    center = left[-1]["slots"][slot][1]+23
    ticks = {round(f["t"]*1000) for f in left+right}
    ticks.update(range(round(a*1000), round(end*1000), 14))
    frames, labels, payments = {}, [], []
    for _, t, image in sparse(get_cap(), 0, sorted(ticks), start-.003, end+.003):
        t = round(t, 3)
        if t in (start, a, b, end):
            hud = gray(image)
            if not visible(image, ui, hud) or not ui.bank.hit(hud, "ready"):
                return
            frames[t] = image
        if a < t < b and (xy := sale_popup(image, template)):
            if not visible(image, ui, gray(image)):
                return
            labels.append(dict(t=t, x=xy[0], y=xy[1]))
        payments.append(dict(t=t, gold=balance(crop(canonical(image), ROI["gold"]))))
    if len(frames) != 4 or not labels:
        return
    panels = [v["t"] for v in labels]
    gain = income(payments, panels)
    # The selected operator moves towards the middle of the screen as
    # the panel opens. Require at least one near the original hand slot.
    if (not gain or not any(abs(v["x"]-center) <= 100 for v in labels)
            or any(abs(v["y"]-343) > 4 for v in labels)
            or any(y-x > .105 for x, y in zip(panels, panels[1:]))):
        return
    hits = [_match(get_model(), frames[v["t"]], v["t"], slot, v["slots"], {}) for v in left]
    name = _seller(hits)
    reward = None
    pre, post = _side(left), _side(right)
    if name:
        pre["names"][slot] = dict(name=name, times=pre["times"])
    else:
        earned = _reward(row, start, panels[-1])
        if not earned or any(v["passed"] and v["top"] != earned["name"] for v in hits):
            return
        # The reward's new slot and the local instance are verified during replay.
        reward = earned["id"]
    proof = dict(old_gold=gain["before"], gold=gain["after"], income=1, panels=panels, grouped=1,
                 left=[slot], right=[], slot_times=dict(before=pre["times"], after=post["times"]),
                 gain_at=gain["times"][2], seller_seen=a if name else None,
                 quick=dict(rows=payments, gain=gain, boxes=labels, x=center, votes=hits, reward=reward))
    q = event("sell", start, panels[-1], end, name=name, origin=slot, flags=["quick_sale"], proof=proof)
    return q, dict(before=pre, after=post)


def profile(signature):
    return field_id([signature]+[digest(Path(__file__).with_name(k+".py"))
                    for k in ("prep_quicksale", "prep_payment", "prep_obscured", "prep_roster")])


def cached(root, signature, row, raw, get_cap, ui, template, get_model):
    probes = list(plans(row, raw["rows"]))
    if not probes:
        return []
    key = field_id([signature, row["key"], probes])
    file = Path(root)/(key+".json")
    if file.exists():
        v = json.loads(load(file))
        if v["key"] != field_id([key, v["items"]]):
            raise ValueError("Unrelated short sale observations")
        return v["items"]
    result = [v for p in probes if (v := recover(row, p, get_cap, ui, template, get_model))]
    save(file, json.dumps(dict(key=field_id([key, result]), items=result), allow_nan=False))
    return result


def validate(q, row, view):
    proof, slot = q["proof"], q["origin"]
    detail = proof["quick"]
    boxes, panels = detail["boxes"], proof["panels"]
    pre, after = view["before"], view["after"]
    a, b = pre["times"][-1], after["times"][0]
    times = [v["t"] for v in detail["rows"]]
    gain = income(detail["rows"], panels)
    if (q["action"] != "sell" or q.get("intent") != "g.sell" or q["flags"] != ["quick_sale"]
            or field_id({k: v for k, v in q.items() if k != "id"})[:20] != q["id"]
            or not slot.startswith("h") or not panels or [v["t"] for v in boxes] != panels
            or not row["start"]-.05 <= q["before_s"] < a < panels[0] <= panels[-1] == q["t_s"] < b
            or not b < q["after_s"] <= row["t"] or not clear(row, q["before_s"], q["after_s"])
            or panels != sorted(set(panels)) or any(y-x > .105 for x, y in zip(panels, panels[1:]))
            or not any(abs(v["x"]-detail["x"]) <= 100 for v in boxes) or any(abs(v["y"]-343) > 4 for v in boxes)
            or times != sorted(set(times)) or not set(panels).issubset(times)
            or any(not q["before_s"] <= checked_time(t) <= q["after_s"] for t in times)
            or any(v["gold"] is not None and (type(v["gold"]) is not int or v["gold"] < 0) for v in detail["rows"])
            or not gain or gain != detail["gain"] or proof["gain_at"] != gain["times"][2]
            or (proof["old_gold"], proof["gold"], proof["income"]) != (gain["before"], gain["after"], 1)
            or pre["times"] != [q["before_s"], a] or after["times"] != [b, q["after_s"]]
            or proof["slot_times"] != dict(before=pre["times"], after=after["times"])
            or proof["left"] != [slot] or proof["right"] or slot not in pre["slots"] or not after["slots"]
            or pre["slots"] != {**after["slots"], slot: pre["slots"][slot]} or slot in after["slots"]
            or [v["t"] for v in detail["votes"]] != pre["times"] or _seller(detail["votes"]) != q["name"]):
        raise ValueError("Invalid short sale observation")
    if q["name"]:
        if (detail["reward"] or pre["names"].get(slot) != dict(name=q["name"], times=pre["times"])
                or proof["seller_seen"] != a):
            raise ValueError("Invalid short sale pose")
    else:
        reward = _reward(row, q["before_s"], q["t_s"])
        if (not reward or detail["reward"] != reward["id"] or pre["names"]
                or any(v["passed"] and v["top"] != reward["name"] for v in detail["votes"])):
            raise ValueError("Invalid preceding reward")
