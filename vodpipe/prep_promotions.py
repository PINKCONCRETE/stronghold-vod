"""Account for automatic promotions without inventing a Gym merge command."""
from __future__ import annotations

from collections import Counter, defaultdict
import json

from .io import load
from .prep_actions import event


def counts(file):
    """Only the normal -> elite edges of a local chess catalogue."""
    data = json.loads(load(file))
    out = {}
    for row in data.values():
        if not row.get("upgradeChessId"):
            continue
        name, need = row["name"], row["upgradeNum"]
        if (not isinstance(name, str) or not name.strip() or type(need) is not int or need not in (2, 3)
                or name in out and out[name] != need):
            raise ValueError("Invalid or conflicting promotion rule")
        out[name] = need
    return out


def catalogue_limits(events):
    """Replay known rules only. A one-off consolidation never establishes a rate."""
    rules = {}
    for event_row in events:
        name, proof = event_row["name"], event_row["proof"]
        count = None if proof.get("rule") in ("observed", "observed_hand") else proof["required"]
        if (name in rules and rules[name] != count
                or count is not None and (type(count) is not int or count not in (2, 3))):
            raise ValueError("Conflicting supplemental promotion rule")
        rules[name] = count
    return {name: total for name, total in rules.items() if total is not None}


def census(sightings, start, end):
    """Max simultaneous count, never sum observations made at different times."""
    times = defaultdict(dict)
    for v in sightings:
        if start <= v["t"] < end:
            times[v["t"]][v["slot"]] = v["name"]
    result = {}
    for t in sorted(times):
        for name, total in Counter(times[t].values()).items():
            if total >= len(result.get(name, {}).get("slots", [])):
                result[name] = dict(t=t, slots=[k for k, v in times[t].items() if v == name])
    return result


def observed_triplet(row, name, t, cause, offer):
    """A single paid copy between two simultaneous copies and one stable survivor.

    An interrupted purchase can be timestamped at the end of the reward.
    Exclude just that receipt and its own selection from the cut-off.
    """
    from .prep_contacts import window
    start = offer["before_s"]
    if (offer.get("parent") or offer["action"] != "reward" or offer.get("kind_of_card") != "chess"
            or offer.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
            or len(offer.get("options", [])) != 3 or not all(offer["options"])
            or offer.get("name") not in offer["options"] or offer["name"] == name):
        return
    before = census(row["sightings"], t-1.6, t).get(name)
    if not before or len(before["slots"]) != 2 or t-before["t"] > .48:
        return
    end = min([row["t"], start+4.] + [window(v)[0] for v in row["actions"]+row["automatic"]
              if v["t_s"] >= t and v["id"] not in (offer["id"], cause)
              and v["action"] not in ("freeze", "unfreeze")])
    visible = [v for v in row["sightings"] if v["name"] == name and v["start"] >= start
               and offer["t_s"] <= v["t"] < end]
    tiers = {v["tier"] for v in visible}
    tiers.update(v["tier"] for v in row["sightings"] if v["name"] == name and v["t"] == before["t"])
    if (len({v["slot"] for v in visible}) != 1 or len({v["t"] for v in visible}) < 2
            or min(v["t"] for v in visible) > start+3.9 or len(tiers) != 1 or None in tiers):
        return
    return before, census(visible, start, end)[name]


def _bridge(offers, reward):
    """Recover a covered slot only when both sides of the interruption agree."""
    start, end = reward["before_s"], reward["after_s"]
    before = [q for q in offers if 0 < start-q["t"] <= 1.35]
    covers = [(q, i) for q in before for i, c in enumerate(q["cards"]) if c["status"] == "cover"]
    if len({i for _, i in covers}) != 1 or len(covers) < 2:
        return None
    pose, i = covers[0]
    size = len(pose["cards"])
    def same(q):
        return (len(q["cards"]) == size and q.get("segment") == pose.get("segment")
                and q.get("viewport") == pose.get("viewport") and q.get("perspective", "self") == "self")
    old = [q for q in before if q["t"] < pose["t"] and same(q) and
           q["cards"][i]["status"] == "offer" and q["cards"][i].get("kind") == "chess"]
    after = [q for q in offers if 0 <= q["t"]-end < 1.3 and same(q) and q["cards"][i]["status"] == "sold"]
    names = {v["cards"][i].get("name") for v in old[-3:]}
    if (len(old) < 2 or len(names) != 1 or None in names or len(after) < 2
            or not all(same(q) for q, _ in covers) or old[-1].get("capacity") in ("roster_full", "unknown")):
        return None
    return event("buy", old[-1]["t"], pose["t"], after[1]["t"], slot=i, name=next(iter(names)),
                 kind_of_card="chess", flags=["reward_bridge"],
                 proof=dict(confirm_frames=len(covers), reward=reward["id"]))


def _incoming(actions, offers, choice, seen, prev):
    a = choice["before_s"]
    candidates = []
    for v in actions:
        if v["id"] in seen or v["action"] != "buy" or v.get("kind_of_card") != "chess" or not v.get("name"):
            continue
        if set(v["flags"]) - {"interrupted_view", "capacity_warning"}:
            continue
        confirm = v["proof"].get("confirm_frames", 0)
        if (0 < a-v["before_s"] <= 1.6 and v["after_s"] > a
                and (not confirm or 0 <= a-v["t_s"] < 1.4)):
            candidates.append(v)
    if len(candidates) == 1:
        return candidates[0], False
    if candidates:
        return None, False
    link = _bridge(offers, choice)
    if link and not any(q["action"] == "buy" and q.get("slot") == link["slot"]
                        and q["before_s"] <= link["t_s"] <= q["after_s"] for q in actions):
        return link, True
    if (prev and prev["action"] == "reward" and prev.get("name") and prev.get("kind_of_card") == "chess"
            and 0 < a-prev["t_s"] <= 1.25 and prev["id"] not in seen):
        return prev, False
    return None, False


