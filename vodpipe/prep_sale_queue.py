"""Exceptional single sales. Only remove the independently identified seller."""
from __future__ import annotations

from .prep_paths import stable


def _hand(side):
    return {k: t for k, t in side["slots"].items() if k.startswith("h")}


def _named(side, slot, name):
    detail = side["names"].get(slot, {})
    return detail.get("name") == name and stable(detail["times"])


def _source(q, check, hand):
    p, name = q["proof"], q["name"]
    dialog = check["dialog"]
    pre, post = check["before"], check["after"]
    a, b = _hand(pre), _hand(post)
    queued = {k: c["tier"] for k, c in hand.items()}
    if not pre["times"]:
        # A long hold can cover every pre-sale badge. Require a full
        # previous hand, and identify *all* surviving cards independently.
        lost = queued.keys()-b.keys()
        if (len(queued) == 10 and len(lost) == 1 and not p["right"] and not p["left"]
                and not a and not q.get("origin") and not p.get("seller_seen")
                and len(dialog) >= 5 and dialog[-1]["t"]-dialog[0]["t"] >= .35
                and b.items() <= queued.items()
                and all(hand[k].get("name") and _named(post, k, hand[k]["name"]) for k in b)):
            return next(iter(lost)), "sale_held"
        return
    s = q.get("origin")
    if (not s or s not in a or s not in queued or s not in p["left"]
            or not stable(pre["times"]) or pre["times"][-1] >= p["panels"][0]
            or not _named(pre, s, name) or not p.get("seller_seen")
            or not 0 <= q["t_s"]-p["seller_seen"] <= .28 or len(pre["times"]) < 4
            or any(k in queued and n.get("name") != hand[k].get("name")
                   for k, n in pre["names"].items() if k.startswith("h"))):
        return
    if s not in b and s != "h0":
        # The orange status text intermittently covers the first badge.
        # Never infer a second transaction or change that card's identity.
        other = {k: t for k, t in queued.items() if k != s}
        if (len(other) >= 5 and "h0" in other and hand["h0"].get("name") not in (None, name)
                and other["h0"] != queued[s] and (("h0" in a) != ("h0" in b))
                and a == {k: t for k, t in queued.items() if k != "h0" or k in a}
                and b == {k: t for k, t in other.items() if k != "h0" or k in b}
                and set(p["left"]) == a.keys()-b.keys() and set(p["right"] or []) == b.keys()-a.keys()
                and (len(dialog) >= 2 or dialog[0]["score"] >= .91)):
            return s, "sale_edge"
    later = check.get("later")
    lost = a.keys()-b.keys()
    if (not later or a != queued or len(a) != 10 or len(lost) != 2 or s not in b or a[s] == b[s]
            or len(dialog) < 2 or set(p["left"]) != lost | {s} or p["right"] != [s]
            or any(a[k] != b[k] for k in b if k != s) or later["slot"] != s
            or later["tier"] != b[s] or later["name"] == name or not later["name"]
            or not q["t_s"] < later["start"] <= later["t"] <= q["t_s"]+1.3
            or later["t"]-later["start"] < .15 or later["hits"] < 2
            or not all(a[k] == b[s] and hand[k].get("name") == later["name"]
                       and not hand[k].get("elite") for k in lost)):
        return
    # Evidence for the sale and refill only. The source of the third
    # copy and any promotion must be determined separately.
    return s, "sale_overlap"


def identify(q, view, slots):
    check, p, name = view.get("exit"), q["proof"], q.get("name")
    if (not check or q["action"] != "sell" or not name or not p.get("from_pose")
            or p.get("grouped") != 1 or not p.get("panels") or p["panels"][-1] != q["t_s"]
            or p.get("quick") or "conflicting_name" in q["flags"] or not p.get("gain_at")
            or not 0 < p["gain_at"]-q["t_s"] <= .85 or p["gold"]-p["old_gold"] != 1):
        return
    dialog = check["dialog"]
    post = check["after"]
    if (len(post["times"]) < 4 or not stable(post["times"]) or post["times"][0] <= q["t_s"]
            or [v["t"] for v in dialog] != p["panels"]
            or any(v.get("pose") != name or v.get("score", 0) < .84 for v in dialog)):
        return
    hand = {k: v for k, v in slots.items() if k.startswith("h")}
    result = _source(q, check, hand)
    if not result:
        return
    slot, basis = result
    card = hand[slot]
    if (card.get("name") != name or any(v.get("tier") != card["tier"] for v in dialog)
            or any(k in hand and k != slot and hand[k].get("name") != n.get("name")
                   for k, n in post["names"].items())):
        return
    return dict(origin=slot, name=name, ref=card["ref"], basis=basis, applied=True,
                flags=["sale_from_queue"])
