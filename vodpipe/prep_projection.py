"""A merged projection is spent immediately. Its target keeps its old equipment count."""
from __future__ import annotations

from .prep_contacts import window


def release(q, gear, view, slots, data):
    from . import prep_rack as rack
    title, rule = q.get("name"), view.get("item_rule")
    if (title != "博士投影" or list(rule or []) != [5, 0] or q["proof"].get("name_frames", 0) < 3
            or gear.get("name") != title or (view.get("title") or {}).get("name", title) != title):
        return
    hover = gear.get("hover") or view.get("hover")
    if not hover or hover.get("full") or hover.get("pocket") not in (0, 1) or not hover.get("prior_name"):
        return
    slot = hover["slot"]
    unit = slots.get(slot) or {}
    start, t = window(q)
    if (not unit.get("name") or unit["name"] != hover["prior_name"] or not unit.get("ref")
            or not start <= hover["start"] < hover["t"] <= t+.04 or t-hover["t"] > .12
            or not start-1.1 < hover.get("prior_t", -1.) < start or len(unit.get("gear", [])) != hover["pocket"]
            or q.get("target_name") not in (None, unit["name"])
            or rack._target(view, slots, slot, unit["tier"], hover) != unit["name"]):
        return
    items = [(k, c) for k, c in slots.items() if k.startswith("t") and c.get("name") == title]
    if len(items) != 1:
        return
    origin, card = items[0]
    if (not card.get("golden") or not card.get("received") or not card.get("merged_from")
            or card["tier"] != 5):
        return
    first = data["before"]
    if not first or any(not v.get("shelf") or len(v["shelf"]) != 5 for v in first+data["after"]):
        return
    pre = rack._stable(first)
    if not pre or len(pre[1]) < 3 or start-pre[1][-1] > .30:
        return
    layout = first[0]["layout"]
    if layout not in (292, 543, 506) or any(f.get("layout") != layout for f in first+data["after"]):
        return
    pick = rack._pickup(layout, data["press"], start, pre[0], 5)
    if not pick or origin != f"t{pick[0]}":
        return
    old, stamps = pre
    new = list(old)
    new[pick[0]] = None
    # The panel opening just after use may hide a neighbouring plaque.
    # Require the complete post-state first and reject any positive rival.
    second = []
    for frame in data["after"]:
        costs = frame["shelf"]
        if len(costs) != 5 or any(cost is not None and cost != new[i] for i, cost in enumerate(costs)):
            return
        if costs == new:
            second.append(frame)
    post = rack._stable(second)
    if (not post or not rack._repeat(post[1], 4, .12) or post[1][0]-t > .32
            or view["before"].get("shelf") not in (None, old) or view["after"].get("shelf") not in (None, new)
            or any(view[k].get("layout") not in (None, layout) for k in ("before", "after"))):
        return
    bars = [rack._bar(part, slot) for part in (first, second)]
    if (any(not bar or bar["count"] != hover["pocket"] or bar["tier"] != unit["tier"] for bar in bars)
            or bars[0]["high"] != bars[1]["high"] or abs(bars[0]["x"]-bars[1]["x"]) > 4
            or not bars[0]["times"][-1] < start < t < bars[1]["times"][0]
            or list(rack._gains(first, second, hover))):
        return
    poses = view.get("pockets", {})
    for side in ("before", "after"):
        samples = poses.get(side, [])
        if (not rack._repeat([x["t"] for x in samples])
                or any(x["slot"] != slot or x["pose"]["top"] != unit["name"] or x["count"] != hover["pocket"]
                       for x in samples)):
            return
    early = [x["t"] for x in poses["before"] if x["pose"]["passed"] and x["pose"]["score"] >= .70
             and x["pose"]["gap"] >= .12]
    if not rack._repeat(early):
        return
    return dict(kind="projection", name=title, tier=5, origin=origin, layout=layout, press=pick[1],
                left=old, right=new, before=stamps, after=post[1], bars=bars, dest=slot,
                target=unit["name"], hover=True, merged=card["received"])


def verify(step, steps):
    hit = step.get("rack", {}).get("result", {})
    if (hit.get("kind") == "projection") != ("golden_projection" in step["flags"]):
        raise ValueError("Missing golden equipment source")
    if hit.get("kind") != "projection":
        return []
    grant = steps.get(hit["merged"])
    if (not grant or grant["basis"] != "gear_merge" or not grant["applied"] or grant["ref"] != step["ref"]
            or grant["name"] != step["name"] or grant["effective_s"] >= hit["press"][0]):
        raise ValueError("Golden equipment unrelated to the received item")
    return [["金色装备来源", grant["effective_s"]]]
