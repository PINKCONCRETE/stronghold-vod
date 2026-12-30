"""Join a confirmed acquisition to a sale that left very few frames in between."""
from __future__ import annotations

import json
from pathlib import Path

from . import prep_cash_probe, prep_cashout, prep_contacts, prep_paths, prep_pointer
from .board_frames import sparse
from .io import field_id, load, save
from .prep_scan import digest


def _hand(reading):
    return {k: v for k, v in reading["slots"].items() if k.startswith("h")}


def _eligible(buy, sale):
    p = sale["proof"]
    if (buy["action"] not in ("buy", "reward") or buy.get("kind_of_card") != "chess" or not buy.get("name")
            or not .12 <= sale["t_s"]-buy["t_s"] <= 1.85 or sale["action"] not in ("sell", "sale_window")
            or sale.get("name") not in (None, buy["name"]) or p.get("right") or p.get("grouped") != 1
            or p.get("income") != 1 or type(p.get("old_gold")) is not int or p.get("gold") != p["old_gold"]+1
            or "conflicting_name" in sale["flags"] or "order_unknown" in buy["flags"]):
        return False
    if buy["action"] == "buy" and not buy["proof"].get("confirm_frames"):
        return False
    if sale["action"] == "sale_window":
        return bool(p.get("next_shop") or p.get("sale_buy") == buy["id"])
    return bool(not sale.get("name") and not p.get("quick") and p.get("panels")
                and p["panels"][-1] == sale["t_s"] and p.get("gain_at") and
                0 < p["gain_at"]-sale["t_s"] <= .82)


def _transition(q, rows):
    """Only read the last visible hand before the popup, never reach back before the purchase."""
    first, t = q["proof"]["panels"][0], q["t_s"]
    sales = list(prep_cashout.rises(rows, t, t+.31, False))
    if len(sales) != 1 or sales[0]["after"] != q["proof"]["gold"]:
        return
    gain = sales[0]
    state = prep_cashout.transition([f for f in rows if f["t"] >= first-.125], gain, q)
    if (state and set(q["proof"]["panels"]) <= set(state["panels"]) and len(state["touch"]["times"]) >= 3
            and any(u <= first for u in state["touch"]["times"])
            and all(v["visible"] for v in rows if first-.12 <= v["t"] <= state["after"]["times"][-1])):
        return dict(state, gain=gain)


def _contact(buy, sale, left, sale_view):
    if not _eligible(buy, sale) or not prep_paths.stable(left["times"]) or left["times"][-1] >= buy["t_s"]:
        return
    p, name = sale["proof"], buy["name"]
    if sale["action"] == "sale_window":
        data = sale_view.get("cashout")
        if (not data or data["name"] != name or data.get("purchased", data["source"]) != buy["id"]
                or not (data.get("offer") or data.get("next_shop"))):
            return
    else:
        rows = sale_view.get("rapid_hand", [])
        stamps = [v["t"] for v in rows]
        if (not stamps or stamps != sorted(set(stamps)) or stamps[0] < sale["t_s"]-.66
                or stamps[-1] > sale["t_s"]+.72 or any(
                    v.get("pointer") and v["pointer"]["t"] != v["t"] for v in rows)):
            return
        data = _transition(sale, rows)
        if not data:
            return
    middle, end, slot = data["before"], data["after"], data["slot"]
    first = (p.get("panels") or [sale["t_s"]])[0]
    a, b, c = map(_hand, (left, middle, end))
    if (len(a) < 3 or a != c or b.keys()-a.keys() != {slot} or not a.items() <= b.items()
            or sale.get("origin") not in (None, slot) or p.get("left") not in ([], [slot])
            or not buy["t_s"] < middle["times"][0] < middle["times"][-1] < first
            or not sale["t_s"] < end["times"][0] < end["times"][-1]
            or min(len(w["times"]) for w in (middle, end)) < 3
            or any(not prep_paths.stable(w["times"]) for w in (middle, end))):
        return
    if exit_view := sale_view.get("exit"):
        pre, post = exit_view["before"], exit_view["after"]
        if (not prep_paths.stable(post["times"]) or _hand(post) != c or _hand(pre) != b
                or pre["names"].get(slot, {}).get("name") not in (None, name)
                or any(v.get("pose") not in (None, name) or v.get("tier", b[slot]) != b[slot]
                       for v in exit_view.get("dialog", []))):
            return
    return middle, dict(purchase=buy["id"], sale=sale["id"], slot=slot, tier=b[slot], name=name,
                        gain=data["gain"]["t"], touch=data["touch"]["times"][-1], after=end["times"][-1])


