"""Indirect sale candidates require a held cursor, a named card, a local +1 and an isolated loss."""
from __future__ import annotations

from collections import Counter
from statistics import median

from .prep_actions import event
from .prep_contacts import window
from .prep_press import dwell
from . import prep_cash_before, prep_cash_pair, prep_cash_reward, prep_cash_twins


def plans(row, changes):
    for q in row["actions"]:
        if prep_cash_twins.requested(row, q):
            yield q, q["t_s"]-.12, q["t_s"]+.72
            continue
        if offer := prep_cash_reward.offer(row, q):
            yield q, max(q["t_s"]+.25, offer["before_s"]-.4), offer["before_s"]
            continue
        if span := prep_cash_before.plan(row, q):
            yield q, *span
            continue
        if prep_cash_pair.eligible(q):
            yield q, q["t_s"]-.45, q["t_s"]+.39
            continue
        if (q["action"] == "sale_window" and q.get("name") and (q.get("origin") or "").startswith("h")
                and not q["proof"].get("panels") and q["proof"].get("left") == [q["origin"]]):
            yield q, q["t_s"]-.36, q["t_s"]+.12
        elif (q["action"] == "refresh" and q.get("payment") == "unknown" and q["after"].get("gold") == 0
              and (change := changes.get(q["id"])) and not change["buy"] and len(change["changed"]) >= 2
              and change["status"] in ("active", "uncertain") and not any(
                  e["action"] in ("sale_window", "sell", "buy", "uncertain")
                  and -.13 <= q["before_s"]-e["t_s"] <= .9 for e in row["actions"])):
            yield q, q["before_s"]-.36, q["before_s"]+.03


def _covered_balance(data, before, i):
    """Bridge a short gold flash only after one stable, visible hand loss."""
    last = before[-1]["t"]
    if data[i]["t"]-last > .15 or before[-1]["t"]-before[-3]["t"] > .12:
        return False
    gap = [f for f in data[:i] if last < f["t"]]
    if (len(gap) < 2 or any(f.get("gold") is not None for f in gap)
            or not all(f.get("visible") for f in before[-3:]+gap+data[i:i+2])):
        return False
    def layout(f):
        return {s: c[0] for s, c in f["hand"].items() if c[2] >= .73}
    a, b = layout(before[-1]), layout(data[i])
    return (bool(b) and len(a)-len(b) == 1 and b.items() <= a.items()
            and all(layout(f) == a for f in before[-3:])
            and all(layout(f) == b for f in gap+data[i:i+2]))


def rises(data, lo, hi, rapid):
    """Distinguish a new increase from the end of a previous flash."""
    for i, now in enumerate(data):
        t, value = now["t"], now["gold"]
        if not lo <= t <= hi or not value or rapid and value != 1:
            continue
        before = [v for v in data[:i] if t-.225 <= v["t"] and v["gold"] is not None]
        if (len(before) < 3 or before[-1]["t"]-before[0]["t"] < .065 or
                t-before[-1]["t"] > .075 and (rapid or not _covered_balance(data, before, i)) or
                any(v["gold"] != value-1 for v in before[-3:])):
            continue
        later = [v for v in data[i:] if v["t"] <= t+(.50 if rapid else .35)]
        if rapid:
            # Immediately rolling away the proceeds may leave only two
            # legible income frames and a third after the flash.
            tail = [v for v in later if v["gold"] is not None]
            if len(tail) < 4 or tail[1]["gold"] != value or not .023 <= tail[1]["t"]-t <= .09:
                continue
            low = next((v["t"] for v in tail if v["gold"] == 0), None)
            if low is None or any(v["gold"] not in (None, 1 if v["t"] < low else 0) for v in later):
                continue
            hits = [v for v in tail if v["t"] < low]
            if len(hits) < 3 or hits[-1]["t"]-t < .09 or low < t+.12:
                continue
        else:
            low = None
            # Some digits briefly merge with the gold outline. Confirm the
            # new value on both sides of the flash, after it has faded.
            hits = [v for v in later if t+.115 <= v["t"] and v["gold"] == value]
            if (len(hits) < 3 or hits[-1]["t"]-hits[0]["t"] < .06
                    or any(v["gold"] not in (None, value) for v in later if v["t"] >= t+.115)):
                continue
        yield dict(t=t, before=value-1, after=value, old=[v["t"] for v in before[-3:]],
                   new=[v["t"] for v in hits], spent=low)


