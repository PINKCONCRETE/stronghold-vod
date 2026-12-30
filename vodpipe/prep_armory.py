"""Equipment evidence at additional frames within a single inventory operation."""
from __future__ import annotations

from . import prep_pockets
from .prep_paths import stable
from .prep_shelf import change, decode


def _hints(q, info, view):
    """Keep patches local to the ledger. Never reclassify the original item journal."""
    if not info:
        return q, info
    panel = view.get("title")
    if (panel and q.get("name") in (None, panel["name"]) and info.get("name") in (None, panel["name"])
            and len(panel["hits"]) >= 2):
        q = dict(q, name=panel["name"], flags=[f for f in q["flags"] if f not in ("brief_name", "unknown_name")])
        info = dict(info, name=panel["name"])
    if view.get("hover") and not info.get("hover") and not info.get("dialog"):
        info = dict(info, hover=view["hover"])
    return q, info


def collect(row, gear, views, rules, get_cap, get_model, ranks, cache, signature):
    """Reuse the pocket matcher with closer, independently timed contact frames."""
    by_id = {v["id"]: v for v in gear.get("items", ())}
    tasks, selected = [], []
    for q in row["actions"]:
        key = q["id"]
        if q["action"] not in ("item_drag", "equip"):
            continue
        q, info = _hints(q, by_id.get(key), views[key])
        if (not info or info.get("reorder")
                or (info.get("loadout") or {}).get("supported") or not q.get("name")
                or q["name"] != info["name"] or q["name"] not in rules):
            continue
        view = views[key]
        view["item_rule"] = list(rules[q["name"]])
        if info.get("dialog"):
            continue
        h = info.get("hover")
        if not h or h["full"] or h["pocket"] not in (0, 1):
            continue
        times = {side: view[side]["times"] for side in ("before", "after")}
        if (all(stable(ts) for ts in times.values()) and
                times["before"][-1] < h["start"] <= h["t"] < times["after"][0]):
            # Only the visual sampling plan is adapted. Never change the trace.
            tasks.append(dict(q, action="item_drag", proof={"slot_times": times}))
            selected.append(info)
    if not tasks:
        return
    samples = prep_pockets.check(get_cap(), dict(row, actions=tasks), selected, ranks, get_model(),
                                 cache, signature)
    for q, info in zip(tasks, selected):
        s = info["hover"]["slot"]
        frames = {}
        for side, times in q["proof"]["slot_times"].items():
            frames[side] = [v for v in samples if v["slot"] == s and v["t"] in times]
        views[q["id"]]["pockets"] = dict(slot=s, **frames)


def _shelf(side, frames):
    if side["shelf"] is not None:
        return side["layout"], side["shelf"]
    # A late animation may hide one badge. Require two stable full readings
    # with no rival layout, not just the last video frame.
    votes = []
    for f in frames:
        options = [v for boss in (False, True) if (v := decode(f["shelf"], boss))]
        if len(options) == 1:
            votes.append((f["t"], options[0]))
    if stable([t for t, _ in votes]) and len({v for _, v in votes}) == 1:
        layout, tiers = votes[0][1]
        return layout, list(tiers)
    return None, None


def _bars(frames, expected):
    good = [f for f in frames if f["count"] is not None]
    return stable([f["t"] for f in good]) and all(f["count"] == expected for f in good)


def _visible_gain(before, after, pocket):
    """A vacant segment can match the background weakly. Never override a positive bar."""
    if not _bars(after, pocket+1):
        return False
    if _bars(before, pocket):
        return True
    return (pocket == 0 and stable([f["t"] for f in before])
            and all(f["count"] in (None, 0) and f.get("score", 1.) < .56 for f in before)
            and stable([f["t"] for f in after if f["count"] == 1 and f.get("score", 0.) >= .80]))


def _unchanged_sprite(tray):
    # Same silhouette in both registered comparisons. This preserves a
    # known identity, it cannot put a name on an unknown unit.
    checks = [v["unit"] for v in tray.get("pairs", [])]
    return (len(checks) == 2 and all(c >= .84 and d <= 18 for c, d in checks)
            and max(c for c, _ in checks) >= .92)


def _missing_neighbor(post, layout, left, press, tier):
    """One changing badge can blink out while another item is being consumed."""
    if not press or not stable([v["t"] for v in post]):
        return None
    src = int(press["slot"][1:])
    if left[src] != tier:
        return None
    results = []
    for f in post:
        decoded = decode(f["shelf"], layout != 506)
        if not decoded or decoded[0] != layout:
            return None
        slots = decoded[1]
        if any(i != src and v is not None and v != left[i] for i, v in enumerate(slots)):
            return None
        results.append(slots)
    if len({s[src] for s in results}) != 1 or results[0][src] == tier:
        return None
    expected = list(left)
    expected[src] = results[0][src]
    return expected if stable([f["t"] for f, v in zip(post, results) if list(v) == expected]) else None


def pager_refill(q, view, tier):
    tray = view.get("tray", {})
    a, b = view["before"], view["after"]
    if (q["action"] != "equip" or q.get("name") != "寻呼模块" or not q["proof"].get("result")
            or not a["shelf"] or None in a["shelf"] or a["shelf"] != b["shelf"]
            or a["shelf"].count(tier) != 1 or not _unchanged_sprite(tray)):
        return
    idx = a["shelf"].index(tier)
    for p in tray["pairs"]:
        if (p["before"] not in a["times"] or p["after"] not in b["times"]
                or p["icons"][idx][0] > .72 or p["icons"][idx][1] < 21
                or any(c < .94 or d > 12 for j, (c, d) in enumerate(p["icons"]) if j != idx)):
            return
    if not all(stable([p[k] for p in tray["pairs"]]) for k in ("before", "after")):
        return
    return idx


