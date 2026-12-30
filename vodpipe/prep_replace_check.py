"""Evidence for a full-slot replacement, including same-tier overflow refills."""
from __future__ import annotations

from .prep_contacts import window
from .prep_rack import _pickup, _repeat, _stable
from .prep_replace import selection


def marked(controls):
    """One button changes text. Its two sides turn red, the other stays normal."""
    result = []
    prior = []
    for f in controls:
        t, buttons = f["t"], f["buttons"]
        if len(buttons) != 2:
            return
        if all(v["normal"] >= .77 and max(v["left"], v["right"]) < .07 for v in buttons):
            if result:
                return
            prior.append(t)
        for i, v in enumerate(buttons):
            other = buttons[1-i]
            if (v["normal"] < .71 and min(v["left"], v["right"]) > .10 and v["red"] > .64
                    and other["normal"] > .81 and max(other["left"], other["right"]) < .07):
                result.append((i, t))
    stamps = [t for i, t in result]
    if (not _repeat(prior[-3:], 2, .026) or not _repeat(stamps, 3, .06)
            or not 0 < stamps[0]-prior[-1] < .16 or any(b-a > .085 for a, b in zip(stamps, stamps[1:]))
            or len({i for i, t in result}) != 1
            or not any(f["buttons"][result[0][0]]["normal"] < .62 for f in controls if f["t"] in stamps)):
        return
    return dict(idx=result[0][0], times=stamps, normal=prior[-1])


def _pointed(frames, mark):
    aimed = selection(frames)
    if not aimed:
        # Only the independent confirmation border allows a pointer tip
        # along the extreme upper or side edge of the red button.
        x = (875, 1091)[mark["idx"]]
        last = [f for f in frames if "panel" in f][-3:]
        times = [f["t"] for f in last]
        if (not _repeat(times, 3) or any(abs(v["x"]-x) > 92 or not 519 <= v["y"] <= 578
                or min(v["panel"]) < .77 or v["score"] < .75 for v in last)
                or any(max(v[k] for v in last)-min(v[k] for v in last) > 6 for k in ("x", "y"))):
            return
        aimed = dict(idx=mark["idx"], times=times)
    if aimed["idx"] == mark["idx"] and 0 < mark["times"][0]-aimed["times"][-1] <= .16:
        return aimed


def _occupied(frames, slot, tier, n):
    shots = [(v["t"], v["units"][slot]) for v in frames if slot in v["units"]]
    stamps = [t for t, p in shots if p["count"] == n]
    if (_repeat(stamps) and len({p["high"] for _, p in shots}) == 1
            and all(p["tier"] == tier and p["count"] in (None, n) for t, p in shots)):
        return stamps


def _resolve_slot(gear, slots, target):
    dialog = gear["dialog"]
    hover = gear.get("hover")
    if hover:
        if (hover["full"] and hover.get("prior_name") in (None, target)
                and hover["start"] <= hover["t"] < dialog["start"]):
            return hover["slot"]
        return
    found = [s for s, v in slots.items() if v["name"] == target and not s.startswith("t")]
    if len(found) == 1:
        slot, = found
        labels = [x and x["name"] for x in slots[slot].get("gear", [])]
        if labels == dialog["options"]:
            return slot


def _change(before, after):
    # At least two independent labels must indicate that queued
    # equipment has filled the newly vacant position.
    left = [f["t"] for f in before if f["capacity"] == "overflow"]
    right = [f["t"] for f in after if f["capacity"] == "equipment_full"]
    if (not _repeat(left) or not _repeat(right) or any(f["capacity"] == "equipment_full" for f in before)
            or any(f["capacity"] == "overflow" and f["t"] >= right[0] for f in after)):
        return
    return [left[-1], right[0], right[-1]]


def _copied(q, target, slot, check, index, merge, slots):
    if (q["name"] != "拟态物质" or not merge or merge.get("name") != target or merge["action"] != "promote"
            or merge["proof"].get("cause") != q["id"] or merge["proof"].get("source") != "item_drag"
            or merge["proof"].get("required") != 3 or not merge["proof"].get("grant")):
        return
    proof = merge["proof"]
    sites = set((proof.get("before") or {}).get("slots", []))
    survivors = (proof.get("after") or {}).get("slots", [])
    if (len(sites) != 2 or slot not in sites or len(survivors) != 1 or set(survivors) != sites-{slot}
            or any(slots.get(s, {}).get("name") != target or slots[s].get("elite") for s in sites)):
        return
    pairs = check.get("pairs", [])
    from .prep_rack_probe import endpoints
    for side in ("before", "after"):
        times = [s["t"] for s in endpoints(check[side])]
        if len(times) != 2 or [p.get(side) for p in pairs] != times:
            return
    readings = [v["t"] for v in check["after"] if v["capacity"] == "overflow" and slot not in v["units"]]
    if (len(pairs) != 2 or not _repeat(readings) or any(p["after"] not in readings for p in pairs)
            or not 0 < merge["t_s"]-readings[-1] < .4
            or not _repeat([v["t"] for v in check["before"] if v["capacity"] == "equipment_full"])
            or any(m["icons"][index][index][0] > .60 or m["icons"][index][index][1] < 24
                   or any(m["icons"][j][j][0] < .90 for j in range(5) if j != index) for m in pairs)):
        return
    return readings


