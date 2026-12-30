"""Adjudicate an unresolved drag. A grant may open this check, never close it alone."""
from __future__ import annotations

from . import prep_roll, prep_source_bench, prep_source_income as income, prep_source_probe as probe
from . import prep_source_signals as signals
from .prep_contacts import window
from .prep_effects import INCOME


def _support(options, src, before, tier, first, start):
    name = options["name"]
    item = before.get(src, {})
    if item.get("name") not in (name, None) or item.get("tier") not in (tier, None):
        return
    for grant in options["items"]:
        if grant["slot"] == src and grant["ref"] == item.get("ref") and grant["t"] < start:
            return "receipt"
    # The only recorded receipt is for another copy of this title. It must
    # remain on its own square, with its own ref, throughout the transition.
    if (options["items"] and item.get("ref") and first["left"].count(tier) >= 2
            and all(s["slot"] != src and s["ref"] != item["ref"] and s["t"] < start
                    and first["left"][int(s["slot"][1:])] == first["right"][int(s["slot"][1:])] == tier
                    for s in options["items"])):
        return "other_copy"
    if any(p["t"] < start and p["crossed"] and name in p["names"] for p in options["pools"]):
        return "pool"


def _same_peers(data, info, changed):
    for i, (old, new) in enumerate(zip(info["left"], info["right"])):
        if i in changed:
            continue
        if old != new or old and any(p["icons"][i][i][0] < .65 for p in data["pairs"]):
            return False
    return True


def _order(data, info, before, i, drop):
    j, stamps = drop
    old, new, tier = info["left"][:], info["right"], info["tier"]
    if (j == i or new[j] != tier or not _same_peers(data, info, {i, j})
            or signals.competing_gain(data, before)):
        return
    masked = j == 0 and old[j] is None and new[i] is not None and info["layout"] == 292
    if masked:
        old[j] = signals.covered(data["before"])
    peer = old[j]
    if (new[i] != peer or peer == tier or before.get(f"t{j}", {}).get("tier") not in (None, peer)
            or any(v["shapes"][i][j] < .74 for v in data["pairs"])):
        return
    if peer:
        if any(v["shapes"][j][i] < .70 or v["icons"][j][i][0] < .74 for v in data["pairs"]):
            return
    elif (info["source"] != "receipt" or any(v["shapes"][i][i] >= .50 for v in data["pairs"])):
        return
    return dict(info, kind="order", dest=f"t{j}", left=old, masked=masked, drop=stamps)


def _steady(data, info, i, before, hit, hover):
    if (info["left"] != info["right"] or signals.competing_gain(data, before)
            or not _same_peers(data, info, {i})
            or any(v["shapes"][i][i] < .78 or v["icons"][i][i][0] < .60 for v in data["pairs"])):
        return
    if info.get("wallet"):
        return dict(info, kind="steady")
    if (not hit or hit["wide"] or len(hit["times"]) < 3 or not hover
            or any(hit[k] != hover[k] for k in ("slot", "pocket", "full"))):
        return
    slot = hit["slot"]
    old, new = (signals.bars(data[k], slot) for k in ("before", "after"))
    unit = before.get(slot, {})
    if (not old or not new or any(old[k] != new[k] for k in ("count", "high", "tier"))
            or unit.get("tier") != old["tier"] or not unit.get("name")
            or len(unit.get("gear", [])) != old["count"] or hit["full"] != (old["count"] == 2)
            or not hit["full"] and hit["pocket"] != old["count"]
            or any(v["units"].get(slot, [0])[0] < .75 for v in data["pairs"])):
        return
    return dict(info, kind="steady", hover=hit, target=unit["name"], bars=[old, new])


def _refilled(data, info, i, previous, unit, event, hit):
    """A same-rank refill requires a covered landing, an empty pocket and a new item flash."""
    landing = (previous or {}).get("item_landing")
    if (not landing or not prep_source_bench.gain(landing)
            or landing["plan"]["item"] != event["id"] or previous["ref"] != unit["ref"]
            or previous["dest"] != hit["slot"] or hit["pocket"] != 0 or hit["wide"] or unit.get("gear")
            or info["source"] != "pool" or info["left"].count(info["tier"]) != 1
            or any(v["units"].get(hit["slot"]) for v in data["before"])
            or any(v["icons"][i][i][1] < 30 for v in data["pairs"])):
        return
    left = [v["light"][i] for v in data["before"]]
    right = [v["light"][i] for v in data["after"]]
    if (sum(cold < .08 and warm > .20 for cold, warm in left) < 4
            or sum(cold > .25 and warm < .08 for cold, warm in right) < 4):
        return
    return dict(count=0, tier=unit["tier"], high=False, hits=3, landing=previous["id"])


