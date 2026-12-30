"""Equipment placed while the target sprite is landing or covered by an effect."""
from __future__ import annotations

from .prep_contacts import window
from .prep_targets import locate


def tail(samples, q):
    """A short active pocket can corroborate a gain on a just-moved unit."""
    a, z = window(q)
    if (not samples or any(x.get("full") or not max(z-.34, a-.018) <= x["t"] <= z+.045 for x in samples)
            or [x["t"] for x in samples] != sorted({x["t"] for x in samples})):
        return
    hits = [x for x in samples if x["score"] >= .80 and x["t"] >= z-.16]
    if (len(hits) < 3 or z-hits[-1]["t"] > .08 or hits[-1]["t"]-hits[0]["t"] < .06
            or max(x["score"] for x in hits) < .86 or any(b["t"]-a["t"] > .055 for a, b in zip(hits, hits[1:]))
            or any(max(x[k] for x in hits)-min(x[k] for x in hits) > 3 for k in ("x", "y"))):
        return
    cell = locate(hits[-1]["x"], hits[-1]["y"])
    if cell and all(locate(x["x"], x["y"]) == cell for x in hits):
        return dict(slot=cell[0], pocket=cell[1], high=cell[2], full=False, start=hits[0]["t"], t=hits[-1]["t"])


def _recent(previous, start, slot, card):
    if (not previous or previous["action"] not in ("move", "drag") or not previous["applied"]
            or previous.get("verb") not in ("deploy", "move", "swap", "reorder", "retreat")
            or previous.get("dest") != slot or previous.get("ref") != card["ref"]
            or previous.get("name") != card["name"] or previous["after"].get(slot) != card
            or not 0 < start-previous["t_s"] <= 1.1
            or {"pointer_conflict", "panel_conflict"} & set(previous["flags"])):
        return
    return dict(id=previous["id"], t=previous["t_s"], ref=card["ref"])


def after_merge(q, view, slots, pairs, info, hover, gain, previous):
    """A promoted instance is already bound to its landing before the next drag."""
    from . import prep_rack as rack

    slot, pre, post = gain
    start, end = window(q)
    unit = slots[slot]
    if (not previous or previous["action"] != "promote" or not previous.get("applied")
            or not unit.get("elite") or unit.get("promotion") != previous["id"] or unit.get("gear")
            or unit.get("ref") != previous.get("ref") or previous.get("name") != unit.get("name")
            or previous.get("basis") != "merge" or not 0 < start-previous["t_s"] <= 1.
            or not any(v["slot"] == slot for v in previous["sources"]) or not hover or hover.get("full")
            or hover["slot"] != slot or hover["pocket"] != 0 or pre["count"] or post["count"] != 1
            or not start-.018 <= hover["start"] <= hover["t"]-.055 or not -.045 <= end-hover["t"] <= .095
            or q["proof"].get("name_frames", 0) < 3 or min(len(pre["times"]), len(post["times"])) < 3
            or not previous["t_s"] < pre["times"][0] < pre["times"][-1] < start < end < post["times"][0]):
        return
    i = int(info["origin"][1:])
    if (info["left"] != info["right"] or None in info["left"]
            or info["left"].count(info["tier"]) != 1
            or not rack._unchanged(pairs, [k for k in range(5) if k != i])
            or any(p["icons"][i][i][0] > .80 or p["icons"][i][i][1] < 15 for p in pairs)):
        return
    before = (view.get("pockets") or {}).get("before", [])
    if (len(before) < 3 or not rack._repeat([f["t"] for f in before])
            or any(f["slot"] != slot or f["tier"] != pre["tier"] or f["count"] != 0
                   or not previous["t_s"] < f["t"] < start or f["pose"]["top"] != unit["name"] for f in before)):
        return
    hits = [f["t"] for f in before if f["pose"]["passed"] and f["pose"]["score"] >= .60
            and f["pose"]["gap"] >= .12]
    if not hits:
        return
    source = dict(id=previous["id"], t=previous["t_s"], ref=unit["ref"])
    proof = dict(prior=source, promotion_pose=hits, pocket=hover["t"], ref=unit["ref"])
    return dict(info, kind="gain", dest=slot, target=unit["name"], bars=[pre, post], hover=True, contact=proof)


