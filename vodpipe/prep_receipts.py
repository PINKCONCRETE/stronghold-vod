"""Second look at a single shop sale. Keep the original event, even on recovery."""
from __future__ import annotations

from .board_context import checked_time
from .rules import collapse, visible_rows


def late_purchase(q, row):
    """A reward can hide the shop even when the two boundary frames look normal."""
    return bool(row and q["action"] == "buy" and q.get("name") and
                any(v.get("action") == "promote" and v.get("name") == q["name"]
                    and v.get("proof", {}).get("source") == "buy" and v["proof"].get("cause") == q["id"]
                    and q["before_s"] <= v["t_s"] < q["t_s"] for v in row.get("automatic", [])))


def wanted(q, row=None):
    return (q["action"] == "buy" and (not q.get("name") or "interrupted_view" in q["flags"] or late_purchase(q, row)) or
            q["action"] == "uncertain" and not q.get("from_level")
            and bool({"capacity_warning", "conflicting_changes"}.intersection(q["flags"])))


def plan(q, samples):
    """Rejoin the *same* stable observations. Never search for a better later shop."""
    i = next((i for i, s in enumerate(samples) if s["t"] == q["before_s"]), None)
    j = next((i for i, s in enumerate(samples) if s["t"] == q["after_s"]), None)
    if i is None or j is None or i >= j:
        raise ValueError("Receipt does not belong to this shop window")
    left, right = samples[i], samples[j]
    n = len(left["cards"])
    if n not in (4, 5, 6) or len(right["cards"]) != n:
        return None

    def context(s):
        return s["viewport"], s.get("segment"), s.get("perspective", "self")

    # Match rules.detect's boundaries, including perspective and viewport cuts.
    a, b = i, j
    current = context(left)
    if current[2] != "self" or any(context(s) != current for s in samples[i:j+1]):
        return None
    while a and context(samples[a-1]) == current:
        a -= 1
    while b+1 < len(samples) and context(samples[b+1]) == current:
        b += 1
    spans = collapse(visible_rows(samples[a:b+1], include_full=True))
    previous = next((v for _, v in spans if v[-1] is left), None)
    following = next((v for _, v in spans if v[0] is right), None)
    if not previous or not following:
        raise ValueError("Inconsistent stable shop observations")
    sold = [k for k, (x, y) in enumerate(zip(left["cards"], right["cards"]))
            if x["status"] == "offer" and y["status"] == "sold"]
    if (len(sold) != 1 or q.get("slot") not in (None, sold[0]) or
            "order_unknown" in q["flags"]):
        return None
    slot = sold[0]
    pre = [s for s in previous[-7:] if s["t"] >= left["t"]-1.3]
    post = [s for s in following[:4] if s["t"] <= right["t"]+.75]
    if (len(post) == 1 and "interrupted_view" in q["flags"] and j and
            samples[j-1]["t"] >= right["t"]-.18 and samples[j-1]["view"] in ("shop", "full")
            and [c["status"] for c in samples[j-1]["cards"]] == [c["status"] for c in right["cards"]]):
        # The earlier transition frame is kept separately by the scanner. A later
        # identical shop after a long pause is insufficient to prove a new buy.
        post = [s for s in following[:2] if s["t"]-right["t"] <= 1.5 and s["gold"] == right["gold"]]
    # The returning cards may finish fading in a few frames after the first
    # stable group. Keep the same statuses only, and stop at a new interaction.
    if len(post) < 4 and "interrupted_view" in q["flags"]:
        for s in samples[j+len(post):j+6]:
            if (s["t"]-right["t"] > .5 or context(s) != current or s["anchor"] < .84
                    or s["view"] not in ("shop", "full") or len(s["cards"]) != n
                    or any(x["status"] != y["status"] or x.get("name") and y.get("name")
                           and x["name"] != y["name"] for x, y in zip(right["cards"], s["cards"]))):
                break
            post.append(s)
            if len(post) == 6:
                break
    if len(pre) < 2 or len(post) < 2:
        return None
    return slot, pre, post, samples[i+1:j]


def overlap(q, row, slot):
    linked, other = [], []
    for e in row["actions"]:
        if e["id"] == q["id"] or not q["before_s"] <= e["t_s"] <= q["after_s"]:
            continue
        if e["action"] == "buy" and e.get("slot") == slot:
            linked.append(e["id"])
        else:
            other.append(e["id"])
    return linked, other


def reward_after(q, row, covers):
    """A three-card selection may replace the shop before the sold slot reappears."""
    if not covers or covers[0]-q["before_s"] > .6:
        return None
    candidates = [r for r in row["actions"] if r["action"] in ("reward", "reward_window")
                  and r.get("kind_of_card") == "chess" and len(r.get("options", ())) == 3
                  and 0 < r["before_s"]-covers[-1] <= .72 and r["before_s"] < q["after_s"]]
    if not candidates:
        return None
    first = min(candidates, key=lambda r: r["before_s"])
    if any(v["id"] != q["id"] and v["id"] != first["id"]
           and q["before_s"] < v["t_s"] <= first["before_s"] for v in row["actions"]):
        return None
    return dict(id=first["id"], t=first["before_s"])


