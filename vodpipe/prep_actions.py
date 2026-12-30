"""Turn visual facts into reviewable decisions, preserving non-actions and gaps."""
from __future__ import annotations

from collections import Counter
from itertools import groupby

from .io import field_id
from .prep_levels import resolve
from .prep_roster import gain_windows

# Local human journal intents. They are not policy action IDs. A video has no
# authoritative UID, original state mask, random seed or client request ID.
INTENTS = {
    "buy": "g.buy", "refresh": "g.refresh", "upgrade": "g.levelUp",
    "freeze": "g.freeze", "unfreeze": "g.freeze", "reward": "g.reward",
    "move": "g.move", "sell": "g.sell", "equip": "g.equip",
    "destroy": "g.destroy", "ready": "g.ready", "band": "g.band",
    "choice": "g.choice", "offer": "g.offer", "command": "g.command",
    "command_choice": "g.commandChoice",
}


def event(action, a, t, z, *, flags=(), **details):
    if not a <= t <= z:
        raise ValueError("Invalid preparation time range")
    e = dict(action=action, intent=INTENTS.get(action), before_s=a, t_s=t, after_s=z,
             flags=list(flags), status="review" if flags else "candidate", **details)
    e["id"] = field_id(e)[:20]
    return e


def shop_decisions(shop, probes):
    for e in shop:
        if e.get("from_level"):
            levels = resolve(e, probes.get(e["id"], []))
            if levels:
                for v in levels:
                    yield event("upgrade", v["before_s"], v["t_s"], v["after_s"],
                                source_id=e["id"], from_level=v["from_level"], to_level=v["to_level"],
                                proof=v, flags=[] if v["paid"] else ["cost_unverified"])
                continue
        row = {k: e[k] for k in ("id", "slot", "name", "kind_of_card", "payment", "from_level", "to_level",
                                  "t_s", "before_s", "after_s", "action", "flags", "proof", "before", "after")
               if k in e}
        if e.get("from_level"):
            row["flags"] = sorted(set(row["flags"]) | {"tier_recheck"})
        row["intent"] = None if e.get("from_level") else INTENTS.get(e["action"])
        row["status"] = "review" if row["flags"] or not row["intent"] else "candidate"
        row["source_id"] = row["id"]
        yield row


def _known_offer(q):
    v = q.get("reward")
    return tuple(v) if v and len(v) == 3 and all(v) and "#" not in v else None


def _reward_groups(rows):
    """Three zero-priced reward cards can be replaced without closing the panel."""
    good = [(i, _known_offer(q)) for i, q in enumerate(rows) if _known_offer(q)]
    for keys, group in groupby(good, key=lambda v: v[1]):
        seen = []
        for i, _ in group:
            if seen and rows[i]["t"]-rows[seen[-1]]["t"] > .55:
                # A menu or a preview may temporarily hide a pending choice.
                # Join only the same offers, never across a return to regular shopping.
                if any(r.get("shop") and not r.get("reward") and r.get("level")
                       for r in rows[seen[-1]+1:i]) or rows[i]["t"]-rows[seen[-1]]["t"] > 6:
                    if len(seen) >= 2:
                        yield keys, seen
                    seen = []
            seen.append(i)
        if len(seen) >= 2:
            yield keys, seen


