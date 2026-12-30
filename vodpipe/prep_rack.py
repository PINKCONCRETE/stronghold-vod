"""Recover a short item operation from independent, registered shelf and unit reads."""
from __future__ import annotations

from .prep_contacts import window
from .prep_shelf import change
from .prep_tray_layout import WIDE_X, WIDE_Y, pitch


def _repeat(stamps, count=2, duration=.06):
    return (len(stamps) >= count and stamps == sorted(set(stamps))
            and stamps[-1]-stamps[0] >= duration
            and all(b-a <= .25 for a, b in zip(stamps, stamps[1:])))


def _pickup(layout, samples, start, old, tier, *, glow=False):
    """A continuous dwell, before the cursor departs. Reject two possible origins."""
    hits = []
    folded = layout == WIDE_X
    bottom, top = (526, WIDE_Y) if folded else (431, 351)
    step = pitch(layout)
    offset, radius = (31, 43.5) if folded else (30, 35)
    for v in samples:
        edge = glow and v["score"] >= .64 and v["margin"] >= .20 and v["gray"] >= .10
        if (not .018 < start-v["t"] <= .36 or v["score"] < .56 or (v["gray"] < .27 and not edge)
                or v["margin"] < .05 or not top <= v["y"] <= bottom):
            continue
        i = round((v["x"]-layout-offset)/step)
        if 0 <= i < 5 and old[i] == tier and abs(v["x"]-layout-offset-i*step) <= radius:
            hits.append((i, v))
    choices = []
    for i, v in hits:
        near = [p for j, p in hits if j == i and max(abs(p["x"]-v["x"]), abs(p["y"]-v["y"])) <= 9]
        stamps = [p["t"] for p in near]
        if glow:
            # The tray illuminates under the pointer at pickup. Only its
            # last frame may lose contrast, following two clear sightings.
            if (len(near) < 3 or near[-1]["gray"] >= .27 or near[-1]["t"]-near[-2]["t"] > .055
                    or any(p["gray"] < .27 for p in near[:-1])
                    or any(p["gray"] < .50 or p["score"] < .70 for p in near[-3:-1])):
                continue
        if (not _repeat(stamps, 3) or start-stamps[-1] > .245
                or max(p["score"] for p in near) < .61
                or any(b-a > .105 for a, b in zip(stamps, stamps[1:]))):
            continue
        choices.append((i, stamps))
    if len({i for i, _ in choices}) != 1:
        return None
    return max(choices, key=lambda x: (len(x[1]), x[1][-1]))


def _run(times):
    spans = [[]]
    for t in times:
        if spans[-1] and t-spans[-1][-1] > .25:
            spans.append([])
        spans[-1].append(t)
    return max(spans, key=len)


def _stable(frames, duration=.06):
    """A late refill can hide briefly. Do not choose between different positive readings."""
    if not _repeat([v["t"] for v in frames], duration=duration):
        return None
    values = []
    for i in range(5):
        seen = [v for v in frames if v["shelf"][i] is not None]
        if not seen:
            values.append(None)
        elif (len({v["shelf"][i] for v in seen}) == 1
              and _repeat(_run([v["t"] for v in seen]), duration=duration)):
            values.append(seen[0]["shelf"][i])
        else:
            return None
    exact = _run([v["t"] for v in frames if v["shelf"] == values])
    return (values, exact) if _repeat(exact, duration=duration) else None


def _reciprocal(pairs, i, j):
    # Two crossed comparisons of each icon, including the displaced one.
    if len(pairs) != 2:
        return False
    best = 0.
    for p in pairs:
        peaks = []
        distinct = True
        for src, dest in ((i, j), (j, i)):
            c, error = p["icons"][src][dest]
            same, old = p["icons"][src][src]
            if c < .72 or error > 21 or c-same < .09 or old-error < 7 and (old <= error or c-same < .18):
                return False
            distinct &= c >= .76 and error <= 19 and c-same >= .18 and old-error >= 6
            peaks.append(c)
        if (max(peaks) < .83 or sum(peaks) < 1.60) and not distinct:
            return False
        best = max(best, max(peaks))
    return best >= .83


