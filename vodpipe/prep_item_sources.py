"""Optional, read-only equipment provenance checks on validated preparation ledgers.

A receipt can identify an item. A unit grant or a counter can only suggest
candidates. None of these checks can establish the recipient or a successful use.
"""
from __future__ import annotations

from collections import defaultdict

from .prep_inventory import new_slot


def _rewards(effect, items, pools):
    """Keep an entire pool or abstain. Missing entries could create false singletons."""
    if effect.get("bb", {}).get("count") != 1:
        return
    keys = effect.get("bbStr", {})
    if keys.get("chess"):
        ids, assumed = [keys["chess"]], False
    else:
        pool = pools.get(keys.get("pool"), {})
        if pool.get("kind") != "equip":
            return
        ids = pool.get("items") or [k for k, _ in pool.get("weighted", [])]
        assumed = bool(pool.get("assumed"))
    if not ids:
        return
    names = defaultdict(set)
    for key in ids:
        item = items.get(key, {})
        tier = item.get("tier")
        if not item.get("name") or type(tier) is not int or not 1 <= tier <= 6:
            return
        names[tier].add(item["name"])
    return dict(tiers={k: sorted(v) for k, v in names.items()}, assumed=assumed)


def catalogue(chess, garrisons, items, choices, bonds):
    """Extract only single-item grants on receipt and explicit layer intervals."""
    pools = choices.get("pools", {})
    gains, layers = defaultdict(list), defaultdict(list)
    for card in chess.values():
        if card.get("isGolden") or not card.get("name"):
            continue
        for key in card.get("garrisonIds", []):
            effect = garrisons.get(key, {})
            if (effect.get("eventType") == "SERVER_GAIN"
                    and effect.get("effectKey") in ("SERVER_GAIN_EQUIP", "SERVER_POOL_EQUIP")):
                gains[card["name"]].append(_rewards(effect, items, pools))
    for bond in bonds.values():
        for effect in bond.get("buffs", []):
            if effect.get("key") != "bond_layer_added_reward_equip" or not bond.get("name"):
                continue
            interval = effect.get("bb", {}).get("layer")
            rule = _rewards(effect, items, pools)
            if rule and type(interval) is int and interval > 0:
                layers[bond["name"]].append(dict(rule, interval=interval))
    return tuple({name: rows[0] for name, rows in group.items() if len(rows) == 1 and rows[0]}
                 for group in (gains, layers))


def receipt(step, gains):
    """Return a named receipt or a possible grant into one newly occupied slot."""
    basis, name, dest = step["basis"], step.get("name"), step.get("dest")
    if (step["action"] not in ("buy", "reward") or not step["applied"] or not name
            or not step.get("ref") or basis not in ("hand_gain", "shelf_gain", "gear_merge")):
        return
    after = step["after"]
    card = after.get(dest, {})
    if (card.get("received") != step["id"] or card.get("ref") != step["ref"]
            or card.get("name") != name):
        return
    if basis == "hand_gain":
        rule = gains.get(name)
        view = step.get("evidence")
        if not rule or not view or not dest.startswith("h"):
            return
        pre, post = view["before"], view["after"]
        if (not pre.get("layout") or pre["layout"] != post.get("layout")
                or any(len(side.get("shelf") or ()) != 5 for side in (pre, post))):
            return
        slot = new_slot(view, True)
        if not slot or slot in step["before"]:
            return
        item = after.get(slot, {})
        tier = post["shelf"][int(slot[1:])]
        names = rule["tiers"].get(tier)
        if (not names or item.get("received") or item.get("tier") != tier
                or item.get("name") and item["name"] not in names):
            return
        kind, assumed = "trait", rule["assumed"]
    else:
        if not dest.startswith("t"):
            return
        if basis == "gear_merge" and not (card.get("golden") and card.get("merged_from")):
            return
        kind = "merge" if basis == "gear_merge" else step["action"]
        slot, item, names, assumed = dest, card, [name], False
    ref = item.get("ref")
    if (not ref or any(v.get("ref") == ref for v in step["before"].values())
            or sum(v.get("ref") == ref for v in after.values()) != 1):
        return
    return dict(id=step["id"], t=step["t_s"], kind=kind, source=name, slot=slot, ref=ref,
                tier=item["tier"], names=list(names), assumed=assumed)


class Trail:
    """Track the live reference and the acquisition separately from later uses."""

    def __init__(self, gains):
        self.gains = gains
        self.active = {}

    def match(self, slot, item):
        event = self.active.get(item.get("ref"))
        if not event or event["slot_now"] != slot or item.get("tier") != event["tier"]:
            return
        expected = None if event["kind"] == "trait" else event["id"]
        if item.get("received") == expected:
            return event

    def advance(self, step):
        active = self.active
        before = step["before"]
        slots = {v.get("ref"): s for s, v in before.items() if s.startswith("t")}
        for ref in list(active):
            if ref not in slots or not self.match(slots[ref], before[slots[ref]]):
                del active[ref]
        src = step.get("origin")
        ref = step.get("ref")
        # An unresolved gesture can see several identical items or the same
        # one repeatedly. Record availability only, never reserve a copy.
        if not step["applied"] and step["basis"] == "unverified_item" and step.get("name"):
            rule = (step.get("evidence") or {}).get("item_rule")
            for key, event in active.items():
                slot = slots[key]
                if (src in (None, slot) and step["name"] in event["names"]
                        and before[slot].get("name") in (None, step["name"])
                        and (not rule or rule[0] == event["tier"])):
                    event.setdefault("visible_at", []).append(dict(id=step["id"], slot=slot))
        if (step["applied"] and step["basis"] in ("equipped", "consumed")
                and ref in active and slots[ref] == src and step.get("name")):
            event = active[ref]
            event["use"] = dict(id=step["id"], t=step["t_s"], slot=src, name=step["name"],
                                matches=step["name"] in event["names"])
            del active[ref]
        after = {v.get("ref"): s for s, v in step["after"].items() if s.startswith("t")}
        for ref in list(active):
            event = active[ref]
            if after.get(ref) == event["slot_now"]:
                continue
            if (ref in after and step["applied"] and step["basis"] in ("shelf_move", "shelf_swap")
                    and ref in (step.get("ref"), step.get("peer"))):
                event["slot_now"] = after[ref]
            else:
                del active[ref]
        if record := receipt(step, self.gains):
            record["slot_now"] = record["slot"]
            active[record["ref"]] = record
            return record


def audit(steps, gains):
    """Summarise one contiguous game, annotating receipts when a later use is observed."""
    trail = Trail(gains)
    return [entry for step in steps if (entry := trail.advance(step))]
