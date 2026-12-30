"""Relate an item draft to the consumed coupon, including nested drafts."""
from __future__ import annotations

from .prep_contacts import window
from .prep_paths import stable

COUPON = "一次性促销券"


def _offer(row, q, start):
    offers = [v for v in row["actions"] if v["action"] in ("reward", "reward_window")
              and 0 < v["before_s"]-start <= .85]
    if len(offers) != 1:
        return
    v, = offers
    if (v["action"] != "reward" or v.get("kind_of_card") != "item" or v.get("reason") != "item_offer"
            or v.get("parent") or v.get("flags") or len(v.get("options", [])) != 3
            or len(set(v["options"])) != 3 or not all(v["options"])
            or v.get("slot") not in range(3) or v["options"][v["slot"]] != v.get("name")
            or v["proof"].get("frames", 0) < 3 or not v["proof"].get("covers")
            or v["proof"]["covers"][-1] != v["t_s"] or not v["proof"].get("cleared")
            or q["proof"].get("result") not in (None, v["id"])
            or any(e["id"] != q["id"] and q["t_s"] <= window(e)[0] <= v["before_s"]
                   for e in row["actions"]+row["automatic"])):
        return
    return v


def receipt(row, q, view, receipts):
    """One title frame needs a separate receipt, press and resulting draft."""
    if (q["action"] != "item_drag" or q.get("name") != COUPON or q["proof"].get("name_frames") != 1
            or set(q["flags"]) != {"brief_name", "item_result_unseen"} or not view
            or view.get("item_rule") != [4, 0]):
        return
    press = view.get("tray", {}).get("press")
    target = view.get("hover") or {}
    if (not press or len(press["times"]) < 3 or not stable(press["times"])
            or len(target.get("samples", [])) < 3 or target.get("full")
            or not press["times"][-1] < target["start"] < target["t"] <= q["t_s"]):
        return
    offer = _offer(row, q, q["t_s"])
    prev = max((e for e in row["actions"]+row["automatic"] if e["t_s"] < q["t_s"]),
               key=lambda e: e["t_s"], default=None)
    if not prev or not offer or prev["action"] != "buy" or not 0 < q["t_s"]-prev["t_s"] <= 1.5:
        return
    rc = receipts.get(prev["id"]) or {}
    if (not rc.get("accepted") or rc["kind"] != "item" or rc["name"] != COUPON
            or not rc["price"] or rc["price"] != rc["paid"]
            or len([f for f in rc["proof"]["before"] if f["name"] == COUPON]) < 3):
        return
    return dict(slot=press["slot"], purchase=prev["id"], offer=offer["id"])


def held(q, view, book):
    match = view.get("coupon")
    if not match or q.get("name") != COUPON or not book:
        return False
    c = book.slots.get(match["slot"], {})
    return (c.get("name") == COUPON and c.get("received") == match["purchase"] and c.get("tier") == 4
            and book.gains.get(match["purchase"]) == c.get("ref"))


def links(row, ledger):
    links = {}
    events = {v["id"]: v for v in row["actions"]}
    steps = {v["id"]: v for v in ledger["steps"]}
    for k, step in steps.items():
        if (not step["applied"] or step.get("basis") != "consumed" or step.get("name") != COUPON
                or step.get("action") not in ("item_drag", "equip")):
            continue
        q = events[k]
        replacement = step.get("replacement") or {}
        if replacement:
            if (replacement.get("incoming") != COUPON or not replacement.get("consumable")
                    or not stable(replacement["pointer"]) or not 0 < replacement["pointer"][-1]-q["t_s"] <= 2.5):
                continue
            start = replacement["pointer"][-1]
        else:
            start = q["t_s"]
        offer = _offer(row, q, start)
        origin, dest = step["origin"], step["dest"]
        if (not offer or not step.get("ref") or step["before"].get(origin, {}).get("ref") != step["ref"]
                or step["after"].get(origin, {}).get("ref") == step["ref"] or not step.get("target_ref")
                or any(side.get(dest, {}).get("ref") != step["target_ref"] for side in (step["before"], step["after"]))):
            continue
        if "coupon_receipt" in step["flags"]:
            match = receipt(row, q, step["evidence"], ledger["receipts"])
            if (not match or match != step["evidence"].get("coupon") or match["offer"] != offer["id"]
                    or match["slot"] != origin or steps[match["purchase"]].get("ref") != step["ref"]
                    or step["before"][origin].get("received") != match["purchase"]):
                raise ValueError("Unverified recent coupon purchase")
        ident = offer["id"]
        if ident in links:
            raise ValueError("More than one coupon for the same offer")
        links[ident] = dict(parent=k, reason="item_offer", offer=ident, started=offer["before_s"],
                            pick=ident, parts=1, ref=step["ref"], target_ref=step["target_ref"], used=start)
    if any("coupon_receipt" in step["flags"] and k not in {v["parent"] for v in links.values()}
           for k, step in steps.items()):
        raise ValueError("Recent coupon never opened an item draft")
    return links
