"""A newly bought 吉星 can leave before the normal sale popup is sampled."""
from __future__ import annotations

from .prep_actions import event
from .prep_contacts import window


def offer(row, purchase):
    if (purchase["action"] != "buy" or purchase.get("name") != "吉星"
            or set(purchase.get("flags", [])) - {"capacity_warning"}
            or purchase.get("kind_of_card") != "chess" or not purchase["proof"].get("confirm_frames")
            or purchase.get("after", {}).get("gold") is None):
        return
    t = purchase["t_s"]
    if purchase.get("flags") and purchase.get("before", {}).get("gold") != purchase["after"]["gold"]+3:
        return
    events = [e for e in row["actions"]+row["automatic"] if e["t_s"] > t]
    nxt = min(events, key=lambda e: window(e)[0], default=None)
    if (not nxt or nxt["action"] not in ("reward", "reward_window") or nxt.get("parent")
            or nxt.get("kind_of_card") != "chess" or not .35 <= nxt["before_s"]-t <= 1.6
            or len(nxt.get("options", [])) != 3 or not all(nxt["options"])
            or len(set(nxt["options"])) != 3):
        return
    return nxt


def identify(row, q, data, gain, state):
    nxt = offer(row, q)
    if (not nxt or q["after"]["gold"] != gain["before"] or state["before"]["slots"][state["slot"]] != 3
            or state["slot"] in state["after"]["slots"] or not 0 <= nxt["before_s"]-gain["t"] <= .4
            or len(state["touch"]["times"]) < 3 or len(state["before"]["times"]) < 4
            or len(state["after"]["times"]) < 4 or len(gain["new"]) < 4):
        return
    start = state["before"]["times"][0]
    end = max(state["after"]["times"][-1], gain["new"][-1])
    if (start <= q["t_s"] or end >= nxt["t_s"]
            or any(not f["visible"] or f.get("pose") and f["pose"]["passed"] and f["pose"]["top"] != q["name"]
                   for f in data if start <= f["t"] <= end)
            or any(v["id"] != q["id"] and start <= window(v)[0] <= end
                   for v in row["actions"]+row["automatic"])):
        return
    return dict(state, name=q["name"], source=q["id"], rapid=False, gain=gain, move=None,
                offer=nxt["id"], votes=[], effective_s=end)


def recovered(p):
    g = p["gain"]
    detail = dict(panels=p["panels"], gain_at=g["t"], income=1, old_gold=g["before"], gold=g["after"],
                  grouped=1, left=[p["slot"]], right=[], sale_buy=p["source"], offer=p["offer"])
    return event("sale_window", p["before"]["times"][0], g["t"], p["effective_s"],
                 name=p["name"], origin=p["slot"], flags=["sale_after_buy"], proof=detail)
