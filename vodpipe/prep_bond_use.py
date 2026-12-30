"""Corroborate an obscured on-board consumable target with its first bond.

A pager shows a draft. A radio immediately adds a card to the hand. A
deduced radio name is review evidence only, never a new roster sighting.
"""
from __future__ import annotations

from collections import defaultdict
import json

from .io import load
from .prep_contacts import window
from .prep_paths import stable
from .prep_tray_layout import pitch

PAGER = "寻呼模块"
RADIO = "简易通讯机"


def catalogue(chess):
    members = defaultdict(dict)
    first = {}
    for v in json.loads(load(chess)).values():
        if (not v.get("visible") or v.get("isHidden") or v.get("isGolden")
                or not v.get("bonds") or not v.get("name") or not v.get("tier")):
            continue
        name = v["name"]
        first[name] = v["bonds"][0]
        for tag in v["bonds"]:
            members[tag][name] = v["tier"]
    return {name: dict(first=tag, members=members[tag]) for name, tag in first.items()}


def _outcome(row, q, a, b, slots, group, slot):
    t = q["t_s"]
    members = group["members"]
    if q["name"] == PAGER:
        reward = next((x for x in row["actions"] if x["id"] == q["proof"].get("result")), None)
        if (not reward or reward.get("parent") != q["id"] or reward.get("action") != "reward"
                or reward.get("reason") != "item_offer" or reward.get("kind_of_card") != "chess"
                or not 0 < reward["before_s"]-t <= 1.2 or reward["t_s"] < reward["before_s"]
                or reward.get("flags") or reward.get("status") != "candidate"):
            return
        opts = reward.get("options") or []
        if (len(opts) != 3 or len(set(opts)) != 3 or not set(opts) <= members.keys()
                or slots[slot]["name"] not in opts or reward.get("name") not in opts):
            return
        return dict(offer=reward["id"], options=opts, at=reward["before_s"])
    joined = b["slots"].keys()-a["slots"].keys()
    if (not a["slots"].items() < b["slots"].items() or len(joined) != 1
            or q["proof"].get("left") or q["proof"].get("result")):
        return
    new, = joined
    if not new.startswith("h") or new in slots or q["proof"].get("right") != [new]:
        return
    matches = [name for name, rank in members.items() if rank == b["slots"][new]]
    if len(matches) != 1 or b["names"].get(new, {}).get("name") not in (None, matches[0]):
        return
    if any(x["id"] != q["id"] and window(q)[0] <= x["t_s"] <= b["times"][-1]
           for x in row["actions"]+row.get("automatic", [])):
        return
    return dict(hand=new, tier=b["slots"][new], possible=matches[0], at=b["times"][-1])


