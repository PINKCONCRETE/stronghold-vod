"""Constrain consecutive recruitments with pre-pick observations and distinct board + hand copies."""
from __future__ import annotations

from collections import Counter

from .prep_actions import event
from .prep_bonus import links
from .prep_paths import stable


def _pair(row, q, views):
    """Names may occur asynchronously, but both tier plates must coexist before the pick."""
    side = (views.get(q["id"]) or {}).get("before")
    t = q["t_s"]
    if not side or not stable(side["times"]) or not 0 < t-side["times"][0] <= .55:
        return None
    latest = {}
    for v in row["sightings"]:
        if t-6 <= v["t"] < t and v["t"] > latest.get(v["slot"], {}).get("t", -1):
            latest[v["slot"]] = v
    copies = {k: v for k, v in latest.items() if v["name"] == q["name"] and k in side["slots"]}
    if (len(copies) != 2 or len({v["tier"] for v in copies.values()}) != 1
            or sum("," in k for k in copies) != 1 or sum(k.startswith("h") for k in copies) != 1
            or any(side["slots"][k] != v["tier"] or side["names"].get(k, v)["name"] != q["name"]
                   for k, v in copies.items())):
        return None
    return dict(t=side["times"][-1], slots=sorted(copies),
                seen={k: copies[k]["t"] for k in sorted(copies)})


def _confirmed(q):
    return (q["action"] == "reward" and q.get("kind_of_card") == "chess" and q.get("name")
            and not q["flags"] and len(q.get("options", ())) == 3 and all(q["options"])
            and q.get("slot") in range(3) and q["options"][q["slot"]] == q["name"]
            and q["proof"].get("covers") and q["proof"]["covers"][-1] == q["t_s"]
            and q["proof"].get("cleared"))


def _reward_pair(row, first, q, views, lineage):
    """A fresh hand copy can be occluded until the next choice consumes it."""
    parent = lineage.get(first["id"], first)
    extra = lineage.get(q["id"], q)
    if (not row.get("reprise") or parent.get("reason") != "promotion" or not parent.get("parent")
            or extra.get("reason") != "reprise_extra" or extra.get("parent") != parent["parent"]
            or not _confirmed(first) or first["name"] != q["name"] or first["options"] == q["options"]
            or not 0 < q["before_s"]-first["t_s"] <= .6 or q["t_s"]-first["t_s"] > 3.
            or any(v["id"] not in (q["id"], first["id"]) and first["t_s"] <= v["t_s"] <= q["t_s"]
                   for v in row["actions"]+row["automatic"])):
        return
    previous, current = views.get(first["id"]) or {}, views.get(q["id"]) or {}
    # Once the promotion is inserted, the second pick ends at that
    # boundary. Its outcome is checked by four independent landing frames.
    stages = [previous.get("before"), previous.get("after"), current.get("before")]
    if any(not side or not stable(side["times"]) for side in stages):
        return
    a, b, c = stages
    if not (first["t_s"]-.55 <= a["times"][0] < a["times"][-1] < first["t_s"] < b["times"][0]
            < b["times"][-1] <= c["times"][0] < c["times"][-1] < q["t_s"]
            and q["t_s"]-c["times"][0] <= .55):
        return
    known = {}
    for v in row["sightings"]:
        if first["t_s"]-2.5 <= v["t"] < q["t_s"] and v["t"] > known.get(v["slot"], {}).get("t", -1):
            known[v["slot"]] = v
    sites = [s for s, v in known.items() if v["name"] == q["name"] and "," in s]
    if len(sites) != 1:
        return
    board, = sites
    tier = known[board]["tier"]
    if (known[board]["t"] < first["t_s"]-.75
            or any(side["slots"].get(board) != tier or
                   side.get("names", {}).get(board, {}).get("name", q["name"]) != q["name"] for side in stages)):
        return

    def matching(side):
        return {k for k, v in side["slots"].items() if v == tier}

    initial = matching(a)
    gained = matching(b)-initial
    if len(gained) != 1 or matching(b) != initial | gained or matching(c) != matching(b):
        return
    hand, = gained
    if (not hand.startswith("h") or hand in a["slots"]
            or any(side.get("names", {}).get(hand, {}).get("name", q["name"]) != q["name"] for side in (b, c))
            or hand in known and known[hand]["t"] > first["t_s"] and known[hand]["name"] != q["name"]):
        return
    return dict(t=c["times"][-1], slots=sorted([board, hand]), seen={board: known[board]["t"]},
                picked=dict(id=first["id"], slot=hand, t=b["times"][-1], tier=tier))