def _stable(values):
    found = [v for v in values if v is not None]
    return found[0] if len(found) >= 2 and len(set(found)) == 1 else None


def _agree(s):
    """A pointer on the illustration can leave the printed title and class intact."""
    art = s.get("art", 0.) >= .84 and s.get("detail", 0.) >= .69
    title = s.get("title", 0.) >= .94 and s.get("symbol", 0.) >= .92
    return (art or title) and s.get("matches", 0) >= 2


def _identity_only(q, proof, reasons, kind, price, paid, direct):
    """An existing purchase can be named without clearing a separate balance warning."""
    if (q["action"] != "buy" or q.get("name") or q.get("slot") != proof["slot"] or not price
            or "unreadable_card" not in q["flags"] or not proof["covers"] or proof["reward"]
            or q["t_s"] != proof["covers"][0] or not .05 <= q["after_s"]-q["before_s"] <= .55
            or q["before"]["level"] is None or q["before"]["level"] != q["after"]["level"]
            or min(q["proof"].get("before_frames", 0), q["proof"].get("after_frames", 0)) < 2
            or q["proof"].get("confirm_frames") != len(proof["covers"])):
        return False
    pre, post = proof["before"], proof["after"]
    if (not all(v.get("name") and v["price"] == price for v in pre[-2:])
            or pre[-1]["t"]-pre[-2]["t"] < .06 or post[1]["t"]-post[0]["t"] < .06):
        return False
    if reasons == ["level_or_refresh"]:
        return bool(direct and direct["paid"] == price and direct["times"][-1] <= post[1]["t"]
                    and q["before"]["free"] == 0 and q["after"]["free"] > 0)
    if (reasons == ["cost_unverified"] and kind == "item" and not direct and paid and 0 < paid < price
            and q["before"]["free"] == q["after"]["free"] == 0
            and all(v["gold"] == q["before"]["gold"] for v in pre[-2:])
            and all(v["gold"] == q["after"]["gold"] for v in post[:2])):
        hits = [v.get("icon") or {} for v in pre[-2:]]
        return all(h.get("art", 0) >= .84 and h.get("text", 0) >= .70 and h.get("margin", 0) >= .22
                   for h in hits) and all(v.get("via") == "icon" for v in pre[-2:])
    return False


def identified(receipt):
    return bool(receipt and (receipt["accepted"] or receipt.get("identity_only")))


def interpret(q, proof):
    pre, post = proof["before"], proof["after"]
    catalogue = {(x["name"], x["kind"]) for x in pre if x.get("name")}
    labels = [x["name"] for x in pre if x.get("name")]
    name = _stable(labels)
    kind = next(iter(catalogue))[1] if name and len(catalogue) == 1 else None
    if kind not in ("chess", "item"):
        name = kind = None
    price = _stable(s.get("price") for s in pre)
    left, right = (_stable(s.get("gold") for s in part[-4:]) for part in (pre, post))
    paid = left-right if left is not None and right is not None else None
    from .prep_payment import settle
    direct = settle(proof.get("payment", []), proof["covers"])
    reasons = []
    if not name:
        reasons.append("card_conflict" if len(catalogue) > 1 else "card_unread")
    if proof["linked"]:
        reasons.append("already_recorded")
    if proof["other"] or proof["interrupted"]:
        reasons.append("shop_interrupted")
    if proof["different"] or not all(_agree(s) for s in proof["comparisons"]):
        reasons.append("other_cards_changed")
    if proof["full"] and (kind, proof["capacity"]) not in (
            ("item", "roster_full"), ("chess", "equipment_full")):
        reasons.append("limit_unresolved")
    if not proof["covers"]:
        reasons.append("no_confirmation")
    if (not price or (direct and direct["paid"] != price) or
            not direct and (paid != price or left != q["before"]["gold"] or right != q["after"]["gold"])):
        reasons.append("cost_unverified")
    if direct and paid is not None and paid != direct["paid"] and not proof["other"]:
        reasons.append("balance_conflict")
    if any(q["before"][k] is not None and q["after"][k] is not None
           and q["before"][k] != q["after"][k] for k in ("level", "free")):
        reasons.append("level_or_refresh")
    # Naming an already detected purchase does not add an action. A new
    # candidate requires all the independent signals, including exact payment.
    approved = not reasons
    if q["action"] == "buy" and name and q.get("name") in (None, name):
        approved = not set(reasons).difference(("no_confirmation", "cost_unverified"))
        if price and (direct and direct["paid"] != price or not direct and paid is not None and price != paid):
            approved = False
    # A verified immediate debit, exact cover and same returning shop
    # isolate a purchase even if a later reward was immediately sold.
    linked_reward = proof.get("reward")
    bridge = bool(linked_reward and kind == "chess" and direct and direct["paid"] == price
                  and direct["times"][-1] <= linked_reward["t"]+.35
                  and not set(reasons)-{"shop_interrupted"})
    if bridge:
        approved = True
    if q.get("name"):
        approved = False  # Already named. Never reclassify this purchase.
    result = dict(slot=proof["slot"], name=name, kind=kind, price=price, paid=paid, immediate=direct,
                  reward_bridge=bridge, reasons=reasons,
                  accepted=approved, recovered=approved and q["action"] == "uncertain", proof=proof)
    if not approved and name and _identity_only(q, proof, reasons, kind, price, paid, direct):
        result["identity_only"] = True
    return result


