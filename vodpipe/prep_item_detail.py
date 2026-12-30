"""Read a weak item title and check a delayed income display in the same gesture."""
from __future__ import annotations

from . import prep_effects, prep_item_icons, prep_shelf_drop
from .board_frames import sparse
from .prep_contacts import window
from .prep_drag_title import detail_samples, identify
from .prep_payment import balance
from .prep_targets import locate
from .vision import ROI, canonical, crop


def collect(row, views, patches, titles, rules):
    for q in row["actions"]:
        k = q["id"]
        if (q["action"] != "item_drag" or k not in patches or k not in views or views[k].get("title")
                or q["proof"].get("name_frames", 0) >= 2 or q["proof"].get("result")):
            continue
        samples = detail_samples(patches[k], titles, q)
        label = identify(q, samples)
        if label and q.get("name") in (None, label[0]) and label[0] in rules:
            views[k]["item_header"] = dict(name=label[0], samples=samples, rule=list(rules[label[0]]))


def tail(samples, q):
    """During zoom, the first marker can be above its final hand position."""
    start, end = window(q)
    if (end-start > .23 or any(h["full"] for h in samples)
            or [h["t"] for h in samples] != sorted({h["t"] for h in samples})):
        return
    hits = [h for h in samples if h["score"] >= .81]
    if not 2 <= len(hits) <= 3:
        return
    first, last = hits[-2:]
    a, b = [locate(h["x"], h["y"]) for h in (first, last)]
    if (not a or a != b or not a[0].startswith("h") or max(first["score"], last["score"]) < .86
            or not max(start-.018, end-.11) <= first["t"] < last["t"] <= end+.017
            or not .012 <= last["t"]-first["t"] <= .056
            or max(abs(first[k]-last[k]) for k in ("x", "y")) > 4):
        return
    if len(hits) == 3:
        old = hits[0]
        if (locate(old["x"], old["y"]) or abs(old["x"]-first["x"]) > 6
                or not 0 < first["y"]-old["y"] <= 10
                or not start-.018 <= old["t"] or not .012 <= first["t"]-old["t"] <= .056):
            return
    return dict(slot=a[0], pocket=a[1], high=a[2], start=first["t"], t=last["t"], full=False)


def payment(row, q, name, samples):
    """Ignore the animated digits at release. Require two stable, isolated runs."""
    start, end = window(q)
    ts = [t for t, _ in samples]
    if (q["action"] != "item_drag" or name not in prep_effects.INCOME or not ts or ts != sorted(set(ts))
            or not start-.5 <= ts[0] or ts[-1] >= min(end+.81, prep_effects._cash_limit(row, q))
            or not prep_effects._isolated(row, q, ts[0], ts[-1])
            or any(not (t < start or t > end+.33) for t in ts)):
        return
    left = [(t, v) for t, v in samples if t < start and v is not None]
    right = [(t, v) for t, v in samples if t > end and v is not None]
    if (len(left) < 3 or len(right) < 3 or start-left[-1][0] > .21 or right[0][0]-end > .57
            or not prep_effects._stamps([t for t, _ in left[-3:]], start-.5, start, 3, .11)
            or not prep_effects._stamps([t for t, _ in right[:3]], end+.33, end+.81, 3, .11)
            or left[-1][0]-left[-3][0] < .085 or right[2][0]-right[0][0] < .055):
        return
    old, new = left[-1][1], right[0][1]
    if (not prep_effects.income_change(row, name, old, new)
            or any(type(v) is not int or v != old for _, v in left)
            or any(type(v) is not int or v != new for _, v in right)):
        return
    return dict(kind="income", before=old, after=new, times=[left[-1][0], right[0][0], right[2][0]])