def _stable_hand(frames):
    """Require at least three separated identical maps, not a single missing badge."""
    def hand(v):
        return tuple(sorted((s, c[0]) for s, c in v["hand"].items() if c[2] >= .73))
    patterns = Counter(hand(v) for v in frames if v.get("hand"))
    if not patterns:
        return
    best, count = patterns.most_common(1)[0]
    stamps = [v for v in frames if hand(v) == best]
    if not best or count < 3 or count <= sum(patterns.values())*.56 or stamps[-1]["t"]-stamps[0]["t"] < .06:
        return
    return dict(times=[v["t"] for v in stamps], slots=dict(best), names={}, shelf=None, layout=None)


def transition(data, delta, q):
    t = delta["t"]
    # A badge may linger during the very first frame of a popup. Keep
    # pre-action evidence strictly before the first visible sale dialog.
    first = min((v["t"] for v in data if t-.31 <= v["t"] < t and v.get("box")), default=t)
    left = _stable_hand([v for v in data if t-.46 <= v["t"] <= t-.09 and v["t"] < first])
    right = _stable_hand([v for v in data if t+.025 <= v["t"] <= t+.26])
    if (not left or not right or t-left["times"][-1] > .36 or
            first-left["times"][-1] > .29 or right["times"][0]-t > .145):
        return
    before, after = left["slots"], right["slots"]
    lost = [s for s in before if before[s] != after.get(s)]
    if len(lost) != 1 or after.keys()-before.keys():
        return
    slot, = lost
    if (q.get("origin") not in (None, slot) or slot in after and q["proof"].get("right") != [slot]
            or slot not in after and q["proof"].get("right")):
        return
    wall = {}
    for s in before:
        xs = [f["hand"][s][1] for f in data if f["t"] in left["times"]]
        if max(xs)-min(xs) > 5:
            return
        wall[s] = (round(median(xs))+23, 487)
    points = [v["pointer"] for v in data if v.get("pointer")]
    touch = dwell(points, wall, t)
    if not touch or touch["slot"] != slot:
        return
    panels = [v["t"] for v in data if t-.31 <= v["t"] < t and v.get("box")
              and abs(v["box"][0]-wall[slot][0]) <= 110 and abs(v["box"][1]-343) <= 4]
    if q["action"] == "refresh" and panels and not .025 <= t-panels[-1] <= .3:
        return
    return dict(slot=slot, touch=touch, before=left, after=right, panels=panels)


def _moved_before_roll(row, q, data, gain, state, change):
    """A direct sale after a reorder may have no dialog or clean idle pose."""
    stamp, slot = gain["t"], state["slot"]
    charge = (change or {}).get("debit")
    if (not charge or change.get("payment") != "paid" or change["status"] != "active"
            or (charge["before"], charge["after"]) != (1, 0)
            or abs(charge["times"][2]-gain["spent"]) > .065
            or any(v.get("box") for v in data if stamp-.35 <= v["t"] <= stamp)
            or len(gain["new"]) < 5 or slot in state["after"]["slots"]):
        return
    hits = state["touch"]["times"]
    if len(hits) < 4 or hits[-1]-hits[0] < .105 or stamp-hits[-1] > .09:
        return
    preceding = [v for v in row["actions"]+row["automatic"] if stamp-.95 <= v["t_s"] < stamp]
    if not preceding:
        return
    move = max(preceding, key=lambda v: v["t_s"])
    origin = move.get("origin")
    if (move["action"] != "move" or not move.get("name") or move.get("dest") != slot
            or not (origin or "").startswith("h") or origin == slot or move["t_s"] >= hits[0]
            or move["proof"].get("left") != [origin] or move["proof"].get("right") != [slot]
            or origin in state["before"]["slots"] or move["t_s"] >= state["before"]["times"][0]
            or any(v["id"] not in (q["id"], move["id"]) and move["t_s"] <= v["t_s"] < q["t_s"]
                   for v in row["actions"]+row["automatic"])):
        return
    return move


