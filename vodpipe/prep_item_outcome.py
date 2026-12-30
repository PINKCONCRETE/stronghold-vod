"""Resolve an isolated drag from its own pixels, without assuming an item source."""
from __future__ import annotations

from . import prep_drag_title, prep_equip_chain, prep_item_currency as coins, prep_item_dialog as dialog
from . import prep_item_window as motion, prep_source_signals as signals
from .prep_contacts import window

COIN = "盟约之币"


def title(q, gear, view, header):
    if (q["action"] != "item_drag" or not gear or not view or gear["id"] != q["id"]
            or gear.get("reorder") or (gear.get("loadout") or {}).get("supported")
            or set(q["flags"])-{"unknown_name", "brief_name", "item_result_unseen"}
            or "target_conflict" in gear.get("flags", [])):
        return
    panel = view.get("title") or {}
    names = {v for v in (q.get("name"), gear.get("name"), panel.get("name")) if v}
    if header:
        hint = prep_drag_title.hint(q, dict(flags=[]), header)
        if not hint or names:
            return
        return hint["name"], hint["times"], "header"
    if len(names) != 1:
        return
    name, = names
    if panel:
        return name, [h["t"] for h in panel["hits"]], "panel"
    times = q["proof"].get("name_times", [])
    if (q.get("name") == gear.get("name") == name and len(times) == q["proof"].get("name_frames")
            and len(times) >= (1 if name == COIN else 2)):
        return name, times, "trace"


def _aim(q, gear, view, data, info, before):
    seen = signals.prompt(data, info)
    hover = gear.get("hover")
    if info["name"] == COIN and not data.get("dialog"):
        hit = coins.bench(data, q)
        if not hit or seen and (seen["slot"] != hit["slot"] or seen["full"]):
            return
    else:
        hit = seen
    if not hit or hover and any(hit[k] != hover[k] for k in ("slot", "full", "pocket")):
        return
    slot = hit["slot"]
    unit = before.get(slot, {})
    name = unit.get("name")
    if (not name or not unit.get("ref") or q.get("dest") not in (None, slot)
            or q.get("target_name") not in (None, name)
            or (hover or {}).get("prior_name") not in (None, name)
            or any(view[key]["names"].get(slot, {}).get("name") not in (None, name)
                   or view[key].get("slots", {}).get(slot) not in (None, unit["tier"])
                   for key in ("before", "after"))):
        return
    old, new = [signals.bars(data[k], slot) for k in ("before", "after")]
    if (not old or not new or old["high"] != new["high"]
            or not old["tier"] == new["tier"] == unit["tier"]
            or hit["full"] != (old["count"] == 2)
            or not hit["full"] and hit["pocket"] != old["count"]):
        return
    return dict(hover=hit, target=name, target_ref=unit["ref"], bars=[old, new])


def _order(data, info, before, i, drop):
    dest, times = drop
    left, right = info["left"], info["right"]
    if (i == dest or left[dest] or right[i] or right[dest] != info["tier"]
            or f"t{dest}" in before or not before.get(info["origin"], {}).get("ref")
            or not motion.peers(data, info, i, dest) or signals.competing_gain(data, before)
            or any(p["icons"][i][i][1] < 24 or p["icons"][dest][dest][1] < 24 for p in data["pairs"])):
        return
    return dict(info, kind="order", dest=f"t{dest}", drop=times)


def _steady(data, info, before, i, drop, aim, hover):
    if (info["left"] != info["right"] or signals.competing_gain(data, before)
            or any(p["icons"][i][i][0] < .65 or p.get("shapes") and p["shapes"][i][i] < .70
                   for p in data["pairs"])):
        return
    if drop and drop[0] == i and not aim and not hover:
        return dict(info, kind="steady", drop=drop[1])
    if not aim:
        return
    hit = aim["hover"]
    slot = hit["slot"]
    old, new = aim["bars"]
    if (old["count"] != new["count"] or len(before[slot].get("gear", [])) != old["count"]
            or not hover and not info.get("dialog") or not hit["full"] and len(hit["times"]) < 3
            or any(p["units"].get(slot, [0])[0] < .75 for p in data["pairs"])):
        return
    return dict(info, kind="steady", **aim)