def _hand_chain(row, views, rewards, lineage, merges, limits):
    """Both old copies were in hand before the first pick of a Reprise pair.

    The first pick may merge while the second offer is already queued.
    A third offer is not sufficient by itself. The independent hand matcher
    must locate a single surviving sprite before the second confirmation.
    """
    if not row.get("reprise"):
        return
    events = row["actions"]+row["automatic"]
    causes = {v["cause"] for v in merges.values()}
    for q, extra, grant in zip(rewards, rewards[1:], rewards[2:]):
        if not all(_confirmed(v) for v in (q, extra, grant)):
            continue
        name = q["name"]
        head, second, last = [lineage.get(v["id"], v) for v in (q, extra, grant)]
        if (head.get("parent") not in merges or head.get("reason") != "promotion"
                or second.get("parent") != head["parent"] or second.get("reason") != "reprise_extra"
                or extra["name"] != name or grant["name"] == name or limits.get(name, 3) != 3
                or q["id"] in causes or extra["id"] in causes or last.get("parent")
                or last.get("reason") not in ("unbound_chess_offer", "insufficient_copies")):
            continue
        if (any(not 0 < b["before_s"]-a["t_s"] <= .60 or a["options"] == b["options"]
                for a, b in ((q, extra), (extra, grant)))
                or grant["before_s"]-q["t_s"] > 5.
                or any(v["id"] not in (q["id"], extra["id"], grant["id"])
                       and q["t_s"] <= v["t_s"] <= grant["before_s"] for v in events)):
            continue
        side = (views.get(q["id"]) or {}).get("before")
        if (not side or not stable(side["times"])
                or not q["t_s"]-.55 <= side["times"][0] < side["times"][-1] < q["t_s"]):
            continue
        # Require the same two sites on at least two simultaneous reads.
        reads = {}
        for v in row["sightings"]:
            if v["name"] == name and q["t_s"]-3. <= v["t"] < q["t_s"]:
                reads.setdefault(v["t"], {})[v["slot"]] = v["tier"]
        times = sorted(reads)
        if (len(times) < 2 or not stable(times[-2:]) or reads[times[-2]] != reads[times[-1]]
                or len(reads[times[-1]]) != 2 or len(set(reads[times[-1]].values())) != 1):
            continue
        cards = reads[times[-1]]
        if (any(not k.startswith("h") or side["slots"].get(k) != v
                or side["names"].get(k, {}).get("name", name) != name for k, v in cards.items())
                or any(v["slot"] in cards and v["name"] != name and times[-2] <= v["t"] < q["t_s"]
                       for v in row["sightings"])):
            continue
        prior = dict(slots=sorted(cards), t=side["times"][-1], seen=dict.fromkeys(cards, times[-1]))
        proof = dict(source="reward", cause=q["id"], required=3, before=prior, after={},
                     grant=grant["id"], offer_s=grant["before_s"], selection_s=q["t_s"],
                     queued_extra=extra["id"], hand_tier=next(iter(cards.values())))
        flags = ["reward_cascade"]
        if name not in limits:
            proof["rule"] = "observed_hand"
            flags.append("missing_catalogue")
        yield event("promote", q["t_s"], extra["before_s"], extra["before_s"], name=name,
                    automatic=True, proof=proof, flags=flags)