def _unchanged(pairs, positions):
    return len(pairs) == 2 and all(m["icons"][j][j][0] >= .88 and m["icons"][j][j][1] <= 18
                                   for m in pairs for j in positions)


def _paired_exchange(pairs, old, i, j):
    """A pointer can partially cover one of four crossed reads, or one neighbour."""
    if len(pairs) != 2:
        return False
    others = [k for k, tier in enumerate(old) if tier and k not in (i, j)]
    clear = 0
    for p in pairs:
        icons = p["icons"]
        for src, dest in ((i, j), (j, i)):
            c, err = icons[src][dest]
            same, cost = icons[src][src]
            if c < .80 or err > 17 or c-same < .15 or cost-err < 6:
                return False
            if any(old[k] == old[i] and (icons[src][k][0] > c-.09 or icons[k][dest][0] > c-.09)
                   for k in others):
                return False
            clear += c >= .93 and err <= 9
    if clear < 3:
        return False
    for k in others:
        reads = [p["icons"][k][k] for p in pairs]
        if any(c < .85 or e > 15 for c, e in reads) or not any(c >= .95 and e <= 9 for c, e in reads):
            return False
    return True


def _bar(side, slot, expected=None):
    samples = [(v["t"], v["units"][slot]) for v in side if slot in v["units"]]
    reads = [(t, x) for t, x in samples if x["count"] is not None]
    if (not samples or len({(x["tier"], x["high"]) for _, x in samples}) != 1
            or max(x["x"] for _, x in samples)-min(x["x"] for _, x in samples) > 5):
        return None
    if not reads and all(x["score"] < .64 for _, x in samples):
        # This may only corroborate the first empty pocket shown by a hover.
        reads = samples
    if expected == 1 and any(x["count"] == 0 for _, x in reads):
        # An item in the tray can occlude a hand unit's bar while the
        # pointer is at rest. Never use a lone flash or a rival positive.
        marked = [(t, x) for t, x in reads if x["count"]]
        if (marked and all(x["count"] == 1 and x["score"] >= .78 for _, x in marked)
                and _repeat([t for t, _ in marked])):
            t, sample = marked[0]
            return dict(count=1, tier=sample["tier"], high=sample["high"], x=sample["x"],
                        times=[t for t, _ in marked], partial=True)
    stamps = [t for t, _ in reads]
    if not _repeat(stamps, 3) or len({x["count"] for _, x in reads}) != 1:
        return None
    f = reads[0][1]
    return dict(count=f["count"], tier=f["tier"], high=f["high"], x=f["x"], times=stamps)


def _gains(a, b, hover):
    for slot in sorted({s for v in a for s in v["units"]}):
        expected = hover.get("pocket") if hover and hover["slot"] == slot else None
        old, new = _bar(a, slot, expected), _bar(b, slot)
        if (not old or not new or old["tier"] != new["tier"] or old["high"] != new["high"]
                or abs(old["x"]-new["x"]) > 5 or new["count"] not in (1, 2)):
            continue
        if old["count"] is None and hover and (hover["slot"], hover["pocket"]) == (slot, 0):
            old = dict(old, count=0, weak=True)
        if old["count"] == new["count"]-1:
            yield slot, old, new


def _same_unit(pairs, slot, strict):
    if len(pairs) != 2 or not all(slot in p["units"] for p in pairs):
        return False
    values = [p["units"][slot] for p in pairs]
    if strict:
        return all(c >= .80 and d <= 19 for c, d in values)
    return all(c >= .72 and d <= 24 for c, d in values) and max(c for c, d in values) >= .84


def _target(view, slots, slot, tier, hover):
    card = slots.get(slot) or {}
    name = card.get("name")
    if not name or card.get("tier") != tier or hover and hover.get("prior_name") not in (None, name):
        return None
    for side in ("before", "after"):
        v = view[side]
        if (v["slots"].get(slot) not in (None, tier)
                or v["names"].get(slot, {}).get("name") not in (None, name)):
            return None
    for side in ("before", "after"):
        for f in view.get("pockets", {}).get(side, []):
            pose = f["pose"]
            if (f["slot"] == slot and pose["passed"] and pose["score"] >= .67
                    and pose["gap"] >= .10 and pose["top"] != name):
                return None
    return name


