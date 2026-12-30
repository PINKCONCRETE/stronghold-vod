"""Local card instances. References are scoped to a contiguous, single-source game."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json

from .io import load
from .prep_disposals import corroborate, lost_card
from .prep_paths import stable
from .prep_tray_layout import pitch


def catalogue(file):
    by_name = defaultdict(set)
    for card in json.loads(load(file)).values():
        if card.get("name") and type(card.get("tier")) is int and 1 <= card["tier"] <= 6:
            by_name[card["name"]].add(card["tier"])
    return {k: next(iter(v)) for k, v in by_name.items() if len(v) == 1}


def custom_tiers(chess, backups):
    """Allowed tiers, never a global tier for a player's custom pick."""
    if not backups:
        return {}
    pool = json.loads(load(backups))
    cards = json.loads(load(chess))
    rules = pool.get("diy", {})
    slots = rules.get("slots", {})
    allowed, ids = defaultdict(set), defaultdict(set)
    fixed = {v.get("name") for v in cards.values() if not v.get("isDiy")}
    if not slots:
        raise ValueError("Missing custom slots in operator pool")
    for key, slot in slots.items():
        tier = slot["tier"]
        preset = cards.get(key, {})
        if (not preset.get("isDiy") or preset.get("isGolden") or preset.get("tier") != tier
                or type(tier) is not int or tier not in (5, 6)):
            raise ValueError("Custom slots disagree with the chess catalogue")
        choices = set(rules["ownedPool"]) | set(rules["prototypes"].get(str(tier), ()))
        for uid in choices:
            name = pool["units"].get(uid, {}).get("name")
            if name and name not in fixed and uid in rules["operators"]:
                allowed[name].add(tier)
                ids[name].add(uid)
    return {k: frozenset(v) for k, v in allowed.items() if len(ids[k]) == 1}


def snapshot(shot):
    if shot["opening_warning"]:
        return {}
    return {c["cell"]: c for c in shot["cells"] if c["kind"] == "operator" and c.get("name")
            and not c["review"] and not c.get("combat_only") and not c.get("flags")}


def shield_turn(shot, slot, observed):
    """A mobile shield can turn its owner after deployment. Never infer a click."""
    if observed.get("name") != "涤火杰西卡" or not observed.get("facing"):
        return None
    x, y = map(int, slot.split(","))
    steps = {(1, 0): "右", (-1, 0): "左", (0, 1): "上", (0, -1): "下"}
    nearby = []
    for c in shot["cells"]:
        if c["kind"] != "shield" or c["review"] or c.get("flags"):
            continue
        u, v = map(int, c["cell"].split(","))
        if steps.get((u-x, v-y)) == observed["facing"]:
            owners = [k for k, card in snapshot(shot).items() if card["name"] == observed["name"]
                      and sum(abs(i-j) for i, j in zip(map(int, k.split(",")), (u, v))) == 1]
            if owners == [slot]:
                nearby.append(c["cell"])
    return nearby[0] if len(nearby) == 1 else None


def placement(shot, slots):
    """Score the held-out opening before using it to seed the next round."""
    if shot["opening_warning"]:
        return None
    expected = snapshot(shot)
    actual = {s: c for s, c in slots.items() if "," in s and c.get("name")}
    result = []
    for s in sorted(expected.keys() | actual.keys()):
        card, at = actual.get(s, {}), expected.get(s, {})
        name, observed = card.get("name"), at.get("name")
        status = ("absent" if not name else "unverified" if not observed else
                  "match" if name == observed else "conflict")
        result.append(dict(slot=s, ref=card.get("ref"), predicted=name, observed=observed, status=status,
                           facing=card.get("facing"), facing_basis=card.get("facing_basis"),
                           observed_facing=at.get("facing"), shield=shield_turn(shot, s, at)))
    return result