def rewards(rows, kinds):
    groups = list(_reward_groups(rows))
    for j, (keys, indices) in enumerate(groups):
        a, b = indices[0], indices[-1]
        if rows[b]["t"]-rows[a]["t"] < .08:
            continue
        nxt = groups[j+1][1][0] if j+1 < len(groups) else len(rows)
        tail = []
        normal_count = 0
        for r in rows[b+1:nxt]:
            if r["t"]-rows[b]["t"] > 8 or r["mode"] == "waiting":
                break
            if r.get("reward"):
                normal_count = 0
            elif r.get("shop"):
                normal_count += 1
            tail.append(r)
            if normal_count == 2:
                break
        choices = []
        for r in tail:
            v = r.get("reward", [])
            if (v.count("#") == 1 and sum(x == y for x, y in zip(keys, v)) >= 1
                    and all(y in (None, "#", x) for x, y in zip(keys, v))):
                choices.append((r["t"], v.index("#")))
        # Do not count browsing an option then cancelling it as taking the reward.
        selected = {slot for _, slot in choices}
        slot = next(iter(selected)) if len(selected) == 1 else None
        t = choices[-1][0] if choices else rows[b]["t"]
        normal = [r["t"] for r in tail if r.get("shop") and not r.get("reward") and t < r["t"] <= t+1.8]
        if len(normal) >= 2:
            after = normal[1]
        elif (nxt < len(rows) and groups[j+1][0] != keys and rows[nxt]["t"]-t <= 1.65):
            after = rows[groups[j+1][1][1]]["t"]
        else:
            after = None
        turn = rows[a]["t"]
        flags = []
        if slot is None:
            flags.append("selection_unseen")
        if after is None:
            flags.append("offer_not_cleared")
        item_types = {kinds.get(n) for n in keys}
        kind = next(iter(item_types)) if len(item_types) == 1 else None
        # Surface even unselected offers as observations, not policy decisions.
        yield event("reward" if not flags else "reward_window", turn, t, after or t,
                    flags=flags, slot=slot, name=keys[slot] if slot is not None else None,
                    options=list(keys), kind_of_card=kind, proof=dict(frames=len(indices),
                    covers=[q[0] for q in choices], cleared=after, last=rows[b]["t"]))


def ready_changes(rows):
    """Only explicit button + waiting changes count. A timer alone proves nothing."""
    last = None
    for state, vals in groupby(rows, key=lambda q: q["mode"]):
        values = list(vals)
        if state not in ("open", "waiting") or len(values) < 2:
            continue
        a = values[0]["t"]
        if last and state != last[0] and a - last[1] <= .65:
            yield event("ready", last[1], a, values[1]["t"], ready=state == "waiting",
                        proof=dict(button_frames=len(values)))
        elif last and state == "waiting" and last[0] == "open" and a-last[1] <= 1.7:
            # The pointer can hide most of the ready label. Require it to
            # reappear after the gap, followed by sustained local waiting.
            gap = [q for q in rows if last[1] < q["t"] < a]
            repeat = [q["t"] for q in gap if q["mode"] == "open"]
            if (repeat and a-repeat[-1] <= .95 and len(values) >= 3
                    and not any(q["mode"] == "waiting" or q.get("drag") or q.get("reward") for q in gap)):
                yield event("ready", last[1], a, values[2]["t"], ready=True, flags=["button_gap"],
                            proof=dict(button_frames=len(values), reappeared=repeat[-1]))
        last = state, values[-1]["t"]


def _held_pager(drag, offers, nxt, rows, drags):
    """Track a zero-price singleton while the player makes room or moves units."""
    t, end = drag["t_s"], nxt["before_s"]
    if (nxt.get("kind_of_card") != "chess" or len(nxt.get("options", [])) != 3
            or not all(nxt["options"]) or any(v["action"] in ("item_drag", "equip")
                and v.get("name") == "寻呼模块" and t < v["t_s"] < end for v in drags)):
        return
    group = [q for q in offers if t < q["t"] < end]
    if (len(group) < 7 or group[0]["t"]-t > .55
            or len({(q.get("segment"), q.get("viewport")) for q in group}) != 1
            or any(q.get("perspective", "self") != "self" or len(q["cards"]) != 6 for q in group)):
        return
    # A partially rendered three-card panel can precede its first clear frame.
    if (end-group[-1]["t"] <= .16 and not any(c.get("name") for c in group[-1]["cards"])
            and [c["status"] for c in group[-1]["cards"]] == ["sold"]*3+["offer"]*3):
        group.pop()
    if any(c["status"] != "sold" for q in group for c in q["cards"][:-1]):
        return
    seen = [q for q in group if q["cards"][-1]["status"] == "offer"]
    clicked = group[len(seen):]
    if (len(seen) < 4 or len(clicked) < 2 or seen != group[:len(seen)]
            or any(q["cards"][-1]["status"] != "cover" for q in clicked)
            or end-clicked[-1]["t"] > .35 or clicked[0]["t"]-seen[-1]["t"] > .32
            or any(not 0 < y["t"]-x["t"] <= .21 for x, y in zip(clicked, clicked[1:]))):
        return
    named = [q for q in seen if q["cards"][-1].get("name")]
    names = {q["cards"][-1]["name"] for q in named}
    if (len(names) != 1 or len(named) < max(4, len(seen)*.70)
            or any(v["cards"][-1].get("kind") != "chess" for v in named)
            or named[0]["t"]-t > .55 or clicked[0]["t"]-named[-1]["t"] > 1.5
            or any(y["t"]-x["t"] > 2.25 for x, y in zip(named, named[1:]))):
        return
    # Income is allowed between appearances. No debit or unreadable
    # confirmation can bridge the free offer to a later shop transaction.
    money = [[v["t"], v["gold"]] for v in group if v.get("gold") is not None]
    finish = [v.get("gold") for v in seen[-2:]+clicked]
    if (len(set(finish)) != 1 or finish[0] is None or len(money) < .7*len(group)
            or any(y[1] < x[1] for x, y in zip(money, money[1:]))):
        return
    free = [r["t"] for r in rows if seen[0]["t"]-.055 <= r["t"] <= clicked[-1]["t"]+.055
            and r.get("last_free") and r.get("mode") == "open"]
    if (len(free) < 5 or free[0]-seen[0]["t"] > .2 or free[-1] < clicked[0]["t"]-.05
            or any(not 0 < y-x <= 1.05 for x, y in zip(free, free[1:]))):
        return
    name, = names
    return event("reward", seen[0]["t"], clicked[-1]["t"], end, flags=["single_card_offer", "held_offer"],
                 slot=0, name=name, options=[name], kind_of_card="chess",
                 proof=dict(frames=len(seen), covers=[v["t"] for v in clicked], cleared=end, last=seen[-1]["t"],
                            item=drag["id"], gold=finish[0], zero_frames=free, named=[v["t"] for v in named],
                            balances=money))