def _poses(view, slot, name):
    p = view.get("pockets", {})
    hits = [f for side in ("before", "after") for f in p.get(side, [])
            if f["slot"] == slot and f["pose"]["passed"] and f["pose"]["top"] == name
            and f["pose"]["score"] >= .70 and f["pose"]["gap"] >= .12]
    if len(hits) >= 2 and hits[-1]["t"]-hits[0]["t"] >= .06:
        return True
    # Corroboration of an existing target name, never an identification.
    # An idle or back pose can fall below the independent naming threshold.
    weak = [f for side in ("before", "after") for f in p.get(side, [])
            if f["slot"] == slot and f["pose"]["top"] == name and f["pose"]["score"] >= .55
            and f["pose"]["gap"] >= .09]
    return (len(weak) >= 2 and weak[-1]["t"]-weak[0]["t"] >= .06
            and (max(f["pose"]["score"] for f in weak) >= .59 or len(weak) >= 3))


def _stationary(view, slot, tier, hover, name):
    """An unchanged equipment count, with evidence of the same unit on each side."""
    groups = []
    strong = []
    pockets = view.get("pockets") or {}
    for side in ("before", "after"):
        frames = pockets.get(side, [])
        if not frames or any(v["slot"] != slot or v["tier"] != tier or v["high"] != frames[0]["high"]
                             or v["count"] not in (None, hover["pocket"]) for v in frames):
            return
        stamps = [v["t"] for v in frames if v["count"] is not None]
        poses = [v for v in frames if v["pose"]["top"] == name and v["pose"]["score"] >= .55
                 and v["pose"]["gap"] >= .09]
        strong.extend(v["t"] for v in poses if v["pose"]["passed"]
                      and v["pose"]["score"] >= .70 and v["pose"]["gap"] >= .12)
        # At the 6 Hz pose cadence two recognitions can straddle one
        # dim frame. It must still agree, with a clear runner-up gap.
        support = [v["t"] for v in frames if v["pose"]["top"] == name and v["pose"]["score"] >= .50
                   and v["pose"]["gap"] >= .09]
        if (not _repeat(stamps) or len(poses) < 2 or not _repeat(support)
                or max(v["pose"]["score"] for v in poses) < .60):
            return
        groups.append(dict(count=hover["pocket"], tier=tier, high=frames[0]["high"], times=stamps))
    if (groups[0]["high"] == groups[1]["high"] == hover.get("high", groups[0]["high"])
            and _repeat(_run(strong))):
        return groups


def _consume(q, view, slots, info, a, b, pairs, hover, hand=None):
    from .prep_effects import brief
    effect = (view.get("activation") or {}).get("result")
    if not effect:
        return
    short = not hover
    if short and effect["kind"] == "income":
        if view["activation"].get("settled_cash"):
            from .prep_item_detail import tail
            hover = tail(view.get("brief_target", []), q)
        else:
            hover = brief(view.get("brief_target", []), q)
    if not hover or hover["full"] or hover["pocket"] not in (0, 1):
        return
    anchor, release = window(q)
    if not anchor-.018 <= hover["start"] < hover["t"] <= release+.045 or release-hover["t"] > .14:
        return
    slot = hover["slot"]
    old = slots.get(slot, {})
    tier = view["before"]["slots"].get(slot)
    name = old.get("name") or effect.get("name")
    if (not name or not tier or tier != view["after"]["slots"].get(slot) or old.get("tier", tier) != tier
            or q.get("target_name") not in (None, name) or effect.get("name", name) != name
            or _target(view, {slot: dict(name=name, tier=tier)}, slot, tier, hover) != name):
        return
    if short:
        bars = [_bar(side, slot) for side in (a, b)]
        if ((hand != slot and not _same_unit(pairs, slot, True)) or not old.get("ref")
                or any(not bar or bar["count"] != hover["pocket"] or bar["tier"] != tier
                       or bar["high"] != hover["high"] for bar in bars)
                or abs(bars[0]["x"]-bars[1]["x"]) > 5):
            return
    else:
        bars = _stationary(view, slot, tier, hover, name)
    if not bars or not bars[0]["times"][-1] < hover["start"] < hover["t"] < bars[1]["times"][0]:
        return
    return dict(info, kind="consume", dest=slot, target=name, bars=bars, hover=True,
                brief_target=short, reseen=not old.get("name"), effect=effect)