def new_slot(view, item):
    pre, post = view["before"], view["after"]
    if not stable(pre["times"]) or not stable(post["times"]):
        return None
    if item:
        if (pre["shelf"] is None or post["shelf"] is None
                or pre["layout"] and pre["layout"] != post["layout"]):
            return None
        a, b = ({f"t{i}": rank for i, rank in enumerate(v["shelf"]) if rank} for v in (pre, post))
    else:
        a, b = ({k: rank for k, rank in v["slots"].items() if k.startswith("h")} for v in (pre, post))
    added = b.keys()-a.keys()
    if len(added) == 1 and all(b.get(k) == v for k, v in a.items()):
        return next(iter(added))


def received_in_hand(q, view, slots, tier):
    """Check for a card behind a closing panel. Never assign by first free index."""
    if (not tier or not q.get("name") or q["flags"] or
            q.get("kind_of_card") != "chess" or not stable(view["after"]["times"])):
        return None
    pre, post = view["before"], view["after"]
    prior = view.get("receipt_prior") or {}
    if not pre["times"] and not prior:
        return None
    a = {k: v for k, v in pre["slots"].items() if k.startswith("h")}
    b = {k: v for k, v in post["slots"].items() if k.startswith("h")}
    old = prior.get("slots", {})
    if any(b.get(k) != v for k, v in a.items() if k != "h0"):
        return None
    if not pre["times"] and any(b.get(k) != v for k, v in old.items() if k != "h0"):
        return None
    if not a and not old:
        return None
    # The leftmost slot can blink out under the details panel. Account
    # for every other new badge, including one of a different tier.
    additions = []
    for k, rank in b.items():
        pose = post["names"].get(k, {})
        known = slots.get(k, {})
        if k in a or old.get(k) == rank:
            continue
        if (known.get("tier") == rank and known.get("name") and
                (k == "h0" or pose.get("name") == known["name"])):
            continue
        if k in slots:
            return None
        additions.append(k)
    if len(additions) != 1 or b[additions[0]] != tier:
        return None
    k = additions[0]
    if (not stable(pre["times"]) and not prior and len(a) < 3
            and post["names"].get(k, {}).get("name") != q["name"]):
        return None
    return k


def elite_receipt(q, view, slots):
    """For an uncatalogued extra pick, require a surviving namesake and a visible return of h0."""
    if (q.get("action") != "reward" or not q.get("name") or q.get("kind_of_card") != "chess"
            or q.get("flags") or q.get("slot") not in range(3) or len(q.get("options", ())) != 3
            or q["options"][q["slot"]] != q["name"] or not q.get("proof", {}).get("cleared")
            or not q["proof"].get("covers") or q["proof"]["covers"][-1] != q["t_s"]):
        return
    pre, post = view["before"], view["after"]
    if (not stable(pre["times"]) or not stable(post["times"])
            or not pre["times"][-1] < q["t_s"] < post["times"][0]):
        return
    a, b = ({k: v for k, v in side["slots"].items() if k.startswith("h")} for side in (pre, post))
    hand = {k: v for k, v in slots.items() if k.startswith("h")}
    first = hand.get("h0") or {}
    visible = post["names"].get("h0") or {}
    if (len(a) < 3 or "h0" in a or not first.get("name") or visible.get("name") != first["name"]
            or not stable(visible.get("times", [])) or not set(visible["times"]) <= set(post["times"])
            or set(hand) != a.keys() | {"h0"} or len(b.keys()-hand.keys()) != 1
            or any(b.get(k) != v["tier"] or k in a and a[k] != v["tier"] for k, v in hand.items())):
        return
    peers = [k for k, card in hand.items() if card.get("name") == q["name"]]
    if len(peers) != 1:
        return
    peer, = peers
    dest, = b.keys()-hand.keys()
    elite = hand[peer]
    if (peer not in a or not elite.get("elite") or not elite.get("promotion") or not elite.get("tier")
            or b[dest] != elite["tier"] or any(side["names"].get(peer, {}).get("name", q["name"]) != q["name"]
                                              for side in (pre, post))
            or post["names"].get(dest, {}).get("name", q["name"]) != q["name"]):
        return
    return dest, peer