def pager_picks(drags, offers, choices, rows):
    """A pager can leave a single card before a promotion replaces the strip.

    A regular last shop slot is not enough. Require a named pager, a row of
    blanks, unchanged cash through the confirmation and an immediate handoff.
    The single price is read independently of the offer and confirmation.
    """
    for drag in drags:
        if (drag["action"] != "item_drag" or drag.get("name") != "寻呼模块"
                or drag["proof"]["name_frames"] < 2):
            continue
        t = drag["t_s"]
        nxt = next((e for e in choices if t < e["before_s"]), None)
        if not nxt:
            continue
        if nxt["before_s"]-t > 2.35:
            if pick := _held_pager(drag, offers, nxt, rows, drags):
                yield pick
            continue
        group = [q for q in offers if t < q["t"] < nxt["before_s"]]
        if (len(group) < 4 or any(len(q["cards"]) != 6 or q.get("perspective", "self") != "self"
                                  or any(c["status"] != "sold" for c in q["cards"][:-1])
                                  for q in group)):
            continue
        first = next((i for i, q in enumerate(group) if q["cards"][-1]["status"] == "cover"), None)
        if not first or first < 2 or len(group)-first < 2:
            continue
        show, clicked = group[:first], group[first:]
        names = {q["cards"][-1].get("name") for q in show if q["cards"][-1].get("kind") == "chess"}
        if (len(names) != 1 or not all(names)
                or any(q["cards"][-1]["status"] != "offer" for q in show)
                or sum(q["cards"][-1].get("name") in names for q in show) < 2
                or any(q["cards"][-1]["status"] != "cover" for q in clicked)
                or len({(q.get("segment"), q.get("viewport")) for q in group}) != 1
                or nxt["before_s"]-clicked[-1]["t"] > .45):
            continue
        funds = {q["gold"] for q in group if q.get("gold") is not None}
        if len(funds) != 1 or any(all(q.get("gold") is None for q in part) for part in (show, clicked)):
            continue
        name, = names
        free = [r["t"] for r in rows if show[0]["t"]-.055 <= r["t"] <= show[-1]["t"]+.055
                and r.get("last_free") and r.get("mode") == "open"]
        if len(free) < 2:
            continue
        yield event("reward", show[0]["t"], clicked[-1]["t"], nxt["before_s"],
                    flags=["single_card_offer"], slot=0, name=name, options=[name], kind_of_card="chess",
                    proof=dict(frames=len(show), covers=[v["t"] for v in clicked], cleared=nxt["before_s"],
                               last=show[-1]["t"], item=drag["id"], gold=next(iter(funds)),
                               zero_frames=free))


