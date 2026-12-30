"""Check a sale-triggered random draw against its visible three-copy consolidation."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from .io import load
from .prep_actions import event
from .prep_cascade import _confirmed
from .prep_contacts import window
from .prep_paths import stable

EFFECT = "SERVER_MOST_BOND"


def catalogue(chess):
    """Only enable the rule when the local version defines the seller's ability."""
    folder = Path(chess).parent
    if not all((folder / part).is_file() for part in ("garrisons.json", "bonds.json")):
        return {}, {}
    traits = json.loads(load(folder / "garrisons.json"))
    board = {k for k, v in json.loads(load(folder / "bonds.json")).items() if v.get("countMode") == "BOARD"}
    sellers, units = {}, {}
    for code, card in json.loads(load(chess)).items():
        name = card.get("name")
        if not name or card.get("isGolden") or not card.get("visible") or card.get("isHidden"):
            continue
        units[name] = dict(tier=card["tier"], bonds=[v for v in card.get("bonds", []) if v in board])
        for key in card.get("garrisonIds", []):
            rule = traits.get(key) or {}
            if (rule.get("eventType") == "SERVER_CHESS_SOLD" and rule.get("effectKey") == EFFECT
                    and code in rule.get("owners", [])):
                sellers[name] = EFFECT
    return sellers, units


def _offer(row, sale):
    t = sale["t_s"]
    offers = [v for v in row["actions"] if v["action"] in ("reward", "reward_window")
              and 0 < v["before_s"]-t <= .62]
    if len(offers) != 1:
        return
    q, = offers
    if (not _confirmed(q) or q.get("parent") or q.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
            or any(e["id"] not in (q["id"], sale["id"]) and t <= window(e)[0] <= q["t_s"]
                   for e in row["actions"]+row["automatic"])):
        return
    return q


def _signals(row, q, view):
    p, s, t = q["proof"], q.get("origin"), q["t_s"]
    check = (view or {}).get("exit")
    offer = _offer(row, q)
    if (not check or not offer or q["action"] != "sell" or not s or not s.startswith("h")
            or len(p.get("panels", [])) < 2 or p["right"] != [s] or len(p["left"]) != 3 or s not in p["left"]
            or not p.get("from_pose") or p["gold"]-p["old_gold"] != 1 or p.get("grouped") != 1):
        return
    pre, post = check["before"]["slots"], check["after"]["slots"]
    pair = sorted(pre.keys()-post.keys())
    if (s not in post or len(pair) != 2 or set(p["left"]) != {*pair, s} or pre.get(s) == post[s]
            or not all(k.startswith("h") and pre[k] == post[s] for k in pair)
            or any(post[k] != pre.get(k) for k in post if k != s)
            or sum(k.startswith("h") for k in pre) != 10):
        return
    start, end = p["panels"][0]-.56, min(offer["t_s"], t+2.)
    poses = [v for v in row["sightings"] if start < v["start"] <= v["t"] < end and v["hits"] >= 2]
    prior = {}
    for k in pair:
        peers = [v for v in poses if v["slot"] == k and v["tier"] == post[s] and v["t"] < p["panels"][0]
                 and v["best"] >= .73]
        if len(peers) < 2 or len({v["name"] for v in peers}) != 1 or not stable([v["t"] for v in peers[-2:]]):
            return
        prior[k] = peers[-1]
    name = prior[pair[0]]["name"]
    if name == q["name"] or prior[pair[1]]["name"] != name:
        return
    after = [v for v in poses if v["slot"] == s and v["start"] >= offer["before_s"]]
    if (len(after) < 2 or any(v["name"] != name or v["tier"] != post[s] for v in after)
            or not stable([v["t"] for v in after[:2]]) or min(v["best"] for v in after[:2]) < .69
            or any(v["start"] > t and (v["slot"] in pair or v["name"] == name and v["slot"] != s)
                   for v in poses)):
        return
    lineup = {}
    for k in pre:
        if "," not in k:
            continue
        seen = [v for v in poses if v["slot"] == k and v["tier"] == pre[k]]
        if len(seen) < 2 or len({v["name"] for v in seen}) != 1:
            return
        lineup[k] = seen[-1]["name"]
    return dict(tier=post[s], name=name, lineup=lineup, grant=offer["id"], offer=offer["before_s"],
                old={k: v["t"] for k, v in prior.items()}, seen=[v["t"] for v in after[:2]])