def eligible(q, gear, view):
    return (q["action"] == "item_drag" and gear and not gear.get("dialog") and not gear.get("reorder")
            and not q["proof"].get("result") and "target_conflict" not in gear["flags"]
            and not set(q["flags"])-{"item_result_unseen", "brief_name", "unknown_name"}
            and view.get("item_rule") and (q.get("name") or view.get("title")))


ISSUES = {
    "missing_title": ("gearTitle", "物品名或版本表缺失"),
    "brief_title": ("gearTitle", "物品名只读到一帧"),
    "name_conflict": ("gearTitle", "物品面板和原记录不同名"),
    "tier_conflict": ("gearTitle", "费用牌与版本表不符"),
    "unstable_shelf": ("gearShelf", "物品栏前后没有稳定画面"),
    "layout_change": ("gearShelf", "物品栏位置发生变化"),
    "shelf_conflict": ("gearShelf", "物品栏两次读数不一致"),
    "short_view": ("gearShelf", "落点只出现一瞬"),
    "stale_view": ("gearShelf", "物品栏画面离松手或拖起太远"),
    "pickup": ("gearShelf", "没看到指针从哪个格子拖起"),
    "origin_conflict": ("gearShelf", "拖起位置和已有物品不符"),
    "target": ("gearTarget", "没能确认目标干员"),
    "target_conflict": ("gearTarget", "悬停目标与装备条或队列不符"),
    "sprite": ("gearTarget", "无法确认前后是同一名干员"),
    "dialog": ("gearTarget", "装备替换弹窗的选择待核"),
    "effect": ("gearEffect", "没有独立证据确认消耗效果"),
    "no_gain": ("gearEffect", "未读到明确的装备增加或换位"),
    "ambiguous": ("gearEffect", "物品栏与装备条的变化无法一一对应"),
    "unchanged": ("gearEffect", "未见阶数变化，同阶换位或补位待核"),
    "incomplete": ("gearEffect", "拖动有其他未解决的线索"),
}


def blocked(q, gear, view):
    if not (q.get("name") or view.get("title")) or not view.get("item_rule"):
        return "missing_title"
    if (gear or {}).get("dialog"):
        return "dialog"
    if "target_conflict" in (gear or {}).get("flags", []):
        return "target_conflict"
    if q["action"] == "equip":
        return "target"
    return "incomplete"


def decide(q, gear, view, slots, data, *, recent=None):
    result = classify(q, gear, view, slots, data, recent=recent)
    return result if isinstance(result, dict) else None


def classify(q, gear, view, slots, data, *, recent=None):
    """Return a transition or the first unmet requirement. Never use the latter as an action."""
    if data.get("detail"):
        from . import prep_item_detail
        return prep_item_detail.classify(q, gear, view, slots, data, recent)
    if data.get("item_icon"):
        from . import prep_item_icons
        return prep_item_icons.classify(q, gear, view, slots, data, recent)
    return _classify(q, gear, view, slots, data, recent=recent, corroborated=False)