def _refill(check, initial, index, mark):
    """Confirm exactly one refill while the target keeps two pieces of gear.

    The shop can show the old item briefly on panel exit. On the left
    boss shelf the first cost badge can also be covered by the health bar.
    Require a capacity notice and paired images in both cases.
    """
    from .prep_rack_probe import endpoints
    a, b, pairs = check["before"], check["after"], check.get("pairs", [])
    if (not b or len(pairs) != 2 or not _repeat([v["t"] for v in b], 4)
            or not 0 < b[0]["t"]-mark["times"][-1] <= .87
            or any(v["shelf"] != initial for v in a) or not initial[index]):
        return
    for side in ("before", "after"):
        times = [s["t"] for s in endpoints(check[side])]
        if len(times) != 2 or [p[side] for p in pairs] != times:
            return
    final = b[-1]["shelf"]
    if (not final[index] or initial[index] == final[index]
            or any(x != y for j, (x, y) in enumerate(zip(initial, final)) if j != index)):
        return
    for pair in pairs:
        if any(pair["icons"][i][i][0] < .87 or pair["icons"][i][i][1] > 20
               for i in range(5) if i != index):
            return
    i0, i1 = [p["icons"][index][index] for p in pairs]
    if i1[0] > .65 or i1[1] < 28:
        return
    if None in initial:
        # A blank plaque alone cannot tell an empty slot from an occlusion.
        prior = [v["t"] for v in a if v["capacity"] == "overflow"]
        later = [v["t"] for v in b if v["capacity"] == "overflow"]
        if (a[0]["layout"] != 292 or initial[0] is not None or initial.count(None) != 1
                or not prior or not _repeat(later, 3) or i0[0] > .65 or i0[1] < 28
                or any(v["capacity"] == "equipment_full" for v in a+b)
                or any(v["shelf"] != final for v in b)):
            return
        return b, dict(kind="covered", prior=prior[-1], when=later[0], last=later[-1])
    banner = _change(a, b)
    transition = next((j for j, v in enumerate(b) if v["shelf"] != initial), len(b))
    if (not banner or transition < 2 or len(b)-transition < 3 or i0[0] < .90 or i0[1] > 18
            or any(v["capacity"] != "overflow" for v in b[:transition])
            or any(v["shelf"] != final for v in b[transition:])
            or b[transition]["t"]-b[0]["t"] > .30 or b[transition]["t"] > banner[1]):
        return
    return b[transition:], dict(kind="delayed", prior=b[transition-1]["t"], when=b[transition]["t"],
                                last=banner[-1], full=banner[1])


def assess(q, view, gear, slots, merge=None):
    extra = view.get("replacement") or {}
    check = extra.get("check")
    rule = view.get("item_rule")
    dialog = (gear or {}).get("dialog") or {}
    target, name = dialog.get("target"), q.get("name")
    if (not check or not target or not name or not rule or rule[1] not in (0, -1)
            or gear["id"] != q["id"] or gear["name"] != name or q.get("target_name") not in (None, target)
            or set(q["flags"])-{"item_result_unseen", "copy_target_inferred"}
            or "target_conflict" in gear.get("flags", []) or q["proof"].get("name_frames", 0) < 2):
        return
    options = dialog["options"]
    if len(options) != 2 or not all(options):
        return
    marker = marked(check["controls"])
    click = _pointed(extra["samples"], marker) if marker else None
    if not click or dialog.get("pointer") not in (None, click["idx"]):
        return
    slot = _resolve_slot(gear, slots, target)
    person = slots.get(slot) or {}
    if not slot or person.get("name") != target or not person.get("tier"):
        return
    old = person.get("gear", [])
    if len(old) == 2 and any(prev and prev["name"] != opt for prev, opt in zip(old, options)):
        return
    a, b = check["before"], check["after"]
    left, right = _stable(a), _stable(b)
    start, end = window(q)
    if not left:
        return
    hit = _pickup(a[0]["layout"], check["press"], start, left[0], rule[0])
    if not hit:
        return
    index, press = hit
    evidence = dict(press=press, mark=marker, from_options=not gear.get("hover"), layout=a[0]["layout"])
    if not right or right[0][index] and None in left[0]:
        if (rule[1] != -1 or not gear.get("hover") or len(old) != 2 or not all(old)
                or len({v["layout"] for v in a+b}) != 1 or not _occupied(b, slot, person["tier"], 2)):
            return
        refill = _refill(check, left[0], index, marker)
        if not refill:
            return
        b, evidence["refill"] = refill
        right = _stable(b)
    if (not right or len({v["layout"] for v in a+b}) != 1 or not a[0]["layout"]
            or start-left[1][-1] > .40 or not 0 < right[1][0]-marker["times"][-1] <= .87
            or not end < dialog["start"] <= click["times"][-1] <= dialog["t"]+.34
            or any(view["before"].get(k) not in (None, expected)
                   for k, expected in (("shelf", left[0]), ("layout", a[0]["layout"])))
            or view["before"]["slots"].get(slot) not in (None, person["tier"])
            or not _occupied(a, slot, person["tier"], 2)):
        return
    src = f"t{index}"
    item = slots.get(src, {})
    if (item.get("tier") != rule[0] or item.get("name") not in (None, name)
            or any(x != y for j, (x, y) in enumerate(zip(left[0], right[0])) if j != index)):
        return
    if rule[1] == 0:
        times = _copied(q, target, slot, check, index, merge, slots)
        if times:
            evidence["merge"] = merge["id"]
    else:
        times = _occupied(b, slot, person["tier"], 2)
        if proof := evidence.get("refill"):
            times = [t for t in times or [] if t >= proof.get("full", proof["when"])]
        if left[0] == right[0]:
            banner = _change(a, b)
            if not banner or not gear.get("hover"):
                return
            evidence["banner"] = banner
            times = [t for t in times or [] if t >= banner[1]]
    if times:
        times = [times[0]]+[t for t in times[1:] if t-times[0] >= .06]
    if not times or not _repeat(times):
        return
    i = click["idx"]
    return dict(origin=src, dest=slot, target=target, target_ref=person["ref"], incoming=name, ref=item["ref"],
                chosen=i, lost=options[i], retained=options[1-i], consumable=rule[1] == 0,
                pointer=click["times"], after=times, refilled=bool(right[0][index]), check=evidence)