def _use(data, info, i, before, hit, previous, event, consume):
    if (not hit or hit["full"] or hit["times"][-1] < info["held"][1]-.105
            or not _same_peers(data, info, {i}) or signals.competing_gain(data, before, hit["slot"])):
        return
    slot = hit["slot"]
    unit = before.get(slot)
    if (not unit or not unit.get("name") or event.get("target_name") not in (None, unit["name"])
            or event.get("dest") not in (None, slot)):
        return
    old, new = (signals.bars(data[k], slot) for k in ("before", "after"))
    refill = info["right"][i] == info["tier"] and not consume
    if refill:
        old = _refilled(data, info, i, previous, unit, event, hit)
    elif (info["right"][i] is not None or len(hit["times"]) < (2 if consume else 3)
          or hit["score"] < .86 or consume and hit["wide"]
          or any(v["units"].get(slot, [0])[0] < .65 for v in data["pairs"])
          or any(v["icons"][i][i][1] < 24 for v in data["pairs"])):
        return
    if (not old or not new or hit["pocket"] != old["count"] or old["count"] != len(unit.get("gear", []))
            or new["count"] != old["count"]+int(not consume) or old["count"] not in (0, 1)
            or not old["high"] == new["high"] == hit["high"] or not old["tier"] == new["tier"] == unit["tier"]):
        return
    return dict(info, kind="consume" if consume else "gain", dest=slot, target=unit["name"],
                target_ref=unit["ref"], bars=[old, new], hover=hit, refill=refill)


def eligible(event, gear):
    return (event["action"] == "item_drag" and event.get("name") and gear
            and gear.get("name") == event["name"] and not gear.get("dialog") and not gear.get("reorder")
            and not (gear.get("loadout") or {}).get("supported"))


def fragments(events, index, prior, items):
    first, last = index, events[index]
    for i in range(index-1, max(-1, index-4), -1):
        step, event = prior[i], events[i]
        if (not eligible(event, items.get(event["id"])) or event["name"] != last["name"]
                or not 0 <= window(events[i+1])[0]-event["t_s"] <= 1.4
                or last["t_s"]-window(event)[0] > 5.5 or step["applied"]
                or step["basis"] not in ("unverified_item", "item_continuation")
                or not step.get("item_source")):
            break
        first = i
    return first


def decide(row, events, first, last, items, rule, before, options, data, prior, rolls):
    if not rule or not options or not data or not 0 <= first <= last < len(events):
        return
    name = options["name"]
    seq, q = events[first:last+1], events[last]
    if (len(seq) > 4 or len(prior) != last or first < fragments(events, last, prior, items)
            or any(not eligible(e, items.get(e["id"])) or e["name"] != name for e in seq)):
        return
    info = signals.window(data, seq, *probe.limits(row, events, first, last))
    if not info:
        return
    ids = {part["id"] for part in seq}
    if any(other["id"] not in ids and data["before"][0]["t"] <= other["t_s"] <= data["after"][-1]["t"]
           for other in row["actions"]+row["automatic"]):
        return
    for part in seq:
        a, z = window(part)
        stamps = part["proof"].get("name_times", [])
        if (not stamps or stamps != sorted(set(stamps)) or len(stamps) != part["proof"]["name_frames"]
                or not max(a-.02, info["held"][0]-.04) <= stamps[0] <= stamps[-1] <= min(z+.02, info["held"][1]+.04)):
            return
    press = signals.pickup(data, info)
    if not press:
        return
    i, times = press
    tier, effect = rule
    origin = f"t{i}"
    source = _support(options, origin, before, tier, info, times[0])
    if (not source or info["left"][i] != tier or q.get("origin") not in (None, origin)
            or len(q["proof"]["name_times"]) < 2 and source != "receipt"):
        return
    info.update(tier=tier, name=name, origin=origin, source=source, press=times,
                parts=[e["id"] for e in seq[:-1]])
    drop = signals.drop(data, info)
    hit = signals.prompt(data, info)
    hover = items[q["id"]].get("hover")
    if first != last:
        if (source != "receipt" or not drop or not before.get(origin)
                or any(s["before"].get(origin) != before[origin] or s["after"].get(origin) != before[origin]
                       or not any(r["ref"] == before[origin]["ref"] for r in s["item_source"]["items"])
                       for s in prior[first:])):
            return
        return _order(data, info, before, i, drop)
    if drop and info["left"] != info["right"]:
        return _order(data, info, before, i, drop)
    if hover and (not hit or any(hover[k] != hit[k] for k in ("slot", "pocket", "full"))):
        return
    if effect == 0 and name in INCOME and source == "receipt":
        amount = None
        if info["left"] != info["right"]:
            if name != "盟约之币":
                return
            amount = income.denomination(row["game"], q, data.get("denomination"))
            if not amount:
                return
        decisions, _ = prep_roll.resolve(row, rolls or {})
        cash = income.income(row, q, data.get("wallet", []), amount, decisions)
        if not cash:
            return
        info.update(wallet=cash, amount=amount)
        if amount:
            return _use(data, info, i, before, hit, None, q, True)
        return _steady(data, info, i, before, hit, hover)
    if effect != -1:
        return
    if info["left"] == info["right"]:
        steady = _steady(data, info, i, before, hit, hover)
        if steady:
            return steady
    if not drop:
        return _use(data, info, i, before, hit, prior[-1] if prior else None, q, False)
