"""Separate two same-name sales using two +1 receipts and three hand states."""
from __future__ import annotations

from .prep_contacts import window
from .prep_paths import stable


def eligible(q):
    p = q.get("proof", {})
    return (q["action"] == "sell" and q.get("name") and not q.get("origin") and p.get("from_pose")
            and p.get("panels") and p["panels"][-1] == q["t_s"] and not p.get("right")
            and type(p.get("old_gold")) is int and p.get("gold") == p["old_gold"]+2
            and p.get("gain_at") and "conflicting_name" not in q["flags"]
            and (p.get("grouped") == 2 and not p.get("left")
                 or p.get("grouped") == 1 and len(p.get("left", [])) == 2))


def partner(row, q):
    p = q["proof"]
    matches = [u for u in row["actions"] if u["action"] == "sell" and u["id"] != q["id"]
               and all(u["proof"].get(k) == p[k] for k in ("old_gold", "gold", "gain_at", "grouped"))]
    if len(matches) != 1:
        return
    u, = matches
    if (.20 <= u["t_s"]-q["t_s"] <= .65 and not u.get("origin") and not u.get("name")
            and u["proof"].get("panels") == [u["t_s"]] and not u["proof"].get("left")
            and not u["proof"].get("right") and "conflicting_name" not in u["flags"]):
        return u


def requested(row, q):
    return eligible(q) and (q["proof"]["grouped"] == 1 or partner(row, q))


def deltas(data, q, lo, hi):
    from .prep_cashout import rises
    t, p = q["t_s"], q["proof"]
    later = [g for g in rises(data, t+.23, hi, False) if g["after"] == p["gold"]]
    if len(later) != 1:
        return []
    b, = later
    # The second +1 can arrive before the first gold animation is over.
    # Inspect the first step only up to the observed second increment.
    earlier = [g for g in rises([f for f in data if f["t"] < b["t"]], max(lo, t+.03), t+.25, False)
               if g["before"] == p["old_gold"]]
    if len(earlier) != 1:
        return []
    a, = earlier
    if (not .24 <= b["t"]-a["t"] <= .64 or not -.04 <= p["gain_at"]-b["t"] <= .55
            or a["new"][-1] < b["old"][0] or a["after"] != b["before"]):
        return []
    return [a, b]


def identify(row, q, data, lo, hi):
    from .prep_cashout import transition
    if not requested(row, q):
        return
    pair = deltas(data, q, lo, hi)
    if not pair:
        return
    a, b = pair
    first, last = [transition(data, gain, q) for gain in pair]
    second = partner(row, q) if q["proof"]["grouped"] == 2 else None
    if (not first or not last or first["slot"] == last["slot"]
            or first["panels"] != q["proof"]["panels"]
            or last["panels"] != (second["proof"]["panels"] if second else [])
            or first["touch"]["times"][-1] >= last["touch"]["times"][0]
            or first["after"]["slots"] != last["before"]["slots"]
            or first["before"]["slots"][first["slot"]] != last["before"]["slots"][last["slot"]]
            or q["proof"]["left"] and set(q["proof"]["left"]) != {first["slot"], last["slot"]}):
        return
    middle = sorted(set(first["after"]["times"]) & set(last["before"]["times"]))
    if len(middle) < 3 or not stable(middle) or not a["t"] < middle[0] < middle[-1] < b["t"]:
        return
    first["after"] = dict(first["after"], times=middle)
    start, end = first["before"]["times"][0], last["after"]["times"][-1]
    excluded = {q["id"], second["id"] if second else None}
    # A failed coarse shop read can span both sales. It only participates
    # when it has a real confirmation or an independently recovered receipt.
    if (any(not f["visible"] for f in data if start <= f["t"] <= end)
            or any(v["id"] not in excluded and v["t_s"] >= start and window(v)[0] <= end
                   and (v["action"] != "uncertain" or v["proof"].get("confirm_frames"))
                   for v in row["actions"]+row["automatic"])):
        return
    parts = []
    for i, (state, gain) in enumerate(zip((first, last), pair), 1):
        hits = [v["pose"] for v in data if v.get("pose") and v["t"] in state["before"]["times"]
                and v.get("pose_slot") == state["slot"]]
        if (len(state["touch"]["times"]) < 3 or len(hits) < 3
                or not stable([h["t"] for h in hits])
                or any(h["top"] != q["name"] or not h["passed"] or h["gap"] < .09 for h in hits)):
            return
        parts.append(dict(state, source=q["id"], move=None, rapid=False, twin=i, name=q["name"],
                          gain=gain, votes=[v["t"] for v in hits], effective_s=state["after"]["times"][-1]))
    return dict(parts[0], following=parts[1], paired=second["id"] if second else None)


def apply(q, hit, book, previous):
    slot, peer = hit["slot"], hit["peer"]
    card = book.slots.get(slot)
    if (not card or card["name"] != hit["name"] or card["tier"] != hit["before"]["slots"][slot]
            or q.get("name") not in (None, hit["name"]) or q.get("origin") not in (None, slot)):
        return
    if hit["twin"] == 1:
        other = book.slots.get(peer["slot"])
        if (not other or other["name"] != card["name"] or other["tier"] != card["tier"]
                or other["ref"] == card["ref"]):
            return
        previous[q["id"], peer["slot"]] = other["ref"]
    elif previous.get((peer["id"], slot)) != card["ref"] or peer["slot"] in book.slots:
        return
    book.slots.pop(slot)
    book.seen[slot] = hit["gain"]["t"]
    return dict(applied=True, basis="sale_by_cursor", name=card["name"], ref=card["ref"],
                origin=slot, effective_s=hit["effective_s"], flags=["split_income", "cursor_and_income"])