def verify(row, q, data, gain, state, change=None):
    if q["action"] == "uncertain" or q["action"] == "buy" and not prep_cash_reward.offer(row, q):
        return prep_cash_before.identify(row, q, data, gain, state)
    if q["action"] == "buy":
        return prep_cash_reward.identify(row, q, data, gain, state)
    slot, t = state["slot"], gain["t"]
    times = state["before"]["times"]
    panels = state["panels"]
    rapid = q["action"] == "refresh"
    direct = None
    if rapid:
        # Require the independent sampled roll to have a single known
        # balance step that the previous pass could not account for.
        if not (gain["spent"] and q["before_s"]-.06 <= gain["spent"] < q["t_s"]):
            return
        if not panels:
            direct = _moved_before_roll(row, q, data, gain, state, change)
            if not direct:
                return
    elif q["proof"]["gold"] != gain["after"]:
        return
    votes = [v["pose"] for v in data if v.get("pose") and v["t"] in times]
    good = [v for v in votes if v["passed"] and v["score"] >= .69 and v["gap"] >= .10]
    names = {v["top"] for v in votes if v["passed"]}
    if len(names) > 1 or q.get("name") and names and q["name"] not in names:
        return
    move_id = None
    if direct:
        if names and direct["name"] not in names:
            return
        name, move_id = direct["name"], direct["id"]
    elif len(good) >= 2 and good[-1]["t"]-good[0]["t"] >= .05:
        name = good[0]["top"]
    elif not rapid and "seller_from_move" in q["flags"] and q["proof"].get("move_id"):
        move_id = q["proof"]["move_id"]
        prior = next((v for v in row["actions"] if v["id"] == move_id), None)
        if (not prior or prior["action"] != "move" or prior.get("dest") != slot or not prior.get("name")
                or prior["name"] != q["name"] or not 0 < t-prior["t_s"] <= 1.25
                or any(prior["t_s"] < v["t_s"] < t and v["id"] != q["id"] for v in row["actions"])):
            return
        name = prior["name"]
    else:
        return
    lo, hi = times[0], max(state["after"]["times"][-1], gain["new"][-1])
    if any(v["id"] != q["id"] and lo <= window(v)[0] <= hi and
           not (v["action"] == "refresh" and v["t_s"] < t-.33)
           for v in row["actions"]+row["automatic"]):
        return
    if any(not v["visible"] for v in data if lo <= v["t"] <= hi):
        return
    return dict(state, name=name, source=q["id"], rapid=rapid, gain=gain, move=move_id,
                votes=[v["t"] for v in good], effective_s=max(hi, t if rapid else q["t_s"]))


def candidate(row, q, data, low, high, change=None):
    times = [v["t"] for v in data]
    if (times != sorted(set(times)) or any(not max(row["start"]-.05, low-.55) <= t <= min(row["t"], high+.4)
            for t in times) or any(v["gold"] is not None and (type(v["gold"]) is not int or v["gold"] < 0)
            or type(v["visible"]) is not bool
            or any(k not in {f"h{i}" for i in range(10)} or type(x[0]) is not int or not 1 <= x[0] <= 6
                   for k, x in v["hand"].items())
            or v.get("pose") and v["pose"]["t"] != v["t"] or v.get("pointer") and v["pointer"]["t"] != v["t"]
            for v in data)):
        raise ValueError("Unrelated sale evidence")
    if prep_cash_twins.requested(row, q):
        return prep_cash_twins.identify(row, q, data, low, high)
    if prep_cash_pair.eligible(q):
        return prep_cash_pair.identify(row, q, data, low, high)
    rapid = q["action"] == "refresh"
    results = []
    for gain in rises(data, low, high, rapid):
        state = transition(data, gain, q)
        if state and (proof := verify(row, q, data, gain, state, change)):
            results.append(proof)
    if len(results) == 1:
        return results[0]


def recovered(proof):
    marks = proof["panels"]
    detail = dict(panels=marks, gain_at=proof["gain"]["t"], income=1, old_gold=0, gold=1, grouped=1,
                  left=[proof["slot"]], right=[], rapid_roll=proof["source"])
    if not marks:
        detail["move_id"] = proof["move"]
    return event("sell", proof["before"]["times"][0], marks[-1] if marks else proof["gain"]["t"],
                 proof["effective_s"], name=proof["name"], origin=proof["slot"],
                 flags=["sale_before_roll"] if marks else ["sale_before_roll", "no_dialog"], proof=detail)


