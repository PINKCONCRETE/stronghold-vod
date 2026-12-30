"""Relink one temporarily unplaceable unit only when a shield vacates the hand."""
from __future__ import annotations

from copy import deepcopy

from .prep_guard import proof
from .prep_paths import stable


def recover(previous, action, step, view, slots):
    """Observe an identity later. Do not assign the displacement a fictitious hand slot."""
    if (len(previous) != 2 or previous[0]["basis"] != "overflow_move" or action != "drag"
            or step["applied"] or step["basis"] != "missing_destination"):
        return
    event, swap = previous
    if (not swap["applied"] or swap.get("verb") != "swap" or swap["basis"] != "reciprocal_extra"
            or not swap["origin"].startswith("h") or "," not in swap["dest"]
            or swap.get("other") != "涤火杰西卡" or step.get("name") != swap["other"]
            or step.get("origin") != swap["origin"] or step.get("dest")
            or slots.get(swap["origin"], {}).get("ref") != swap.get("peer")):
        return
    old = event["before"][event["dest"]]
    name, tier = old["name"], old["tier"]
    if not name or tier == 4 or any(c.get("name") == name or c["ref"] == old["ref"]
                                   for row in (event["after"], swap["before"], swap["after"], slots)
                                   for c in row.values()):
        return
    a, b = swap["evidence"]["before"], swap["evidence"]["after"]
    c, d = view["before"], view["after"]
    initial = event["evidence"]["after"]["slots"]
    if (not all(stable(v["times"]) for v in (a, b, c, d))
            or not event["t_s"] < a["times"][0] < swap["t_s"] < b["times"][0]
            or d["times"][-1]-event["t_s"] > 8
            or a["slots"] not in (initial, {k: v for k, v in initial.items() if k != "h0"})
            or b["slots"] != c["slots"] or c["slots"] != d["slots"]):
        return
    orig, dest = swap["origin"], swap["dest"]
    moved = {**initial, orig: initial[dest], dest: initial[orig]}
    diff = {k for k in moved.keys() | b["slots"].keys() if moved.get(k) != b["slots"].get(k)}
    if len(diff) != 1:
        return
    back, = diff
    if (back in (orig, dest) or back in slots or not back.startswith("h") or initial.get(back) != 4
            or b["slots"].get(back) != tier or back in event["after"] or back in swap["before"]
            or any(back in v["names"] for v in (a, b, c))):
        return
    landing = d["names"].get(back)
    if (not landing or landing["name"] != name or not stable(landing["times"])
            or not set(landing["times"]).issubset(d["times"])
            or any(k != back and v["name"] == name for k, v in d["names"].items())):
        return
    shields = proof([hit for f in event["settled"]["after"] if f.get("overflow")
                     for hit in f.get("shields", []) if hit["slot"] == back and hit["t"] == f["t"]
                     and f["ranks"].get(back) == 4])
    if len(shields) < 3:
        return
    return dict(cause=event["id"], swap=swap["id"], slot=back, ref=old["ref"], name=name,
                times=landing["times"], shield=[s["t"] for s in shields], vacated=b["times"])


def restore(book, previous, match):
    card = deepcopy(previous[0]["before"][previous[0]["dest"]])
    card.pop("facing", None)
    card.pop("facing_basis", None)
    book.slots[match["slot"]] = card
    book.seen[match["slot"]] = match["times"][-1]


def validate(previous, step):
    expected = recover(previous, step["action"], step, step["evidence"], step["before"])
    if (not expected or step["overflow_return"] != expected or
            step["after"].get(expected["slot"], {}).get("ref") != expected["ref"]):
        raise ValueError("Unrelated overflow return")
    return [["溢出时的盾牌", expected["shield"][-1]], ["盾牌消失并补位", expected["vacated"][-1]],
            ["补位后小人", expected["times"][-1]]]