def _recent_receipts(actions, cause, trigger, name, need, old, merged):
    """Rapid buys can finish before the second copy ever gets two pose votes."""
    if not old or len(old) >= need-1 or name in merged:
        return []
    recent = []
    for q in actions:
        if q["id"] == cause["id"] or q["t_s"] >= trigger:
            continue
        if q["action"] in ("sell", "sale_window") and q.get("name") in (name, None):
            return []
        if q["action"] not in ("buy", "reward") or q.get("name") != name:
            continue
        if (q.get("kind_of_card") != "chess" or q["flags"]
                or not 0 < trigger-q["after_s"] <= 3.5 or q["after_s"] > cause["before_s"]
                or q["action"] == "buy" and q["proof"].get("confirm_frames", 0) < 2):
            return []
        recent.append(dict(id=q["id"], source=q["action"], t=q["after_s"]))
    return recent if len(old)+len(recent) == need-1 else []


def promotions(actions, choices, previous, sightings, offers, limits, reprise):
    """Link purchases, successful reward picks or a copier to one reward group.

    This is a conservative hypothesis ledger. No disappearance is a transaction
    by itself. Equipment choices, opportunities and unbound causes stay distinct.
    """
    seen, used = set(), set()
    incoming, system = [], []
    bonus = None
    prev = None
    for choice in choices:
        t = choice["before_s"]
        if choice.get("kind_of_card") != "chess":
            choice["reason"] = "item_offer" if choice.get("kind_of_card") == "item" else "unknown_offer"
            prev = choice
            continue
        drag = [q for q in actions if q["action"] == "item_drag" and q.get("name")
                and 0 <= t-q["t_s"] < 2.35 and q["id"] not in used]
        item = drag[-1] if drag else None
        if item and item["name"] == "寻呼模块":
            choice.update(reason="item_offer", parent=item["id"])
            used.add(item["id"])
            prev = choice
            continue
        if bonus and prev and prev["action"] == "reward" and 0 < t-prev["t_s"] <= 1.25:
            choice.update(reason="reprise_extra", parent=bonus)
            bonus = None
            prev = choice
            continue
        bonus = None
        gained, recovery = _incoming(actions, offers, choice, seen, prev)
        cause = gained
        if not gained and item and item["name"] == "拟态物质":
            cause = item
        trigger = min(t, cause["t_s"]) if cause else t
        prior = census(sightings, trigger-6., trigger)
        post = census(sightings, t+.15, t+3.5)
        name = gained.get("name") if gained else None
        if cause and cause["action"] == "item_drag":
            used.add(cause["id"])
            possibles = [s for s, v in prior.items() if len(v["slots"]) == limits.get(s, 3)-1
                         and len(v["slots"]) >= 2 and s in post and len(post[s]["slots"]) == 1]
            if len(possibles) == 1:
                name = possibles[0]
        if not cause or not name or name not in limits:
            choice["reason"] = "unbound_chess_offer"
            prev = choice
            continue
        need = limits[name]
        old = [p for p in previous if p["name"] == name]
        recent = prior.get(name, {})
        remaining = post.get(name, {})
        seen_before = len(recent.get("slots", []))
        seen_after = len(remaining.get("slots", []))
        flags = []
        receipts = _recent_receipts(actions, cause, trigger, name, need, old, {m["name"] for m in system})
        if not (seen_before == need-1 or len(old) == need-1 or receipts and seen_after == 1):
            choice["reason"] = "insufficient_copies"
            prev = choice
            continue
        if any(q["action"] == "sell" and q.get("name") == name
               and recent.get("t", -1) < q["t_s"] <= t for q in actions):
            flags.append("possible_sale")
        if receipts and seen_before < need-1:
            flags.append("copies_from_receipts")
        elif seen_before != need-1 or seen_after != 1:
            flags.append("copy_change_unverified")
        if cause["action"] == "item_drag":
            flags.append("copy_target_inferred")
        if "capacity_warning" in cause["flags"]:
            flags.append("capacity_warning")
        if "single_card_offer" in cause["flags"]:
            flags.append("single_card_offer")
        if recovery:
            flags.append("reward_bridge")
            incoming.append(gained)
        seen.add(cause["id"])
        # A transaction can be observed through the shop long after a reward
        # has closed. Anchor the promotion to the reward's appearance.
        proof = dict(previous=[v["cell"] for v in old], before=recent, after=remaining,
                     required=need, grant=choice["id"], source=cause["action"], cause=cause["id"])
        if receipts:
            proof["receipts"] = receipts
        if cause["action"] == "item_drag":
            proof["item"] = cause["name"]
        merge = event("promote", trigger, t, max(t, remaining.get("t", t)), name=name,
                      flags=flags, proof=proof, automatic=True)
        if reprise and not system:
            bonus = merge["id"]
        system.append(merge)
        choice.update(reason="promotion", parent=merge["id"])
        prev = choice
    return incoming, system
