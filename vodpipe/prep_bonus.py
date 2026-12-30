"""Recover automatic promotions and keep interrupted selections linked to their offers."""
from __future__ import annotations

from collections import Counter

from .prep_actions import event
from .prep_promotions import census, observed_triplet


def supplements(row, receipts, limits):
    """Only a covered card, an exact debit and the next chess offer can start a repair.

    This is a list of hypotheses. A replay must still account for every normal
    copy in its pre-action roster before the extra event can be retained.
    """
    actions = {v["id"]: v for v in row["actions"]}
    used = {v["proof"]["cause"] for v in row["automatic"] if v["action"] == "promote"}
    grants = {v["proof"]["grant"] for v in row["automatic"] if v["action"] == "promote"}
    candidates = []
    for key, rc in receipts.items():
        if key in used or not rc.get("reward_bridge") or not rc.get("immediate") or rc["kind"] != "chess":
            continue
        q = actions[key]
        name = rc["name"]
        need = limits.get(name)
        proof = rc["proof"]
        if (name in limits and need not in (2, 3) or not name or not proof["covers"] or proof["linked"]
                or not proof.get("reward") or rc["immediate"]["paid"] != rc["price"]
                or q.get("kind_of_card") not in (None, "chess") or q.get("name") not in (None, name)
                or not (rc["accepted"] or q["action"] == "buy" and q.get("name") == name)):
            continue
        grant = actions[proof["reward"]["id"]]
        if (grant["id"] in grants or grant.get("parent") or grant.get("kind_of_card") != "chess"
                or grant.get("reason") not in ("insufficient_copies", "unbound_chess_offer")
                or grant["action"] not in ("reward", "reward_window") or len(grant.get("options", ())) != 3):
            continue
        confirm, start = proof["covers"][0], grant["before_s"]
        stamp = max(start, rc["immediate"]["times"][-1])
        if (not 0 < start-confirm <= 2.4 or not stamp < grant["t_s"] or
                q["action"] == "buy" and q["t_s"] != confirm and not proof.get("dense_confirm") or
                q["action"] == "uncertain" and not rc["recovered"] or
                q["action"] not in ("buy", "uncertain") or
                any(v["id"] not in (key, grant["id"]) and confirm <= v["t_s"] <= stamp
                    for v in row["actions"]+row["automatic"])):
            continue
        before = census(row["sightings"], confirm-6., confirm).get(name)
        if not before or any(e["action"] in ("sell", "sale_window") and e.get("name") in (name, None)
                            and before["t"] < e["t_s"] <= stamp for e in row["actions"]):
            continue
        after = census(row["sightings"], stamp+.15, stamp+3.5).get(name, {})
        source = dict(before=before, after=after, required=need, grant=grant["id"], source="buy",
                      cause=key, receipt_s=confirm, offer_s=start)
        flags = ["shop_recheck"]
        if name not in limits:
            if (not rc["accepted"] or len(proof["covers"]) < 2 or proof["covers"][-1] >= start
                    or stamp != start or not rc["price"] or rc["price"] <= 0):
                continue
            transition = observed_triplet(row, name, confirm, key, grant)
            if not transition:
                continue
            before, after = transition
            source.update(required=3, rule="observed", before=before, after=after)
            flags.append("missing_catalogue")
        candidates.append(event("promote", confirm, stamp, max(stamp, after.get("t", stamp)), name=name,
                                flags=flags, automatic=True, proof=source))
    counts = Counter(q["proof"]["grant"] for q in candidates)
    return sorted((q for q in candidates if counts[q["proof"]["grant"]] == 1), key=lambda q: q["t_s"])