def _classify(q, gear, view, slots, data, *, recent, corroborated, hand=None):
    if data.get("drop"):
        from . import prep_shelf_drop
        if hit := prep_shelf_drop.confirm(q, gear, view, slots, data):
            return hit
    if not eligible(q, gear, view):
        return blocked(q, gear, view)
    title = view.get("title") or {}
    name = q.get("name") or title.get("name")
    if not name or name not in (gear["name"], title.get("name")) or title.get("name", name) != name:
        return "name_conflict"
    tier, duration = view["item_rule"]
    if duration == 0 and name == "博士投影":
        from . import prep_projection
        if spent := prep_projection.release(q, gear, view, slots, data):
            return spent
    a = [v for v in data["before"] if v.get("shelf") is not None]
    b = [v for v in data["after"] if v.get("shelf") is not None]
    layouts = {v["layout"] for v in a+b if v.get("layout")}
    x, y = _stable(a), _stable(b, duration=.028)
    if len(layouts) != 1 or not x or not y:
        return "layout_change" if len(layouts) > 1 else "unstable_shelf"
    layout, = layouts
    anchor, release = window(q)
    hit = _pickup(layout, data["press"], anchor, x[0], tier)
    hover = gear.get("hover") or view.get("hover")
    glow = False
    if (not hit and duration == -1 and hover and not hover.get("full") and x[0].count(tier) == 1
            and q["proof"].get("name_frames", 0) >= 3 and min(len(x[1]), len(y[1])) >= 3):
        # Permit one obscured cursor frame only for a verified equipment
        # gain at the hovered pocket. A full shelf can refill immediately.
        gains = list(_gains(a, b, hover))
        if (len(gains) == 1 and gains[0][0] == hover["slot"] and gains[0][1]["count"] == hover["pocket"]
                and not any(gains[0][1].get(k) for k in ("partial", "weak"))
                and _same_unit(data["pairs"], hover["slot"], True)
                and _unchanged(data["pairs"], [j for j, cost in enumerate(x[0]) if cost and cost != tier])):
            hit = _pickup(layout, data["press"], anchor, x[0], tier, glow=True)
            glow = bool(hit)
    if not hit:
        return "pickup"
    i, press = hit
    old, before = x
    new, after = y
    src = f"t{i}"
    previous = slots.get(src, {})
    if old[i] != tier or previous.get("tier", tier) != tier or previous.get("name") not in (None, name):
        return "origin_conflict"
    if anchor-before[-1] > .4 or after[0]-release > .68:
        return "stale_view"
    if any(view[k].get("layout") not in (layout, None) or view[k].get("shelf") not in (None, side)
           for k, side in (("before", old), ("after", new))):
        return "shelf_conflict"
    info = dict(origin=src, name=name, tier=tier, layout=layout, before=before, after=after,
                left=old, right=new, press=press)
    pairs = data["pairs"]
    if any(pair["before"] not in before or pair["after"] not in after for pair in pairs):
        return "shelf_conflict"
    if glow:
        info["pickup_glow"] = True
    gains = list(_gains(a, b, hover))
    multi = corroborated or q["proof"].get("name_frames", 0) >= 2 or len(title.get("hits", [])) >= 2
    brief = after[-1]-after[0] < .06
    if brief and not (multi and len(before) >= 3 and len(pairs) == 2 and old.count(tier) == 1
                      and new.count(tier) == 1 and len(press) >= 3):
        return "short_view"

    def recheck(issue):
        if brief or not multi or duration != -1:
            return issue
        from . import prep_equip_chain
        return prep_equip_chain.corroborate(q, view, slots, data, info, hover, gains, recent) or issue

    if not gains:
        if (duration == 0 and not brief and multi and new[i] != old[i]
                and (not new[i] or None not in old) and all(old[j] == new[j] for j in range(5) if j != i)):
            if not view.get("activation"):
                return "effect"
            return _consume(q, view, slots, info, a, b, pairs, hover, hand) or "target"
        shifted = change((layout, old), (layout, new), tier)
        if shifted and shifted["origin"] == src:
            j = int(shifted["dest"][1:])
            required = .87 if brief else .72
            if (len(pairs) == 2 and all(m["icons"][i][j][0] >= required and m["icons"][i][j][1] <= 23
                                        for m in pairs)):
                return dict(info, kind="order", dest=shifted["dest"], brief=brief)
        if not brief and old == new and len(pairs) == 2:
            robust = multi and not hover and min(len(before), len(after)) >= 3
            dests = [j for j in range(5) if j != i and old[j] == tier and
                     (_reciprocal(pairs, i, j) or robust and _paired_exchange(pairs, old, i, j))]
            if len(dests) == 1:
                j = dests[0]
                if (_unchanged(pairs, [k for k in range(5) if old[k] and k not in (i, j)])
                        or robust and _paired_exchange(pairs, old, i, j)):
                    return dict(info, kind="cross", dest=f"t{j}")
            quiet = (duration == 0 and not q["proof"].get("left") and not q["proof"].get("right")
                     and not view.get("activation"))
            if multi and (duration == -1 or quiet) and min(len(before), len(after)) >= 3:
                if duration == -1 and _unchanged(pairs, [k for k in range(5) if old[k]]):
                    return dict(info, kind="steady")
                if data.get("icon_run"):
                    from .prep_shelf_still import confirm
                    repeat = confirm(data, info, hover)
                    if repeat and (not repeat.get("outline") or
                                   duration == -1 and q["proof"].get("name_frames", 0) >= 3):
                        return dict(info, kind="steady", repeated=repeat)
        if not multi:
            return "brief_title"
        return "unchanged" if old == new else "effect" if duration == 0 else recheck("no_gain")
    # Both forms share a title and duration=0 in the local catalogue. Only the
    # normal projection remains in a pocket until the next round. A single
    # verified extra segment with a vacated tray slot distinguishes that form.
    delayed = (name == "博士投影" and (tier, duration) == (5, 0) and bool(hover)
               and new[i] is None and not previous.get("golden"))
    if (brief or not multi or duration != -1 and not delayed
            or len(gains) != 1 or any(old[j] != new[j] for j in range(5) if j != i)
            or new[i] and None in old):
        return "ambiguous" if multi else "brief_title"
    slot, pre, post = gains[0]
    if hover and (hover["slot"] != slot or hover.get("full") or hover["pocket"] != pre["count"]
                  or hover.get("high", pre["high"]) != pre["high"]):
        return "target_conflict"
    target = _target(view, slots, slot, pre["tier"], hover)
    if not target or q.get("target_name") not in (None, target):
        return "target"
    if (pre.get("partial") and (not hover or hover.get("prior_name") != target or not _poses(view, slot, target))
            or pre.get("weak") and (not hover or not _same_unit(pairs, slot, True) or post["count"] != 1)):
        return "sprite"
    if not hover:
        if old == new or (hand != slot and not _same_unit(pairs, slot, True)):
            return recheck("sprite")
    elif not _same_unit(pairs, slot, False) and not _poses(view, slot, target):
        if duration == -1:
            from . import prep_equip_chain
            if attached := prep_equip_chain.after_merge(q, view, slots, pairs, info, hover, gains[0], recent):
                return attached
        return recheck("sprite")
    if delayed:
        info["delayed"] = True
    return dict(info, kind="gain", dest=slot, target=target, bars=[pre, post], hover=bool(hover))


