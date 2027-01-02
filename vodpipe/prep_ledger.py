"""Chronological reconstruction of a local roster, separate from the raw scanner."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path

from .board_context import checked_time, index, pair
from .board_end import source_for
from .board_flags import snapshots
from .board_frames import BoardUI
from .board_rewind import LockMatcher
from .board_scan import bounded_jobs
from .io import field_id, jsonl, records
from . import (prep_armory, prep_badges, prep_bridges, prep_contacts, prep_exits, prep_gaps, prep_letters, prep_panels,
               prep_pockets, prep_pointer, prep_press, prep_release, prep_replace, prep_spots, prep_targets,
               prep_titles, prep_trays)
from .prep_contacts import actions, window
from . import prep_bonus, prep_cashout, prep_continuity, prep_elite, prep_exchange, prep_proceeds
from . import prep_pose_title
from .prep_inventory import Inventory, catalogue, placement
from .prep_loadout import effective_action, item_rules
from .prep_paths import evidence, resolve, stable
from .prep_read import read_cues
from .prep_receipts import identified
from . import prep_sale_grant
from .scan import video
from .templates import Library


def _key(row):
    return field_id({k: v for k, v in row.items() if k != "key"})


def promote(book, q, seen, *, settled_at=None):
    """Consume only explicitly located normal copies and a distinct incoming copy.

    The reward opening is a trigger, not proof of the survivor's position.
    The survivor stays unplaced until an independent later sighting.
    """
    proof, name, t = q["proof"], q["name"], q["t_s"]
    cause = seen.get(proof["cause"])
    need = proof["required"]
    result = dict(applied=False, basis="copy_gap", name=name, flags=[], sources=[])
    at = settled_at if settled_at is not None else t
    if not cause or cause["t_s"] > at:
        return dict(result, basis="late_receipt")
    copied = proof["source"] == "item_drag"
    drawn = proof["source"] == "sell" and proof.get("sale_draw")
    consumable = "简易通讯机" if "radio_s" in proof else "拟态物质"
    if ("possible_sale" in q["flags"] or need not in (2, 3) or not name
            or cause["id"] in book.consumed
            or copied and (cause.get("name") != consumable or cause.get("action") != "equip"
                           or cause.get("target_name") not in (None, name))
            or drawn and (cause["action"] != "sell" or cause.get("name") != drawn["seller"]
                          or cause.get("name") == name or not cause["proof"].get("panels"))
            or not copied and not drawn and (cause.get("name") != name or cause["action"] not in ("buy", "reward")
                               or cause["action"] != proof["source"] or cause.get("kind_of_card") == "item")):
        return dict(result, basis="cause_conflict")
    incoming = book.gains.get(cause["id"])
    old = {s: c for s, c in book.slots.items() if c.get("name") == name and not c.get("elite")
           and c["ref"] != incoming and not s.startswith("t")}
    raw = proof.get("before") or {}
    sites = set(raw.get("slots", []))
    if "receipt_s" in proof:
        elites = {s for s in sites if book.slots.get(s, {}).get("elite")
                  and book.slots[s]["name"] == name}
        if elites:
            sites -= elites
            result["flags"].append("prior_elite_excluded")
        if not sites or len(old) != need-1 or not sites.issubset(old):
            return result
    if len(sites) == need-1 and sites.issubset(old) and 0 <= t-raw["t"] <= 6.1:
        chosen = sorted(sites)
    elif len(old) == need-1 and sites.issubset(old):
        chosen = sorted(old)
        result["flags"].append("copies_from_queue")
    else:
        return dict(result, sources=[dict(slot=k, ref=v["ref"]) for k, v in sorted(old.items())])
    total = [dict(slot=k, ref=old[k]["ref"]) for k in chosen]
    attached = [s for s, c in book.slots.items() if c["ref"] == incoming]
    if name in book.pending or incoming and len(attached) != 1:
        return result
    if not incoming:
        incoming = book.create(name, book.tiers.get(name))["ref"]
    total.append(dict(slot=attached[0] if attached else None, ref=incoming, cause=cause["id"]))
    if len({v["ref"] for v in total}) != need:
        return result
    book.consumed.add(cause["id"])
    for slot in chosen+attached:
        book.slots.pop(slot)
        book.seen[slot] = at
    tier = book.tiers.get(name, proof.get("hand_tier", proof.get("observed_tier")))
    survivor = book.create(name, tier, elite=True, promotion=q["id"])
    existing = {s for s, card in book.slots.items() if card["name"] == name}
    book.pending[name] = dict(t=at, card=survivor, existing=existing, sites=chosen)
    return dict(result, applied=True, sources=total, ref=survivor["ref"], basis="merge")


def _delayed(book, q, seen, pending):
    """A deferred receipt can corroborate a merge only at the later timestamp."""
    t = q["t_s"]
    prior, intervening = pending
    proof, name = prior["proof"], prior["name"]
    before, after = proof.get("before") or {}, proof.get("after") or {}
    sites = set(before.get("slots", ()))
    remaining = after.get("slots", ())
    if (q["action"] != "buy" or proof["source"] != "buy" or q.get("name") != name
            or "interrupted_view" not in q["flags"] or not q["before_s"] <= prior["t_s"] < t
            or t-prior["t_s"] > 6 or len(sites) != proof["required"]-1 or len(remaining) != 1
            or remaining[0] not in sites or not prior["t_s"] < after["t"] <= t
            or any(v["action"] != "reward" or v.get("name") in (None, name) for v in intervening)
            or any(s not in book.slots or book.slots[s].get("name") != name for s in sites)):
        return None
    result = promote(book, prior, seen, settled_at=t)
    if not result["applied"]:
        return None
    book.settle(name, remaining[0], t, [after["t"], t], "delayed_receipt")
    return dict(result, basis="delayed_merge", promotion=prior["id"], dest=remaining[0],
                flags=["delayed_receipt"])


def _ordered(row):
    # An offer may appear at the same time as the click that triggered it.
    return sorted(actions(row)+row["automatic"], key=lambda v: (v["t_s"], bool(v.get("automatic")), v["id"]))


def _view_at(view, limit):
    # Preparation probes around a shop click must not cross the opening
    # of a promotion reward (which isn't itself a player action).
    if view and any(t >= limit for t in view["after"]["times"]):
        view = dict(view, after=dict(times=[], names={}, slots={}, shelf=None, layout=None))
        for key in ("repeat", "pockets", "tray", "replacement", "appearance_times", "changes", "exchange"):
            view.pop(key, None)
        if "compass" in view:
            view.update(changes={}, compass=dict(view["compass"], arrows=[], landed=None, agreed=False,
                                                 facing=None))
    return view


def _retained(q, view, scenes, limit):
    """One of two identical units can blink out while its peer is being moved."""
    if q["action"] != "drag" or not q.get("name") or not q.get("dest"):
        return view
    pre, post = view["before"], view["after"]
    if not stable(post["times"]) or post["names"].get(q["dest"], {}).get("name") != q["name"]:
        return view
    old = {k for k, v in pre["names"].items() if v["name"] == q["name"] and k not in post["slots"]}
    if len(old) < 2:
        return view
    confirmed = {}
    for v in scenes:
        if (v["slot"] in old and post["times"][-1] < v["start"] and
                v["t"] < min(limit, q["t_s"]+1.25) and v["t"]-v["start"] >= .15):
            confirmed.setdefault(v["slot"], v)
    if len(old-confirmed.keys()) != 1 or any(v["name"] != q["name"] for v in confirmed.values()):
        return view
    return dict(view, retained=[{k: v[k] for k in ("slot", "start", "t", "name")}
                                for v in confirmed.values()])


def _sale_followup(q, view, scenes, limit):
    if q["action"] != "sell" or "exit" not in view:
        return view
    check = view["exit"]
    if q.get("origin") and (q["proof"].get("right") != [q["origin"]]
                            or len(q["proof"].get("left", [])) != 3):
        return view
    names = check["before"]["names"]
    sites = [s for s, v in names.items() if v["name"] == q.get("name") and stable(v["times"])]
    if len(sites) != 1:
        return view
    after = [v for v in scenes if v["slot"] == sites[0] and v["start"] > q["t_s"]
             and v["t"] < min(limit, q["t_s"]+1.3) and v["t"]-v["start"] >= .15]
    if after and len({v["name"] for v in after}) == 1 and after[0]["name"] != q["name"]:
        return dict(view, exit=dict(check, later=after[0]))
    return view


def _play(book, q, view, gear, seen, *, motion_check=None):
    a, t = q["action"], q["t_s"]
    if a == "promote":
        return promote(book, q, seen)
    if a in ("buy", "reward"):
        return book.acquire(q, view, t)
    if a in ("sell", "sale_window"):
        earned = q["proof"].get("quick", {}).get("reward")
        if q["proof"].get("quick", {}).get("field"):
            old = book.slots.get(q["origin"], {})
            if (not old.get("ref") or old.get("name") != q["name"]
                    or old.get("tier") != view["before"]["slots"][q["origin"]]):
                return dict(applied=False, basis="seller_conflict", name=None, flags=[])
        if earned:
            card = book.slots.get(q["origin"], {})
            if (card.get("received") != earned or book.gains.get(earned) != card.get("ref")
                    or not card.get("name") or card["name"] != seen.get(earned, {}).get("name")
                    or card["tier"] != view["before"]["slots"].get(q["origin"])):
                return dict(applied=False, basis="seller_conflict", name=None, flags=[])
        if view.get("rapid_receipt"):
            from . import prep_sale_link
            if match := prep_sale_link.identify(q, view, book, seen):
                book.slots.pop(match["origin"])
                book.seen[match["origin"]] = t
                return match
        result = book.sell(q, view, t)
        if not result["applied"]:
            match = prep_proceeds.verify(q, view, book, seen)
            if not match:
                from . import prep_sale_queue
                match = prep_sale_queue.identify(q, view, book.slots)
            if not match and view.get("sale_recheck"):
                from . import prep_sale_exam
                match = prep_sale_exam.assess(q, view, book.slots)
                if match and not match["applied"]:
                    return match
            if match:
                book.slots.pop(match["origin"])
                book.seen[match["origin"]] = t
                return match
        return result
    if q.get("verb") == "item_reorder":
        return book.reorder(q, gear, t)
    if a == "item_drag" and view.get("radio"):
        from . import prep_radio
        if verified := prep_radio.apply(q, view, book):
            return verified
    if a in ("item_drag", "equip") and view.get("copier"):
        from . import prep_copier
        if verified := prep_copier.apply(q, view, book):
            return verified
    if a in ("item_drag", "equip") and (change := prep_replace.assess(q, view, gear, book)):
        return prep_replace.apply(change, book)
    if a in ("item_drag", "equip") and (review := prep_armory.assess(q, view, gear, book)):
        if review.get("reorder"):
            change = review["reorder"]
            moved = dict(q, origin=change["origin"], dest=change["dest"])
            result = book.reorder(moved, review, t)
            result["verb"] = "item_reorder"
        else:
            proposed = dict(q, target_name=review["loadout"]["target"])
            before = dict(view["before"], layout=review["layout"], shelf=review["shelf"])
            result = book.equip(proposed, review, dict(view, before=before), t)
        result["flags"].extend(review["flags"])
        return result
    if a in ("move", "drag"):
        if view.get("letter") and not q.get("name") and view["letter"]["name"] in book.tiers:
            q = dict(q, name=view["letter"]["name"])
        path = resolve(q, view, book.slots)
        if view.get("late_outline"):
            path["flags"].append("rechecked_outline")
        path = prep_exchange.confirm(q, view, book.slots, path)
        if not path["applied"] and path["basis"] in ("unconfirmed_swap", "incomplete_transition"):
            from . import prep_hand_drop
            path = prep_hand_drop.recover(q, view, book.slots, path)
        if motion_check:
            path = motion_check(path)
        if view.get("letter") and path.get("name") == view["letter"]["name"]:
            path["flags"].append("name_from_glyph")
        if path["applied"]:
            if q.get("name") and q["proof"].get("name_frames", 0) >= 2:
                path["read_at"] = q["proof"].get("name_times", [])
            book.transfer(path, view, t)
        elif path.get("reorient"):
            # A repeated selection or the first known heading provides
            # an observation for the next drag, not another player move.
            book.slots[path["dest"]].update(facing=path["facing"], facing_basis="observed_release")
        return path
    if a == "equip":
        return book.equip(q, gear or {}, view, t)
    return dict(applied=False, basis="unverified_item", flags=[], name=q.get("name"))


def _check_slots(slots):
    refs = [v["ref"] for v in slots.values()]
    if len(set(refs)) != len(refs):
        raise ValueError("Instance appears at two locations")


def _opposite(s):
    x, y = s.split(",")
    return f"{9-int(x)},{y}"


def register(book, row, views, anchors=None):
    """Test the two boss-map projections *before* the first roster action."""
    if row["round"] < 14 or not any("," in s for s in book.slots):
        return None
    first = next(iter(_ordered(row)), None)
    view = views.get(first["id"], {}).get("before") if first else None
    early = None
    if first and first["action"] == "promote":
        from . import prep_camera
        early = (anchors or {}).get(first["id"], [])
        view = prep_camera.anchors(row, first, early)
    board = {k: c for k, c in book.slots.items() if "," in k and c.get("tier")}
    result = registration(board, view)
    if early and view:
        result["early"] = early
    if result["mode"] == "mirror":
        book.slots = {(_opposite(s) if "," in s else s): c for s, c in book.slots.items()}
        book.seen = {(_opposite(s) if "," in s else s): t for s, t in book.seen.items()}
        for s, card in book.slots.items():
            if "," in s:
                card.pop("facing", None)
                card.pop("facing_basis", None)
    elif result["mode"] == "unregistered":
        # Preserve custody of the hand. Unknown board coordinates can only
        # be restored by individual observations in the new camera.
        book.slots = {s: c for s, c in book.slots.items() if "," not in s}
    return result


def registration(board, view):
    times = view["times"] if view else []

    def score(flip):
        hits, wrong = 0, 0
        for k, card in board.items():
            s = _opposite(k) if flip else k
            if not view or s not in view["slots"]:
                continue
            pose = view["names"].get(s, {}).get("name")
            if view["slots"][s] == card["tier"] and pose in (None, card["name"]):
                hits += 1
            else:
                wrong += 1
        return hits, wrong

    same, reverse = score(False), score(True)
    def supported(a, b):
        return (stable(times) and a[0] >= max(4, .75*len(board)) and a[1] == 0
                and a[0] >= b[0]+2)
    mode = "unregistered"
    if supported(reverse, same):
        mode = "mirror"
    elif supported(same, reverse):
        mode = "same"
    return dict(mode=mode, times=times, direct=list(same), mirror=list(reverse))


def follow(book, row, views, gear, *, receipts=None, witnesses=None, rack=None, guard=None, settled=None,
           chevron=None, token_contacts=(), rolls=None, item_sources=None, elite=None, tentative=()):
    """No access to the current opening. Preserve every drag, including cancellations."""
    entries = _ordered(row)
    if len({q["id"] for q in entries}) != len(entries):
        raise ValueError("Duplicate preparation action")
    if any(not row["start"]-.05 <= checked_time(q["t_s"]) <= row["t"] for q in entries):
        raise ValueError("Invalid action time")
    if any(not row["start"]-.05 <= checked_time(window(q)[0]) <= q["t_s"] for q in entries):
        raise ValueError("Invalid preparation contact")
    expected = {q["id"] for q in actions(row)}
    if views.keys() != expected or any(not v for v in views.values()):
        raise ValueError("Missing or unrelated roster views")
    chains = prep_proceeds.chains(row["actions"]+row["automatic"], views)
    copies = {e["proof"]["cause"] for e in row["automatic"] if e["proof"].get("source") == "item_drag"}
    items = {v["id"]: v for v in gear.get("items", [])}
    if gear:
        targets = {q["id"]: q.get("name") for q in row["actions"] if q["action"] in ("equip", "item_drag")}
        if (len(items) != len(gear["items"]) or items.keys() != targets.keys()
                or any(v["name"] != targets[key] for key, v in items.items())):
            raise ValueError("Missing, mismatched or repeated equipment observation")
    scenes = sorted(row["sightings"], key=lambda v: (v["t"], v["slot"]))
    cursor, seen, delayed = 0, {}, {}
    prior_refs = {}
    last_hand = None
    previous = None
    scheduled = []
    recent_steps = []
    source_history = None
    if item_sources:
        from .prep_source_context import History
        source_history = History(item_sources)
    intervening_tokens = list(reversed(token_contacts))

    def observe_until(limit):
        nonlocal cursor
        while cursor < len(scenes) and scenes[cursor]["t"] < limit:
            v = scenes[cursor]
            if not row["start"]-.05 <= checked_time(v["start"]) <= checked_time(v["t"]) <= row["t"]:
                raise ValueError("Invalid roster sighting time")
            book.observe(v["slot"], v["name"], v["tier"], v["t"], v["start"])
            cursor += 1

    def settle_until(limit):
        while scheduled and scheduled[0][0] < limit:
            stamp, settle, parent, proof = scheduled.pop(0)
            observe_until(stamp+.0001)
            settle(book, parent, proof)
        observe_until(limit)

    def advance(limit):
        while intervening_tokens and intervening_tokens[-1]["end"] < limit:
            from .prep_token_moves import advance_hand
            contact = intervening_tokens.pop()
            settle_until(contact["start"])
            advance_hand(book, contact)
        settle_until(limit)

    for i, raw in enumerate(entries):
        key = raw["id"]
        q = effective_action(raw, items.get(key))
        start, t = window(q)
        limit = window(entries[i+1])[0] if i+1 < len(entries) else row["t"]
        view = _retained(q, _view_at(views.get(key), limit), scenes, limit)
        if q["action"] == "reward" and view and not view["after"]["times"] and i+1 < len(entries):
            later = entries[i+1]
            view = prep_continuity.reward_before_sale(q, view, later, views.get(later["id"])) or view
        view = prep_continuity.adjoining(q, view, previous)
        view = _sale_followup(q, view, scenes, prep_sale_grant.followup_limit(entries, i, limit))
        if key in chains:
            view = dict(view, sale_chain=chains[key])
        if view and (view.get("copier") or view.get("radio")) and key not in copies:
            view = {k: v for k, v in view.items() if k not in ("copier", "radio")}
        if view and view.get("panel_copy"):
            from . import prep_copier
            merge = next((v for v in row["automatic"] if v["proof"].get("cause") == key), None)
            view = prep_copier.panel_view(view, merge)
        if (last_hand and q["action"] in ("buy", "reward") and
                0 < start-last_hand["times"][-1] <= 4.):
            view = dict(view, receipt_prior=last_hand)
        elif q["action"] == "reward" and not last_hand:
            from . import prep_copier
            if post_merge := prep_copier.reward_hand(q, view, recent_steps):
                view = dict(view, receipt_prior=post_merge)
        advance(start)
        earlier = last_hand
        gap = None
        panel = view.get("title") if view else None
        status = None
        receipt = (receipts or {}).get(key)
        if identified(receipt) and q["action"] == "buy" and not q.get("name"):
            # Only the pre-click name is eligible. Do not invent contact frames
            # for a previously ambiguous change made visible by a later shop.
            q = dict(q, name=receipt["name"], kind_of_card=receipt["kind"])
            status = "name_from_shop"
        if panel:
            name = panel["name"]
            if prep_titles.complete(q, view, book.slots):
                q = dict(q, name=name)
                status = "title_expanded"
            elif q.get("name") or view.get("letter"):
                independent = {v for v in (q.get("name"), view.get("letter", {}).get("name")) if v}
                status = "panel_agrees" if independent == {name} else "panel_conflict"
            elif name in (book.items if prep_titles.category(raw) else book.tiers):
                q = dict(q, name=name)
                status = "name_from_panel"
        if view:
            gap = book.reconcile_hand(earlier, view["before"], view.get("press"))
            book.read_side(view["before"])
        last_hand = None
        before = book.freeze()
        if not q.get("automatic") and status != "panel_conflict":
            seen[key] = q
        if q["action"] == "promote" and "receipt_s" in q["proof"]:
            ident = q["proof"]["cause"]
            check = (receipts or {}).get(ident)
            if (not check or not check["reward_bridge"] or check["name"] != q["name"]
                    or check["proof"]["covers"][0] != q["proof"]["receipt_s"]):
                raise ValueError("Missing promotion receipt")
            if check["recovered"] and check["accepted"] and ident not in seen:
                # The original uncertain observation might end much later,
                # once the shop reopens. This receipt is not a second click.
                seen[ident] = dict(id=ident, name=q["name"], action="buy", kind_of_card="chess",
                                   t_s=q["proof"]["receipt_s"])
        if q["action"] == "promote" and q["proof"]["source"] == "buy":
            ident = q["proof"]["cause"]
            check = (receipts or {}).get(ident)
            if (ident not in seen and check and check.get("reward_bridge") and check["name"] == q["name"]
                    and check["proof"].get("dense_confirm") and check["immediate"]["times"][-1] <= t
                    and check["proof"]["reward"]["id"] == q["proof"]["grant"]):
                seen[ident] = dict(id=ident, name=q["name"], action="buy", kind_of_card="chess",
                                   t_s=check["proof"]["covers"][0])
                status = "confirmation_before_offer"
        if status == "panel_conflict":
            outcome = dict(applied=False, basis="panel_conflict", name=q.get("name"), flags=[])
        elif q["action"] == "buy" and key in book.consumed:
            outcome = dict(applied=False, basis="already_merged", name=q.get("name"), flags=[])
        elif view and view.get("cashout"):
            outcome = prep_cashout.apply(q, view["cashout"], book, prior_refs)
            if not outcome and (view["cashout"]["rapid"] or view["cashout"].get("part")
                                or view["cashout"].get("twin") or view["cashout"].get("next_shop")):
                outcome = dict(applied=False, basis="seller_conflict", name=q.get("name"), flags=[])
        else:
            outcome = _delayed(book, q, seen, delayed.pop(key)) if key in delayed else None
        lower = entries[i-1]["t_s"] if i else row["start"]-.05
        if not outcome and rack and q["action"] == "reward" and q.get("kind_of_card") == "item":
            from . import prep_forge
            outcome = prep_forge.apply(rack, q, view, book, lower, limit, row["round"])
        if not outcome:
            def check_motion(path):
                if path["basis"] == "missing_name" and view.get("paired_title"):
                    old = view["paired_title"]["hits"][0]["anchor"]["id"]
                    path = prep_pose_title.recover(q, view, before, seen.get(old), views.get(old),
                                                   prior_refs.get(old)) or path
                if guard:
                    path = guard.inspect(row, q, view, before, path, lower, limit)
                if settled and not path["applied"]:
                    path = settled.inspect(row, q, view, before, path, lower, limit)
                    if path["basis"] == "concurrent":
                        from . import prep_occlusion
                        path = prep_occlusion.inspect(settled, row, q, view, before, path, lower, limit)
                    if not path["applied"] and status != "panel_conflict":
                        from . import prep_shield_route
                        path = prep_shield_route.inspect(settled, row, raw, view, before, path, lower, limit)
                if chevron and not path["applied"] and status != "panel_conflict":
                    from . import prep_reorient
                    path = prep_reorient.recover(chevron, row, raw, view, before, path, limit)
                if settled and not path["applied"] and status != "panel_conflict":
                    from . import prep_stationary
                    path = prep_stationary.inspect(settled, row, raw, view, before, path, lower, limit)
                if chevron and not path["applied"] and status != "panel_conflict":
                    from . import prep_hand_landing
                    path = prep_hand_landing.recover(chevron, row, raw, view, before, path, limit, book.custom)
                if (settled and not path["applied"] and status != "panel_conflict"
                        and getattr(chevron, "cue", None) is not None):
                    from . import prep_bench
                    path = prep_bench.recover(settled, chevron.cue, row, raw, view, before, path, lower, limit)
                if (source_history and rack and status != "panel_conflict" and not path["applied"]
                        and i+1 < len(entries) and entries[i+1]["action"] == "item_drag"):
                    from . import prep_source_bench
                    following = views.get(entries[i+1]["id"])
                    path = prep_source_bench.recover(rack, source_history, row, entries, i, view,
                                                     following, before, path)
                if (not path["applied"] and status != "panel_conflict" and
                        (view.get("drag_title") or recent_steps and recent_steps[-1].get("detail_name"))):
                    from . import prep_drag_title
                    path = prep_drag_title.recover(chevron, row, raw, view, before, path, limit,
                                                   recent_steps[-1] if recent_steps else None)
                return path
            outcome = _play(book, q, view, items.get(key), seen, motion_check=check_motion)
        if (rack and outcome["basis"] in ("unverified_item", "item_effect")
                and view and (view.get("replacement") or {}).get("check")):
            from . import prep_replace_check
            merge = next((v for v in row["automatic"] if v["proof"].get("cause") == key), None)
            choice = prep_replace_check.assess(q, view, items.get(key), before, merge)
            if choice and book.items.get(choice["incoming"]) == view["item_rule"][0]:
                if choice["check"].get("merge"):
                    pending_copy = deepcopy(book)
                    prep_replace.apply(choice, pending_copy)
                    tentative = dict(seen)
                    if merge["proof"].get("panel_s") and view.get("panel_copy"):
                        tentative[key] = dict(q, action="equip", target_name=choice["target"])
                    if not promote(pending_copy, merge, tentative)["applied"]:
                        choice = None
                if choice:
                    outcome = prep_replace.apply(choice, book)
                    if choice["check"].get("merge") and view.get("panel_copy"):
                        outcome["flags"].append("copier_spent")
        if (rack and outcome["basis"] in ("unverified_item", "item_effect")
                and view and key in items and q.get("name") in ("拟态物质", "人事部记录")):
            from . import prep_use_receipt
            spent = prep_use_receipt.apply(rack, book, row, q, items[key], view, lower, limit, rolls)
            if spent:
                outcome, view = spent
        if (rack and outcome["basis"] in ("unverified_item", "item_effect")
                and view and key in items and getattr(rack, "bond_pool", None)):
            from . import prep_bond_use
            if q.get("name") in (prep_bond_use.PAGER, prep_bond_use.RADIO):
                outcome = prep_bond_use.apply(book, row, q, items[key], view, rack.bond_pool) or outcome
        if rack and outcome["basis"] in ("unverified_item", "item_effect", "target_conflict"):
            from . import prep_rack, prep_shelf_drop
            can_drop = (getattr(rack, "cue", None) is not None and prep_shelf_drop.eligible(q, items.get(key)))
            if outcome["basis"] == "unverified_item" and (can_drop or prep_rack.eligible(q, items.get(key), view)):
                samples = rack.read(row, q, lower, limit)
                if not samples["before"] and not samples["after"]:
                    from . import prep_folded_tray
                    samples = prep_folded_tray.read(rack, row, q, lower, limit)
                previous_step = recent_steps[-1] if recent_steps else None
                decision = prep_rack.classify(q, items[key], view, before, samples, recent=previous_step)
                weak_title = decision in ("missing_title", "brief_title")
                # Preserve release evidence even when an icon could also explain the move.
                if can_drop and decision in ("no_gain", "missing_title", "shelf_conflict", "effect"):
                    plan = prep_shelf_drop.plan(q, items[key], view, before, samples)
                    if plan:
                        samples = dict(samples, drop=prep_shelf_drop.capture(rack, q, plan, lower, limit))
                        decision = prep_rack.classify(q, items[key], view, before, samples, recent=previous_step)
                if can_drop and weak_title and (isinstance(decision, str) or not decision.get("name")):
                    from . import prep_item_icons
                    if icon := prep_item_icons.probe(rack, row, q, items[key], view, before, samples):
                        candidate = dict(samples, item_icon=icon)
                        matched = prep_rack.classify(q, items[key], view, before, candidate, recent=previous_step)
                        if isinstance(matched, dict) or isinstance(decision, str):
                            samples, decision = candidate, matched
                rule = view.get("item_rule") or (samples.get("item_icon") or {}).get("rule")
                if decision == "unchanged" and rule and rule[1] in (-1, 0) and getattr(rack, "get_cap", None):
                    from . import prep_shelf_still
                    run = prep_shelf_still.read(rack, row, q, samples, rule[0])
                    if run:
                        samples = dict(samples, icon_run=run)
                        decision = prep_rack.classify(q, items[key], view, before, samples, recent=previous_step)
                if (can_drop and decision in ("missing_title", "brief_title", "effect", "target")
                        and not samples.get("item_icon") and getattr(rack, "get_cap", None)):
                    from . import prep_item_detail
                    if retry := prep_item_detail.probe(rack, row, raw, items[key], view, before, samples,
                                                      lower, limit, previous_step):
                        view, samples, decision = retry
                if isinstance(decision, str):
                    outcome["item_issue"] = decision
                elif (book.items.get(decision["name"]) != decision["tier"]
                      and not (decision.get("drop") and decision["name"] is None)
                      or decision["kind"] == "consume" and not book.target_tier(decision)):
                    outcome["item_issue"] = "tier_conflict"
                else:
                    outcome = prep_rack.apply(book, q, view, decision)
                    outcome["rack"] = dict(samples=samples, result=decision)
            elif q["action"] in ("item_drag", "equip"):
                outcome["item_issue"] = prep_rack.blocked(q, items.get(key), view)
        if (source_history and rack and view and outcome["basis"] == "unverified_item"
                and status != "panel_conflict"):
            from . import prep_item_followup, prep_source_review
            args = rack, source_history, book, row, entries, i, items, view, before, rolls
            outcome = prep_source_review.recover(*args) or prep_item_followup.recover(*args) or outcome
        if q["action"] in ("move", "drag", "sale_window") and outcome["applied"] and outcome.get("ref"):
            prior_refs[key] = outcome["ref"]
            if chevron and q["action"] in ("move", "drag") and not outcome.get("reorient"):
                from . import prep_chevron
                prep_chevron.apply(chevron, row, q, view, outcome, book, limit)
        if "copier_spent" in outcome["flags"] or "radio_spent" in outcome["flags"]:
            seen[key] = dict(q, action="equip", target_name=outcome["target"])
        if status:
            outcome["flags"].append(status)
        for _, intervening in delayed.values():
            intervening.append(q)
        if outcome["basis"] == "late_receipt":
            delayed[q["proof"]["cause"]] = q, []
        if outcome["basis"] == "merge" and key in (witnesses or {}):
            proof = witnesses[key]
            if not t < proof["times"][0] < proof["times"][-1] < limit:
                raise ValueError("Out-of-order merge confirmation")
            scheduled.append((proof["times"][-1], prep_continuity.settle, q, proof))
        previous = (key, view["after"]) if view and q["action"] in ("move", "drag") else None
        if view:
            if (not gap and not outcome["applied"] and q["action"] == "drag" and
                    q["proof"].get("name_frames", 0) >= 1):
                gap = book.reconcile_hand(earlier, view["before"], view.get("press"),
                                          later=view["after"], name=q.get("name"))
            if gap:
                outcome["gap"] = gap
            if recent_steps and recent_steps[0]["basis"] == "overflow_move":
                from . import prep_overflow
                link = prep_overflow.recover(recent_steps, q["action"], outcome, view, before)
                if link and link["name"] not in book.pending:
                    prep_overflow.restore(book, recent_steps, link)
                    outcome["overflow_return"] = link
            if outcome.get("item_followup"):
                prep_item_followup.settle(book, view, outcome["item_followup"]["result"])
            else:
                book.read_side(view["after"])
            side = view["after"]
            if stable(side["times"]) and side["slots"]:
                last_hand = dict(times=side["times"], slots={k: v for k, v in side["slots"].items()
                                                             if k.startswith("h")})
        _check_slots(book.slots)
        if view and not outcome["applied"] and ("drag_title" in view or "item_header" in view):
            from . import prep_drag_title
            samples = view.get("drag_title") or (view.get("item_header") or {}).get("samples")
            if hint := prep_drag_title.hint(raw, outcome, samples):
                outcome["title_hint"] = hint
        if view and "drag_title" in view:
            view = {k: v for k, v in view.items() if k != "drag_title"}
        if view and "item_header" in view and "item_detail_check" not in outcome["flags"]:
            view = {k: v for k, v in view.items() if k != "item_header"}
        step = dict(id=key, t_s=t, action=q["action"], before=before, after=book.freeze(),
                    evidence=view, **outcome)
        if elite and step["basis"] == "merge" and step["applied"]:
            visual = elite.read(row, *prep_elite.interval(row, entries, i, token_contacts))
            step["elite_visual"] = visual
            # Never let a hypothetical extra transaction supply its own proof.
            if key not in tentative and key not in (witnesses or {}) and prep_elite.can_place(step, visual):
                scheduled.append((visual["times"][-1], prep_elite.settle, step, visual))
        if source_history and (origin := source_history.record(raw, step)):
            step["item_source"] = origin
        recent_steps = recent_steps[-1:]+[step]
        yield step
    advance(row["t"]+.001)
    if cursor != len(scenes):
        raise ValueError("Roster observations beyond the opening")
    _check_slots(book.slots)


def reconnect(book, shot, row, old, bridges):
    """Keep a hidden identity only across one physically verified boundary."""
    if not bridges or row["round"] >= 14 or shot["opening_warning"]:
        return []
    blocked = {c["cell"] for c in shot["cells"] if c["kind"] != "unknown" or c.get("flags")}
    candidates = {s: c for s, c in old.items() if "," in s and s not in blocked and s not in book.slots
                  and c.get("tier") and c.get("name") and not c.get("continuity")}
    results = bridges(candidates) if candidates else []
    for v in results:
        slot = v["slot"]
        card = candidates[slot]
        if (v["ref"] != card["ref"] or v["name"] != card["name"] or v["tier"] != card["tier"]
                or v["passed"] != prep_bridges.supported(v)
                or not stable(v["before"]) or not stable(v["after"]) or v["before"][-1] >= shot["t"]
                or not row["start"]-.05 <= v["after"][0] < v["after"][-1] < window(_ordered(row)[0])[0]):
            raise ValueError("Invalid cross-round continuity")
        if v["passed"]:
            linked = dict(card, continuity=True)
            linked.pop("facing", None)
            linked.pop("facing_basis", None)
            book.slots[slot] = linked
            book.seen[slot] = v["after"][-1]
    return results


def replay(group, tiers, items, *, bridges=None, receipts=None, rechecks=None, rack=None, guard=None, settled=None,
           miracle_names=(), custom=None, chevron=None, elite=None):
    """Each tuple contains one trace, opening, paired observation set and optional gear."""
    previous, book, prior_key = None, None, None
    prior_gear = None
    last_sources = None
    for row, shot, views, gear in group:
        g, n = pair(row)
        if not checked_time(row["start"]) < checked_time(row["t"]):
            raise ValueError("Invalid roster interval")
        if (pair(shot) != (g, n) or shot["source"] != row["source"] or row["key"] != _key(row)
                or shot["key"] != row["board_key"] or shot["t"] != row["t"]):
            raise ValueError("Mismatched opening for roster")
        if gear and (gear["trace_key"] != row["key"] or gear["source"] != row["source"] or pair(gear) != (g, n)):
            raise ValueError("Stale equipment for roster")
        from . import prep_reserve
        hidden, returning, hand_links = {}, None, []
        checks = (rechecks or {}).get(row["key"], {})
        if previous and previous[0]["game"] == g and previous[0]["round"]+1 == n:
            last, board, last_steps = previous
            if last["source"] != row["source"] or last["t"] >= row["start"]:
                raise ValueError("Mismatched adjacent preparation rounds")
            # Bridges and reserve reattachments also take their cards from this snapshot.
            book.expire_equipment()
            if board["opening_warning"]:
                if board["opening_warning"] == "late_view":
                    returning = (last, prior_key, book.freeze())
                book = None
            else:
                hidden = book.freeze()
                carry, hand_links = prep_reserve.boundary(last, last_steps, hidden, row,
                                                          checks.get("actions", []))
                book.start_round(board, carry)
        else:
            book = None
        if book is None:
            book = Inventory(n, tiers, items, custom=custom)
            prior_key = None
        original = row
        if checks.get("picks"):
            from . import prep_pick
            row = prep_pick.apply(row, checks["picks"])
        if checks.get("actions"):
            row = dict(row, actions=sorted(row["actions"]+checks["actions"], key=lambda v: v["t_s"]))
        edges = []
        gear_windows = checks.get("gear_windows")
        if rack and prior_gear and prior_key and gear_windows and _ordered(row):
            from . import prep_gear_boundary
            prior_row, last_slots, left = prior_gear
            projection = register(deepcopy(book), row, views, checks.get("anchors")) if n >= 14 else None
            edges = prep_gear_boundary.apply(rack, prior_row, row, previous[2], last_slots,
                                             book.slots, left, gear_windows[0], projection)
        initial = book.freeze()
        links = reconnect(book, board, row, hidden, bridges) if hidden else []
        if hand_links:
            prep_reserve.attach(book, hidden, hand_links)
            links.extend(hand_links)
        if returning and checks.get("returning"):
            from . import prep_return
            prior, key, old = returning
            links = prep_return.restore(book, prior, row, old, checks["returning"])
            if links:
                prior_key = key
        sales = (receipts or {}).get(row["key"], {})
        if checks.get("receipt_slots"):
            from . import prep_receipt_slots
            row = prep_receipt_slots.apply(row, sales, views, checks["receipt_slots"])
        extra = checks.get("automatic", [])
        source_data = checks.get("item_sources")
        if source_data:
            from .prep_source_context import contextualize
            source_data = contextualize(source_data, original, previous[0] if previous else None,
                                        dict(item_sources=last_sources) if prior_key else None)
        while True:
            # An unsupported hypothesis must not truncate another contact or
            # consume a card. Discard the trial including all of its effects.
            trial = deepcopy(book) if extra else book
            augmented = dict(row, automatic=row["automatic"]+extra)
            camera = register(trial, augmented, views, checks.get("anchors"))
            steps = list(follow(trial, augmented, views, gear, receipts=sales, witnesses=checks.get("witnesses"),
                                rack=rack, guard=guard, settled=settled, chevron=chevron,
                                token_contacts=checks.get("token_contacts", ()), rolls=checks.get("rolls"),
                                item_sources=source_data, elite=elite, tentative={q["id"] for q in extra}))
            if not extra:
                break
            moves = {v["id"]: v for v in steps}
            from . import prep_copier, prep_pager
            valid = [v for v in extra if prep_bonus.compatible(v, moves[v["id"]])]
            valid = [v for v in valid if not v["proof"].get("sale_draw")
                     or prep_sale_grant.corroborated(v, moves, trial.landings)]
            valid = [v for v in valid if not v["proof"].get("pager")
                     or prep_pager.compatible(v, moves, initial, trial.landings)]
            valid = [v for v in valid if not ("panel_s" in v["proof"] or "radio_s" in v["proof"])
                     or prep_copier.matched_landing(v, moves[v["id"]], trial.landings, row["sightings"])]
            valid = [v for v in valid if "radio_s" not in v["proof"] or (
                "radio_spent" in moves[v["proof"]["cause"]]["flags"])]
            valid = [v for v in valid if not v["proof"].get("panel_s")
                     or (moves[v["proof"]["cause"]].get("replacement") or {}).get("check", {}).get("merge")
                     == v["id"]]
            valid = [v for v in valid if not ("checkout_s" in v["proof"] or v["proof"].get("rule") == "observed")
                     or prep_bonus.pose_landing(v, moves[v["id"]], trial.landings)]
            located = {v["promotion"] for v in trial.landings}
            valid = [v for v in valid if not ("selection_s" in v["proof"] or "checkout_s" in v["proof"])
                     or v["id"] in located
                     and not moves[v["proof"]["cause"]]["applied"]]
            if valid == extra:
                book = trial
                break
            # A dependent cascade may not survive rejection of a
            # preceding purchase or copied-card hypothesis.
            from . import prep_cascade
            parents = [q for q in valid if "selection_s" not in q["proof"]]
            if len(valid) != len(parents):
                skipped = dict(row, automatic=row["automatic"]+parents)
                from .prep_promotions import catalogue_limits
                candidates = prep_cascade.proposals(skipped, views, catalogue_limits(valid), initial)
                valid = [v for v in valid if v in parents or v in candidates]
            extra = valid
        if elite:
            located = {v["promotion"]: v for v in book.landings}
            events = _ordered(augmented)
            for i, step in enumerate(steps):
                if "elite_visual" in step:
                    prep_elite.finish(elite, augmented, events, i, checks.get("token_contacts", ()),
                                      step, located.get(step["id"]))
        final = book.freeze()
        row_out = dict(schema=1, game=g, round=n, source=row["source"], trace_key=row["key"],
                       board_key=row["board_key"], previous_key=prior_key,
                       items_key=field_id(gear) if gear else None, initial=initial, camera=camera, bridges=links,
                       steps=steps, final=final, gaps=book.revisions[:], landings=book.landings[:],
                       pending=[v["card"] for v in book.pending.values()], opening=placement(shot, final))
        if edges:
            row_out["gear_edges"] = edges
        last_sources = source_data
        if source_data:
            row_out["item_sources"] = source_data
        prior_gear = (augmented, final, gear_windows[1]) if rack and gear_windows else None
        if sales:
            row_out["receipts"] = sales
        if checks.get("receipt_slots"):
            row_out["receipt_slots"] = checks["receipt_slots"]
        if checks.get("token_contacts"):
            from . import prep_token_moves
            row_out["token_contacts"] = checks["token_contacts"]
            row_out["token_decisions"] = list(prep_token_moves.resolve(augmented, row_out))
            if chevron and getattr(chevron, "cue", None) is not None:
                from . import prep_token_aim
                directions = prep_token_aim.collect(chevron, augmented, row_out)
                if directions:
                    row_out["token_aim"] = directions
        if checks.get("picks"):
            row_out["picks"] = checks["picks"]
        if checks.get("resumed"):
            row_out["resumed"] = checks["resumed"]
        if checks.get("rolls"):
            row_out["rolls"] = checks["rolls"]
            if miracle_names:
                row_out["miracle_names"] = miracle_names
        if checks.get("buttons"):
            row_out["buttons"] = checks["buttons"]
        if checks.get("toggles"):
            row_out["toggles"] = checks["toggles"]
        if checks.get("cashouts"):
            row_out["cashouts"] = checks["cashouts"]
        if checks.get("cycles"):
            row_out["cycles"] = checks["cycles"]
        if checks.get("actions"):
            row_out["extra_actions"] = checks["actions"]
        if extra:
            row_out["extra_automatic"] = extra
        if offers := prep_bonus.sales(augmented, steps, tiers):
            row_out["sale_rewards"] = offers
        prior_key = field_id(row_out)
        previous = original, shot, steps
        yield dict(row_out, key=prior_key)


def stats(rows):
    moves = [s for r in rows for s in r["steps"] if s["action"] in ("drag", "move") and
             not s["basis"].startswith("shelf")]
    actual = [s for s in moves if s["applied"] and s.get("verb") != "pair"]
    compared = [v for row in rows for v in row["opening"] or []]
    return dict(rounds=len(rows), observed=len(moves), linked=len(actual),
                recovered=sum(x["action"] == "drag" for x in actual),
                names=sum(bool(x.get("name")) for x in actual),
                unordered=sum(s["applied"] and s.get("verb") == "pair" for s in moves),
                facing=dict(Counter(s["facing"] for s in actual if s.get("facing"))),
                actions=dict(Counter(q["verb"] for q in actual)),
                opening=dict(Counter(v["status"] for v in compared)))


def scan(jobs, out, game, board, controls, settings, cues, chess, items, *, batch=False, gear=False, pointer=None,
         panels=False, shop=None, studio=None, ocr=True, recheck=False, dense=False, cards=None, backups=None,
         tokens=None, panel_font=None, item_icons=None, item_sources=False, source_badges=None, source_coins=None,
         shop_font=None, shop_art=None, elite_templates=None):
    if (shop_font or shop_art) and not (studio and shop):
        raise ValueError("Shop templates require --studio and --shop")
    if (source_badges or source_coins) and not item_sources:
        raise ValueError("Source templates require --item-sources")
    if item_sources and not (gear and items and chess and pointer and recheck):
        raise ValueError("Use --item-sources with --chess, --items, --pointer and --recheck")
    if item_icons and not (gear and items and pointer and recheck):
        raise ValueError("Use --item-icons with --items, --pointer and --recheck")
    if tokens and not (panel_font and pointer and recheck):
        raise ValueError("Use --tokens with --panel-font, --pointer and --recheck")
    if panel_font and not (tokens or panels):
        raise ValueError("Use --panel-font with --panels or --tokens")
    if cards and not (shop and studio):
        raise ValueError("--cards requires --shop and --studio")
    if recheck and not (shop and studio) or dense and not recheck:
        raise ValueError("Use --recheck with --shop and --studio, plus --dense for dense scans")
    if studio and not shop:
        raise ValueError("A receipt reader requires --shop")
    root = Path(out)
    folder = root if batch else root/"prep"/f"game-{game}"
    def selected(file):
        return index([v for v in records(folder/file) if v["game"] == game])
    traces = selected("prep_trace.jsonl")
    equipment = selected("prep_items.jsonl") if gear else {}
    if not traces or gear and equipment.keys() != traces.keys():
        raise ValueError("Missing preparation or equipment for selected game")
    if gear:
        from .prep_gym import journal
        expected = [v for v in records(folder/"prep_intents.jsonl") if v["game"] == game]
        if list(journal(traces.values(), equipment.values())) != expected:
            raise ValueError("Equipment does not match the selected intent journal")
    raw = records(root/"boards.jsonl")
    boards = index(raw)
    safe = index(snapshots(raw))
    tasks = index(list(bounded_jobs(jobs, jobs)))
    ui = BoardUI(Path(board)/"emblems.npz", Library(controls, settings))
    receipts = {}
    if shop:
        from .prep_counter import Reader
        counter = Reader(shop, studio, ui.bank, root/"receipt_cache", ocr=ocr, cards=cards,
                         shop_font=shop_font, shop_art=shop_art)
    bank = read_cues(cues)
    ranks = bank["ranks"]
    sight = prep_contacts.profile(ui, board, cues)
    person = prep_spots.profile(board)
    rechecks = {}
    if recheck:
        from .prep_recheck import Recheck
        from .prep_promotions import counts
        from . import prep_fringe
        limits = counts(chess)
        fringe = prep_fringe.profile(sight)
    cue = prep_release.profile()
    if panels:
        titles = prep_titles.PanelBook()
        badge_signature = prep_badges.profile()
    if panel_font:
        from .prep_labels import Titles
        labels = Titles(chess, panel_font, tokens)
    if gear:
        rules = item_rules(items)
        pockets = prep_pockets.profile(board, cues)
    item_labels = (Titles(items, panel_font) if gear and panel_font and panels and pointer and recheck
                   and len(rules) >= 2 else None)
    if pointer:
        from .prep_gear import templates
        from .prep_scan import digest
        gear_cues, signature = templates(pointer), digest(pointer)
        arrow = gear_cues["pointer"]
    if recheck:
        supplementary = Recheck(root, counter, board, cues, ui, bank, sight, person, dense=dense,
                                cursor=(arrow, signature) if pointer else None)
        supplementary.sale_rules = prep_sale_grant.catalogue(chess)
        if gear:
            from . import prep_radio
            supplementary.singletons = prep_radio.singletons(chess)
        if tokens:
            supplementary.titles = labels
    cap = model = current = None

    def get_cap():
        nonlocal cap
        if cap is None:
            cap = video(current)
        return cap

    def get_model():
        nonlocal model
        if model is None:
            model = LockMatcher(Path(board))
        return model

    elite = prep_elite.Reader(elite_templates, get_cap, get_model, ranks, ui) if elite_templates else None
    guard = rack = settled = chevron = None
    if recheck:
        from . import prep_guard, prep_settle_probe
        guard = prep_guard.Reader(root/"guard_cache", sight, get_cap, ranks, ui)
        settled = prep_settle_probe.Reader(root/"settled_cache", [sight, person], get_cap, get_model, ranks, ui)
        from .prep_chevron_probe import Reader as ChevronReader
        chevron = ChevronReader(root/"chevron_cache", [cue, signature if pointer else None], get_cap,
                                arrow if pointer else None)
    if recheck and gear and pointer:
        from . import prep_bond_use, prep_forge, prep_rack_probe
        rack = prep_rack_probe.Reader(root/"rack_cache", prep_rack_probe.profile(sight, signature),
                                      get_cap, ranks, ui, arrow)
        rack.merge_rules = prep_forge.catalogue(items) if items else {}
        rack.bond_pool = prep_bond_use.catalogue(chess)
        if item_sources:
            from .prep_source_context import Reader as SourceReader
            rack.sources = SourceReader(root/"source_badge_cache", sight, chess, items,
                                        source_badges, source_coins)
            rack.source_cues = gear_cues
            rack.item_labels = item_labels
            rack.unit_labels = labels if item_labels else None
            rack.item_rules = rules
        if item_icons:
            from .prep_item_icons import Bank
            rack.item_icons = Bank.load(item_icons, items)
    recent = []

    def bridges(candidates):
        return prep_bridges.search(root/"bridge_cache", cue, recent[0], recent[1], get_cap, candidates)

    def rounds():
        nonlocal current, cap
        for key in sorted(traces):
            row, raw = traces[key], boards[key]
            if (_key(row) != row["key"] or raw["key"] != row["board_key"] or raw["source"] != row["source"]
                    or raw["t"] != row["t"]):
                raise ValueError("Stale preparation for roster")
            src = source_for(raw, tasks[key])
            if shop:
                from .prep_windows import verify
                verify(counter.windows.get(key, {}), raw)
            if current != src:
                if cap is not None:
                    cap.release()
                current, cap = src, None
            frames = prep_contacts.cached(root/"contact_cache", sight, row, get_cap, ui, ranks)
            if recheck and row["round"] >= 14:
                from . import prep_grid
                frames = prep_grid.cached(root/"rear_cache", sight, row, frames, ranks, get_cap)
            votes = prep_spots.cached(root/"spot_cache", person, row, frames, get_cap, get_model)
            markers = prep_release.cached(root/"release_cache", cue, row, frames, get_cap)
            gaps = prep_gaps.cached(root/"gap_cache", [sight, person], row, frames, get_cap,
                                    get_model, ui, ranks)
            print(f"G{key[0]:02} R{key[1]:02}", len(frames), "contact frames,", len(votes), "pose checks",
                  flush=True)
            views = evidence(row, frames, votes, markers, gaps)
            for gap in gaps:
                if gap.get("press_glow"):
                    views[gap["id"]]["press_glow"] = gap["press_glow"]
            if chevron:
                chevron.contacts = frames
            if panels:
                patches = prep_badges.cached(root/"badge_cache", badge_signature, row, get_cap)
                for ident, observation in titles.match(row, patches).items():
                    views[ident]["title"] = observation
                prep_pose_title.collect(row, patches, views)
            if pointer:
                matches = prep_pointer.cached(root/"pointer_cache", signature, row, get_cap, arrow)
                for ident, press in prep_press.associate(row, frames, matches).items():
                    views[ident]["press"] = press
            for ident, label in prep_letters.cached(root/"letter_cache", row, get_cap).items():
                views[ident]["letter"] = label
            if panels and panel_font:
                from . import prep_drag_title
                prep_drag_title.collect(row, views, patches, labels)
                if item_labels:
                    from . import prep_item_detail
                    prep_item_detail.collect(row, views, patches, item_labels, rules)
            checks = prep_exits.cached(root/"exit_cache", [sight, person], row, get_cap, get_model, ui, bank)
            for ident, check in checks.items():
                views[ident]["exit"] = check
            if gear:
                if pointer:
                    cues_by_id = {}
                    targets = prep_targets.cached(root/"target_cache", signature, row, equipment[key], get_cap,
                                                  gear_cues, samples=cues_by_id if recheck else None)
                    from .prep_effects import INCOME
                    from .prep_equip_chain import tail
                    for q in row["actions"]:
                        header = (views.get(q["id"]) or {}).get("item_header") or {}
                        if ((q.get("name") or header.get("name")) in INCOME and q["id"] in cues_by_id
                                and q["id"] not in targets):
                            views[q["id"]]["brief_target"] = cues_by_id[q["id"]]
                        elif (q["id"] not in targets and tail(cues_by_id.get(q["id"]), q)):
                            views[q["id"]]["pocket_tail"] = cues_by_id[q["id"]]
                    for ident, target in targets.items():
                        views[ident]["hover"] = target
                prep_armory.collect(row, equipment[key], views, rules, get_cap, get_model, ranks,
                                   root/"pocket_cache", pockets)
                if pointer:
                    prep_trays.cached(root/"tray_cache", signature, row, views, frames, get_cap, arrow)
                    prep_panels.cached(root/"replacement_cache", [signature, sight], row, equipment[key], views,
                                       get_cap, ui, ranks, gear_cues)
                    if recheck:
                        from . import prep_replace_probe
                        prep_replace_probe.collect(root/"replace_check_cache", [signature, sight], row, views,
                                                   equipment[key], get_cap, ui, ranks, gear_cues)
            if shop:
                receipts[row["key"]] = counter.read(row, get_cap)
            if recheck:
                prep_fringe.cached(root/"fringe_cache", fringe, row, frames, views, ranks, get_cap)
                from . import prep_late_outline
                prep_late_outline.collect(row, views, get_cap)
                prep_exchange.collect(root/"exchange_cache", sight, row, frames, views, get_cap)
                prior = key[0], key[1]-1
                late = traces.get(prior) if safe.get(prior, {}).get("opening_warning") == "late_view" else None
                from .prep_inventory import snapshot
                initial = snapshot(safe[prior]) if (prior in safe and prior in traces
                          and safe[prior]["source"] == row["source"] and not safe[prior]["opening_warning"]) else {}
                rechecks[row["key"]] = supplementary.read(row, views, get_cap, get_model, receipts[row["key"]],
                                                           limits, late=late, gear=equipment.get(key), initial=initial)
            if item_sources:
                rechecks[row["key"]]["item_sources"] = rack.sources.read(row, get_cap, ui)
            recent[:] = [*recent[-1:], (row, frames)]
            yield row, safe[key], views, equipment.get(key, {})
    try:
        from .prep_roll import miracle_names
        from .prep_inventory import custom_tiers
        results = list(replay(rounds(), catalogue(chess), catalogue(items) if items else {},
                              bridges=bridges, receipts=receipts, rechecks=rechecks, rack=rack,
                              guard=guard, settled=settled, miracle_names=miracle_names(chess),
                              custom=custom_tiers(chess, backups), chevron=chevron, elite=elite))
    finally:
        if cap is not None:
            cap.release()
    jsonl(folder/(f"prep_ledger-{game}.jsonl" if batch else "prep_ledger.jsonl"), results)
    summary = stats(results)
    if elite:
        summary["elite_visual"] = dict(Counter(s["elite_visual"]["status"] for r in results
                                              for s in r["steps"] if "elite_visual" in s))
    return summary