def compatible(q, step):
    """Validate the distinct original instances. Previously promoted copies stay put."""
    need, name = q["proof"]["required"], q["name"]
    sources = step.get("sources", [])
    if (not step["applied"] or step.get("basis") != "merge" or step.get("name") != name
            or len(sources) != need or len({s["ref"] for s in sources}) != need
            or sources[-1].get("cause") != q["proof"]["cause"]):
        return False
    before = step["before"]
    old = {k: v["ref"] for k, v in before.items() if not k.startswith("t") and v.get("name") == name
           and not v.get("elite") and v["ref"] != sources[-1]["ref"]}
    sites = set(q["proof"]["before"]["slots"])
    if tier := q["proof"].get("hand_tier", q["proof"].get("observed_tier")):
        if sites != old.keys() or any(before[k].get("tier") != tier for k in sites):
            return False
    if source := q["proof"]["before"].get("picked"):
        card = before.get(source["slot"], {})
        if (source["slot"] not in old or card.get("received") != source["id"]
                or card.get("tier") != source["tier"]):
            return False
    elites = {k for k, v in before.items() if v.get("elite") and v.get("name") == name}
    return (len(old) == need-1 and bool(sites & old.keys()) and sites <= old.keys() | elites
            and old == {s["slot"]: s["ref"] for s in sources[:-1]}
            and all(step["after"].get(k) == before[k] for k in elites)
            and not {s["ref"] for s in sources}.intersection(v["ref"] for v in step["after"].values()))


def pose_landing(q, step, landings):
    return any(p["promotion"] == q["id"] and p["ref"] == step["ref"] and p["basis"] == "pose"
               and p["slot"] in q["proof"]["after"]["slots"] for p in landings)


def _continued(left, right, events, resumed):
    """A brief obstruction must not create another reward selection."""
    return (left["action"] == "reward_window"
            and {"selection_unseen", "offer_not_cleared"}.issubset(left["flags"])
            and not right.get("parent") and not left.get("name")
            and left.get("kind_of_card") == right.get("kind_of_card") == "chess"
            and len(left.get("options", ())) == 3 and all(left["options"])
            and left["options"] == right.get("options")
            and (0 < right["before_s"]-left["t_s"] <= 1.2 or right["id"] in resumed)
            and not any(left["t_s"] < v["t_s"] <= right["before_s"] for v in events))


def links(row, resumed=None):
    """Preserve raw flags and parents. Add a separate lineage for display and export."""
    if resumed:
        from . import prep_modal
        prep_modal.validate(row, resumed)
    offers = sorted((v for v in row["actions"] if v["action"] in ("reward", "reward_window")),
                    key=lambda v: v["before_s"])
    groups = []
    events = row["actions"]+row["automatic"]
    for q in offers:
        if groups and _continued(groups[-1][-1], q, events, resumed or {}):
            groups[-1].append(q)
        else:
            groups.append([q])
    merges = sorted((m for m in row["automatic"] if m["action"] == "promote"), key=lambda v: v["t_s"])
    causes = {m["proof"]["grant"]: m["id"] for m in merges if m["proof"].get("grant")}
    first = merges[0]["id"] if row.get("reprise") and merges else None
    result = {}
    extra = None
    for group in groups:
        head, pick = group[0], group[-1]
        parent = causes.get(head["id"])
        reason = "promotion" if parent else head.get("reason")
        if not parent:
            parent = head.get("parent")
        if (not parent and extra and head.get("kind_of_card") == "chess"
                and reason in ("unbound_chess_offer", "insufficient_copies")
                and 0 < head["before_s"]-extra["t_s"] <= 1.25 and head.get("options") != extra.get("options")
                and not any(extra["t_s"] < e["t_s"] <= head["before_s"]
                            and not (e["action"] == "promote" and e["proof"].get("queued_extra") == head["id"]
                                     and e["proof"]["cause"] == extra["id"] and e["t_s"] == head["before_s"])
                            for e in events)):
            parent, reason = first, "reprise_extra"
        extra = None
        if first and parent == first and reason == "promotion" and pick["action"] == "reward":
            extra = pick
        if parent != head.get("parent") or len(group) > 1:
            for v in group:
                result[v["id"]] = dict(parent=parent, reason=reason, offer=head["id"], started=head["before_s"],
                                       pick=pick["id"] if pick["action"] == "reward" else None,
                                       parts=len(group))
    return result