def direction_cell(xy, boss=False):
    """Map the cancel icon to the proposed destination, not the final facing."""
    if not xy:
        return None
    x, y = xy
    centers = ((12, 112, 511, 70), (11, 167, 507, 73), (10, 225, 501, 76), (9, 288, 493, 80))
    hits = []
    for row, cy, cx, pitch in centers:
        if boss:
            pitch -= 1.3
        col = round(5+(x-cx)/pitch)
        if 0 <= col < 10 and abs(y-cy) <= 12 and abs(x-(cx+(col-5)*pitch)) <= 14:
            hits.append(f"{col},{row}")
    return hits[0] if len(hits) == 1 else None


def _near(rows, t, after):
    samples = []
    # The next drag or camera change can happen in the gap before the first
    # readable plaque. Do not borrow even one sample from across that boundary.
    for r in rows if after else reversed(rows):
        dt = (r["t"]-t)*(1 if after else -1)
        if dt <= 0:
            continue
        if dt >= 1.1 or r.get("drag") or r.get("mode") != "open":
            break
        if samples and abs(r["t"]-samples[0]["t"]) > .46:
            break
        if "slots" in r:
            samples.append(r)
    counts = Counter((k, v[0]) for q in samples for k, v in q["slots"].items() if v[2] >= .72)
    slots = {k: rank for (k, rank), count in counts.items() if count*2 > len(samples)}
    return slots, sorted(r["t"] for r in samples)


def _transition(rows, start, end):
    before, pre = _near(rows, start, False)
    after, post = _near(rows, end, True)
    times = dict(before=pre, after=post)
    if not before or not after:
        return before, after, [], [], times
    left = [s for s in before if before[s] != after.get(s)]
    right = [s for s in after if after[s] != before.get(s)]
    return before, after, left, right, times


def _drags(rows):
    for kind, group in groupby(rows, key=lambda q: q.get("drag")):
        if not kind:
            continue
        g = []
        for q in group:
            if g and q["t"]-g[-1]["t"] > .21:
                yield kind, g
                g = []
            g.append(q)
        if g:
            yield kind, g


def moves(rows, boss=False):
    for kind, group in _drags(rows):
        if len(group) < 2:
            continue
        start, end = group[0]["t"], group[-1]["t"]
        names = Counter(v["name"] for v in group if v.get("name"))
        name = next(iter(names)) if len(names) == 1 else None
        votes = [direction_cell(q.get("direction"), boss) for q in group]
        cells = {v for v in votes if v}
        target = next(iter(cells)) if len(cells) == 1 else None
        before, after, left, right, times = _transition(rows, start, end)
        flags = []
        if not name or names[name] < 2:
            flags.append("brief_name" if name else "unknown_name")
        proof = dict(name_frames=names.get(name, 0), aim_frames=votes.count(target) if target else 0,
                     left=left, right=right, slot_times=times, drag_start=start,
                     name_times=[q["t"] for q in group if name and q.get("name") == name],
                     aim_times=[q["t"] for q, aim in zip(group, votes) if target and aim == target])
        if kind == "item":
            yield event("item_drag", start, end, end, flags=flags+["item_result_unseen"],
                        name=name, proof=proof)
            continue
        dest = target
        if not dest and len(left) == len(right) == 1 and right[0].startswith("h"):
            dest = right[0]
        origin = None
        if dest and dest in after:
            sources = [k for k in left if k != dest and before[k] == after[dest]]
            if len(sources) == 1:
                origin = sources[0]
        if not dest:
            flags.append("destination_unseen")
        elif not origin or dest not in right:
            flags.append("unchanged_or_obscured")
        if len(cells) > 1 or target and target not in right and right:
            flags.append("aim_conflict")
        if dest and dest.startswith("h"):
            verb = "reorder" if origin and origin.startswith("h") else "retreat"
        elif origin and origin.startswith("h"):
            verb = "deploy"
        elif origin and dest in before:
            verb = "swap"
        else:
            verb = "move"
        if not origin:
            verb = "aim" if target else "drag"
        if origin and (set(left) | set(right)) - {dest, origin}:
            flags.append("concurrent_change")
        a, z = min([start]+times["before"]), max([end]+times["after"])
        yield event("move" if origin and dest in right else "drag", a, end, z, flags=flags,
                    name=name, origin=origin, dest=dest, verb=verb, proof=proof)


def _popup_groups(hits):
    groups = []
    for q in sorted(hits, key=lambda v: v["t"]):
        if not groups or q["t"]-groups[-1][-1]["t"] > .23:
            groups.append([])
        groups[-1].append(q)
    return groups


