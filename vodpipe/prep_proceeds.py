"""Reconcile short sale sequences against receipts, dialogs and stable hand slots."""
from __future__ import annotations

from collections import defaultdict

from .prep_paths import stable


def _hand(side):
    return {s: t for s, t in side["slots"].items() if s.startswith("h")}


def _named(side, slot, name):
    p = side["names"].get(slot, {})
    return p.get("name") == name and stable(p["times"])


def _ordered_losses(events, views):
    """Use both views *between* sales to disambiguate repeated names."""
    result, prior = {}, None
    for q in events:
        p, name = q["proof"], q.get("name")
        check = views[q["id"]].get("exit")
        if not check or not name or not p.get("panels"):
            return {}
        before, after = check["before"], check["after"]
        a, b = _hand(before), _hand(after)
        if (not before["times"] or not after["times"] or len(a)-len(b) != 1
                or not b.items() <= a.items() or not p.get("from_pose") or p.get("right")
                or set(q["flags"])-{"brief_popup", "slot_change_unverified", "shared_income"}
                or not before["times"][-1] < p["panels"][0] <= p["panels"][-1] == q["t_s"] < after["times"][0]):
            return {}
        if prior:
            times = sorted(set(prior["times"]+before["times"]))
            if (_hand(prior) != a or not stable(times) or times[0] <= previous["t_s"]
                    or times[-1] >= p["panels"][0]):
                return {}
            result[previous["id"]]["between"] = times
        slot, = a.keys()-b.keys()
        dialog = check["dialog"]
        hits = [v for v in dialog if v.get("pose")]
        # A one-frame first popup may cover the sprite. The previous
        # stable pose, a second independent recent sighting, the exact
        # single loss and the *next* pre-sale view must all agree.
        seen = p.get("seller_seen")
        hidden = (not prior and len(events) == 2 and not hits and dialog == [{"t": q["t_s"]}]
                  and q.get("origin") == slot and p["left"] == [slot]
                  and seen in before["times"] and 0 < q["t_s"]-seen <= .20
                  and _named(before, slot, name) and before["names"][slot]["times"][-1] < seen
                  and len(after["times"]) >= 2)
        if (q.get("origin") not in (None, slot) or p["left"] not in ([], [slot])
                or not _named(before, slot, name) or not hits and not hidden
                or [v.get("t") for v in dialog] != p["panels"]
                or any(v["pose"] != name or v.get("tier") != a[slot] or v.get("score", 0) < .72 for v in hits)
                or any(v.get("tier", a[slot]) != a[slot] for v in dialog)
                or not hidden and len(hits) < len(dialog) and
                (p["left"] != [slot] or max(v["score"] for v in hits) < .85)):
            return {}
        result[q["id"]] = dict(origin=slot, tier=a[slot])
        if hidden:
            result[q["id"]]["covered_at"] = seen
        prior, previous = after, q
    return result


def _group(events, views, actions):
    first, last = events[0], events[-1]
    total = len(events)
    proof = first["proof"]
    if (not 2 <= total <= 5 or proof["grouped"] != total or proof["gold"]-proof["old_gold"] != total
            or not last["t_s"] <= proof["gain_at"] <= last["t_s"]+1.2
            or any(q not in events and first["t_s"] <= q["t_s"] <= last["t_s"] for q in actions)
            or any(y["t_s"]-x["t_s"] > .82 for x, y in zip(events, events[1:]))):
        return {}
    first_side = views[first["id"]].get("exit", {}).get("before")
    last_side = views[last["id"]].get("exit", {}).get("after")
    if not first_side or not last_side or not stable(first_side["times"]) or not stable(last_side["times"]):
        return {}
    pre, post = _hand(first_side), _hand(last_side)
    if not post or len(pre)-len(post) != total or not post.items() <= pre.items():
        return {}
    if ordered := _ordered_losses(events, views):
        for loss in ordered.values():
            loss.update(ids=[x["id"] for x in events], start=first_side["times"][0],
                        end=last_side["times"][-1], income=total, gain_at=proof["gain_at"])
        return ordered
    missing = pre.keys()-post.keys()
    result = {}
    for q in events:
        p, name = q["proof"], q.get("name")
        check = views[q["id"]].get("exit")
        if (not name or not check or not p.get("panels") or p.get("right") or not p.get("from_pose")
                or set(q["flags"])-{"brief_popup", "slot_change_unverified", "shared_income"}
                or not check["dialog"] or p["panels"][-1] != q["t_s"]
                or any(v.get("pose") != name or v.get("score", 0) < .72 for v in check["dialog"])):
            return {}
        before = check["before"]
        possible = [s for s in missing if q.get("origin") in (None, s)
                    and before["slots"].get(s) == pre[s] and all(v["tier"] == pre[s] for v in check["dialog"])
                    and (_named(before, s, name) or _named(first_side, s, name)
                         or (p["left"] == [s] and before["names"].get(s, {}).get("name") == name
                             and len(check["dialog"]) >= 2))]
        if len(possible) != 1:
            return {}
        slot, = possible
        missing.remove(slot)
        result[q["id"]] = dict(origin=slot, tier=pre[slot], ids=[x["id"] for x in events],
                               start=first_side["times"][0], end=last_side["times"][-1],
                               income=total, gain_at=proof["gain_at"])
    return result


