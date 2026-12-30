"""Check a named sale dialog against local income and the contents of that exact slot."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_cash_probe, prep_cashout, prep_guard, prep_pointer
from .board_frames import sparse
from .io import field_id, load, save
from .prep_paths import stable
from .prep_scan import digest

BASES = ("sale_popup_loss", "sale_shield", "sale_retained")


def plan(q, view):
    p = q["proof"]
    check = view.get("exit")
    name = q.get("name")
    if (q["action"] != "sell" or not name or not check or not p.get("from_pose")
            or any(type(p.get(k)) is not int or p[k] < 0 for k in ("gold", "old_gold"))
            or "conflicting_name" in q["flags"] or not p.get("panels") or p["panels"][-1] != q["t_s"]
            or len(p.get("left", [])) == 1 or p.get("right") or p.get("grouped") != 1):
        return
    pre, post, dialog = check["before"], check["after"], check["dialog"]
    a, b = pre["slots"], post["slots"]
    if (not stable(pre["times"]) or not stable(post["times"]) or len(b) < 3 or not b.items() <= a.items()
            or post["times"][-1] > q["t_s"]+.76
            or not pre["times"][-1] < p["panels"][0] <= q["t_s"] < post["times"][0]
            or [u["t"] for u in dialog] != p["panels"] or any(
                u.get("pose") != name or not u.get("x") or u.get("score", 0) < .8 for u in dialog)):
        return
    slots = [k for k, v in pre["names"].items() if v["name"] == name and stable(v["times"])
             and all(u["tier"] == a.get(k) for u in dialog)
             and (k not in b or len(a) == len(b))]
    if (len(slots) != 1 or not slots[0].startswith("h") or len(a)-len(b) > 1
            or q.get("origin") not in (None, slots[0])):
        return
    slot, = slots
    after = post["names"].get(slot, {})
    delta = p["gold"]-p["old_gold"]
    if slot not in b and delta == 1 and len(pre["names"][slot]["times"]) >= 5:
        return slot, "sale_popup_loss"
    if a == b and not p.get("left"):
        if (delta > 1 and after.get("name") == name and len(after["times"]) >= 4 and stable(after["times"])):
            return slot, "sale_retained"
        if (a[slot] == 4 and not after and delta == 1 and len(dialog) >= 2
                and all(v["score"] >= .88 for v in dialog) and len(pre["names"][slot]["times"]) >= 4):
            return slot, "sale_shield"


def assess(q, view, slots):
    check = plan(q, view)
    data = view.get("sale_recheck")
    if not check or not data:
        return
    slot, reason = check
    p, t = q["proof"], q["t_s"]
    pre, post = view["exit"]["before"], view["exit"]["after"]
    prior = slots.get(slot, {})
    if prior.get("name") != q["name"] or prior.get("tier") != pre["slots"][slot]:
        return
    seq = data["rows"]
    times = [v["t"] for v in seq]
    if (times != sorted(set(times)) or not set(p["panels"]) <= set(times)
            or times[0] < t-.67 or times[-1] > t+.76 or any(
                v.get("pointer") and v["pointer"]["t"] != v["t"] for v in seq)):
        return
    nearby = [v for v in seq if t-.14 <= v["t"] <= t+.28]
    labels = [v["hand"][slot] for v in nearby if slot in v["hand"] and v["t"] < p["panels"][0]]
    if (len(labels) < 2 or not all(v["visible"] for v in nearby)
            or any(x[0] != prior["tier"] or abs(x[1]+23-u["x"]) > 8 for x in labels for u in view["exit"]["dialog"])):
        return
    result = dict(applied=reason != "sale_retained", basis=reason, name=q["name"], origin=slot,
                  ref=prior["ref"], flags=["panel_check"])
    if reason == "sale_retained":
        before = [v for v in nearby if v["t"] < p["panels"][0]]
        after = [v for v in nearby if v["t"] > t]
        if (len(before) < 3 or len(after) < 4 or before[-1]["t"]-before[0]["t"] < .06
                or any(v["gold"] != p["gold"] for v in nearby)):
            return
        return dict(result, observed_balance=before[0]["t"])
    gains = list(prep_cashout.rises(seq, t, t+.31, False))
    if len(gains) != 1 or gains[0]["after"] != p["gold"] or gains[0]["before"] != p["old_gold"]:
        return
    gain, = gains
    if reason == "sale_popup_loss":
        state = prep_cashout.transition(seq, gain, q)
        if (not state or state["slot"] != slot or not set(p["panels"]) <= set(state["panels"])
                or any(state[side]["slots"] != {k: n for k, n in view["exit"][side]["slots"].items()
                                                if k.startswith("h")} for side in ("before", "after"))
                or len(state["touch"]["times"]) < 4):
            return
    else:
        shields = data["shield"]
        before = [v for v in shields if v["t"] in pre["times"]]
        after = prep_guard.proof([v for v in shields if v["t"] in post["times"]])
        if (len(before) < 2 or any(v["score"] > .65 for v in before) or len(after) < 3
                or [v["t"] for v in shields] != sorted({v["t"] for v in shields})
                or any(v["slot"] != slot for v in shields) or max(v["score"] for v in after) < .9):
            return
        result["shield_at"] = after[-1]["t"]
    return dict(result, observed_balance=gain["t"], effective_s=max(gain["new"][-1], post["times"][-1]))


def collect(folder, signature, row, views, get_cap, ui, ranks, sell, arrow, model):
    for q in row["actions"]:
        v = views.get(q["id"])
        if q["action"] != "sell" or not v or v.get("cashout") or not (request := plan(q, v)):
            continue
        slot, reason = request
        key = field_id([signature, row["key"], q["id"], request, v["exit"], digest(Path(__file__)),
                        digest(prep_cash_probe.__file__), digest(prep_cashout.__file__),
                        digest(prep_pointer.__file__), digest(prep_guard.__file__)])
        file = Path(folder)/(key+".json")
        if file.is_file():
            payload = json.loads(load(file))
            data = payload["data"]
            if payload.get("check") != field_id([key, data]):
                raise ValueError("Invalid sale recheck")
        else:
            t = q["t_s"]
            rows = prep_cash_probe._inspect(row, q, t-.12, t+.31, get_cap, ui, ranks, sell, arrow, model)
            shields = []
            if reason == "sale_shield":
                ref = cv2.cvtColor(ui.refs["shield"], cv2.COLOR_BGR2GRAY)
                frames = {v["t"]: v["hand"][slot] for v in rows if slot in v["hand"] and v["hand"][slot][0] == 4}
                times = v["exit"]["before"]["times"]+v["exit"]["after"]["times"]
                for _, stamp, img in sparse(get_cap(), 0, [round(x*1000) for x in times], t-.65, t+.68):
                    u = round(stamp, 3)
                    if u in frames:
                        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                        shields.append(dict(t=u, slot=slot, **prep_guard.score(gray, slot, frames[u], ref)))
            data = dict(rows=rows, shield=shields)
            save(file, json.dumps(dict(data=data, check=field_id([key, data])), allow_nan=False))
        v["sale_recheck"] = data