def _sale_step(rows, first, last, lower, upper):
    """The board often settles *before* the balance. Stop at the next menu."""
    # Skip a brief closing animation, but keep any intervening drag as a boundary.
    isolated = []
    for q in rows:
        if not lower < q["t"] < upper:
            continue
        if q["t"] > last and (q.get("drag") or q.get("popup") or q["mode"] != "open"):
            break
        isolated.append(q)
    before, after, left, right, times = _transition(isolated, first, last+.12)
    return before, after, left, right, times


def _prior_seller(sightings, slot, first):
    return [q for q in sightings if q["slot"] == slot and 0 <= first-q["t"] <= 1.7]


def _named_drag(rows, drags, slot, first):
    """Suggest a name from a recent move, without upgrading an uncertain sale."""
    if not slot:
        return None
    recent = [v for v in drags if 0 < first-v["t_s"] <= 1.1]
    if not recent:
        return None
    m = recent[-1]
    if (m["action"] != "move" or m["dest"] != slot or not m["name"]
            or set(m["flags"]) - {"brief_name"}):
        return None
    path = [r for r in rows if m["t_s"] < r["t"] < first]
    plaques = [q["slots"].get(slot) for q in path if "slots" in q]
    if (len(plaques) < 2 or any(p is None or p[2] < .72 for p in plaques)
            or len({v[0] for v in plaques}) != 1
            or any(v.get("drag") or v.get("reward") or v.get("popup") or v["mode"] != "open" for v in path)):
        return None
    return m


def _purchased_seller(rows, shop, slot, first, old):
    """A fresh receipt can name one newly filled slot, never an existing copy."""
    if not slot or not slot.startswith("h"):
        return None
    recent = [q for q in shop if 0 < first-q["t_s"] <= 2.2]
    if len(recent) != 1:
        return None
    buy, = recent
    if (buy["action"] != "buy" or not buy.get("name") or buy["flags"]
            or buy.get("kind_of_card") != "chess" or buy["proof"].get("confirm_frames", 0) < 2
            or not 0 <= first-buy["after_s"] <= 1.15
            or buy.get("after", {}).get("gold") != old
            or (buy.get("before", {}).get("gold") or 0) <= old):
        return None
    path = [q for q in rows if buy["t_s"]-.8 <= q["t"] < first]
    if any(q.get("drag") or q.get("popup") or q.get("reward") or q["mode"] != "open" for q in path):
        return None
    pre = [q for q in path if q["t"] < buy["t_s"] and "slots" in q]
    post = [q for q in path if buy["after_s"]-.14 <= q["t"] and "slots" in q]
    if len(pre) < 2 or len(post) < 2 or first-post[-1]["t"] > .36:
        return None
    def state(q):
        return {k: v[0] for k, v in q["slots"].items() if v[2] >= .72}
    prior, current = state(pre[0]), state(post[0])
    if (not prior or slot in prior or set(current) != set(prior) | {slot}
            or any(current[k] != v for k, v in prior.items())
            or any(slot in q["slots"] or state(q) != prior for q in pre)
            or any(state(q) != current for q in post)):
        return None
    return buy


def _unseen_sale(rows, sightings, a, z, old, new, *, shared=False, drags=()):
    """Inventory loss + income without a visible menu is a question, not g.sell."""
    if z-a > 1.1 or any(v["mode"] != "open" or v.get("drag") or v.get("reward")
                        or v.get("popup") for v in rows if a <= v["t"] <= z):
        return
    before, after, left, right, times = _transition(rows, a+.001, a+.08)
    if len(left) != 1 or not left[0].startswith("h") or right and right != left:
        return
    slot = left[0]
    if len(times["before"]) < 2 or len(times["after"]) < 2 or len(after) < 2:
        return
    # Other visible slots must anchor this read. A briefly lost camera is not a sale.
    if any(slot in r["slots"] and r["slots"][slot][0] == before[slot] for r in rows
           if r["t"] in times["after"]):
        return
    evidence = _prior_seller(sightings, slot, a+.001)
    names = {v["name"] for v in evidence}
    flags = ["popup_unseen"]
    if names:
        if len(names) != 1 or a-evidence[-1]["t"] > .62:
            return
        name, = names
        origin = dict(from_pose=True, seller_seen=evidence[-1]["t"])
    else:
        move = _named_drag(rows, drags, slot, a+.001)
        if not move or move["flags"] or right or shared:
            return
        name = move["name"]
        flags.append("seller_from_move")
        origin = dict(from_pose=False, seller_seen=move["proof"]["name_times"][-1], move_id=move["id"])
    if right:
        flags.append("slot_replaced")
    if shared:
        flags.append("shared_income")
    t = times["after"][0]
    yield event("sale_window", times["before"][0], t, max(z, times["after"][-1]),
                flags=flags, name=name, origin=slot,
                proof=dict(old_gold=old, gold=new, gain_at=z, income=None, **origin,
                           panels=[], slot_times=times, left=left, right=right))