def corroborate(q, view, slots, data, info, hover, gains, previous):
    from . import prep_rack as rack

    i = int(info["origin"][1:])
    old, new = info["left"], info["right"]
    if (len(gains) > 1 or len(data["pairs"]) != 2 or not all(
            old[x] == new[x] for x in range(5) if x != i) or old[i] == new[i] or new[i] and None in old):
        return
    start, end = window(q)
    partial = not hover
    hover = hover or tail(view.get("pocket_tail"), q)
    if (not hover or hover.get("full") or hover["pocket"] not in (0, 1)
            or not {"t", "start"}.issubset(hover)
            or not start-.018 <= hover["start"] <= hover["t"]-.055
            or not -.045 <= end-hover["t"] <= .095):
        return
    slot, count = hover["slot"], hover["pocket"]
    card = slots.get(slot, {})
    if (not card.get("ref") or not card.get("name")
            or gains and gains[0][0] != slot):
        return
    a, b = [[x for x in data[side] if x["t"] in info[side] and slot in x["units"]]
            for side in ("before", "after")]
    post = rack._bar(b, slot)
    if (not post or post["count"] != count+1 or len(post["times"]) < 4
            or post["times"][-1]-post["times"][0] < .09
            or post["tier"] != card["tier"] or hover.get("high", post["high"]) != post["high"]):
        return
    target = rack._target(view, slots, slot, post["tier"], hover)
    if not target or q.get("target_name") not in (None, target):
        return
    # The newly visible bar must stay anchored to the same rank plaque.
    bars = [x["units"][slot] for x in b if x["t"] in post["times"]]
    if (min(x["score"] for x in bars) < .78 or max(x["score"] for x in bars) < .80
            or not all(len(x.get("offset", [])) == 2 for x in bars)
            or any(max(x["offset"][d] for x in bars)-min(x["offset"][d] for x in bars) > 2 for d in (0, 1))):
        return
    prior = _recent(previous, start, slot, card)
    pose = rack._poses(view, slot, target)
    sprite = rack._same_unit(data["pairs"], slot, True)
    if not (prior or pose or sprite) or partial and not (prior and gains):
        return
    samples = [f["units"][slot] for f in a]
    times = [f["t"] for f in a]
    if (not rack._repeat(times) or any(
            v["tier"] != post["tier"] or v["high"] != post["high"] or abs(v["x"]-post["x"]) > 3
            for v in samples)):
        return
    gap = len(card.get("gear", [])) != count
    if gap:
        # The old equipment may have left during a round transition.
        # Re-anchor only the current count. This does not identify a
        # removal, automatic merge, or the destination of the old item.
        poses = [f for f in view.get("pockets", {}).get("after", []) if f["slot"] == slot
                 and f["count"] == 1 and f["pose"]["top"] == target and f["pose"]["score"] >= .58
                 and f["pose"]["gap"] >= .06 and f["t"] in view["after"]["times"]
                 and post["times"][0] <= f["t"] <= post["times"][-1]]
        if (count != 0 or len(card.get("gear", [])) != 1 or partial or not prior or not gains or new[i]
                or len(samples) < 3 or not rack._repeat(times, 3, .16)
                or any(v["count"] != 0 or v["score"] >= .42 for v in samples)
                or not rack._repeat([v["t"] for v in poses])
                or not any(v["pose"]["passed"] for v in poses)):
            return
    if count == 0:
        if (any(v["count"] not in (0, None) or v["score"] >= .71 for v in samples)
                or not any(v["count"] == 0 for v in samples) and not (sprite and pose and len(samples) >= 3)):
            return
    else:
        # A moving pointer may obscure one of the two segments. An isolated
        # pre-drag read needs the known equipment, title and sprite as well.
        valid = [t for v, t in zip(samples, times) if v["count"] == 1 and v["score"] >= .78]
        if any(v["count"] == 2 for v in samples) or not valid:
            return
        if len(valid) < 3 and not (pose and hover.get("prior_name") == target and card["gear"][0]):
            return
        times = valid
    pre = dict(tier=card["tier"], count=count, high=post["high"], x=samples[-1]["x"], times=times)
    proof = dict(prior=prior, pose=pose, sprite=sprite, partial=partial, pocket=hover["t"], ref=card["ref"])
    if gap:
        proof["new_baseline"] = [f["t"] for f in poses]
    return dict(info, kind="gain", dest=slot, target=target, bars=[pre, post], hover=True, contact=proof)
