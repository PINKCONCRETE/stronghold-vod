"""A one-use radio can supply a third copy when the first bond has a single visible operator."""
from __future__ import annotations

from collections import defaultdict
import json

from .io import load
from .prep_actions import event
from .prep_cascade import _confirmed
from .prep_contacts import window
from .prep_paths import stable
from .prep_tray_layout import pitch

RADIO = "简易通讯机"


def singletons(chess):
    """All visible base operators sharing the bond count, even as a secondary bond."""
    rows = [v for v in json.loads(load(chess)).values() if v.get("visible") and not v.get("isHidden")
            and not v.get("isGolden") and v.get("bonds") and v.get("name")]
    members = defaultdict(set)
    for v in rows:
        for label in v["bonds"]:
            members[label].add(v["name"])
    return {v["name"]: dict(bond=v["bonds"][0], tier=v["tier"]) for v in rows
            if len(members[v["bonds"][0]]) == 1 and v.get("upgradeNum") == 3 and v.get("upgradeChessId")}


def plan(row, q, gear, view, unique):
    h = gear.get("hover") or {}
    slot, name = h.get("slot"), h.get("prior_name")
    if (not unique or not unique.get("bond") or not unique.get("tier") or not name
            or q.get("name") != RADIO or q["action"] != "item_drag" or gear.get("name") != RADIO
            or q["proof"].get("name_frames", 0) < 3 or set(q["flags"])-{"item_result_unseen"}
            or not view or list(view.get("item_rule") or ()) != [2, 0] or not slot or not slot.startswith("h")
            or gear.get("dialog") or h.get("full") or h.get("pocket") not in (0, 1)
            or q.get("target_name") not in (None, name) or not 0 <= q["t_s"]-h["t"] <= .12
            or not window(q)[0]-.02 <= h["start"] <= h["t"]-.05):
        return
    a, b = view["before"], view["after"]
    if (not stable(a["times"]) or not stable(b["times"]) or not a["layout"] or a["layout"] != b["layout"]
            or not a["times"][-1] < window(q)[0] <= q["t_s"] < b["times"][0] < b["times"][-1] < q["t_s"]+.65
            or not a["shelf"] or not b["shelf"] or len(a["shelf"]) != 5 or len(b["shelf"]) != 5
            or a["slots"].get(slot) != unique["tier"] or len(a["slots"]) < 4):
        return
    spent = [i for i, (x, y) in enumerate(zip(a["shelf"], b["shelf"])) if x != y]
    removed = a["slots"].keys()-b["slots"].keys()
    if (len(spent) != 1 or a["shelf"][spent[0]] != 2 or len(removed) != 1
            or not b["slots"].items() < a["slots"].items()):
        return
    lost, = removed
    if not lost.startswith("h") or a["slots"][lost] != unique["tier"]:
        return
    prior = [v["slot"] for v in row["sightings"] if v["name"] == name and v["tier"] == unique["tier"]
             and v["t"] == h.get("prior_t") and 0 < window(q)[0]-v["t"] <= .55]
    fresh = None
    if slot not in prior:
        return
    if slot == lost:
        if len(prior) != 2:
            return
        keep = next((k for k in prior if "," in k), None)
        if not keep:
            return
    else:
        # A newly received second card is translucent. Its specific receipt
        # must still be present in the queue when the radio is consumed.
        keep = slot
        earlier = [v for v in row["actions"]+row["automatic"] if v["t_s"] < window(q)[0]]
        last = max(earlier, key=lambda v: v["t_s"], default=None)
        if (not last or not _confirmed(last) or last["name"] != name or window(q)[0]-last["t_s"] > .65
                or set(prior)-{lost, keep}):
            return
        fresh = last["id"]
    if (b["slots"].get(keep) != unique["tier"] or any(
            side["names"].get(k, {}).get("name", name) != name for k in (lost, keep) for side in (a, b))):
        return
    following = [v for v in row["actions"]+row["automatic"] if v["t_s"] > q["t_s"]]
    grant = min(following, key=lambda v: v["t_s"], default=None)
    if (not grant or not _confirmed(grant) or not 0 < grant["before_s"]-q["t_s"] <= .60
            or grant.get("parent") or grant.get("reason") not in ("unbound_chess_offer", "insufficient_copies")
            or grant["t_s"]-q["t_s"] < 1.55 or any(
                v["proof"].get("grant") == grant["id"] or v["proof"].get("cause") == q["id"]
                for v in row["automatic"])):
        return
    return dict(slot=slot, name=name, lost=lost, keep=keep, unique=unique, index=spent[0], fresh_id=fresh,
                grant=grant["id"], start=grant["before_s"], end=grant["t_s"], earned=None)