def context(row, q, view, samples, rules):
    sellers, units = rules
    if q["action"] != "sell" or q.get("name") not in sellers:
        return
    hit = _signals(row, q, view)
    if not hit:
        return
    times = [v for v in samples if q["t_s"]-.4 <= v["t"] <= hit["offer"]+.5 and v.get("level")]
    needed = {hit["name"], *hit["lineup"].values()}
    if needed <= units.keys() and times:
        return dict(effect=sellers[q["name"]], seller=q["name"], units={k: units[k] for k in sorted(needed)},
                    levels=[[v["t"], v["level"]] for v in times])


def proposal(row, q, view, limits):
    rule = (view or {}).get("sale_grant")
    if not rule or rule["effect"] != EFFECT or rule["seller"] != q.get("name"):
        return
    hit = _signals(row, q, view)
    if not hit or limits.get(hit["name"]) != 3 or not hit["lineup"]:
        return
    levels, units = rule["levels"], rule["units"]
    name, t = hit["name"], q["t_s"]
    if (len({lv for _, lv in levels}) != 1 or len(levels) < 4 or not levels[0][0] < t < levels[-1][0]
            or not t-.4 <= levels[0][0] or levels[-1][0] > hit["offer"]+.5
            or [k for k, _ in levels] != sorted({k for k, _ in levels})
            or not hit["tier"] == units[name]["tier"] <= levels[0][1] <= 6):
        return
    counts = Counter(bond for op in set(hit["lineup"].values()) for bond in units[op]["bonds"])
    matching = sorted(b for b in units[name]["bonds"] if counts and counts[b] == max(counts.values()))
    if not matching:
        return
    before = dict(t=max(hit["old"].values()), slots=sorted(hit["old"]), seen=hit["old"])
    after = dict(t=hit["seen"][0], slots=[q["origin"]], times=hit["seen"])
    detail = dict(seller=q["name"], level=levels[0][1], bonds=matching, lineup=hit["lineup"])
    proof = dict(source="sell", cause=q["id"], required=3, grant=hit["grant"], offer_s=hit["offer"],
                 before=before, after=after, observed_tier=hit["tier"], sale_draw=detail)
    return event("promote", t, hit["offer"], hit["seen"][-1], name=name, automatic=True,
                 proof=proof, flags=["sale_draw_inferred"])


def corroborated(merge, steps, landings):
    p = merge["proof"]
    sale, elite = steps[p["cause"]], steps[merge["id"]]
    lineup = p["sale_draw"]["lineup"]
    slot, = p["after"]["slots"]
    original = sale["before"].get(slot, {})
    return (sale["applied"] and sale["basis"] == "sale_overlap" and sale["origin"] == slot
            and sale.get("ref") == original.get("ref") and sale["name"] == p["sale_draw"]["seller"]
            and slot not in sale["after"] and not original.get("elite")
            and {k: v.get("name") for k, v in sale["before"].items() if "," in k} == lineup
            and all(sale["after"].get(k) == elite["before"].get(k) for k in p["before"]["slots"])
            and any(v["promotion"] == merge["id"] and v["slot"] == slot and v["basis"] == "pose"
                    and v["ref"] == elite.get("ref") and v["t"] in p["after"]["times"] for v in landings))


def followup_limit(events, i, limit):
    """A sale may itself cause a merge. Read its refill only until the next independent action."""
    if events[i]["action"] == "sell" and i+2 < len(events):
        proof = events[i+1]["proof"]
        if proof.get("sale_draw") and proof["cause"] == events[i]["id"] and proof["grant"] == events[i+2]["id"]:
            return window(events[i+2])[0]
    return limit