def assess(q, view, gear, book):
    """Corroborate a use via the roster and pocket change, never a hover alone."""
    rule = view.get("item_rule")
    q, gear = _hints(q, gear, view)
    from . import prep_coupon
    coupon = prep_coupon.held(q, view, book)
    if (not rule or not gear or gear.get("dialog") or gear["id"] != q["id"]
            or not q.get("name") or gear["name"] != q["name"]
            or (not coupon and q["proof"].get("name_frames", 0) < 2 and
                (view.get("title", {}).get("name") != q["name"] or len(view["title"]["hits"]) < 2))
            or set(q["flags"])-{"item_result_unseen", "target_unseen"}-({"brief_name"} if coupon else set())
            or "target_conflict" in gear.get("flags", [])):
        return None
    tier, duration = rule
    if book.items.get(q["name"]) != tier or duration not in (-1, 0):
        return None
    a, b = view["before"], view["after"]
    if not all(stable(v["times"]) for v in (a, b)):
        return None
    proof = view.get("pockets", {})
    pre, post = proof.get("before", []), proof.get("after", [])
    layout, left = _shelf(a, pre)
    later, right = _shelf(b, post)
    tray = view.get("tray", {})
    pressed = tray.get("press")
    flags = ["equipment_from_queue"]
    if coupon:
        flags.append("coupon_receipt")
    if layout and left and right is None and duration == -1:
        right = _missing_neighbor(post, layout, left, pressed, tier)
        if right:
            flags.append("neighbor_recheck")
    if not layout or later not in (None, layout) or left is None or right is None:
        return None
    hover = gear.get("hover")
    if not hover:
        if q["action"] != "item_drag":
            return None
        shifted = change((layout, left), (later, right), tier)
        if shifted:
            return dict(reorder=shifted, flags=["shelf_recheck"])
        return None
    slot, pocket = hover["slot"], hover["pocket"]
    target = book.slots.get(slot, {})
    name = target.get("name")
    if (not name or hover["full"] or pocket not in (0, 1) or proof.get("slot") != slot
            or hover.get("prior_name") not in (None, name) or q.get("target_name") not in (None, name)
            or not a["times"][-1] < hover["start"] <= hover["t"] < b["times"][0]
            or not target["tier"] or target["tier"] != a["slots"].get(slot)
            or target["tier"] != b["slots"].get(slot)):
        return None
    if (any(f["tier"] != target["tier"] for f in pre+post) or len({f["high"] for f in pre+post}) != 1):
        return None
    if "high" in hover and any(f["high"] != hover["high"] for f in pre+post):
        return None
    confident = [f for f in pre+post if f["pose"]["passed"] and f["pose"]["score"] >= .67 and f["pose"]["gap"] >= .10]
    if any(f["pose"]["top"] != name for f in confident):
        return None
    strong = [f for f in confident if f["pose"]["score"] >= .70 and f["pose"]["gap"] >= .12]
    if len(strong) < 2 or strong[-1]["t"]-strong[0]["t"] < .06:
        if duration != -1 or not _unchanged_sprite(tray):
            return None
        flags.append("same_target_sprite")
    if duration == -1 and _bars(pre, pocket) and _bars(post, pocket) and q["action"] == "item_drag":
        # Moving across a hovering target can momentarily light its pocket.
        # A reciprocal tray move with no new bar is still a reorder.
        shifted = change((layout, left), (later, right), tier)
        if shifted and (not pressed or pressed["slot"] == shifted["origin"]):
            return dict(reorder=shifted, flags=["shelf_recheck", "hover_only"])
    if duration == -1:
        if not _visible_gain(pre, post, pocket):
            return None
        if not _bars(pre, pocket):
            flags.append("vacancy_from_hover")
    elif not _bars(pre, pocket) or not _bars(post, pocket):
        return None
    altered = [i for i, (old, new) in enumerate(zip(left, right)) if old != new]
    if not altered and duration == 0 and all(any(f in strong for f in group) for group in (pre, post)):
        if (idx := pager_refill(q, view, tier)) is not None:
            altered = [idx]
            flags.extend(["same_tier_refill", "pager_refill"])
    if (not altered and duration == -1 and pressed and None not in left
            and left[int(pressed["slot"][1:])] == tier):
        # All five badges remain lit, including the spent tier. Require an
        # independent pick-up location AND an actual new equipment segment.
        altered = [int(pressed["slot"][1:])]
        flags.append("same_tier_refill")
    if (len(altered) != 1 or left[altered[0]] != tier
            or pressed and pressed["slot"] != f"t{altered[0]}"):
        return None
    idx = altered[0]
    refilled = right[idx] is not None
    # A full inventory may replace the spent item immediately. A consumable
    # has no permanent equipment bar, so also require an independent result.
    if refilled and (None in left or duration == 0 and not q["proof"].get("result")):
        return None
    current = book.slots.get(f"t{idx}")
    if current and (current.get("tier") != tier or current.get("name") not in (None, q["name"])):
        return None
    if view.get("hover"):
        flags.append("high_ground_target" if hover["high"] else "dense_target")
    if refilled:
        flags.append("shelf_refilled")
    if "same_target_sprite" not in flags and (not any(f in strong for f in pre) or not any(f in strong for f in post)):
        flags.append("one_sided_pose")
    return dict(loadout=dict(slot=slot, target=name, consumable=duration == 0, item_tier=tier,
                             removed_x=layout+idx*74, before=pocket, after=pocket+(duration == -1),
                             supported=True), shelf=left, layout=layout, flags=flags)