def proposal(row, q, gear, view, evidence, limits):
    """No inferred draw from the item alone. Require two simultaneous sites and the single survivor."""
    from .prep_copier import _strong

    c = evidence
    plan_data = plan(row, q, gear, view, c.get("unique"))
    if not plan_data or any(c.get(k) != v for k, v in plan_data.items()) or limits.get(c["name"]) != 3:
        return
    a, b = c["before"], c["after"]
    left, right = ([x["t"] for x in group] for group in (a, b))
    name, src, keep, lost, tier = c["name"], c["slot"], c["keep"], c["lost"], c["unique"]["tier"]
    if (len(a) < 3 or len(b) < 6 or c["tier"] != tier or not stable(left)
            or left+right != sorted(set(left+right))
            or not window(q)[0]-.4 <= left[0] < left[-1] < window(q)[0]
            or not q["t_s"] < right[0] < right[-1] < c["end"]
            or any(v["layout"] != view["before"]["layout"] or v["slots"].get(keep) != tier for v in a+b)
            or any(v["shelf"] != view["before"]["shelf"] or v["slots"].get(lost) != tier for v in a)
            or any(v["shelf"] != view["after"]["shelf"] or lost in v["slots"] for v in b)):
        return
    for k in {src, keep}:
        hits = c["poses"].get(k, [])
        if [v["t"] for v in hits] != left or not _strong(hits, name):
            return
    # Wait out the merge animation and require a separate set of pose votes.
    later = [t for t in right if q["t_s"]+.66 <= t < q["t_s"]+1.45]
    votes = c["return_pose"]
    if (len(later) < 5 or [v["t"] for v in votes] != later or later[0] >= q["t_s"]+.80
            or any(v["passed"] and v["top"] != name for v in votes)):
        return
    times = [v["t"] for v in votes if v["t"] >= q["t_s"]+.87 and v["passed"] and v["top"] == name
             and v["gap"] >= .08 and v["score"] >= .60]
    if (len(times) < 3 or not stable(times) or times[-1]-times[0] < .15
            or any(y-x > .17 for x, y in zip(times, times[1:]))
            or not any(v["t"] in times and v["score"] >= .68 and v["gap"] >= .12 for v in votes)):
        return
    proof = dict(source="item_drag", item=RADIO, cause=q["id"], radio_s=q["t_s"], grant=c["grant"],
                 offer_s=c["start"], required=3, observed_tier=tier, bond=c["unique"]["bond"],
                 before=dict(slots=sorted([keep, lost]), t=left[-1]), after=dict(slots=[keep], t=times[-1], times=times))
    return event("promote", q["t_s"], later[0], times[-1], name=name, automatic=True, proof=proof,
                 flags=["radio_draw_inferred"])


def apply(q, view, book):
    c = view["radio"]
    src = f't{c["index"]}'
    item = book.slots.get(src, {})
    target = book.slots.get(c["slot"], {})
    normal = {k for k, v in book.slots.items() if v.get("name") == c["name"] and not v.get("elite")}
    if (q.get("name") != RADIO or book.items.get(RADIO) != 2 or item.get("name") != RADIO
            or item.get("tier") != 2 or item.get("golden") or not item.get("received")
            or normal != {c["keep"], c["lost"]} or not target.get("ref")
            or any(book.slots[k]["tier"] != c["tier"] for k in normal)
            or c["fresh_id"] and book.slots[c["lost"]].get("received") != c["fresh_id"]):
        return
    layout = view["before"]["layout"]
    loadout = dict(supported=True, target=c["name"], slot=c["slot"], item_tier=2,
                   removed_x=layout+pitch(layout)*c["index"], consumable=True)
    outcome = book.equip(dict(q, target_name=c["name"]), dict(loadout=loadout), view, q["t_s"])
    if outcome["applied"]:
        outcome["flags"].append("radio_spent")
        outcome["effective_s"] = view["after"]["times"][1]
    return outcome


def verify(merge, cause):
    c = (cause.get("evidence") or {}).get("radio")
    if not c or "radio_spent" not in cause["flags"]:
        raise ValueError("Missing radio evidence")
    src = f't{c["index"]}'
    item = cause["before"].get(src, {})
    target = cause["before"].get(c["slot"], {})
    new_tier = cause["evidence"]["after"]["shelf"][c["index"]]
    refill = cause["after"].get(src)
    if (not item.get("received") or item.get("name") != RADIO or item.get("tier") != 2 or item.get("golden")
            or item.get("ref") != cause["ref"] or src != cause["origin"]
            or any(v["ref"] == item["ref"] for v in cause["after"].values())
            or bool(refill) != bool(new_tier)
            or refill and (refill["tier"] != new_tier or not refill.get("ref")
                           or any(v["ref"] == refill["ref"] for v in cause["before"].values()))
            or cause["dest"] != c["slot"] or cause["target_ref"] != target.get("ref")
            or target.get("elite") or cause["after"].get(c["slot"]) != target
            or cause["effective_s"] != cause["evidence"]["after"]["times"][1]
            or not cause["t_s"] < cause["effective_s"] < merge["t_s"]
            or c["fresh_id"] and cause["before"].get(c["lost"], {}).get("received") != c["fresh_id"]):
        raise ValueError("Unconfirmed radio consumption or reward receipt")