def proposals(row, views, limits, initial=None):
    """Require an otherwise unclaimed offer. A queued pair has no verifiable internal order."""
    rewards = sorted((v for v in row["actions"] if v["action"] in ("reward", "reward_window")),
                     key=lambda v: v["before_s"])
    lineage = links(row)
    merges = {q["id"]: q["proof"] for q in row["automatic"] if q["action"] == "promote"}
    causes = {m["cause"] for m in merges.values()}
    possible = []
    for i, q in enumerate(rewards[:-1]):
        if not _confirmed(q) or limits.get(q["name"]) != 3 or q["id"] in causes:
            continue
        origin = lineage.get(q["id"], q)
        if origin.get("reason") not in ("promotion", "reprise_extra") or origin.get("parent") not in merges:
            continue
        first = grant = rewards[i+1]
        source = lineage.get(first["id"], first)
        queued = None
        if source.get("reason") == "reprise_extra":
            # The extra selection of the first promotion can already be
            # waiting when each of its two rewards itself causes a merge.
            if (not row.get("reprise") or origin["reason"] != "promotion" or i+3 >= len(rewards)
                    or source.get("parent") != origin["parent"] or not _confirmed(first)):
                continue
            other, grant = rewards[i+2:i+4]
            earlier = lineage.get(other["id"], other)
            merged = merges.get(earlier.get("parent"), {})
            if (earlier.get("reason") != "promotion" or merged.get("cause") != first["id"]
                    or merged.get("grant") != other["id"] or not _confirmed(other)
                    or other["name"] == q["name"] or first["name"] == q["name"]):
                continue
            queued = dict(parallel=earlier["parent"], offers=[other["id"], grant["id"]])
        target = lineage.get(grant["id"], grant)
        if (target.get("parent") or target.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
                or grant.get("kind_of_card") != "chess" or len(grant.get("options", ())) != 3
                or not all(grant["options"]) or grant.get("name") == q["name"]):
            continue
        chain = rewards[i:i+(4 if queued else 2)]
        ids = {v["id"] for v in chain}
        if queued:
            ids.add(queued["parallel"])
        if (any(not 0 < b["before_s"]-a["t_s"] <= .6 or a["options"] == b.get("options")
                for a, b in zip(chain, chain[1:])) or grant["before_s"]-q["t_s"] > 5.
                or any(e["id"] not in ids and q["t_s"] <= e["t_s"] <= grant["before_s"]
                       for e in row["actions"]+row["automatic"])):
            continue
        before = _pair(row, q, views)
        if not before and i and not queued:
            before = _reward_pair(row, rewards[i-1], q, views, lineage)
        if not before:
            continue
        proof = dict(source="reward", cause=q["id"], required=3, before=before, after={},
                     grant=grant["id"], offer_s=grant["before_s"], selection_s=q["t_s"])
        flags = ["reward_cascade"]
        if queued:
            proof["queued"] = queued
            flags.append("grant_order_unverified")
        possible.append(event("promote", q["t_s"], first["before_s"], first["before_s"],
                              name=q["name"], automatic=True, proof=proof, flags=flags))
    possible.extend(_hand_chain(row, views, rewards, lineage, merges, limits))
    from . import prep_pager
    possible.extend(prep_pager.proposals(row, views, rewards, lineage, limits, initial))
    counts = Counter(v["proof"]["grant"] for v in possible)
    return [v for v in possible if counts[v["proof"]["grant"]] == 1]


def groups(row):
    """Mark both original and added links as a group instead of guessing the order."""
    result = {}
    for q in row["automatic"]:
        group = q["proof"].get("queued")
        if not group:
            continue
        parents = [q["id"], group["parallel"]]
        for key in group["offers"]:
            offer = next(v for v in row["actions"] if v["id"] == key)
            result[key] = dict(parent=None, parents=parents, reason="promotion_group", offer=key,
                               started=offer["before_s"], pick=key if offer["action"] == "reward" else None,
                               parts=1)
    return result