def apply(book, q, view, review):
    """Record a verified transition. A steady shelf never consumes an instance."""
    kind = review["kind"]
    name = review["name"]
    src = review["origin"]
    tier = review["tier"]
    if book.items.get(name) != tier and not (kind == "order" and review.get("drop") and name is None):
        raise ValueError("Unrecognized item tier for the current version")
    if kind == "steady":
        extra = ["item_from_icon"] if review.get("item_icon") else []
        return dict(name=name, origin=src, basis="rack_steady", applied=False, flags=["rack_unchanged"]+extra)
    if kind in ("order", "cross"):
        result = book.reorder(dict(q, name=name, origin=src, dest=review["dest"]),
                              dict(reorder=dict(tier=tier, before=review["left"], after=review["right"])), q["t_s"])
        result["verb"] = "item_reorder"
        if kind == "cross":
            result["flags"].append("same_tier_exchange")
        if review.get("drop"):
            result["flags"].append("shelf_release")
            if not review["title"] and not review.get("item_icon"):
                result["flags"].append("item_from_queue" if name else "unread_item")
        if review.get("brief"):
            result["flags"].append("brief_landing")
    else:
        before, after = review["bars"]
        gear = dict(loadout=dict(supported=True, target=review["target"], slot=review["dest"], item_tier=tier,
                                 removed_x=review["layout"]+int(src[1:])*pitch(review["layout"]),
                                 consumable=kind in ("consume", "projection"),
                                 before=before["count"], after=after["count"]))
        left = dict(view["before"], shelf=review["left"], layout=review["layout"])
        result = book.equip(dict(q, name=name, target_name=review["target"]), gear, dict(view, before=left), q["t_s"])
        if result["applied"] and review.get("delayed"):
            book.slots[review["dest"]]["gear"][-1]["until_next_round"] = True
            result["flags"].append("delayed_equipment")
        if kind == "projection":
            result["flags"].append("golden_projection")
        if kind == "consume":
            result["flags"].append("activation_confirmed")
            if review["target"] in book.custom and review["target"] not in book.tiers:
                result["flags"].append("custom_tier")
            if review["reseen"]:
                result["flags"].append("target_reseen")
            if review["brief_target"]:
                result["flags"].append("brief_target")
        if not review["hover"]:
            result["flags"].append("target_from_bars")
        if before.get("weak"):
            result["flags"].append("vacancy_from_hover")
        if review["right"][int(src[1:])]:
            result["flags"].append("shelf_refilled")
            if review["left"] == review["right"]:
                result["flags"].append("same_tier_refill")
    if not result["applied"]:
        raise ValueError("Incompatible shelf reconstruction")
    result["flags"].append("rack_recheck")
    if review.get("item_icon"):
        result["flags"].append("item_from_icon")
    if review.get("detail"):
        result["flags"].append("item_detail_check")
    if review["layout"] == WIDE_X:
        result["flags"].append("folded_shelf")
    return result


