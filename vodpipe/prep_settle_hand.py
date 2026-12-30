"""Swaps that keep the reserve badge exactly where it was."""
from __future__ import annotations

from .prep_paths import stable


def plan(q, v, slots, path):
    if (path["applied"] or path["basis"] not in ("missing_name", "unconfirmed_swap")
            or q["action"] != "drag" or {"concurrent_change", "aim_conflict", "conflicting_name"} & set(q["flags"])):
        return
    pre, post, aim = v["before"], v["after"], v["compass"]
    a, b = pre["slots"], post["slots"]
    press = v.get("press") or {}
    src = press.get("slot")
    if (not src or not src.startswith("h") or not a.get(src) or a != b
            or len(press["times"]) < 3 or not all(stable(w["times"]) for w in (pre, post, press))
            or q.get("origin") not in (None, src) or path.get("origin") not in (None, src)
            or pre.get("camera") != post.get("camera") or aim["conflict"]):
        return
    card = slots.get(src, {})
    name = card.get("name")
    if (not name or card["tier"] != a[src] or q.get("name") not in (None, name)
            or pre["names"].get(src, {}).get("name") != name or not stable(pre["names"][src]["times"])):
        return
    changed = set()
    for k, cost in a.items():
        if cost != a[src]:
            continue
        patch = v["changes"].get(k)
        if not patch:
            return
        c, delta = patch["same"]
        if c < .6 and delta >= 32:
            changed.add(k)
        elif c < .8 or delta > 25:
            return
    if len(changed) != 2 or src not in changed:
        return
    dst, = changed-{src}
    peer = slots.get(dst, {}).get("name")
    if (not peer or peer == name or slots[dst]["tier"] != a[dst] or q.get("dest") not in (None, dst)
            or path.get("dest") not in (None, dst)
            or pre["names"].get(dst, {}).get("name") not in (None, peer)
            or post["names"].get(dst, {}).get("name") not in (None, name)
            or post["names"].get(src, {}).get("name") not in (None, peer)):
        return
    if dst.startswith("h"):
        if aim.get("dest") or aim.get("prompts") or aim.get("arrows"):
            return
        if not stable(pre["names"].get(dst, {}).get("times", [])):
            if not _exchange(v, slots, src, dst):
                return
            return dict(src=src, dest=dst, tier=a[src], kind="swap", hand=True, missing=[],
                        name=name, peer=peer, crossed=True)
    else:
        votes = aim.get("prompts", [])
        if (aim.get("dest") != dst or q.get("dest") != dst or not aim.get("selected")
                or q["proof"].get("aim_frames", 0) < 2 or len(votes) < 3
                or any(face != aim["selected"] for t, face in votes)):
            return
    return dict(src=src, dest=dst, tier=a[src], kind="swap", hand=True, missing=[], name=name, peer=peer)


def _exchange(v, slots, src, dst):
    """Read both cross-patches when the unpressed unit has no clear name."""
    if (not slots[src].get("ref") or not slots[dst].get("ref") or slots[src]["ref"] == slots[dst]["ref"]
            or not slots[dst].get("received") or v.get("press_glow")):
        return False
    for a, b in ((src, dst), (dst, src)):
        patch = v["changes"][a]
        score, diff = patch.get("cross", {}).get(b, (0, 255))
        if score < .86 or diff > 20 or patch["same"][0] > .5 or patch["same"][1] < 40:
            return False
    return True


def followed(p, pre, post):
    """Only the two nominated cards may switch. Track the pressed one across release."""
    for frames, key, name in ((pre, p["src"], p["name"]), (post, p["dest"], p["name"])):
        hits = [h for f in frames if (h := f["poses"].get(key)) and h["passed"]]
        if (any(h["top"] != name for h in hits) or len(hits) < 3 or hits[-1]["t"]-hits[0]["t"] < .09
                or sum(h["score"] >= .65 and h["gap"] >= .15 for h in hits) < 3):
            return False
    return True


def crossing(q, v, p):
    """The peer leaves its board tile and matches in hand after the dust clears."""
    src, dst = p["src"], p["dest"]
    if dst.startswith("h") or q.get("name") or q["proof"].get("name_frames"):
        return False
    reverse = v["changes"][dst].get("cross", {}).get(src, [0, 255])
    forward = v["changes"][src].get("cross", {}).get(dst, [0, 255])
    return (reverse[0] >= .9 and reverse[1] <= 14 and forward[0] >= .64 and forward[1] <= 26
            and all(v["changes"][k]["same"][0] < .4 for k in (src, dst)))