def validate(q, result, row):
    """Evidence must bind to one event, its actual sale interval and its original row."""
    proof = result["proof"]
    pre, post, covers = proof["before"], proof["after"], proof["covers"]
    slot, count = proof["slot"], proof["count"]
    if (not wanted(q, row) or proof["shop_key"] != row["shop_key"] or proof["id"] != q["id"]
            or count not in (4, 5, 6) or type(slot) is not int or not 0 <= slot < count
            or q.get("slot") not in (None, slot) or len(pre) < 2 or len(post) < 2
            or pre[-1]["t"] != q["before_s"] or post[0]["t"] != q["after_s"]
            or (proof["linked"], proof["other"]) != overlap(q, row, slot)
            or proof.get("reward") != reward_after(q, row, covers)):
        raise ValueError("Incorrect shop receipt")
    times = [s["t"] for s in pre]+covers+[s["t"] for s in post]
    if (times != sorted(set(times)) or any(not row["start"]-.05 <= checked_time(t) <= row["t"] for t in times)
            or pre[0]["t"] < q["before_s"]-1.3 or post[-1]["t"] > q["after_s"]+(
                1.5 if "interrupted_view" in q["flags"] else .75)
            or any(type(s.get("price")) is not int or not 1 <= s["price"] <= 9
                   for s in pre if s.get("price") is not None)):
        raise ValueError("Wrong receipt timestamps or price")
    ids = [v["slot"] for v in proof["comparisons"]]
    amounts = proof.get("payment", [])
    if amounts:
        readings = [v["t"] for v in amounts]
        if (not covers or readings != sorted(set(readings)) or any(
                not max(row["start"]-.05, covers[0]-.43) <= checked_time(v["t"]) <= min(covers[-1]+.7, row["t"])
                or v["gold"] is not None and (type(v["gold"]) is not int or v["gold"] < 0)
                for v in amounts)):
            raise ValueError("Invalid immediate shop payment")
    from .prep_icons import valid_label
    if not all(map(valid_label, pre)):
        raise ValueError("Invalid card template match")
    if (len(set(ids)) != len(ids) or any(i == slot or i not in range(count) for i in ids)
            or result != interpret(q, proof)):
        raise ValueError("Invalid receipt comparison")
    return result


def describe(q, row, planned, pictures, comparisons, *, payment=None):
    slot, before, after, middle = planned
    a, b = before[-1], after[0]
    n = len(a["cards"])
    hits, different, interrupted = [], False, False
    for k, (x, y) in enumerate(zip(a["cards"], b["cards"])):
        if k == slot:
            continue
        if x["status"] != y["status"] or x.get("name") and y.get("name") and x["name"] != y["name"]:
            different = True
    sequence = [a, *middle, b]
    if any(s["t"]-v["t"] > .5 for v, s in zip(sequence, sequence[1:])):
        interrupted = True
    stage = 0
    for s in middle:
        if len(s["cards"]) != n:
            interrupted = True
            continue
        if any(c["status"] == "cover" and k != slot for k, c in enumerate(s["cards"])):
            interrupted = True
        phase = {"offer": 0, "cover": 1, "sold": 2}.get(s["cards"][slot]["status"], -1)
        if phase < stage:
            interrupted = True
        stage = phase
        if phase == 1:
            hits.append(s["t"])
    linked, other = overlap(q, row, slot)
    pre = []
    for s, read in zip(before, pictures, strict=True):
        card = s["cards"][slot]
        if card.get("name"):
            if read.get("name") and read["name"] != card["name"]:
                different = True
            read = dict(read, name=card["name"], kind=card.get("kind"), via="shop")
        pre.append(dict(t=s["t"], gold=s["gold"], **read))
    proof = dict(id=q["id"], shop_key=row["shop_key"], slot=slot, count=n,
                 before=pre, after=[dict(t=s["t"], gold=s["gold"]) for s in after], covers=hits,
                 full=a["view"] == "full", capacity=a.get("capacity"), comparisons=comparisons,
                 interrupted=interrupted, different=bool(different), linked=linked, other=other,
                 payment=payment or [], reward=reward_after(q, row, hits))
    return validate(q, interpret(q, proof), row)