def _verified_sale(q, step, card):
    """Use the same sold instance as the cash or rapid-receipt check."""
    pos = step["origin"]
    proof = q["proof"]
    details = step.get("evidence") or {}
    if q.get("origin") not in (None, pos):
        return False
    if step.get("basis") == "sale_on_receipt":
        receipt = details.get("rapid_receipt") or {}
        return (step["action"] == "sell" and proof.get("panels") and proof.get("income") == 1
                and receipt.get("sale") == step["id"] and receipt.get("slot") == pos
                and receipt.get("name") == card["name"] and receipt.get("tier") == card.get("tier")
                and card.get("received") and card["received"] == receipt.get("purchase")
                and pos not in step["after"])
    if q.get("origin") != pos:
        return False
    bought = (step["action"] == "sale_window" and step["basis"] == "sale_by_cursor"
              and proof.get("sale_buy") and card.get("received") == proof["sale_buy"])
    if (proof.get("panels") or bought) and proof.get("income") == 1:
        return True
    cash = details.get("cashout")
    if not cash or step.get("basis") != "sale_by_cursor" or step["action"] != "sale_window":
        return False
    gain = cash["gain"]
    return (not cash["rapid"] and not gain.get("spent") and cash["source"] == step["id"]
            and cash["name"] == card["name"] and cash["slot"] == pos == (cash.get("touch") or {}).get("slot")
            and len(cash["votes"]) >= 2 and cash["before"]["slots"].get(pos) == card["tier"]
            and pos not in cash["after"]["slots"] and pos not in step["after"]
            and gain["before"] == proof.get("old_gold") and gain["after"] == proof.get("gold")
            and gain["after"]-gain["before"] == 1 and len(gain["new"]) >= 3 and len(gain["old"]) >= 3)


def sales(row, steps, tiers):
    """In Reprise a sold 吉星 opens a one- or five-tier special recruitment.

    The procs belong to the sold instance. An unbound window, a nearby
    disappearance, or the name in a sale popup alone is insufficient.
    """
    result = {}
    already = links(row)
    seen = set()
    events = row["actions"]+row["automatic"]
    by_id = {q["id"]: q for q in row["actions"]}
    for s in steps:
        if s["action"] not in ("sell", "sale_window") or not s["applied"] or s.get("name") != "吉星":
            continue
        q = by_id[s["id"]]
        card = s["before"].get(s["origin"], {})
        if (card.get("name") != s["name"] or not s.get("ref")
                or card.get("ref") != s["ref"] or s["ref"] in seen or q.get("name") not in (None, s["name"])
                or any(v["ref"] == s["ref"] for v in s["after"].values())
                or not _verified_sale(q, s, card)):
            continue
        offers = [v for v in events if v["action"] in ("reward", "reward_window")
                  and 0 < v["before_s"]-s["t_s"] <= .65]
        if len(offers) != 1:
            continue
        offer, = offers
        opts, key = offer.get("options", ()), offer["id"]
        tier = 5 if card.get("elite") else 1
        if (key in already or offer.get("parent") or offer.get("kind_of_card") != "chess"
                or offer.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
                or len(opts) != 3 or len(set(opts)) != 3 or not all(tiers.get(v) == tier for v in opts)
                or offer["action"] == "reward" and offer.get("name") not in opts
                or any(v["id"] not in (key, s["id"]) and s["t_s"] <= v["t_s"] <= offer["before_s"]
                       for v in events)):
            continue
        seen.add(s["ref"])
        result[key] = dict(parent=q["id"], reason="sale_bonus", ref=s["ref"], offer=key,
                           started=offer["before_s"], pick=key if offer["action"] == "reward" else None,
                           parts=1, tier=tier, options=opts)
    return result
