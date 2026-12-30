"""Rules for a seller who is obscured or instantly replaced in the same slot."""
from __future__ import annotations

from .prep_paths import stable


def _matches(view, slot, name):
    pose = view["names"].get(slot, {})
    return pose.get("name") == name and stable(pose["times"])


def _unchanged_others(before, after, slot):
    def hand(v):
        return {s: t for s, t in v["slots"].items() if s.startswith("h") and s != slot}
    return bool(hand(before)) and hand(before) == hand(after)


def _trailing(dialog, name):
    """Ignore an earlier panel only after a long, consistent new selection."""
    hits = []
    for p in dialog[::-1]:
        if p.get("pose") != name:
            break
        hits.append(p["t"])
    return len(hits) >= 3 and hits[0]-hits[-1] >= .15


def lost_card(q, check, slots):
    """An inventory loss without a popup does not identify a sale action."""
    s = q.get("origin")
    card = slots.get(s)
    if not check or not card or not q.get("name") or q["name"] != card.get("name"):
        return None
    pre, post = check["before"], check["after"]
    if (stable(pre["times"]) and stable(post["times"]) and s.startswith("h")
            and s in pre["slots"] and pre["slots"][s] == card["tier"]
            and post["slots"].get(s) != card["tier"] and q["proof"]["left"] == [s]
            and _unchanged_others(pre, post, s) and pre["names"].get(s, {}).get("name") in (None, q["name"])):
        return card["ref"]


def corroborate(q, check, slots):
    if not check or q["action"] != "sell" or not q["proof"].get("panels"):
        return None
    proof = q["proof"]
    pre, post, dialog = check["before"], check["after"], check["dialog"]
    s = q.get("origin")
    name = q.get("name")
    later = check.get("later")
    if not s and later and name:
        known = [k for k, v in slots.items() if k.startswith("h") and v["name"] == name]
        if known == [later["slot"]] and later["name"] != name:
            s = known[0]
    if not s or s not in slots or not s.startswith("h") or not dialog:
        return None
    card = slots[s]
    if not card["name"] or card["tier"] != pre["slots"].get(s) or not _unchanged_others(pre, post, s):
        return None
    if name and name != card["name"]:
        return None
    same = [v for v in dialog if v.get("pose") == card["name"] and v["tier"] == card["tier"]]
    if (not same or same[-1]["t"] < q["t_s"]-.11 or not post["times"]
            or proof["gold"] <= proof["old_gold"]):
        return None

    def support(basis, flag):
        return dict(name=card["name"], origin=s, basis=basis, ref=card["ref"], flags=[flag], applied=True)

    gone = s not in post["slots"]
    if "conflicting_name" in q["flags"]:
        # Rapidly switching targets can create a mixed sequence of dialogs.
        # Require one final run, a separate pre-click pose and an isolated loss.
        if (gone and stable(post["times"]) and _trailing(dialog, card["name"]) and
                proof["left"] == [s] and not proof["right"] and proof["grouped"] == 1
                and pre["names"].get(s, {}).get("name") == card["name"]):
            return support("sale_final_panel", "earlier_panel")
        return None
    if not _matches(pre, s, name) or any(v.get("pose") not in (None, name) for v in dialog):
        return None
    if (gone and "shared_income" in q["flags"] and len(same) >= 2 and proof["left"] == [s]
            and not proof["right"] and proof["grouped"] > 1):
        return support("sale_group", "pooled_income")
    if not stable(post["times"]) or proof["grouped"] != 1:
        return None
    if (not gone and proof["right"] == proof["left"] == [s] and card["tier"] != post["slots"][s]
            and post["names"].get(s, {}).get("name") != name):
        return support("sale_refilled", "slot_refilled")
    if (not gone and later and later["slot"] == s and later["name"] != name
            and later["tier"] == post["slots"][s] == card["tier"] and not proof["right"]
            and not proof["left"] and len(same) >= 2 and later["start"] > q["t_s"]
            and later["t"]-q["t_s"] <= 1.3):
        return support("sale_refilled", "same_tier_refill")
    if gone and not proof["right"] and proof["left"] == [s] and "concurrent_change" in q["flags"]:
        return support("sale_isolated", "panel_check")
