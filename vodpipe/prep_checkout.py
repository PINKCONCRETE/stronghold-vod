"""Verify purchases hidden by an empty balance, a shop resize or a reward panel."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_contacts, prep_counter, prep_paths, prep_payment
from .board_context import checked_time
from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_actions import event
from .prep_icons import valid_label
from .prep_obscured import clear, visible
from .prep_promotions import observed_triplet
from .prep_scan import digest


def _isolated(row, a, b):
    # An unnamed buy, interrupted transaction or multi-card change could
    # already contain the debit. Do not charge the player a second time.
    return clear(row, a, b) and not any(
        q["action"] in ("buy", "refresh", "upgrade", "uncertain")
        and q["before_s"] <= b and q["after_s"] >= a
        for q in row["actions"])


def plans(row, samples):
    """Two stable positive reads followed by two zeroes, with known shop width."""
    readable = [v for v in samples if v["mode"] == "open" and v.get("shop") and v.get("gold") is not None]
    for i in range(2, len(readable)-1):
        left, old, first, last = readable[i-2:i+2]
        a, b = old["t"], first["t"]
        # A preceding sale can fund the entire purchase. Shorten the
        # search only if we read that balance twice *after* the sale.
        boundary = max((q["t_s"] for q in row["actions"]
                        if a-.45 <= q["t_s"] < left["t"] and q["action"] in ("sell", "sale_window")
                        and q.get("proof", {}).get("gold") == old["gold"]), default=None)
        lo = boundary+.001 if boundary is not None else a-.45
        if (not 1 <= old["gold"] <= 9 or left["gold"] != old["gold"] or first["gold"] or last["gold"]
                or not .04 <= b-a <= .26 or a-left["t"] > .22 or last["t"]-b > .22
                or not _isolated(row, lo, b+.15)):
            continue
        widths = [v["width"] for v in readable if a-.55 <= v["t"] <= b+.15 and v.get("width")]
        if len(widths) < 2 or len(set(widths)) != 1 or widths[0] not in (4, 5, 6):
            continue
        plan = dict(a=a, b=b, old=old["gold"], count=widths[0])
        if boundary is not None:
            plan["after_sale"] = boundary
        yield plan


def _reward(row, a, b):
    choices = [v for v in row["actions"] if v["action"] in ("reward", "reward_window")
               and a < v["before_s"] <= b+.58]
    if len(choices) == 1:
        return choices[0]


def _enough(times):
    return len(times) >= 2 and .055 <= times[-1]-times[0] <= .62


def _common(check):
    return (check["matches"] == 2 and check["art"] >= .84 and check["detail"] >= .69 or
            check.get("empty") and max(check["empty"]) < 53)


def _interpret(row, p):
    covers = p["covers"]
    found = p["cards"]
    post = p["sold"]
    count, slot = p["count"], p["slot"]
    if (count not in (4, 5, 6) or type(slot) is not int or not 0 <= slot < count or
            not all(_enough(seq) for seq in (covers, [v["t"] for v in found], [v["t"] for v in post]))):
        return
    a, b = covers[0], covers[-1]
    times = [v["t"] for v in found]+covers+[v["t"] for v in post]
    reward = _reward(row, a, b)
    expected = reward["id"] if reward else None
    last = reward["after_s"] if reward else b
    if (p["reward"] != expected or p["shop_key"] != row["shop_key"] or times != sorted(set(times))
            or any(not row["start"]-.05 <= checked_time(t) <= row["t"] for t in times)
            or not _isolated(row, times[0], b+.08) or a-times[0] > .75 or a-found[-1]["t"] > .48
            or not last < post[0]["t"] < times[-1] <= last+.76
            or any(y-x > .13 for x, y in zip(covers, covers[1:]))
            or any(v["dark"] >= 53 for v in post)
            or any(v["id"] != expected and a < prep_contacts.window(v)[0] <= times[-1]
                   for v in row["actions"]+row["automatic"])):
        return
    other = p["others"]
    if (sorted(v["slot"] for v in other) != [i for i in range(count) if i != slot]
            or not all(_common(v) for v in other) or sum(v["matches"] == 2 for v in other) < 2):
        return
    funds = p["payment"]
    stamps = [v["t"] for v in funds]
    if (stamps != sorted(set(stamps)) or any(not max(row["start"]-.05, a-.43) <= checked_time(v["t"])
            <= min(b+.7, row["t"]) or v["gold"] is not None and (type(v["gold"]) is not int or v["gold"] < 0)
            for v in funds)):
        return
    change = prep_payment.settle(funds, covers)
    if (not change or change["after"] != 0 or change["times"][-1] > times[-1]
            or not 1 <= change["paid"] <= 9 or change != p["debit"]):
        return
    named = [(v["name"], v["kind"]) for v in found if v["name"]]
    prices = [v["price"] for v in found if v.get("price") is not None]
    if (len(named) < 2 or len(set(named)) != 1 or named[0][1] not in ("item", "chess")
            or sum(v.get("price") == change["paid"] for v in found) < 2
            or any(type(v) is not int or v != change["paid"] for v in prices)
            or not all(map(valid_label, found))):
        return
    name, kind = named[0]
    return event("buy", times[0], a, times[-1], flags=["checkout_recheck"], name=name, slot=slot,
                 kind_of_card=kind, proof=dict(checkout=p, confirm_frames=len(covers)))


def validate(q, row):
    if q["action"] != "buy" or _interpret(row, q["proof"]["checkout"]) != q:
        raise ValueError("Unverified additional purchase")


def _small(card):
    return cv2.resize(card, (58, 74), interpolation=cv2.INTER_AREA)


def _dark(card):
    return round(float(_small(card)[20:64, 5:52].mean()), 2)


def _inspect(row, plan, get_cap, ui, ranks, reader):
    start, end, count = plan["a"], plan["b"], plan["count"]
    studio = reader.studio
    part = []
    seen = []
    stamps = range(round(start*1000)-615, round(end*1000)+55, 24)
    for _, t, img in sparse(get_cap(), 0, stamps, max(start-.63, row["start"]-.045), min(end+.07, row["t"])):
        cards = prep_counter.strip(img, count, studio)
        if not cards or not visible(img, ui, gray(img)):
            continue
        ts = round(t, 3)
        hits = [i for i, c in enumerate(cards) if studio.sf.is_confirmation(_small(c))]
        seen.extend((ts, i) for i in hits)
        if not hits:
            part.append((ts, cards, img))
    if not seen or len({v[1] for v in seen}) != 1:
        return
    covers = [v[0] for v in seen]
    if not _enough(covers):
        return
    a, b = covers[0], covers[-1]
    slot = seen[0][1]
    before = [v for v in part if a-.62 <= v[0] < a-.14 and v[0] > plan.get("after_sale", -1)
              and _dark(v[1][slot]) >= 100][::2]
    if not _enough([v[0] for v in before]):
        return
    reward = _reward(row, a, b)
    last = reward["after_s"] if reward else b
    if last-b > 10:
        return
    stop = min([row["t"], last+.72]+[prep_contacts.window(q)[0]-.025 for q in row["actions"]
               if q["t_s"] > b and q is not reward])
    after = []
    stamps = [round((last+dt)*1000) for dt in (.085, .14, .21, .29, .375, .47, .57, .67)]
    for _, t, img in sparse(get_cap(), 0, stamps, last+.05, stop):
        cards = prep_counter.strip(img, count, studio)
        if cards and _dark(cards[slot]) < 53 and visible(img, ui, gray(img)):
            after.append((round(t, 3), cards, img))
    if not _enough([v[0] for v in after]):
        return
    other = []
    for k in range(count):
        if k == slot:
            continue
        x, y = [[v[1][k] for v in group] for group in (before, after)]
        result = prep_counter.compare(k, x, y)
        if not _common(result):
            result["empty"] = [_dark(c) for c in x+y]
        other.append(result)
    payment = prep_payment.sample(get_cap, row, dict(id="", before_s=before[0][0]), covers)
    debit = prep_payment.settle(payment, covers)
    if not debit or debit["paid"] != plan["old"]:
        return
    reads = prep_counter._read([dict(cards=[{}]*count) for _ in before], [v[1][slot] for v in before],
                               slot, studio, reader.bank)
    proof = dict(count=count, slot=slot, covers=covers, shop_key=row["shop_key"], payment=payment, debit=debit,
                 cards=[dict(x, t=v[0]) for v, x in zip(before, reads, strict=True)], others=other,
                 sold=[dict(t=v[0], dark=_dark(v[1][slot])) for v in after], reward=reward["id"] if reward else None)
    q = _interpret(row, proof)
    if not q:
        return

    def side(group):
        readings = []
        for t, _, img in group:
            frame = prep_contacts.read_frame(img, ui, ranks, row["round"] >= 14, ())
            if frame["mode"] == "shop":
                readings.append(dict(frame, t=t))
        return prep_paths._view(readings, {})
    return q, dict(before=side(before), after=side([] if reward else after))


def recover(root, tag, row, samples, get_cap, ui, ranks, reader):
    pending = list(plans(row, samples))
    if not pending:
        return []
    key = field_id([tag, reader.tag, row["key"], pending, digest(Path(__file__))])
    file = Path(root)/(key+".json")
    if file.exists():
        payload = json.loads(load(file))
        results = payload["extra"]
        if payload.get("check") != field_id([key, results]):
            raise ValueError("Mismatched checkout cache")
    else:
        results = [pair for plan in pending if (pair := _inspect(row, plan, get_cap, ui, ranks, reader))]
        save(file, json.dumps(dict(extra=results, check=field_id([key, results])), allow_nan=False))
    for q, _ in results:
        validate(q, row)
    return results


def promotions(row, limits):
    """A paid third copy may resolve before the shop returns.

    Some recorded operators have no edge in the supplied simulator version.
    In that case preserve an *observed* three-to-one transition only. Do not
    extend the catalogue or assume the same rule for a future acquisition.
    """
    granted = {m["proof"]["grant"] for m in row["automatic"] if m["action"] == "promote"}
    for q in row["actions"]:
        checkout = q["proof"].get("checkout")
        if (not checkout or q["kind_of_card"] != "chess" or not checkout["reward"]
                or checkout["reward"] in granted):
            continue
        name, t = q["name"], q["t_s"]
        if limits.get(name, 3) != 3:
            continue
        offer = next(v for v in row["actions"] if v["id"] == checkout["reward"])
        start = offer["before_s"]
        if not checkout["covers"][-1] < start or checkout["debit"]["times"][-1] > start:
            continue
        transition = observed_triplet(row, name, t, q["id"], offer)
        if not transition:
            continue
        before, after = transition
        proof = dict(source="buy", cause=q["id"], grant=offer["id"], required=3,
                     checkout_s=t, before=before, after=after, offer_s=start,
                     rule="catalogue" if name in limits else "observed")
        flags = ["checkout_recheck"]+([] if name in limits else ["missing_catalogue"])
        granted.add(offer["id"])
        yield event("promote", t, start, max(start, after["t"]), name=name,
                    automatic=True, flags=flags, proof=proof)