def _observe(row, buy, sale, get_cap, ui, ranks, sell, arrow, model, earlier):
    t = sale["t_s"]
    rows = prep_cash_probe._inspect(row, sale, t-.12, t+.31, get_cap, ui, ranks, sell, arrow, model)
    left = None
    if earlier:
        a = buy["before_s"]
        stamps = [round((a+d)*1000) for d in (-.24, -.17, -.10, -.03, 0)]
        frames = []
        for _, u, img in sparse(get_cap(), 0, stamps, max(a-.28, row["start"]), a+.01):
            v = prep_contacts.read_frame(img, ui, ranks, row["round"] >= 14, ())
            if v["mode"] == "shop":
                frames.append(dict(v, t=round(u, 3)))
        left = prep_paths._view(frames, {})
    return dict(rows=rows, earlier=left)


def collect(folder, signature, row, views, get_cap, ui, ranks, sell, arrow, model):
    events = sorted(row["actions"]+row["automatic"], key=lambda e: e["t_s"])
    for buy, sale in zip(events, events[1:]):
        if not _eligible(buy, sale):
            continue
        old, new = views[buy["id"]], views[sale["id"]]
        left = old["before"]
        if sale["action"] == "sell":
            if old["after"]["times"] and "slot_change_unverified" not in sale["flags"]:
                continue
            earlier = (not left["times"] and buy["action"] == "buy"
                       and buy["proof"]["confirm_frames"] >= 3 and "interrupted_view" in buy["flags"]
                       and not any(buy["before_s"]-.3 < q["t_s"] < buy["t_s"] for q in events))
            if not earlier and not prep_paths.stable(left["times"]):
                continue
            key = field_id([signature, row["key"], buy["id"], sale["id"], earlier, digest(Path(__file__)),
                            digest(prep_cash_probe.__file__), digest(prep_cashout.__file__), digest(prep_pointer.__file__)])
            file = Path(folder)/(key+".json")
            if file.exists():
                cached = json.loads(load(file))
                data = cached["data"]
                if cached.get("check") != field_id([key, data]):
                    raise ValueError("Stale quick purchase evidence")
            else:
                data = _observe(row, buy, sale, get_cap, ui, ranks, sell, arrow, model, earlier)
                save(file, json.dumps(dict(check=field_id([key, data]), data=data), allow_nan=False))
            new = dict(new, rapid_hand=data["rows"])
            left = data["earlier"] or left
        if pair := _contact(buy, sale, left, new):
            middle, link = pair
            views[buy["id"]] = dict(old, before=left, after=middle, rapid_receipt=link)
            views[sale["id"]] = dict(new, rapid_receipt=link)


def identify(sale, view, book, seen):
    link = view.get("rapid_receipt")
    if not link or sale["action"] != "sell" or link["sale"] != sale["id"]:
        return
    buy, slot = seen.get(link["purchase"]), link["slot"]
    card = book.slots.get(slot, {})
    if (buy and _eligible(buy, sale) and card.get("name") == link["name"] == buy["name"]
            and card.get("tier") == link["tier"] and card.get("received") == buy["id"]
            and book.gains.get(buy["id"]) == card.get("ref")):
        return dict(basis="sale_on_receipt", applied=True, name=link["name"], origin=slot,
                    ref=card["ref"], flags=["seller_from_queue"], effective_s=link["after"])


def validate(buy, sale, purchase, result):
    left, right = purchase["evidence"], result["evidence"]
    link = left.get("rapid_receipt")
    if (not link or link != right.get("rapid_receipt")
            or _contact(buy, sale, left["before"], right) != (left["after"], link)
            or left["before"]["times"][0] < buy["before_s"]-.66
            or not purchase["applied"] or purchase["basis"] != "hand_gain"
            or purchase.get("dest") != link["slot"] or purchase["name"] != link["name"]):
        raise ValueError("Sale not preceded by a verified receipt")
    slot = link["slot"]
    if (result["applied"] and (result["basis"] not in ("sale_by_cursor", "sale_on_receipt")
            or result.get("origin") != slot or result.get("name") != link["name"]
            or purchase["ref"] != result.get("ref") or result["before"][slot]["ref"] != purchase["ref"]
            or slot in result["after"])):
        raise ValueError("Sold instance is not the incoming card")
    return [["新卡到手", left["after"]["times"][-1]], ["出售指针", link["touch"]], ["原格恢复", link["after"]]]