def validate(q, gear, step, lo, hi, *, recent=None, row=None):
    """Bind the observation to the same drag, adjacent actions and instance snapshot."""
    proof = step.get("rack")
    if not proof:
        if set(step["flags"]) & {"rack_recheck", "rack_unchanged", "same_tier_exchange", "target_from_bars",
                                 "shelf_release", "item_from_queue", "unread_item", "item_from_icon",
                                 "item_detail_check"}:
            raise ValueError("Missing shelf evidence")
        return []
    data, hit = proof["samples"], proof["result"]
    start, end = window(q)
    for side, low, high in (("before", max(lo, start-1.16), start),
                            ("press", max(lo, start-.36), start),
                            ("after", end, min(hi, end+.94))):
        times = [v["t"] for v in data[side]]
        if times != sorted(set(times)) or any(not low < t < high for t in times):
            raise ValueError("Shelf reading outside the item operation")
    from .prep_rack_probe import endpoints
    for side in ("before", "after"):
        if any(len(v["shelf"]) != 5 for v in data[side] if v.get("shelf") is not None):
            raise ValueError("Incomplete item shelf")
        times = [v["t"] for v in endpoints(data[side])]
        if len(times) != 2 or [m[side] for m in data["pairs"]] != times:
            raise ValueError("Mismatched paired icon readings")
    if (not hit or decide(q, gear, step["evidence"], step["before"], data, recent=recent) != hit
            or hit["origin"] != step["origin"] or hit["name"] != step["name"]
            or hit.get("target") != step.get("target") or hit.get("dest") != step.get("dest")
            or step["applied"] != (hit["kind"] != "steady")):
        raise ValueError("Different item operation")
    if hit["kind"] == "gain":
        unit = step["before"][hit["dest"]]
        worn = step["after"][hit["dest"]]["gear"][-1]
        if (step["basis"] != "equipped" or unit["ref"] != step.get("target_ref")
                or worn["ref"] != step["ref"] or worn["name"] != hit["name"]
                or bool(hit.get("delayed")) != bool(worn.get("until_next_round"))
                or bool(hit.get("delayed")) != ("delayed_equipment" in step["flags"])):
            raise ValueError("Uncorroborated equipment gain")
    elif hit["kind"] in ("consume", "projection"):
        old = step["before"].get(hit["dest"], {})
        new = step["after"].get(hit["dest"], {})
        if "custom_tier" in step["flags"] and (not old.get("ref") or old.get("name") != hit["target"]
                or old.get("tier") not in (5, 6) or any(b["tier"] != old["tier"] for b in hit["bars"])):
            raise ValueError("Custom operator tier disagrees with observed unit")
        if (step["basis"] != "consumed" or not new or new["ref"] != step.get("target_ref")
                or new["name"] != hit["target"] or new["tier"] != hit["bars"][0]["tier"]
                or old.get("ref", new["ref"]) != new["ref"] or old.get("gear", []) != new.get("gear", [])
                or step["before"].get(hit["origin"], {}).get("ref", step["ref"]) != step["ref"]
                or any(unit["ref"] == step["ref"] or any(x and x["ref"] == step["ref"]
                       for x in unit.get("gear", [])) for unit in step["after"].values())):
            raise ValueError("Consumed item or target disagrees with inventory")
    elif hit["kind"] != "steady":
        if (step.get("verb") != "item_reorder" or step["ref"] != step["after"][hit["dest"]]["ref"]
                or hit["kind"] == "cross" and step["peer"] != step["after"][hit["origin"]]["ref"]):
            raise ValueError("Uncorroborated item exchange")
    result = [["物品原位", hit["before"][0]], ["拖起指针", hit["press"][-1]], ["物品落定", hit["after"][-1]]]
    if hit.get("pickup_glow"):
        result.insert(1, ["高亮前指针", hit["press"][-2]])
    if bool(hit.get("detail")) != ("item_detail_check" in step["flags"]):
        raise ValueError("Missing item detail verification")
    if detail := hit.get("detail"):
        if strip := detail.get("strip"):
            if any(not lo < f["t"] < hi for k in ("before", "after") for f in data["hand_strip"][k]):
                raise ValueError("Identity comparison crosses another action")
            result.extend([["拖起前的干员", strip["before"][0]], ["落定后同一干员", strip["after"][-1]]])
        if detail["source"] == "glyph":
            result.extend([["物品字形 · "+hit["name"], t] for t in (detail["times"][0], detail["times"][-1])])
        if hit["kind"] == "consume":
            times = step["evidence"]["activation"]["samples"]
            if not times or not lo < times[0][0] < times[-1][0] < hi:
                raise ValueError("Payment crosses another action")
    if bool(hit.get("item_icon")) != ("item_from_icon" in step["flags"]):
        raise ValueError("Missing icon corroboration")
    if icon := hit.get("item_icon"):
        from . import prep_item_icons
        if not row or not prep_item_icons.check(data["item_icon"], prep_item_icons.recording(row), row["game"]):
            raise ValueError("Item templates from the same recording or a different request")
        result.extend([["物品图标 · "+hit["name"], t] for t in icon["times"]])
    if bool(hit.get("drop")) != ("shelf_release" in step["flags"]):
        raise ValueError("Missing item release evidence")
    if drop := hit.get("drop"):
        if (any(not lo < x["t"] < hi for x in data["drop"])
                or step["before"][hit["origin"]]["ref"] != step["ref"]
                or hit["origin"] in step["after"]
                or ("unread_item" in step["flags"]) != (hit["name"] is None)
                or ("item_from_queue" in step["flags"]) != bool(hit["name"] and not hit["title"] and not icon)):
            raise ValueError("Unrelated empty-slot item release")
        result.extend([["物品栏高亮消失", drop["edge"]], ["松手指针", drop["times"][-1]]])
    if link := hit.get("contact"):
        if (hit["kind"] != "gain" or step["target_ref"] != link["ref"]
                or bool(link.get("new_baseline")) != ("gear_history_gap" in step["flags"])
                or link["prior"] and link["prior"]["t"] != lo):
            raise ValueError("Equipment linked to another unit or prior deployment")
        result.append(["空装备格悬停", link["pocket"]])
        if link.get("promotion_pose"):
            result.append(["精锐原格复查", link["promotion_pose"][-1]])
        elif link["prior"]:
            result.append(["同一干员刚落地", link["prior"]["t"]])
        if link.get("new_baseline"):
            result.append(["重新核对装备数量", link["new_baseline"][-1]])
    if hit["kind"] in ("gain", "consume", "projection"):
        result.extend([["装备条复查 · 前", hit["bars"][0]["times"][-1]],
                       ["装备条复查 · 后", hit["bars"][1]["times"][-1]]])
    if repeat := hit.get("repeated"):
        result.extend([["原图案", repeat["before"][0]], ["再次核对原图案", repeat["after"][-1]]])
    return result