def chains(actions, views):
    groups = defaultdict(list)
    for q in actions:
        proof = q.get("proof", {})
        if q["action"] == "sell" and proof.get("grouped", 0) > 1 and proof.get("gain_at") is not None:
            key = tuple(proof[k] for k in ("gain_at", "old_gold", "gold", "grouped"))
            groups[key].append(q)
    result = {}
    for group in groups.values():
        result.update(_group(sorted(group, key=lambda v: v["t_s"]), views, actions))
    return result


def continuations(events, steps):
    """Link a split first popup frame without counting another sale or receipt."""
    result = {}
    for prev, q, nxt in zip(events, events[1:], events[2:]):
        if not all(e["action"] == "sell" for e in (prev, q, nxt)):
            continue
        a, p, b = prev["proof"], q["proof"], nxt["proof"]
        left, mid, right = (steps[e["id"]] for e in (prev, q, nxt))
        t = q["t_s"]
        if (mid["applied"] or not left["applied"] or not right["applied"] or q.get("name")
                or q.get("origin") or p.get("panels") != [t] or p.get("left") or p.get("right")
                or p.get("gain_at") != t or p.get("grouped") != 2 or b.get("grouped") != 1
                or not 0 < t-prev["t_s"] <= 1. or not b.get("panels")
                or not 0 < b["panels"][0]-t <= .05 or len(b["panels"]) < 2
                or any(a.get(k) != p.get(k) for k in ("gain_at", "grouped", "old_gold", "gold"))
                or not p["old_gold"]+1 == p["gold"] == b["old_gold"] == b["gold"]-1
                or not b.get("gain_at") or b["gain_at"] <= nxt["t_s"]
                or left.get("ref") == right.get("ref") or left.get("origin") == right.get("origin")
                or any(not s.get("name") or not s.get("ref") or e["proof"]["left"] != [s.get("origin")]
                       or (s["before"].get(s["origin"]) or {}).get("ref") != s["ref"]
                       or s["origin"] in s["after"] for s, e in ((left, prev), (right, nxt)))):
            continue
        result[q["id"]] = dict(income=prev["id"], panel=nxt["id"], continued_s=b["panels"][0])
    return result


def _recent(q, slot, card, book, seen):
    earlier = seen.get(card.get("received"))
    if (not earlier or earlier["action"] not in ("buy", "reward") or not earlier.get("name")
            or earlier.get("kind_of_card") != "chess" or earlier["name"] != card["name"]
            or book.gains.get(earlier["id"]) != card["ref"]
            or not .12 <= q["t_s"]-earlier["t_s"] <= 1.2):
        return False
    others = [p for p in seen.values() if earlier["t_s"] < p["t_s"] < q["t_s"]]
    if others:
        return False
    if q.get("name") in (None, card["name"]):
        return True
    # A pre-sale pose on a slot that has since sold and refilled belongs to
    # the earlier instance. Never override any newer or conflicting name.
    pose = q["proof"].get("seller_seen")
    return bool(pose and q["proof"].get("from_pose") and any(
        v["action"] == "sell" and v.get("name") == q["name"] and v.get("origin") == slot
        and pose < v["t_s"] < earlier["t_s"] for v in seen.values()))


