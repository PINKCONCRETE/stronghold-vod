"""A two-copy equipment upgrade caused by an item reward, without an extra player input."""
from __future__ import annotations

import json

import cv2

from . import prep_rack as rack
from .board_frames import sparse
from .io import load


def catalogue(path):
    """Only normal/golden pairs with a shared display name and tier can be joined."""
    table = json.loads(load(path))
    options = {}
    for base in table.values():
        if base.get("isGolden") or not base.get("name"):
            continue
        gold = table.get(base.get("goldenId")) or {}
        if (base.get("itemType") == "EQUIP" and base.get("mergeable") and base.get("upgradeNum") == 2
                and gold.get("isGolden") and gold.get("baseId") == base.get("id")
                and gold.get("name") == base["name"] and base["tier"] == gold.get("tier")):
            rule = dict(base=base["id"], upgraded=gold["id"], tier=base["tier"], copies=2)
        else:
            rule = None
        options.setdefault(base["name"], []).append(rule)
    return {name: rules[0] for name, rules in options.items() if len(rules) == 1 and rules[0]}


def source(q, slots):
    name, proof = q.get("name"), q.get("proof") or {}
    covers = proof.get("covers", [])
    if (q["action"] != "reward" or q.get("kind_of_card") != "item" or q["flags"] or not name
            or q.get("slot") not in range(len(q.get("options", ()))) or q["options"][q["slot"]] != name
            or len(covers) < 2 or covers != sorted(set(covers)) or covers[-1] != q["t_s"]
            or not .045 <= covers[-1]-covers[0] <= .45 or not q["before_s"] <= covers[0]
            or any(k.startswith("t") and v.get("name") == name for k, v in slots.items())):
        return
    owners = [(k, i, d["ref"]) for k, v in slots.items() if v.get("name") and not k.startswith("t")
              for i, d in enumerate(v.get("gear", [])) if d and d.get("name") == name and not d.get("golden")]
    if len(owners) == 1:
        slot, _, _ = owners[0]
        if all(slots[slot]["gear"]):
            return owners[0]


def observe(reader, q, slot, lower, upper):
    from .prep_rack_probe import _scene
    first, t = q["proof"]["covers"][0], q["t_s"]
    times = [first+d for d in (-.55, -.42, -.32, -.22, -.16, -.10, -.06)]
    times += [t+d for d in (.08, .12, .16, .20, .25, .30, .36, .40)]
    before, after, patches = [], [], {}
    lo, hi = max(lower+.04, first-.60), min(upper-.04, t+.45)
    stamps = [round(s*1000) for s in times if lo < s < hi]
    if not stamps or lo >= first or hi <= t:
        return
    for _, actual, image in sparse(reader.get_cap(), 0, stamps, lo, hi):
        at = round(actual, 3)
        sample, images = _scene(at, image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY),
                                reader.ui, reader.ranks, q.get("round", 0) >= 14)
        if not images or sample["shelf"] is None:
            continue
        unit = sample["units"].get(slot)
        if not unit or slot not in images[0]:
            return
        (before if at < first else after).append(dict(t=at, layout=sample["layout"], shelf=sample["shelf"],
                                                      units={slot: unit}))
        patches[at] = images[0][slot]
    if len(before) < 3 or len(after) < 3:
        return
    from .prep_release import compare
    pairs = [dict(before=before[i]["t"], after=after[i]["t"],
                  units={slot: compare(patches[before[i]["t"]], patches[after[i]["t"]])}) for i in (0, -1)]
    return dict(before=before, after=after, pairs=pairs)