class Inventory:
    def __init__(self, round_no, tiers, items, custom=None):
        self.tiers, self.items = tiers, items
        self.custom = custom or {}
        self.serial = Counter()
        self.prefix = str(round_no)
        self.slots = {}
        self.seen = {}
        self.pending = {}
        self.landings = []
        self.gains = {}
        self.consumed = set()
        self.revisions = []

    def create(self, name, tier, item=False, **info):
        kind = "I" if item else "C"
        self.serial[kind] += 1
        ref = f"{kind}{self.prefix}-{self.serial[kind]:03}"
        return dict(ref=ref, name=name, tier=tier, **info)

    def target_tier(self, evidence):
        """Require a known instance and both visual reads for a custom operator."""
        name, slot = evidence["target"], evidence["dest"]
        tier = evidence["bars"][0]["tier"]
        if name in self.tiers:
            return self.tiers[name] == tier
        card = self.slots.get(slot, {})
        return bool(tier in self.custom.get(name, ()) and card.get("ref") and card.get("name") == name
                    and card.get("tier") == tier and tier == evidence["bars"][1]["tier"])

    def reset(self, slot, t, reason):
        card = self.slots.pop(slot, None)
        if card:
            self.revisions.append(dict(t=t, slot=slot, ref=card["ref"], name=card["name"], reason=reason))
        self.seen[slot] = t

    def locate(self, slot, name, tier, t, reason="reobserved"):
        item = slot.startswith("t")
        old = self.slots.get(slot)
        if old and (name and old.get("name") not in (None, name) or tier and old.get("tier") not in (None, tier)):
            self.reset(slot, t, reason)
            old = None
        if not old:
            old = self.create(name, tier, item)
            self.slots[slot] = old
        if name:
            old["name"] = name
        if tier:
            old["tier"] = tier
        self.seen[slot] = t
        return old

    def expire_equipment(self):
        """A delayed item is gone next round. Its outcome still needs a separate read."""
        for unit in self.slots.values():
            worn = unit.get("gear", [])
            if any(v and v.get("until_next_round") for v in worn):
                unit["gear"] = [v for v in worn if not v or not v.get("until_next_round")]

    def start_round(self, shot, hand):
        """Never re-use an unverified prediction as the next known board."""
        self.seen.clear()
        self.pending.clear()
        self.landings.clear()
        self.gains.clear()
        self.consumed.clear()
        self.revisions.clear()
        board = snapshot(shot)
        visible = {s: dict(name=c["name"], facing=c.get("facing")) for s, c in board.items()}
        if not shot["opening_warning"]:
            visible.update({v["slot"]: dict(name=v["name"], tier=v.get("tier")) for v in hand})
        # Neither a temporary item nor an unobserved reserve can be carried
        # through a battle on the sole basis of a similar price badge.
        self.slots = {k: v for k, v in self.slots.items() if k in visible and v["name"] == visible[k]["name"]}
        for s, observed in sorted(visible.items()):
            name = observed["name"]
            card = self.locate(s, name, observed.get("tier") or self.tiers.get(name), shot["t"])
            card.pop("continuity", None)
            if s in board and shield_turn(shot, s, board[s]):
                if card.get("facing"):
                    card["facing_basis"] = "before_shield"
                continue
            card.pop("facing", None)
            card.pop("facing_basis", None)
            if observed.get("facing"):
                card["facing"] = observed["facing"]
                card["facing_basis"] = "previous_opening"

    def settle(self, name, slot, t, times, basis):
        candidate = self.pending.pop(name)
        card = candidate["card"]
        if slot in self.slots:
            self.reset(slot, t, "promotion_landing")
        self.slots[slot] = card
        self.seen[slot] = t
        self.landings.append(dict(slot=slot, t=t, times=times, ref=card["ref"], name=name,
                                  promotion=card["promotion"], basis=basis))

    def identify(self, s, name, tier, t, start, basis):
        entry = self.pending.get(name)
        if (entry and s not in entry["existing"] and start >= entry["t"] and t-entry["t"] <= 4.
                and entry["card"]["tier"] in (None, tier) and s not in self.slots):
            self.settle(name, s, t, [start, t], basis)

    def observe(self, s, name, tier, t, start):
        """A new observation may repair a gap, never rewrite a previous transfer."""
        if start < self.seen.get(s, -1)-.001:
            return
        entry = self.pending.get(name)
        if entry and s not in entry["existing"] and start < entry["t"]:
            return
        self.identify(s, name, tier, t, start, "pose")
        self.locate(s, name, tier, t)

    def surviving_slot(self, side):
        """Keep the only remaining original board position as a weaker inference.

        Require the other copies to be gone in two separate observations.
        A remaining hand slot can instead be a new purchase or a reward.
        """
        times, slots = side["times"], side["slots"]
        for name, entry in list(self.pending.items()):
            if times[0] < entry["t"] or times[-1]-entry["t"] > 4. or not slots:
                continue
            tier = entry["card"]["tier"]
            sites = entry["sites"]
            remaining = [s for s in sites if slots.get(s) == tier]
            if (not tier or len(remaining) != 1 or "," not in remaining[0] or
                    remaining[0] in self.slots or any(s in slots for s in sites if s != remaining[0])):
                entry.pop("first", None)
                continue
            s = remaining[0]
            if s in side["names"] and side["names"][s]["name"] != name:
                entry.pop("first", None)
                continue
            old, stamps = entry.get("first", (None, []))
            if old == s and times[0] > stamps[-1]+.05:
                self.settle(name, s, times[-1], stamps+times, "surviving_slot")
            elif old != s:
                entry["first"] = s, times

    def read_side(self, side):
        times = side["times"]
        if not stable(times):
            return
        for s, pose in side["names"].items():
            if stable(pose["times"]):
                self.observe(s, pose["name"], side["slots"][s], pose["times"][-1], pose["times"][0])
        self.surviving_slot(side)
        if side["shelf"] is not None:
            for i, value in enumerate(side["shelf"]):
                s = f"t{i}"
                if value:
                    self.locate(s, None, value, times[-1], "item_changed")
                elif s in self.slots:
                    self.reset(s, times[-1], "shelf_gap")

    def reconcile_hand(self, old, before, press, *, later=None, name=None):
        """An off-sample reorder can be seen between two stable hand views.

        Keep the instance when its identity was seen in the new position.
        The missing input is a gap, not a timestamped player action.
        """
        if (not old or not press or not stable(old["times"]) or not stable(before["times"])
                or not 0 < before["times"][0]-old["times"][-1] <= 1.):
            return
        a = old["slots"]
        b = {k: v for k, v in before["slots"].items() if k.startswith("h")}
        left, right = a.keys()-b.keys(), b.keys()-a.keys()
        if (len(left) != 1 or len(right) != 1 or press["slot"] not in right or
                any(a[k] != b[k] for k in a.keys() & b.keys())):
            return
        src, dest = next(iter(left)), next(iter(right))
        card = self.slots.get(src)
        pose = before["names"].get(dest, {})
        t = before["times"][-1]
        if later:
            if (not name or dest in before["names"] or not stable(later["times"])
                    or {k: v for k, v in later["slots"].items() if k.startswith("h")} != b):
                return
            pose = later["names"].get(dest, {})
            if pose.get("name") != name:
                return
            t = later["times"][-1]
        if (not card or dest in self.slots or card["tier"] != a[src] or a[src] != b[dest]
                or not card["name"] or pose.get("name") != card["name"] or not stable(pose["times"])):
            return
        self.slots[dest] = self.slots.pop(src)
        self.seen[src] = self.seen[dest] = t
        gap = dict(t=t, start=old["times"][-1], slot=dest, prior=src,
                   ref=card["ref"], name=card["name"], reason="unseen_reorder")
        self.revisions.append(gap)
        return gap

    def acquire(self, q, view, t):
        item = q.get("kind_of_card") == "item"
        unknown = q.get("kind_of_card") not in ("chess", "item")
        dest = new_slot(view, item) if not unknown else None
        name = q.get("name")
        if unknown and not new_slot(view, False) and new_slot(view, True):
            item, dest = True, new_slot(view, True)
        tier = (self.items if item else self.tiers).get(name)
        result = dict(name=name, dest=dest, applied=False, basis="unlocated", flags=[])
        if not dest and not item:
            dest = received_in_hand(q, view, self.slots, tier)
            if dest:
                result.update(dest=dest, flags=["receipt_from_queue"])
            elif not tier and (paired := elite_receipt(q, view, self.slots)):
                dest, peer = paired
                result.update(dest=dest, peer=peer, flags=["receipt_from_queue", "tier_from_elite"])
        if not dest:
            return result
        after = view["after"]
        observed = after["shelf"][int(dest[1:])] if item else after["slots"][dest]
        pose = after["names"].get(dest, {})
        if (tier and tier != observed or pose and name and pose["name"] != name):
            result["basis"] = "receipt_conflict"
            return result
        if not name and not item:
            return result
        if not name:
            result["flags"].append("item_name_missing")
        if dest in self.slots:
            self.reset(dest, t, "new_receipt")
        card = self.create(name, observed, item, received=q["id"])
        self.slots[dest] = card
        self.gains[q["id"]] = card["ref"]
        self.seen[dest] = t
        return dict(result, applied=True, basis="shelf_gain" if item else "hand_gain", ref=card["ref"])

    def transfer(self, path, view, t):
        pre, post = view["before"], view["after"]
        if path["verb"] == "pair":
            x, y = path["pair"]
            for s, label in zip((x, y), path["names"]):
                if self.tiers.get(label, pre["slots"][s]) != pre["slots"][s]:
                    path.update(basis="tier_conflict", applied=False)
                    return
            a, b = (self.locate(s, label, pre["slots"][s], t)
                    for s, label in zip((x, y), path["names"]))
            self.slots[x], self.slots[y] = b, a
            self.seen[x] = self.seen[y] = t
            path.update(ref=a["ref"], peer=b["ref"])
            return
        src, dest = path["origin"], path["dest"]
        name = path["name"]
        tier = pre["slots"].get(src) or post["slots"].get(dest) or self.tiers.get(name)
        expected = self.tiers.get(name)
        if expected and tier != expected:
            path.update(basis="tier_conflict", applied=False)
            return
        if stable(pre["times"]) and src in pre["slots"] and path.get("read_at"):
            self.identify(src, name, tier, t, pre["times"][0], "drag_name")
        moving = self.locate(src, name, tier, t, "different_source")
        other = None
        if path["verb"] == "swap":
            other = self.locate(dest, path.get("other"), pre["slots"].get(dest) or post["slots"].get(src), t)
            path.update(peer=other["ref"], other=other.get("name"))
            # The displaced unit was not necessarily facing the direction
            # chosen by the player for the dragged unit.
            other.pop("facing", None)
            other.pop("facing_basis", None)
        elif dest != src and dest in self.slots:
            self.reset(dest, t, "unit_overflow" if path.get("basis") == "overflow_move" else "unexplained_occupant")
        self.slots.pop(src, None)
        if other:
            returned = path.get("return_to", src)
            if returned != src and returned in self.slots:
                self.reset(returned, t, "unexplained_occupant")
            self.slots[returned] = other
            self.seen[returned] = t
        moving.pop("facing", None)
        moving.pop("facing_basis", None)
        if path.get("facing") and "," in dest:
            moving["facing"] = path["facing"]
            moving["facing_basis"] = "release"
        self.slots[dest] = moving
        self.seen[src] = self.seen[dest] = t
        path.update(ref=moving["ref"])

    def sell(self, q, view, t):
        s = q.get("origin")
        card = self.slots.get(s)
        name = q.get("name")
        result = dict(name=name, origin=s, applied=False, basis="unconfirmed_sale", flags=[])
        check = view.get("exit")
        if q["action"] == "sale_window":
            ref = lost_card(q, check, self.slots)
            if ref:
                self.reset(s, t, "loss_without_dialog")
                return dict(result, basis="observed_loss", ref=ref, flags=["no_dialog"])
            return result
        extra = corroborate(q, check, self.slots)
        if extra:
            self.slots.pop(extra["origin"])
            self.seen[extra["origin"]] = t
            return extra
        if q["action"] != "sell" or not s or not q["proof"].get("panels"):
            return result
        if card and card.get("name") and name and card["name"] != name:
            return dict(result, basis="seller_conflict")
        a, b = view["before"], view["after"]
        confirmed = (stable(a["times"]) and stable(b["times"]) and s in a["slots"] and
                     s not in b["slots"] and bool(b["slots"]) and q["proof"]["left"] == [s])
        if not name and card and confirmed and "conflicting_name" not in q["flags"]:
            name = card.get("name")
            if name:
                result.update(name=name, flags=["seller_from_queue"])
        if not name or "conflicting_name" in q["flags"]:
            return result
        if not confirmed and q["flags"]:
            return result
        if q["proof"].get("right") or "concurrent_change" in q["flags"]:
            return result
        if not card:
            card = self.create(name, self.tiers.get(name))
        self.slots.pop(s, None)
        self.seen[s] = t
        return dict(result, applied=True, ref=card["ref"], basis="sale_and_loss" if confirmed else "sale")

    def reorder(self, q, gear, t):
        change = gear["reorder"]
        src, dest = q["origin"], q["dest"]
        tier = change["tier"]
        result = dict(origin=src, dest=dest, name=q["name"], flags=[], applied=False, basis="shelf_conflict")
        if change["before"][int(src[1:])] != tier or change["after"][int(dest[1:])] != tier:
            return result
        moving = self.locate(src, q["name"], tier, t, "different_item")
        peer = change["before"][int(dest[1:])]
        if peer is not None:
            other = self.locate(dest, None, peer, t)
            self.slots[src] = other
            result.update(peer=other["ref"], other=other["name"])
        else:
            self.slots.pop(src, None)
        self.slots[dest] = moving
        return dict(result, basis="shelf_swap" if peer else "shelf_move", applied=True, ref=moving["ref"])

    def equip(self, q, gear, view, t):
        proof = gear.get("loadout") or {}
        result = dict(name=q.get("name"), target=q.get("target_name"), flags=[], applied=False, basis="item_effect")
        if not proof.get("supported"):
            return result
        s = proof["slot"]
        target = self.slots.get(s)
        pose = view["before"]["names"].get(s, {}).get("name")
        if (target and target["name"] not in (None, proof["target"]) or
                pose not in (None, proof["target"]) or q.get("target_name") != proof["target"]):
            return dict(result, dest=s, basis="target_conflict")
        target = self.locate(s, proof["target"], self.tiers.get(proof["target"]), t)
        tier = proof["item_tier"]
        # One slot can have different x offsets in boss layouts. Use the
        # paired shelf view, not the equipment's tier, to resolve its index.
        layout = view["before"]["layout"]
        src = None
        if layout and view["before"]["shelf"] is not None:
            sites = [i for i in range(5) if abs(proof["removed_x"]-layout-pitch(layout)*i) <= 4]
            if len(sites) == 1 and view["before"]["shelf"][sites[0]] == tier:
                src = f"t{sites[0]}"
        if src:
            item = self.locate(src, q["name"], tier, t, "different_item")
            self.slots.pop(src)
        else:
            item = self.create(q["name"], tier, True)
            result["flags"].append("item_origin_missing")
        if not proof["consumable"]:
            worn = list(target.get("gear", []))
            if len(worn) != proof["before"]:
                result["flags"].append("gear_history_gap")
                worn = [None]*proof["before"]
            attached = dict(ref=item["ref"], name=item["name"])
            if item.get("golden"):
                attached["golden"] = True
            target["gear"] = worn+[attached]
        return dict(result, origin=src, dest=s, applied=True, ref=item["ref"], target_ref=target["ref"],
                    basis="consumed" if proof["consumable"] else "equipped")

    def freeze(self):
        return deepcopy(self.slots)
