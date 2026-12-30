"""Verify a pager draw followed by a separate automatic recruitment."""
from __future__ import annotations

from .prep_actions import event
from .prep_paths import stable


def _deployed(row, view, pick, drag):
    """A single free card can wait while the second copy moves onto the board."""
    p = pick["proof"]
    t = pick["t_s"]
    if (set(pick["flags"]) != {"single_card_offer", "held_offer"} or pick["slot"] != 0
            or pick["options"] != [pick["name"]] or p.get("item") != drag["id"]
            or len(p.get("covers", [])) < 2 or p["covers"][-1] != t or not p.get("named")
            or len(p.get("zero_frames", [])) < 5 or p["zero_frames"][-1] < p["covers"][0]-.05
            or not stable(view["times"]) or not t-.55 <= view["times"][0] < view["times"][-1] < t):
        return
    move = max((v for v in row["actions"]+row["automatic"] if v["t_s"] < t),
               key=lambda v: v["t_s"], default=None)
    if (not move or move["action"] != "move" or move["flags"] or move.get("verb") != "deploy"
            or move.get("name") != pick["name"] or move["proof"].get("name_frames", 0) < 2
            or move["proof"].get("aim_frames", 0) < 2 or not 0 < t-move["t_s"] <= 1.1
            or not pick["before_s"] < move["t_s"] < move["after_s"] < p["covers"][0]
            or move["proof"]["left"] != [move["origin"]] or move["proof"]["right"] != [move["dest"]]
            or not stable(move["proof"]["slot_times"]["after"])):
        return
    dest = move["dest"]
    prior = {v["slot"]: v for v in row["sightings"] if v["name"] == pick["name"]
             and move["t_s"] < v["t"] < p["covers"][0] and "," in v["slot"]}
    if len(prior) != 1 or dest in prior:
        return
    board, = prior
    tier = prior[board]["tier"]
    if (any(view["slots"].get(k) != tier or view["names"].get(k, {}).get("name", pick["name"]) != pick["name"]
            for k in (dest, board)) or move["origin"] in view["slots"]):
        return
    return dict(board=board, peer=dest, moved=move["id"], tier=tier,
                seen={board: prior[board]["t"], dest: move["after_s"]})


def _standing(row, views, pick, drag, initial):
    """The old board copy may be occluded. Verify its instance again during replay."""
    name, t = pick["name"], pick["t_s"]
    kit = views.get(drag["id"]) or {}
    before = views[pick["id"]]["before"]
    if (not initial or t-drag["t_s"] > 3. or not kit.get("pockets") or not before["times"]
            or not 0 < t-before["times"][-1] <= .55 or any(drag["t_s"] < v["t_s"] < t
                  for v in row["actions"]+row["automatic"])):
        return
    hand = kit["pockets"]["slot"]
    boards = [k for k, c in initial.items() if "," in k and c.get("name") == name]
    if len(boards) != 1 or not hand.startswith("h"):
        return
    board, = boards
    tier = before["slots"].get(board)
    recent = [x for x in row["sightings"] if x["name"] == name and x["slot"] == hand
              and x["tier"] == tier and drag["before_s"]-.8 < x["t"] < drag["before_s"]]
    if (not tier or not stable([x["t"] for x in recent[-2:]])
            or any(v["t_s"] < t and board in (v.get("origin"), v.get("dest"))
                   for v in row["actions"] if v["action"] in ("move", "drag", "sell", "sale_window"))
            or any(not stable(kit[k]["times"]) for k in ("before", "after"))
            or any(side["slots"].get(k) != tier or side["names"].get(k, {}).get("name", name) != name
                   for side in (kit["before"], kit["after"], before) for k in (hand, board))):
        return
    return dict(board=board, peer=hand, tier=tier, seen={hand: recent[-1]["t"], board: before["times"][-1]})


def proposals(row, views, rewards, lineage, limits, initial):
    from .prep_cascade import _confirmed

    actions = {v["id"]: v for v in row["actions"]}
    causes = {v["proof"].get("cause") for v in row["automatic"]}
    for pick, grant in zip(rewards, rewards[1:]):
        drag = actions.get(pick.get("parent"))
        offer = lineage.get(grant["id"], grant)
        before = (views.get(pick["id"]) or {}).get("before")
        if (not drag or pick.get("reason") != "item_offer" or pick["action"] != "reward" or not before
                or pick.get("kind_of_card") != "chess" or limits.get(pick.get("name")) != 3
                or drag["action"] != "equip" or drag.get("name") != "寻呼模块"
                or drag["proof"].get("result") != pick["id"] or pick["id"] in causes
                or not 0 < pick["before_s"]-drag["t_s"] <= 1.2 or not _confirmed(grant)
                or not 0 < grant["before_s"]-pick["t_s"] <= .60 or grant["name"] == pick["name"]
                or pick["options"] == grant["options"] or offer.get("parent")
                or offer.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
                or any(v["id"] != pick["id"] and pick["t_s"] <= v["t_s"] <= grant["before_s"]
                       for v in row["actions"]+row["automatic"])):
            continue
        pair = (_standing(row, views, pick, drag, initial) if _confirmed(pick)
                else _deployed(row, before, pick, drag))
        if not pair:
            continue
        prior = dict(t=before["times"][-1], slots=sorted(pair["seen"]), seen=pair["seen"])
        proof = dict(source="reward", cause=pick["id"], required=3, before=prior, after={},
                     grant=grant["id"], offer_s=grant["before_s"], selection_s=pick["t_s"],
                     pager=dict(item=drag["id"], board=pair["board"], peer=pair["peer"], moved=pair.get("moved")),
                     observed_tier=pair["tier"])
        yield event("promote", pick["t_s"], grant["before_s"], grant["before_s"], name=pick["name"],
                    automatic=True, proof=proof, flags=["reward_cascade", "pager_cascade"])


def compatible(merge, steps, initial, landings):
    """The pager target and both distinct copies must still be the same instances."""
    p = merge["proof"]["pager"]
    step = steps[merge["id"]]
    use = steps.get(p["item"]) or {}
    board, peer = p["board"], p["peer"]
    sites = step["before"]
    target = board if p["moved"] else peer
    if (not use.get("applied") or use.get("basis") != "consumed" or use.get("name") != "寻呼模块"
            or use.get("dest") != target or use.get("target") != merge["name"]
            or not {board, peer} <= sites.keys() or sites[target]["ref"] != use.get("target_ref")
            or not any(v["promotion"] == merge["id"] and v["ref"] == step.get("ref")
                       and v["slot"] == board and v["t"] > merge["t_s"] for v in landings)):
        return False
    if p["moved"]:
        move = steps[p["moved"]]
        return (move["applied"] and move.get("dest") == peer and move.get("verb") == "deploy"
                and move.get("ref") == sites[peer]["ref"] and move.get("name") == merge["name"])
    return initial.get(board, {}).get("ref") == sites[board]["ref"]
