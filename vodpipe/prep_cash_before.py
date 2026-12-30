"""Look for the sale that paid for the next shop click, even across a folded shop."""
from __future__ import annotations

from .prep_actions import event
from .prep_contacts import window


def _funding(row, q):
    if q["action"] not in ("uncertain", "buy") or q.get("from_level") or not q.get("before"):
        return
    at = q["before_s"]
    previous = max((u for u in row["actions"]+row["automatic"] if u["t_s"] < q["t_s"]),
                   key=lambda u: u["t_s"], default=None)
    if previous and (previous["action"] in ("sell", "sale_window") or previous["t_s"] >= at-.22):
        return
    if (q["action"] == "uncertain" and "conflicting_changes" in q["flags"]
            and q["before"]["gold"] is None and q["after"]["gold"] == 0 and q["t_s"]-at <= 1):
        # Even without a verified debit, a visible +1 can support the sale.
        return -1.05, None
    if (q["action"] == "buy" and not q["flags"] and q["proof"].get("confirm_frames")
            and q["before"].get("gold") and q["after"]["gold"] == q["before"]["gold"]
            and previous and previous["action"] == "buy" and not previous["flags"]
            and previous.get("name") and previous.get("kind_of_card") == "chess"
            and previous["proof"].get("confirm_frames") and previous.get("after", {}).get("gold") == q["before"]["gold"]
            and .5 <= at-previous["t_s"] <= 1.4):
        return previous["t_s"]+.21-at, previous


def plan(row, q):
    selected = _funding(row, q)
    if selected:
        return q["before_s"]+selected[0], q["before_s"]-.12


def identify(row, q, data, gain, state):
    selected = _funding(row, q)
    if not selected:
        return
    _, bought = selected
    slot = state["slot"]
    pre, post = state["before"]["times"], state["after"]["times"]
    first, last = pre[0], max(post[-1], gain["new"][-1])
    if (slot in state["after"]["slots"] or not state["panels"] or not 0 < gain["t"]-state["panels"][-1] <= .28
            or len(state["touch"]["times"]) < 4 or len(pre) < 4 or len(post) < 4 or len(gain["new"]) < 3
            or last >= q["t_s"] or post[0] > q["before_s"] or not 0 < q["before_s"]-gain["t"] <= 1.05
            or any(e["id"] != q["id"] and first <= window(e)[0] <= q["t_s"]
                   for e in row["actions"]+row["automatic"])
            or any(not f["visible"] for f in data if first <= f["t"] <= last)):
        return
    votes = [u["pose"] for u in data if u["t"] in pre and u.get("pose") and u["pose"]["passed"]]
    hits = [v for v in votes if v["score"] >= .72 and v["gap"] >= .12]
    if bought:
        if (bought["t_s"] >= first or bought["after"]["gold"] != gain["before"]
                or q["after"]["gold"] != gain["before"]):
            return
        name = bought["name"]
    elif len(hits) >= 3 and hits[-1]["t"]-hits[0]["t"] >= .09:
        name = hits[0]["top"]
    else:
        return
    if any(v["top"] != name for v in votes):
        return
    return dict(state, name=name, source=q["id"], rapid=False, gain=gain, move=None,
                next_shop=True, purchased=bought["id"] if bought else None,
                votes=[v["t"] for v in hits], effective_s=last)


def recovered(p):
    g = p["gain"]
    detail = dict(panels=p["panels"], gain_at=g["t"], income=1, old_gold=g["before"], gold=g["after"],
                  grouped=1, left=[p["slot"]], right=[], next_shop=p["source"])
    return event("sale_window", p["before"]["times"][0], p["panels"][-1], p["effective_s"],
                 name=p["name"], origin=p["slot"], flags=["sale_before_shop"], proof=detail)