def resolve(row, changes, readings):
    probes = {q["id"]: (q, a, b) for q, a, b in plans(row, changes)}
    if not readings.keys() <= probes.keys():
        raise ValueError("Orphaned pointer sale")
    results, extra = {}, []
    for key, data in readings.items():
        source, a, b = probes[key]
        proof = candidate(row, source, data, a, b, changes.get(key))
        if not proof:
            raise ValueError("Unverified cursor or sale income")
        if "following" in proof:
            second, ident = proof.pop("following"), proof.pop("paired")
            if not ident:
                later = prep_cash_pair.preceding(second)
                ident = later["id"]
                extra.append((later, dict(before=second["before"], after=second["after"])))
            if ident in results or ident in readings:
                raise ValueError("Duplicated second hand sale")
            proof["peer"] = dict(id=ident, slot=second["slot"])
            second["peer"] = dict(id=source["id"], slot=proof["slot"])
            results[ident] = second
        if "preceding" in proof:
            first = proof.pop("preceding")
            prior = prep_cash_pair.preceding(first)
            first["peer"] = dict(id=source["id"], move=proof["move"], slot=proof["slot"], name=proof["name"])
            proof["peer"] = dict(id=prior["id"], move=first["move"], slot=first["slot"], name=first["name"])
            extra.append((prior, dict(before=first["before"], after=first["after"])))
            results[prior["id"]] = first
        if proof["rapid"]:
            source = recovered(proof)
            extra.append((source, dict(before=proof["before"], after=proof["after"])))
        elif proof.get("offer"):
            source = prep_cash_reward.recovered(proof)
            extra.append((source, dict(before=proof["before"], after=proof["after"])))
        elif proof.get("next_shop"):
            source = prep_cash_before.recovered(proof)
            extra.append((source, dict(before=proof["before"], after=proof["after"])))
        results[source["id"]] = proof
    if len({v["gain"]["t"] for v in results.values()}) != len(readings)+sum(
            v.get("part") == 1 or v.get("twin") == 1 for v in results.values()):
        raise ValueError("Duplicated sale proceeds")
    return results, extra


def link_roll(state, key, proof):
    delta = proof["gain"]
    if not proof["rapid"] or delta["before"] != 0 or delta["after"] != 1:
        raise ValueError("Unrelated roll proceeds")
    if state.get("debit"):
        charge = state["debit"]
        if state.get("payment") != "paid" or charge["before"] != 1 or not (
                abs(charge["times"][2]-delta["spent"]) <= .065):
            raise ValueError("Sale and refresh payments disagree")
    else:
        charge = dict(before=1, after=0, times=delta["new"][-2:]+[delta["spent"]])
    return dict(state, status="active", debit=charge, payment="paid", sale=key)


def apply(q, proof, book, previous):
    if proof.get("twin"):
        return prep_cash_twins.apply(q, proof, book, previous)
    slot = proof["slot"]
    card = book.slots.get(slot)
    if proof.get("purchased") and (not card or card.get("received") != proof["purchased"]
            or book.gains.get(proof["purchased"]) != card.get("ref")):
        return None
    if proof.get("offer") and (not card or card.get("received") != proof["source"]
            or book.gains.get(proof["source"]) != card.get("ref")
            or q["proof"].get("sale_buy") != proof["source"]):
        return None
    second = proof.get("part") == 2 and proof["source"] == q["id"] and prep_cash_pair.eligible(q)
    if proof.get("part"):
        peer = proof["peer"]
        other = book.slots.get(peer["slot"], {})
        moved = previous.get(peer["move"])
        if (not moved or second and previous.get(peer["id"]) != moved
                or not second and (other.get("ref") != moved or other.get("name") != peer["name"])):
            return None
    if (not card or not card["name"] or card["name"] != proof["name"]
            or not second and (card["name"] != q.get("name") or q.get("origin") != slot)
            or proof["move"] and previous.get(proof["move"]) != card["ref"]
            or card["tier"] != proof["before"]["slots"][slot]):
        return None
    book.slots.pop(slot)
    book.seen[slot] = max(q["t_s"], proof["gain"]["t"])
    return dict(applied=True, basis="sale_before_roll" if proof["rapid"] else "sale_by_cursor",
                name=card["name"], ref=card["ref"], origin=slot, effective_s=proof["effective_s"],
                flags=["split_income", "cursor_and_income"] if proof.get("part") else
                ["income_flash", "no_dialog"] if proof["rapid"] and not proof["panels"] else
                ["income_flash"] if proof["rapid"] else ["cursor_and_income"] if proof.get("next_shop")
                else ["no_dialog", "cursor_and_income"])