def confirm(q, slots, view, data, rule, lower, upper):
    owner = source(q, slots)
    if (not owner or not data or not rule or rule.get("copies") != 2
            or not rule.get("base") or not rule.get("upgraded") or rule["base"] == rule["upgraded"]
            or type(rule.get("tier")) is not int or not 1 <= rule["tier"] <= 6):
        return
    slot, index, lost = owner
    unit = slots[slot]
    first, t = q["proof"]["covers"][0], q["t_s"]
    a, b = data["before"], data["after"]
    if (min(len(a), len(b)) < 3 or not max(lower, first-.60) < a[0]["t"] < a[-1]["t"] < first
            or not t < b[0]["t"] < b[-1]["t"] < min(upper, t+.46)
            or first-a[-1]["t"] > .25 or b[0]["t"]-t > .21
            or any(len(f["shelf"]) != 5 or slot not in f["units"] or f["units"][slot]["score"] < .76
                   for f in a+b)):
        return
    layouts = {f["layout"] for f in a+b}
    if len(layouts) != 1 or a[0]["layout"] not in (292, 506, 543):
        return
    old, new = a[0]["shelf"], b[0]["shelf"]
    if any(not rack._repeat([v["t"] for v in side], 3, .11) or any(f["shelf"] != costs for f in side)
           for side, costs in ((a, old), (b, new))):
        return
    for side, costs in (("before", old), ("after", new)):
        scene = view[side]
        if (scene.get("shelf") not in (None, costs) or scene.get("layout") not in (None, a[0]["layout"])
                or scene["slots"].get(slot) not in (None, unit["tier"])
                or scene["names"].get(slot, {}).get("name") not in (None, unit["name"])):
            return
    changed = [j for j, (x, y) in enumerate(zip(old, new)) if x != y]
    if len(changed) != 1 or old[changed[0]] is not None or new[changed[0]] != rule["tier"]:
        return
    dest = f"t{changed[0]}"
    if dest in slots:
        return
    pairs = data["pairs"]
    if (not rack._same_unit(pairs, slot, True)
            or any(p["before"] != a[i]["t"] or p["after"] != b[i]["t"] for i, p in zip((0, -1), pairs))):
        return
    pre, post = rack._bar(a, slot), rack._bar(b, slot)
    if (not pre or not post or pre["count"] != len(unit["gear"]) or post["count"] != pre["count"]-1
            or pre["tier"] != unit["tier"] or post["tier"] != unit["tier"]
            or pre["high"] != post["high"] or abs(pre["x"]-post["x"]) > 4):
        return
    return dict(slot=slot, holder=unit["ref"], name=unit["name"], pocket=index, prior=lost, receipt=q["id"],
                dest=dest, tier=rule["tier"], bars=[pre, post], before=old, after=new, at=post["times"][-1])


def apply(reader, q, view, book, lower, upper, round_no):
    rule = getattr(reader, "merge_rules", {}).get(q.get("name"))
    owner = source(q, book.slots) if rule else None
    if not owner or book.items.get(q["name"]) != rule["tier"]:
        return
    data = observe(reader, dict(q, round=round_no), owner[0], lower, upper)
    hit = confirm(q, book.slots, view, data, rule, lower, upper)
    if not hit:
        return
    book.slots[hit["slot"]]["gear"].pop(hit["pocket"])
    item = book.create(q["name"], hit["tier"], True, received=q["id"], golden=True, merged_from=hit["prior"])
    book.slots[hit["dest"]] = item
    book.gains[q["id"]] = item["ref"]
    book.seen[hit["dest"]] = hit["at"]
    return dict(basis="gear_merge", name=q["name"], dest=hit["dest"], ref=item["ref"], applied=True,
                flags=["golden_reward"], effective_s=hit["at"], forge=dict(hit=hit, rule=rule, samples=data))


def validate(q, step, lower, upper):
    info = step.get("forge")
    if not info or step["basis"] != "gear_merge" or not step["applied"] or "golden_reward" not in step["flags"]:
        raise ValueError("Missing equipment upgrade")
    hit = confirm(q, step["before"], step["evidence"], info["samples"], info["rule"], lower, upper)
    if not hit or hit != info["hit"]:
        raise ValueError("Inconsistent equipment upgrade")
    item = step["after"].get(hit["dest"], {})
    owner = step["after"].get(hit["slot"], {})
    gear = list(step["before"][hit["slot"]]["gear"])
    gear.pop(hit["pocket"])
    if (step["name"] != q["name"] or step.get("dest") != hit["dest"] or step.get("effective_s") != hit["at"]
            or item.get("name") != q["name"] or item.get("ref") != step.get("ref")
            or item.get("tier") != hit["tier"] or item.get("received") != q["id"]
            or item.get("merged_from") != hit["prior"] or item.get("golden") is not True
            or item["ref"] == hit["prior"] or owner.get("ref") != hit["holder"] or owner.get("gear") != gear):
        raise ValueError("Upgraded item has incompatible owner or slot")
    return [["领取前装备条", hit["bars"][0]["times"][-1]], ["同名装备合成", hit["bars"][1]["times"][0]],
            ["金色装备落位", hit["at"]]]