def sales(rows, checks, sightings, drags=(), shop=()):
    """Require independent income. Delayed payment must not absorb the next move."""
    previous_gain = -1
    for a, z, old, new in gain_windows(rows):
        lower = max(a-.85, previous_gain)
        previous_gain = z
        samples = [v for v in checks if v["left"] == a and v["right"] == z and lower < v["t"] <= z]
        samples.extend(r for r in rows if r.get("popup") and lower < r["t"] <= z)
        groups = _popup_groups(samples)
        if not groups:
            yield from _unseen_sale(rows, sightings, a, z, old, new, drags=drags)
            continue
        for i, support in enumerate(groups):
            at = sorted({v["t"] for v in support})
            first, last = at[0], at[-1]
            l = groups[i-1][-1]["t"]+.12 if i else first-1.1
            u = groups[i+1][0]["t"] if i+1 < len(groups) else last+.86
            before, after, left, right, times = _sale_step(rows, first, last, l, u)
            names = {v[k] for v in support for k in ("name", "pose") if v.get(k)}
            ranks = {v["tier"] for v in support if v.get("tier")}
            options = [s for s in left if not ranks or s.startswith("h") and before[s] in ranks]
            slot = options[0] if len(options) == 1 else None
            evidence = _prior_seller(sightings, slot, first)
            names.update(v["name"] for v in evidence)
            previous = _named_drag(rows, drags, slot, first) if not names else None
            purchase = None
            if not names and not previous and len(groups) == len(left) == 1 and not right:
                purchase = _purchased_seller(rows, shop, slot, first, old)
            name = next(iter(names)) if len(names) == 1 else None
            flags = []
            if previous:
                flags.append("seller_from_move")
                name = previous["name"]
            elif purchase:
                flags.append("seller_from_buy")
                name = purchase["name"]
            elif not name:
                flags.append("conflicting_name" if names else "unknown_name")
            if not slot:
                flags.append("slot_change_unverified")
            if right:
                flags.append("slot_replaced" if right == [slot] else "concurrent_change")
            if len(at) < 2 and not evidence:
                flags.append("brief_popup")
            shared = len(groups) > 1 or len(left) > 1
            intermediate = [r for r in rows if last < r["t"] < z
                            and r.get("gold") is not None and old < r["gold"] < new]
            if shared or intermediate:
                # Never credit the total increase to each of several names.
                flags.append("shared_income")
            if any(q.get("reward") or q.get("drag") or q["mode"] != "open"
                   for q in rows if min(a, first) <= q["t"] <= z) and "concurrent_change" not in flags:
                flags.append("concurrent_change")
            proof = dict(old_gold=old, gold=new, income=None if shared or intermediate else new-old,
                         panels=at, grouped=len(groups), left=left, right=right,
                         slot_times=times, gain_at=z,
                         from_pose=bool(evidence) or any(v.get("pose") for v in support))
            if previous:
                proof.update(move_id=previous["id"], seller_seen=previous["proof"]["name_times"][-1])
            elif purchase:
                proof.update(buy_id=purchase["id"], seller_seen=purchase["t_s"])
            elif evidence:
                proof["seller_seen"] = evidence[-1]["t"]
            yield event("sell", min([a, first]+times["before"]), last, max([z]+times["after"]),
                        flags=flags, name=name, origin=slot, proof=proof)
            if len(groups) == 1 and intermediate and times["after"]:
                # A second operator may disappear before a second visible balance.
                # Require an intermediate balance and an independent slot transition.
                rest = [r for r in rows if r["t"] > last+.12]
                for cut in times["after"]:
                    if intermediate[-1]["t"] <= cut < z:
                        hint = next(_unseen_sale(rest, sightings, cut, z, old, new, shared=True), None)
                        if hint and hint["origin"] != slot:
                            yield hint
                            break
