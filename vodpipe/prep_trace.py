"""Join preparation evidence without changing the underlying shop/board labels."""
from __future__ import annotations

from collections import Counter
from itertools import chain

from .board_context import checked_time, field, pair, receipts
from .io import field_id
from .prep_actions import INTENTS, moves, pager_picks, ready_changes, rewards, sales, shop_decisions
from .prep_promotions import promotions
from .prep_roster import last_hand


def item_results(extra, choices, automatic):
    """A matching consumable effect can corroborate use, not a target UID."""
    copies = {m["proof"]["cause"]: m for m in automatic if m["proof"]["source"] == "item_drag"}
    for choice in choices:
        if choice["action"] != "reward":
            continue
        items = [q for q in extra if q["action"] == "item_drag" and
                 0 <= choice["before_s"]-q["t_s"] < 2.35]
        if not items:
            continue
        item = items[-1]
        if item["proof"]["name_frames"] < 2:
            continue
        merge = copies.get(item["id"])
        if merge and choice.get("parent") == merge["id"]:
            target = merge["name"]
        elif (item.get("name") == "寻呼模块" and choice.get("parent") == item["id"]
              or item.get("name") == "一次性促销券" and choice["kind_of_card"] == "item"
              and choice["before_s"]-item["t_s"] <= 1.0):
            target = None
        else:
            continue
        item.update(action="equip", intent="g.equip", target_name=target,
                    flags=["copy_target_inferred" if target else "target_unseen"])
        item["proof"]["result"] = choice["id"]


def changes(actions, automatic, buys):
    """Apply only attributable changes. Distinguish copies from promotion costs."""
    observed = {q["id"] for q in buys}
    events = {q["id"]: q for q in actions}
    for v in actions:
        if v["flags"] or not v.get("name"):
            continue
        if v["action"] == "reward" and v["kind_of_card"] == "chess":
            yield dict(id=v["id"], t=v["after_s"], name=v["name"], delta=1, reason="reward")
        elif v["action"] == "sell":
            yield dict(id=v["id"], t=v["after_s"], name=v["name"], delta=-1, reason="sell")
    for v in automatic:
        if v["flags"]:
            continue
        cause = events[v["proof"]["cause"]]
        # A reward dialog can interrupt the shop for many seconds. Only add
        # the covered purchase when the full copy change corroborates it.
        t = max(v["after_s"], cause["after_s"])
        if cause["action"] == "buy" and cause["id"] not in observed:
            yield dict(id=cause["id"], t=t, name=v["name"], delta=1, reason="interrupted_buy")
        yield dict(id=v["id"], t=t, name=v["name"], delta=1-v["proof"]["required"], reason="promote")


def trace(shot, prior, shop, offers, evidence, kinds, limits, reprise):
    rows, sightings = evidence["rows"], evidence["sightings"]
    start = checked_time(evidence["start"])
    end = checked_time(shot["t"])
    if evidence["board_key"] != shot["key"] or pair(evidence) != pair(shot) or evidence["source"] != shot["source"]:
        raise ValueError("Stale or mismatched preparation cache")
    if any(not start-.05 <= checked_time(q["t"]) <= end for q in chain(rows, sightings, offers)):
        raise ValueError("Preparation observation outside this opening")
    if any(a["t"] >= b["t"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected distinct increasing preparation times")
    if any(pair(e) != pair(shot) or e["source"] != shot["source"] for e in shop):
        raise ValueError("Shop action source does not match opening")
    if any(not start-.05 <= e["before_s"] <= e["t_s"] <= e["after_s"] <= end for e in shop):
        raise ValueError("Shop action outside preparation")
    consecutive = bool(prior and prior["source"] == shot["source"] and
                       pair(prior) == (shot["game"], shot["round"]-1) and not prior["opening_warning"])
    prev = field(prior) if consecutive else []
    initial = list(shop_decisions(shop, evidence["levels"]))
    drags = list(moves(rows, shot["round"] >= 14))
    extra = list(chain(drags, ready_changes(rows), sales(rows, evidence["sale_checks"], sightings, drags, initial)))
    choices = list(rewards(rows, kinds))
    singles = list(pager_picks(drags, offers, choices, rows))
    choices = sorted(choices+singles, key=lambda q: q["before_s"])
    gains, auto = promotions(initial+extra, choices, prev, sightings, offers, limits, reprise)
    item_results(extra, choices, auto)
    actions = sorted(initial+extra+choices+gains, key=lambda a: (a["t_s"], a["id"]))
    if len({v["id"] for v in actions+auto}) != len(actions+auto):
        raise ValueError("Duplicate preparation event")
    buys = receipts(shop, prior["t"] if consecutive else -1, end)
    updates = sorted(changes(actions, auto, buys), key=lambda v: v["t"])
    reserve = last_hand(rows, sightings)
    # Appearance evidence must remain separate from executable intent labels.
    row = dict(schema=1, game=shot["game"], round=shot["round"], source=shot["source"],
               t=end, start=start, board_key=shot["key"], shop_key=evidence["shop_key"],
               actions=actions, automatic=auto, reserve=reserve, changes=updates,
               sightings=sightings, offer_frames=[r["t"] for r in rows if r.get("reward") or any(
                   q["before_s"] <= r["t"] <= q["t_s"] for q in singles)], reprise=reprise)
    return dict(row, key=field_id(row))


def summary(rows):
    actions = [e for r in rows for e in r["actions"]]
    intent = Counter(q["intent"] for q in actions if q.get("intent") and not q["flags"])
    return dict(rounds=len(rows), by_intent={t: intent[t] for t in sorted(set(INTENTS.values()))},
                review=sum(bool(e["flags"]) for e in actions), automatic=sum(len(v["automatic"]) for v in rows),
                roster_checks=sum(len(v["sightings"]) for v in rows))
