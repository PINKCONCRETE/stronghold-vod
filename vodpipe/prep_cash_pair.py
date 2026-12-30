"""Two separate +1 receipts hidden inside one coarse, unnamed +2 sale."""
from __future__ import annotations

from .prep_actions import event
from .prep_contacts import window


def eligible(q):
    p = q.get("proof", {})
    return (q["action"] == "sell" and not q.get("name") and not q.get("origin")
            and p.get("grouped") == 1 and p.get("income") == 2 and p.get("panels") == [q["t_s"]]
            and p.get("gold") == p.get("old_gold") + 2 and not p.get("left") and not p.get("right")
            and "conflicting_name" not in q["flags"])


def deltas(data, q, low, high):
    from .prep_cashout import rises
    p, t = q["proof"], q["t_s"]
    end = [d for d in rises(data, t+.03, high, False) if d["after"] == p["gold"]]
    if len(end) != 1:
        return []
    y, = end
    prior = [v for v in data if v["t"] < y["t"]]
    start = [d for d in rises(prior, low, t-.04, False) if d["before"] == p["old_gold"]]
    if len(start) != 1:
        return []
    x, = start
    if not .24 <= y["t"]-x["t"] <= .68 or any(
            v["gold"] not in (None, x["after"]) for v in prior if v["t"] >= x["t"]):
        return []
    return [x, y]


def _part(data, q, gain, state, moves, number):
    # A weak sprite match is never the source of a name. The preceding
    # gesture must name the unit and the ledger must still hold that ref.
    slot, times = state["slot"], state["before"]["times"]
    poses = [v["pose"] for v in data if v.get("pose") and v["t"] in times]
    if (len(poses) < 3 or len({v["top"] for v in poses}) != 1
            or poses[-1]["t"]-poses[0]["t"] < .085
            or any(v["score"] < .52 or v["gap"] < .09 for v in poses)):
        return
    name = poses[0]["top"]
    prior = [m for m in moves if m.get("name") == name and m.get("dest") in (None, slot)]
    if len(prior) != 1 or not name or not prior[0]["t_s"] < times[0]:
        return
    after = state["after"]
    if number == 1:
        after = dict(after, times=[u for u in after["times"] if u < q["t_s"]])
        if len(after["times"]) < 3 or after["times"][-1]-after["times"][0] < .06:
            return
    return dict(state, after=after, name=name, move=prior[0]["id"], source=q["id"], part=number,
                votes=[v["t"] for v in poses], gain=gain, rapid=False,
                effective_s=max(after["times"][-1], gain["new"][-1]))


def identify(row, q, data, low, high):
    from .prep_cashout import transition
    gains = deltas(data, q, low, high)
    if not gains:
        return
    x, y = gains
    first, last = [transition(data, gain, q) for gain in gains]
    if (not first or not last or first["slot"] == last["slot"]
            or first["panels"] or last["panels"] != [q["t_s"]]
            or first["touch"]["times"][-1] >= last["touch"]["times"][0]
            or first["after"]["slots"] != last["before"]["slots"]
            or len(set(first["after"]["times"]) & set(last["before"]["times"])) < 3):
        return
    start = first["before"]["times"][0]
    stop = max(last["after"]["times"][-1], y["new"][-1])
    other = [e for e in row["actions"]+row["automatic"] if e["id"] != q["id"]]
    if (any(not v["visible"] for v in data if start <= v["t"] <= stop)
            or any(e["t_s"] >= start and window(e)[0] <= stop for e in other)):
        return
    moves = sorted((m for m in other if 0 < start-m["t_s"] <= 2.), key=lambda m: m["t_s"])[-2:]
    if len(moves) != 2 or any(m["action"] not in ("move", "drag") or not m.get("name") for m in moves):
        return
    a = _part(data, q, x, first, moves, 1)
    b = _part(data, q, y, last, moves, 2)
    if not a or not b or a["move"] == b["move"]:
        return
    return dict(b, preceding=a)


def preceding(proof):
    gain = proof["gain"]
    detail = dict(panels=[], gain_at=gain["t"], income=1, old_gold=gain["before"], gold=gain["after"],
                  grouped=1, left=[proof["slot"]], right=[], split_source=proof["source"])
    return event("sale_window", proof["before"]["times"][0], gain["t"], proof["effective_s"],
                 name=proof["name"], origin=proof["slot"], flags=["split_income"], proof=detail)