def inspect(row, q, gear, view, slots, group):
    """Require a known item instance, a standing target and an independent result."""
    name = q.get("name")
    if not group or not group.get("first") or not group.get("members") or name not in (PAGER, RADIO):
        return
    tier, action, allowed = ((4, "equip", "target_unseen") if name == PAGER
                             else (2, "item_drag", "item_result_unseen"))
    if (not gear or gear.get("dialog") or set(gear.get("flags", ())) - {allowed} or gear.get("id") != q["id"]
            or gear.get("name") != name or list(view.get("item_rule") or ()) != [tier, 0]
            or q["action"] != action or set(q["flags"])-{allowed} or q["proof"].get("name_frames", 0) < 3):
        return
    h = gear.get("hover") or {}
    slot = h.get("slot")
    unit = slots.get(slot, {})
    target = unit.get("name")
    a, b = view["before"], view["after"]
    if (not slot or "," not in slot or h.get("full") or h.get("pocket") not in (0, 1)
            or not target or not unit.get("ref") or not unit.get("tier") or unit.get("shield")
            or unit.get("facing_basis") != "previous_opening" or unit["tier"] != group["members"].get(target)
            or not (unit.get("received") or unit.get("promotion"))
            or h.get("prior_name") not in (None, target) or q.get("target_name") not in (None, target)
            or not all(stable(o["times"]) for o in (a, b)) or a.get("camera") != b.get("camera")
            or not a["times"][-1] < window(q)[0] <= h["start"] <= h["t"]-.05
            or not 0 <= q["t_s"]-h["t"] <= .12 or not q["t_s"] < b["times"][0] < b["times"][-1] <= q["t_s"]+.65):
        return
    pockets = view.get("pockets") or {}
    if pockets.get("slot") != slot:
        return
    levels = set()
    for label, side in (("before", a), ("after", b)):
        frames = pockets.get(label, [])
        if (side["slots"].get(slot) != unit["tier"]
                or side["names"].get(slot, {}).get("name") not in (None, target)
                or [f["t"] for f in frames] != side["times"]
                or any(f["count"] != h["pocket"] or f["tier"] != unit["tier"]
                       or f["pose"]["passed"] and f["pose"]["top"] != target for f in frames)):
            return
        levels.update(f["high"] for f in frames)
        if name == RADIO and not any(f["pose"]["passed"] and f["pose"]["score"] >= .63
                                     and f["pose"]["gap"] >= .13 for f in frames):
            return
    if len(levels) != 1 or h.get("high", next(iter(levels))) not in levels:
        return
    left, right = a.get("shelf"), b.get("shelf")
    if (not left or not right or len(left) != 5 or len(right) != 5
            or not a.get("layout") or a["layout"] != b.get("layout")):
        return
    changed = [i for i in range(5) if left[i] != right[i]]
    if len(changed) != 1 or left[changed[0]] != tier or right[changed[0]] and None in left:
        return
    index, = changed
    src = f"t{index}"
    item = slots.get(src, {})
    tray = view.get("tray") or {}
    if (item.get("name") != name or item.get("tier") != tier or not item.get("ref")
            or not item.get("received") or item.get("golden") or item["ref"] == unit["ref"]
            or (tray.get("press") or {}).get("slot", src) != src):
        return
    pairs = tray.get("pairs", [])
    if (len(pairs) != 2 or not all(stable([p[k] for p in pairs]) for k in ("before", "after"))):
        return
    for p in pairs:
        if (p["before"] not in a["times"] or p["after"] not in b["times"]
                or p["unit"][0] < .93 or p["unit"][1] > 12 or len(p["icons"]) != 5
                or p["icons"][index][0] > .78 or p["icons"][index][1] < 16
                or any(c < .90 or d > 16 for j, (c, d) in enumerate(p["icons"]) if j != index)):
            return
    result = _outcome(row, q, a, b, slots, group, slot)
    if result:
        return dict(group=group, origin=src, dest=slot, name=name, tier=tier, target=target,
                    ref=item["ref"], target_ref=unit["ref"], hover=h["t"], result=result)


def apply(book, row, q, gear, view, pool):
    target = book.slots.get((gear.get("hover") or {}).get("slot"), {}).get("name")
    data = inspect(row, q, gear, view, book.slots, pool.get(target))
    if not data or book.items.get(q["name"]) != data["tier"]:
        return
    x = view["before"]["layout"]
    i = int(data["origin"][1:])
    proof = dict(slot=data["dest"], target=target, consumable=True, supported=True,
                 item_tier=data["tier"], removed_x=x+i*pitch(x))
    used = book.equip(dict(q, target_name=target), dict(loadout=proof), view, q["t_s"])
    if (not used["applied"] or any(used.get(k) != data[k] for k in ("origin", "dest", "ref", "target_ref"))):
        raise ValueError("Different consumable or actor at release")
    used["flags"].append("bond_target_inferred")
    if view["after"]["shelf"][i]:
        used["flags"].append("shelf_refilled")
    return dict(used, bond_use=data)


def validate(row, q, gear, step):
    data = step.get("bond_use")
    slots = step["before"]
    if (not data or "bond_target_inferred" not in step["flags"]
            or not step["applied"] or step["basis"] != "consumed"
            or inspect(row, q, gear, step["evidence"], slots, data.get("group")) != data
            or any(step.get(k) != data[k] for k in ("origin", "dest", "name", "target", "ref", "target_ref"))
            or step["after"].get(data["dest"], {}).get("ref") != data["target_ref"]
            or any(x.get("ref") == data["ref"] for x in step["after"].values())):
        raise ValueError("Inconsistent bond consumable")
    effect = data["result"]
    return [["目标悬停 · "+data["target"], data["hover"]],
            ["同盟约三选一" if "offer" in effect else "同盟约备战位新增", effect["at"]]]
