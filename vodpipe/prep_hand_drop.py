"""Recognize a deployment whose hand badge remains at the original cost."""
from __future__ import annotations

from .prep_paths import stable


def _witness(side, slot, name):
    pose = side["names"].get(slot, {})
    return pose.get("name") == name and stable(pose.get("times", []))


def _alternatives(view, src, dst, tier):
    """Every alternative with this price must stay put, including duplicate names."""
    old, new = view["before"], view["after"]
    for s, cost in old["slots"].items():
        if cost != tier or s in (src, dst):
            continue
        same, delta = view["changes"].get(s, {}).get("same", (0, 255))
        pre = old["names"].get(s, {}).get("name")
        post = new["names"].get(s, {}).get("name")
        if same < .76 or delta > 20 or pre and post and pre != post:
            return False
        if same < .85 and (not pre or pre != post):
            return False
    return True


def recover(q, view, roster, path):
    """Look for exactly one altered hand sprite, not a guess from the supply count."""
    if (q["action"] != "drag" or path["applied"]
            or path["basis"] not in ("incomplete_transition", "unconfirmed_swap")
            or {"aim_conflict", "concurrent_change", "conflicting_name"}.intersection(q["flags"])):
        return path
    pre, post, aim = view["before"], view["after"], view["compass"]
    a, b = pre["slots"], post["slots"]
    press = view.get("press") or {}
    src, dst = path.get("origin") or press.get("slot"), path.get("dest")
    name = q.get("name") or (view.get("letter") or {}).get("name")
    if (not name or not src or not src.startswith("h") or not dst or "," not in dst
            or q.get("origin") not in (None, src) or q.get("dest") != dst
            or press.get("slot", src) != src or pre.get("camera") != post.get("camera")
            or not stable(pre["times"]) or not stable(post["times"]) or not a.get(src)
            or a[src] != b.get(src) or b.get(dst) != a[src]
            or not all(a.get(k) == b.get(k) for k in a.keys() | b.keys() if k != dst)
            or roster.get(src, {}).get("name") != name or roster[src].get("tier") != a[src]
            or (view.get("title") or {}).get("name") not in (None, name)
            or pre["names"].get(src, {}).get("name") not in (None, name)
            or post["names"].get(dst, {}).get("name") not in (None, name)
            or not _alternatives(view, src, dst, a[src])):
        return path
    side = aim.get("facing")
    arrows, prompts = aim.get("arrows", []), aim.get("prompts", [])
    if (not side or not aim.get("agreed") or aim.get("conflict") or aim.get("dest") != dst
            or side != aim.get("selected") or side != aim.get("landed")
            or len(arrows) < 3 or not stable([t for t, _ in arrows]) or len(prompts) < 2
            or any(mark != side for _, mark in arrows+prompts)):
        return path
    pressed = len(press.get("times", [])) >= 3 and stable(press["times"])
    read = q["proof"].get("name_frames", 0) >= 3
    seen = _witness(pre, src, name)
    same, delta = view["changes"].get(src, {}).get("same", (1, 0))
    peer = None
    if dst in a:
        peer = roster.get(dst, {}).get("name")
        match, old = view["changes"].get(dst, {}).get("same", (1, 0))
        if (path["basis"] != "unconfirmed_swap" or not peer or name == peer or a[dst] != a[src]
                or not _witness(pre, dst, peer) or roster[dst].get("tier") != a[dst]
                or post["names"].get(src, {}).get("name") not in (None, peer)
                or max(same, match) > .65 or min(delta, old) < 32
                or not (read and (pressed or seen or roster[src].get("received")) or
                        pressed and seen and (view.get("letter") or {}).get("name") == name)):
            return path
        basis, verb = "hand_exchange", "swap"
    else:
        # A new token can occupy the vacated slot at once. Its identity
        # is unknown. Never give it the operator's ref or emit a second move.
        if (path["basis"] != "incomplete_transition" or not pressed or not read or dst in roster
                or src in post["names"] or same > .32 or delta < 40
                or not (seen or roster[src].get("received"))):
            return path
        basis, verb = "hand_refilled", "deploy"
    return dict(path, applied=True, name=name, origin=src, dest=dst, facing=side, other=peer, basis=basis,
                verb=verb, flags=sorted(set(path["flags"]) | {"appearance_check"}))


def validate(q, step):
    exchange = step["basis"] == "hand_exchange"
    src, dst = step["origin"], step["dest"]
    initial = dict(origin=src if exchange else None, dest=dst, applied=False, flags=[],
                   basis="unconfirmed_swap" if exchange else "incomplete_transition")
    path = recover(q, step["evidence"], step["before"], initial)
    if (not step["applied"] or not path["applied"] or
            any(path[k] != step.get(k) for k in ("basis", "verb", "name", "origin", "dest", "other", "facing"))
            or step["before"][src]["ref"] != step.get("ref") or step["after"][dst]["ref"] != step.get("ref")
            or exchange and (step["before"][dst]["ref"] != step.get("peer")
                             or step["after"][src]["ref"] != step.get("peer"))
            or not exchange and src in step["after"]):
        raise ValueError("Unverified same-cost hand change")