def _gain(q, data, info, before, i, aim, prior):
    hit, (old, new) = aim["hover"], aim["bars"]
    slot = hit["slot"]
    if (hit["full"] or len(hit["times"]) < 3 or hit["score"] < .86
            or q["t_s"]-hit["times"][-1] > .105 or old["count"]+1 != new["count"]
            or signals.competing_gain(data, before, slot)):
        return
    scores = [p["units"].get(slot, [0])[0] for p in data["pairs"]]
    # A moving sprite can be obscured by the effect. Require an independent
    # landing by this instance, or a stable bar and matching portrait pair.
    landing = prep_equip_chain._recent(prior, info["held"][0], slot, before[slot])
    if ((min(scores) < .35 or max(scores) < .62) and
            (not landing or len(hit["times"]) < 5 or min(old["hits"], new["hits"]) < 6)):
        return
    if old["high"] != hit["high"] and min(scores) < .9:
        return
    same = info["right"][i] == info["tier"]
    if same:
        if (info["left"].count(info["tier"]) != 1 or min(scores) < .85 or len(hit["times"]) < 4
                or min(old["hits"], new["hits"]) < 6 or not before.get(info["origin"])):
            return
    elif any(p["icons"][i][i][1] < 22 for p in data["pairs"]):
        return
    gap = len(before[slot].get("gear", [])) != old["count"]
    if gap and (min(old["hits"], new["hits"]) < 6 or len(hit["times"]) < 5 or max(scores) < .85 and not landing):
        return
    return dict(info, kind="gain", dest=slot, refill=bool(info["right"][i]), history_gap=gap, landing=landing, **aim)


def decide(row, events, index, gear, view, before, samples, rule, header, rolls, prior):
    q = events[index]
    label = title(q, gear, view, header)
    if not label or not rule or not samples or view.get("item_rule") not in (None, rule):
        return
    name, stamps, basis = label
    tier, effect = rule
    if (not 1 <= tier <= 6 or effect != (0 if name == COIN else -1)
            or not stamps or stamps != sorted(set(stamps))):
        return
    raw = motion.window(row, events, index, gear, samples)
    if not raw:
        return
    a, z = window(q)
    if not max(a-.04, raw["held"][0]-.04) <= stamps[0] <= stamps[-1] <= min(z+.04, raw["held"][1]+.04):
        return
    info = motion.pickup(samples, raw, tier, before)
    if (not info or q.get("origin") not in (None, info["origin"])
            or before.get(info["origin"], {}).get("name") not in (None, name)):
        return
    for key, side in (("before", "left"), ("after", "right")):
        # A delayed read may fill holes, never overwrite a positive rank.
        observed = view[key].get("shelf") or []
        if (view[key].get("layout") not in (None, info["layout"]) or observed and len(observed) != 5
                or any(a is not None and a != b for a, b in zip(observed, info[side]))):
            return
    i = int(info["origin"][1:])
    info.update(name=name, title=basis, title_times=stamps, source="visual")
    drop = motion.drop(samples, info)
    aim = _aim(q, gear, view, samples, info, before)
    if drop and drop[0] != i:
        if not gear.get("hover") and not aim and not samples.get("dialog") and not gear.get("dialog"):
            return _order(samples, info, before, i, drop)
        return
    if info["brief"] or not motion.peers(samples, info, i):
        return
    if samples.get("dialog"):
        if not aim or not aim["hover"]["full"] or drop or any(b["count"] != 2 for b in aim["bars"]):
            return
        slot = aim["hover"]["slot"]
        panel = dialog.decision(samples, info, gear, before[slot])
        if not panel or signals.competing_gain(samples, before):
            return
        info["dialog"] = panel
        if not panel["cancelled"]:
            if (effect != -1 or info["right"][i] == tier or not before.get(info["origin"])
                    or view.get("replacement") or any(p["units"].get(slot, [0])[0] < .75 for p in samples["pairs"])):
                return
            return dict(info, kind="replace", dest=slot, refill=bool(info["right"][i]), **aim)
        if effect == 0:
            money = coins.payment(row, dict(q, name=name), samples, rolls, close=info["closed"])
            if not money:
                return
            info.update(money)
        return _steady(samples, info, before, i, None, aim, gear.get("hover"))
    if gear.get("dialog"):
        return
    if effect == 0:
        if drop or not aim or any(b["count"] != aim["bars"][0]["count"] for b in aim["bars"]):
            return
        slot = aim["hover"]["slot"]
        if (len(before[slot].get("gear", [])) != aim["bars"][0]["count"]
                or max(p["units"].get(slot, [0])[0] for p in samples["pairs"]) < .80):
            return
        money = coins.payment(row, dict(q, name=name), samples, rolls)
        if money:
            return dict(info, kind="consume", dest=slot, refill=bool(info["right"][i]), **aim, **money)
        return
    if not drop and aim:
        gain = _gain(q, samples, info, before, i, aim, prior)
        if gain:
            return gain
    return _steady(samples, info, before, i, drop, aim, gear.get("hover"))
