"""Use only time-aligned observations between consecutive preparation contacts."""
from __future__ import annotations

from .prep_contacts import window
from .prep_paths import stable


def adjoining(q, view, previous):
    """A rapid second drag can share its only visible frame with the first landing."""
    if (not previous or not view or q["action"] != "drag" or not q.get("dest")
            or not q.get("name") or q["proof"].get("name_frames", 0) < 2):
        return view
    ident, last = previous
    pre = view["before"]
    times = last["times"]
    if (len(pre["times"]) != 1 or not stable(times) or pre["times"][0] != times[-1]
            or not 0 < window(q)[0]-times[0] <= .45 or last["slots"] != pre["slots"]
            or len(pre["slots"]) < 2 or q["dest"] not in pre["slots"]
            or not stable(view["after"]["times"])):
        return view
    for k, v in pre["names"].items():
        if k in last["names"] and last["names"][k]["name"] != v["name"]:
            return view
    # Reuse only the badge map. Names, arrows, pockets and the individual
    # contact remain the original reads, independent of the previous play.
    return dict(view, before=dict(pre, times=times), shared=dict(previous=ident, t=times[-1]))


def reward_before_sale(q, view, sale, sale_view):
    """The short sale's before frames may also show the newly received card."""
    panel = sale.get("proof", {})
    if (q["action"] != "reward" or q.get("kind_of_card") != "chess" or not q.get("name")
            or sale["action"] != "sell" or panel.get("quick", {}).get("reward") != q["id"]
            or not panel.get("panels") or not sale_view or not stable(view["before"]["times"])):
        return
    left, right = view["before"], sale_view["before"]
    if (not stable(right["times"]) or not q["t_s"] < right["times"][0] < right["times"][-1] < panel["panels"][0]
            or not 0 < sale["t_s"]-q["t_s"] <= 1. or left["times"][-1] >= q["t_s"]):
        return
    a = {k: v for k, v in left["slots"].items() if k.startswith("h")}
    b = {k: v for k, v in right["slots"].items() if k.startswith("h")}
    slot = sale["origin"]
    if (len(a) >= 3 and b.keys()-a.keys() == {slot} and a.items() <= b.items()
            and a == sale_view["after"]["slots"] and slot not in right["names"]):
        return dict(view, after=right, receipt_at_sale=sale["id"])


def landings(row, samples):
    """A reward panel can outlast the normal short-lived merge observation."""
    result = {}
    for q in row["automatic"]:
        proof = q["proof"]
        if q["action"] != "promote" or proof.get("after") or "possible_sale" in q["flags"]:
            continue
        start = q["t_s"]
        sites = set((proof.get("before") or {}).get("slots", []))
        if len(sites) != proof["required"]-1 or len(sites) < 2 or not any("," in s for s in sites):
            continue
        end = min([window(e)[0] for e in row["actions"]+row["automatic"]
                   if e["t_s"] > start] + [row["t"], start+1.65])
        # On a cascade the preceding selection is already confirmed. The
        # animation may have begun before the first frame of the new offer.
        delay = .16 if "selection_s" in proof and start-proof["selection_s"] >= .16 else .32
        observed = [v for v in samples if start+delay <= v["t"] < end-.04]
        if not observed or any(v["mode"] != "open" or v.get("drag") or not v.get("shop") for v in observed):
            continue
        visible = [v for v in observed if v.get("slots")]
        if len(visible) < 4:
            continue
        times = [v["t"] for v in visible[:4]]
        if times[-1]-times[0] < .45 or any(b-a > .33 for a, b in zip(times, times[1:])):
            continue
        frames = [v["slots"] for v in visible[:4]]
        if any(len(f) < 3 for f in frames):
            continue
        # Four distinct frames, with every source except the same board tile
        # absent and an independently stable backdrop. No use of the opening.
        remaining = sites & set().union(*(set(f) for f in frames))
        if len(remaining) != 1:
            continue
        slot, = remaining
        if ("," not in slot or not all(slot in f and f[slot][2] >= .78 for f in frames)
                or any(abs(f[slot][1]-frames[0][slot][1]) > 3 for f in frames)
                or len({(f[slot][0], *f[slot][3:]) for f in frames}) != 1):
            continue
        anchors = [s for s in frames[0] if s not in sites and all(
            s in f and f[s][0] == frames[0][s][0] and f[s][2] >= .73 for f in frames)]
        if len(anchors) < 2 or any(s.startswith("h") for s in sites) and not any(
                s.startswith("h") for s in anchors):
            continue
        result[q["id"]] = dict(slot=slot, times=times, tier=frames[0][slot][0], sites=sorted(sites),
                               anchors=sorted(anchors))
    return result


def settle(book, q, proof):
    name = q["name"]
    pending = book.pending.get(name)
    hand = proof.get("hand_match")
    if (not pending or pending["card"]["promotion"] != q["id"]
            or pending["card"]["tier"] != proof["tier"] or set(proof["sites"]) != set(pending["sites"])
            or proof["slot"] in book.slots or not hand and proof["slot"] not in pending["sites"]
            or proof["slot"] in pending.get("existing", ())
            or pending["t"] != q["t_s"]):
        return
    times = proof["times"]
    matched = hand or proof.get("copy_pose")
    book.settle(name, proof["slot"], times[-1], times, "pose" if matched else "reward_plaques")
    book.landings[-1]["proof"] = proof