def _read(reader, row, q, low, high):
    start, end = window(q)
    low = max(low, row["start"]-.05)
    high = min(high, prep_effects._cash_limit(row, q))
    if high-end < .47 or start-low < .24:
        return []
    times = [start-x for x in (.45, .383, .316, .25, .183, .116, .066)]
    times += [end+x for x in (.367, .433, .47, .50, .533, .567, .6, .633, .667, .70, .766)]
    when = sorted({round(t*1000) for t in times if low+.035 < t < high-.033})
    return [[round(t, 3), balance(crop(canonical(im), ROI["gold"]))]
            for _, t, im in sparse(reader.get_cap(), 0, when, low+.012, high-.012)]


def _label(q, gear, v, slots, data):
    if not prep_shelf_drop.eligible(q, gear) or data.get("item_icon"):
        return
    header, panel = v.get("item_header"), v.get("title")
    if header:
        found = identify(q, header["samples"])
        plan = prep_item_icons.query(q, gear, v, slots, data)
        if (not found or found[0] != header["name"] or not plan or plan["tier"] != header["rule"][0]
                or panel or not 0 <= q["proof"].get("name_frames", 0) < 2
                or slots.get("t"+str(plan["index"]), {}).get("name") not in (None, found[0])):
            return
        name, times = found
        source, rule = "glyph", header["rule"]
    elif panel and len(panel["hits"]) >= 2:
        name, times = panel["name"], [h["t"] for h in panel["hits"]]
        source, rule = "panel", v.get("item_rule")
    elif q.get("name") and q["proof"].get("name_frames", 0) >= 2:
        name, times = q["name"], q["proof"].get("name_times", [])
        if len(times) != q["proof"]["name_frames"]:
            return
        source, rule = "trace", v.get("item_rule")
    else:
        return
    start, end = window(q)
    if (not rule or len(times) < 2 or times != sorted(set(times)) or times[-1]-times[0] < .06
            or not start-.05 <= times[0] < times[-1] <= end+.05
            or q.get("name") not in (None, name) or gear.get("name") not in (None, name)
            or v.get("item_rule") not in (None, rule)
            or not (name in prep_effects.INCOME and rule[1] == 0 or source == "glyph" and rule[1] == -1)):
        return
    return dict(name=name, times=times, source=source, rule=rule)


def classify(q, gear, view, slots, data, recent):
    from .prep_rack import _classify
    label = _label(q, gear, view, slots, data)
    if (not label or label != data["detail"] or data.get("drop")
            or view.get("item_rule") != label["rule"]):
        return "name_conflict"
    name = label["name"]
    strip = None
    if data.get("hand_strip"):
        from .prep_item_identity import confirm
        strip = confirm(q, view, slots, data)
        if not strip or gear.get("hover"):
            return "sprite"
    result = _classify(dict(q, name=name), dict(gear, name=name), view, slots, data,
                       recent=recent, corroborated=True, hand=strip and strip["slot"])
    expected = "consume" if name in prep_effects.INCOME else "gain"
    if isinstance(result, dict) and result["kind"] == expected and result["name"] == name:
        if strip:
            if strip["slot"] != result["dest"]:
                return "target"
            label = dict(label, strip=strip)
        return dict(result, detail=label)
    return result if isinstance(result, str) else "incomplete"


def probe(reader, row, q, gear, view, slots, samples, low, high, recent):
    label = _label(q, gear, view, slots, samples)
    if not label:
        return
    v = dict(view, item_rule=label["rule"])
    data = {k: val for k, val in samples.items() if k != "drop"}
    name = label["name"]
    if name in prep_effects.INCOME:
        if not (gear.get("hover") or v.get("hover") or tail(v.get("brief_target", []), q)):
            return
        proof = _read(reader, row, q, low, high)
        result = payment(row, q, name, proof)
        if not result:
            return
        v["activation"] = dict(result=result, samples=proof, settled_cash=True)
    data["detail"] = label
    decided = classify(q, gear, v, slots, data, recent)
    if decided in ("target", "sprite") and not gear.get("hover"):
        from .prep_item_identity import read
        strip = read(reader, row, q, v, slots, data, low, high)
        if strip:
            data["hand_strip"] = strip
            decided = classify(q, gear, v, slots, data, recent)
    if isinstance(decided, dict):
        return v, data, decided