def validate(q, gear, step, lower, limit, entry, automatic, steps):
    view = step["evidence"] or {}
    extra = view.get("replacement") or {}
    data = extra.get("check")
    change = step.get("replacement") or {}
    proof = change.get("check")
    if not data:
        if proof:
            raise ValueError("Missing replacement corroboration")
        return
    start, end = window(q)
    for key, low, high in (("before", max(start-.76, lower), start), ("press", max(start-.36, lower), start),
                           ("after", end, limit), ("controls", end, limit)):
        times = [v["t"] for v in data[key]]
        if times != sorted(set(times)) or any(not low < t < high for t in times):
            raise ValueError("Replacement observation outside this gesture")
    mark = marked(data["controls"])
    if mark:
        if change and change["chosen"] != mark["idx"]:
            raise ValueError("Button and selected equipment disagree")
        entry["replace_mark"] = mark
        entry["evidence"].extend([["替换键原状", mark["normal"]],
                                  ["确认销毁 · "+("左" if mark["idx"] == 0 else "右"), mark["times"][-1]]])
    if not proof:
        return
    merge = next((v for v in automatic if v["proof"].get("cause") == q["id"]), None)
    if proof.get("receipt"):
        from .prep_use_receipt import replacement
        info = step.get("use_receipt") or {}
        if not info.get("click") or replacement(info, q["name"], step["before"]) != change:
            raise ValueError("Replacement inconsistent with item consumption")
    elif not step["applied"] or assess(q, view, gear, step["before"], merge) != change:
        raise ValueError("Replacement outcome cannot be reproduced")
    if any(step.get(k) != change[k] for k in ("origin", "dest", "target_ref", "target", "ref")):
        raise ValueError("Changed replacement participant")
    target = step["after"][change["dest"]]
    equipment = target.get("gear", [])
    old = step["before"][change["dest"]].get("gear", [])
    kept = old[1-change["chosen"]] if len(old) == 2 else None
    if (step["effective_s"] != change["after"][1] or target["ref"] != change["target_ref"]
            or step["after"].get(change["origin"], {}).get("ref") == step["ref"]
            or len(equipment) != (1 if change["consumable"] else 2)
            or not equipment[0] or equipment[0]["name"] != change["retained"]
            or kept and kept["ref"] != equipment[0]["ref"]
            or not change["consumable"] and equipment[-1]["ref"] != step["ref"]):
        raise ValueError("Inconsistent equipment after replacement")
    if proof.get("merge"):
        promoted = steps.get(proof["merge"]) or {}
        if (not promoted.get("applied") or not any(card["ref"] == step["target_ref"]
                                                   for card in promoted.get("sources", []))):
            raise ValueError("Copy did not contribute to the indicated promotion")
    entry["evidence"].extend([["物品原位", proof["press"][-1]], ["替换后物品栏", step["effective_s"]]])
    if proof.get("banner"):
        entry["evidence"].extend([["替换前有溢出", proof["banner"][0]], ["补位后满栏", proof["banner"][-1]]])
    if refill := proof.get("refill"):
        labels = ("旧图标残留", "新物品补位", "补位后满栏") if refill["kind"] == "delayed" else (
            "首格遮挡时有溢出", "补位后仍溢出", "再次确认溢出")
        entry["evidence"].extend([[label, refill[k]] for label, k in zip(labels, ("prior", "when", "last"))])