def isolated(q, view, slots):
    """An independently repeated hand loss when the sale animation hides a name."""
    p = q["proof"]
    check = view.get("exit")
    if (not check or q["action"] != "sell" or p.get("quick") or p.get("grouped") != 1
            or not p.get("panels") or p["panels"][-1] != q["t_s"] or p.get("right")
            or "conflicting_name" in q["flags"] or "shared_income" in q["flags"]
            or not p.get("gain_at") or not 0 < p["gain_at"]-q["t_s"] <= .85
            or p["gold"]-p["old_gold"] != 1):
        return
    pre, post = check["before"], check["after"]
    left, right = _hand(pre), _hand(post)
    lost = left.keys()-right.keys()
    if (len(lost) != 1 or len(right) < 3 or not right.items() <= left.items()
            or not stable(pre["times"]) or not stable(post["times"])
            or pre["times"][-1] >= p["panels"][0] or post["times"][0] <= q["t_s"]):
        return
    slot, = lost
    card = slots.get(slot, {})
    name = card.get("name")
    dialog = check.get("dialog", [])
    if (not name or p["left"] not in ([], [slot]) or q.get("origin") not in (None, slot)
            or card["tier"] != left[slot] or q.get("name") not in (None, name)
            or not dialog or dialog[-1]["t"] != q["t_s"]
            or any(v.get("pose") not in (None, name) or v.get("tier", left[slot]) != left[slot] for v in dialog)
            or pre["names"].get(slot, {}).get("name") not in (None, name)):
        return
    seen = p.get("seller_seen")
    prior = (p["left"] == [slot] and q.get("name") == name and seen is not None
             and 0 <= q["t_s"]-seen <= .8 and len(post["times"]) >= 3 and
             (p.get("from_pose") or p.get("buy_id") and p["buy_id"] == card.get("received")))
    named = (_named(pre, slot, name) and len(pre["times"]) >= 3 and
             (len(dialog) >= 2 and len(post["times"]) >= 3 or
              p.get("from_pose") and q.get("name") == name and
              dialog[-1].get("pose") == name and dialog[-1].get("score", 0) >= .88))
    if not (prior or named):
        return
    return dict(origin=slot, name=name, ref=card["ref"], basis="sale_hand_loss", applied=True,
                flags=["seller_from_queue"] if not q.get("name") else ["panel_check"])


def verify(q, view, book, seen):
    if q["action"] != "sell" or q["proof"].get("quick") or not q["proof"].get("panels"):
        return None
    p = q["proof"]
    group = view.get("sale_chain")
    check = view.get("exit") or view
    pre, post = check["before"], check["after"]
    left, right = _hand(pre), _hand(post)
    if group:
        slot = group["origin"]
        card = book.slots.get(slot)
        if not card or card["name"] != q["name"] or card["tier"] != group["tier"]:
            return None
        return dict(origin=slot, name=card["name"], ref=card["ref"], basis="sale_sequence", applied=True,
                    flags=["pooled_income"], effective_s=max(group["end"], group["gain_at"]))
    if (p.get("grouped") != 1 or not p.get("gain_at") or p["gold"] <= p["old_gold"]
            or not stable(pre["times"]) or not stable(post["times"]) or not right
            or "conflicting_name" in q["flags"]):
        return None
    changed = {s for s in left.keys() | right.keys() if left.get(s) != right.get(s)}
    if len(changed) != 1:
        return None
    slot, = changed
    card = book.slots.get(slot)
    if (q.get("origin") not in (None, slot) or not card or not card.get("name")
            or left.get(slot) != card["tier"] or pre["names"].get(slot, {}).get("name") not in (None, card["name"])):
        return None
    name = card["name"]
    dialog = check.get("dialog", [])
    if any(v.get("pose") not in (None, name) for v in dialog):
        return None
    hits = [v for v in dialog if v.get("pose") == name and v.get("tier") == card["tier"]]
    basis, flags = None, []
    if (slot not in right and p["left"] == [slot] and not p["right"]
            and (q.get("name") != name or "unknown_name" in q["flags"] or
                 len(dialog) >= 3 and q.get("origin") == slot and not hits and p["gold"]-p["old_gold"] == 1)
            and _recent(q, slot, card, book, seen)):
        basis = "sale_after_gain"
        flags.append("prior_seller" if q.get("name") and q["name"] != name else "seller_from_queue")
    elif q.get("name") in (None, name) and _named(pre, slot, name):
        if (slot not in right and hits and not p["right"] and (
                len(hits) >= 2 or p["left"] == [slot] and len(dialog) >= 2)):
            basis = "sale_isolated"
            flags.append("panel_check")
        elif (slot in right and p["right"] == p["left"] == [slot] and len(p["panels"]) >= 2
              and q.get("name") == name and p.get("from_pose") and len(pre["names"][slot]["times"]) >= 3
              and post["names"].get(slot, {}).get("name") != name):
            basis = "sale_refilled"
            flags.append("slot_refilled")
    if basis:
        return dict(origin=slot, name=name, ref=card["ref"], basis=basis, flags=flags, applied=True)
    return isolated(q, view, book.slots)
