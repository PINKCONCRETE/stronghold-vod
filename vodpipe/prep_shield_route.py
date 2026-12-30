"""Disambiguate operator drags when a mobile shield occupies one of the cells.

The shield never becomes an operator in the roster. Its before and after
positions must be visually corroborated on the same frames as the operator.
"""
from __future__ import annotations

import cv2

from . import prep_guard
from .prep_contacts import window
from .prep_paths import stable

OWNER = "涤火杰西卡"
BASES = ("shield_cross", "shield_hand", "shield_grant")


def badge(gray, slot, plaque, ref):
    """Search only at a tier-IV plaque. The next row can hide one end of the emblem."""
    if slot.startswith("h"):
        return dict(part="full", **prep_guard.score(gray, slot, plaque, ref))
    y = (132, 180, 235, 292)[12-int(slot.split(",")[1])] - 14 * plaque[3]
    x = plaque[1]
    patch = gray[y:y+80, x-2:x+56]
    if patch.shape != (80, 58):
        return
    best = None
    for n in range(19, 25):
        for flip in (False, True):
            icon = cv2.resize(ref[:, ::-1] if flip else ref, (n, round(n*ref.shape[0]/ref.shape[1])),
                              interpolation=cv2.INTER_AREA)
            left, top = 25-round(n/2), 48-round(icon.shape[0]/2)
            for part, first, last in (("top", 0, round(n*.56)), ("bottom", n//3, len(icon))):
                fragment = icon[first:last]
                roi = patch[top+first-4:top+last+5, left-3:left+n+4]
                _, value, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(roi, fragment, cv2.TM_CCOEFF_NORMED))
                if best is None or value > best[0]:
                    best = value, flip, n, part, u-3, v-4
    value, flip, size, part, dx, dy = best
    return dict(part=part, score=round(value, 4), flip=flip, size=size, x=x+23+dx, y=y+48+dy,
                full=prep_guard.score(gray, slot, plaque, ref)["score"])


def _changed(view, slot):
    same = view.get("changes", {}).get(slot, {}).get("same")
    return same and same[0] < .55 and same[1] > 30


def _duplicates(view, slots, src, name):
    for slot, card in slots.items():
        if slot == src or card.get("name") != name:
            continue
        same = view.get("changes", {}).get(slot, {}).get("same")
        if (not same or same[0] < .90 or same[1] > 16
                or any(view[k]["names"].get(slot, {}).get("name") != name for k in ("before", "after"))):
            return False
    return True


def plan(q, view, slots):
    if (q.get("action") not in ("drag", "move") or not q.get("name")
            or q["proof"].get("name_frames", 0) < 4 or "conflicting_name" in q["flags"]
            or not view or not view.get("press") or not view.get("compass")):
        return
    press, cue = view["press"], view["compass"]
    src, dest = press.get("slot"), cue.get("dest")
    who = slots.get(src, {})
    name, tier = who.get("name"), who.get("tier")
    pre, post = view["before"], view["after"]
    a, b = pre["slots"], post["slots"]
    if (not src or not dest or "," not in dest or dest in slots or src == dest
            or q.get("origin") not in (None, src) or q.get("dest") not in (None, dest)
            or len(press["times"]) < 4 or not stable(press["times"])
            or not all(stable(v["times"]) for v in (pre, post)) or pre.get("camera") != post.get("camera")
            or not who.get("ref") or not tier or name != q["name"] or a.get(src) != tier or b.get(dest) != tier
            or pre["names"].get(src, {}).get("name") not in (name, None)
            or post["names"].get(dest, {}).get("name") not in (name, None)
            or not _duplicates(view, slots, src, name)):
        return
    delta = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    if name == OWNER:
        if (not src.startswith("h") or not who.get("received") or tier != 4 or delta != {dest}
                or dest in a or not _changed(view, src) or cue.get("conflict")
                or len(cue.get("outline", [])) < 3 or len(cue.get("arrows", [])) < 3
                or not cue.get("landed") or cue.get("landed") != cue.get("facing")):
            return
        kind, owner, source, result = "shield_grant", src, None, src
    else:
        owners = [k for k, c in slots.items() if c.get("name") == OWNER and c.get("ref")
                  and a.get(k) == b.get(k) == c.get("tier") == 4 and prep_guard.adjacent(k, dest)]
        if (len(owners) != 1 or "," not in src or a.get(dest) != 4 or len(cue.get("prompts", [])) < 2
                or not cue.get("selected") or pre["names"].get(dest) or post["names"].get(src)):
            return
        owner, source = owners[0], dest
        if not delta:
            if (tier != 4 or not prep_guard.adjacent(owner, src) or cue.get("conflict")
                    or len(cue.get("outline", [])) < 3 or cue.get("selected") != cue.get("facing")
                    or not all(_changed(view, k) for k in (src, dest))):
                return
            kind, result = "shield_cross", src
        else:
            hands = [k for k in b.keys()-a.keys() if k.startswith("h") and b[k] == 4]
            if (len(hands) != 1 or hands[0] in slots or src in b or delta != {src, dest, hands[0]}
                    or q.get("origin") != src or q.get("dest") != dest or post["names"].get(hands[0])):
                return
            kind, result = "shield_hand", hands[0]
    return dict(kind=kind, src=src, dest=dest, ref=who["ref"], name=name, tier=tier, source=source,
                result=result, owner=owner, owner_ref=slots[owner]["ref"])


def _run(samples):
    for i, first in enumerate(samples):
        hits = []
        hand = first["slot"].startswith("h")
        for v in samples[i:]:
            if (v["t"]-first["t"] > .6 or hits and v["t"]-hits[-1]["t"] > .135
                    or v["part"] != first["part"] or v["flip"] != first["flip"]
                    or max(abs(v[k]-first[k]) for k in ("x", "y", "size")) > 3
                    or hand and (v["part"] != "full" or v["score"] < .80)
                    or not hand and (v["part"] not in ("top", "bottom") or v["score"] < .79
                                     or v["full"] < .50 or not 19 <= v["size"] <= 24)):
                break
            hits.append(v)
        if (len(hits) >= 3 and stable([v["t"] for v in hits])
                and max(v["score"] for v in hits) >= (.86 if hand else .83)):
            yield hits

def _review(p, data, side, lo, hi):
    frames = data[side]
    pre = side == "before"
    site = p["src"] if pre else p["dest"]
    shield = p["source"] if pre else p["result"]
    times = [f["t"] for f in frames]
    if (len(times) < 3 or times != sorted(set(times)) or not lo < times[0] < times[-1] < hi
            or any(b-a < .014 for a, b in zip(times, times[1:]))):
        return
    poses, badges = [], []
    for f in frames:
        t, a = f["t"], f["ranks"]
        if a.get(site) != p["tier"] or p["kind"] != "shield_grant" and a.get(p["owner"]) != 4:
            return
        pose = f["poses"].get(site)
        if pose and pose["passed"]:
            if pose["t"] != t or pose["top"] != p["name"]:
                return
            if pose["score"] >= .60 and pose["gap"] >= .10:
                poses.append(pose)
        if not shield:
            if p["dest"] in a:
                return
            continue
        if p["kind"] == "shield_hand" and (p["result"] if pre else p["src"]) in a:
            return
        v = f.get("emblem")
        if not v:
            continue
        if (v["slot"] != shield or v["t"] != t or a.get(shield) != 4
                or not 0 <= v["score"] <= 1 or not isinstance(v["flip"], bool)):
            return
        badges.append(v)
    if not shield:
        return [], []
    need_pose = not pre or p["kind"] == "shield_cross"
    for group in _run(badges):
        if not need_pose:
            return group, []
        stamps = {v["t"] for v in group}
        both = [h for h in poses if h["t"] in stamps]
        if (len(both) >= 3 and stable([h["t"] for h in both])
                and (max(h["score"] for h in both) >= .68 or
                     p["kind"] == "shield_cross" and all(h["score"] >= .61 and h["gap"] >= .16 for h in both))):
            return group, [h["t"] for h in both]


def confirm(p, q, data, low, high):
    start, end = window(q)
    first = _review(p, data, "before", max(low, start-.46), start)
    last = _review(p, data, "after", end+.36, min(high, end+1.44))
    if first and last:
        return dict(p, before=first[0], after=last[0], previous=first[1], current=last[1], samples=data)


def inspect(reader, row, q, view, slots, path, low, high):
    if path["applied"] or path["basis"] not in ("unconfirmed_swap", "incomplete_transition", "concurrent"):
        return path
    p = plan(q, view, slots)
    if not p or path.get("origin") not in (None, p["src"]) or path.get("dest") not in (None, p["dest"]):
        return path
    data = reader.read(row, q, p, low, high)
    hit = confirm(p, q, data, low, high)
    if not hit:
        return path
    cue = view["compass"]
    verb = "deploy" if p["kind"] == "shield_grant" else "move"
    move = {k: v for k, v in path.items() if k not in ("peer", "return_to")}
    return dict(move, guard=hit, applied=True, basis=p["kind"], origin=p["src"], dest=p["dest"],
                name=p["name"], other=None, verb=verb, facing=None if cue.get("conflict") else cue.get("facing"))


def validate(q, step, low, high):
    hit, view = step.get("guard"), step["evidence"]
    p = plan(q, view, step["before"])
    cue = view["compass"]
    if (not hit or not p or hit != confirm(p, q, hit["samples"], low, high)
            or not step["applied"] or step["basis"] != p["kind"]
            or step["verb"] != ("deploy" if p["kind"] == "shield_grant" else "move")
            or step.get("peer") or step.get("return_to") or step.get("other")
            or step.get("ref") != p["ref"] or step.get("origin") != p["src"]
            or step.get("dest") != p["dest"] or step.get("name") != p["name"]
            or step.get("facing") != (None if cue.get("conflict") else cue.get("facing"))
            or step["after"].get(p["dest"], {}).get("ref") != p["ref"]
            or p["src"] in step["after"] or p["result"] in step["after"]
            or p["source"] and step["after"].get(p["owner"]) != step["before"][p["owner"]]):
        raise ValueError("Inconsistent mobile shield or dragged operator")
    points = [["移动前盾徽", hit["before"][-1]["t"]]] if hit["before"] else []
    if hit["previous"]:
        points.append(["移动前干员与盾牌同帧", hit["previous"][-1]])
    return points+[["松手后干员与盾牌同帧", hit["current"][-1]], ["盾牌落位", hit["after"][-1]["t"]]]
