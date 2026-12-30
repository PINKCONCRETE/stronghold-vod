"""Resolve an unreadable drag title only with a unique pressed board unit."""
from __future__ import annotations

from .prep_paths import stable


def endpoints(q, view):
    press = view.get("press") or {}
    aim = view.get("compass") or {}
    src, dst = press.get("slot"), q.get("dest")
    pre, post = view["before"], view["after"]
    if (q["action"] != "drag" or q.get("name") or q.get("origin") not in (None, src)
            or {"aim_conflict", "concurrent_change", "conflicting_name"}.intersection(q["flags"])
            or not src or not dst or src == dst or "," not in src or "," not in dst
            or len(press.get("times", [])) < 3 or not stable(press["times"])
            or not all(stable(v["times"]) for v in (pre, post))
            or aim.get("dest") != dst or not aim.get("facing") or aim.get("conflict")
            or not q["proof"].get("aim_frames") or pre.get("camera") != post.get("camera")):
        return
    tier = pre["slots"].get(src)
    if not tier or post["slots"].get(dst) != tier:
        return
    return src, dst, tier


def pair(q, view):
    sites = endpoints(q, view)
    if not sites:
        return
    src, dst, tier = sites
    aim = view["compass"]
    before = view["before"]["slots"]
    cues = aim.get("prompts", [])
    if (before != view["after"]["slots"] or before.get(dst) != tier
            or aim.get("selected") != aim["facing"] or len(cues) < 2
            or any(side != aim["facing"] for t, side in cues)
            or cues[-1][0]-cues[0][0] < .025):
        return
    return sites


def crossed(scores):
    """A repeatable move of one sprite and a clear reverse match.

    The pointer often hides the displaced operator in one of the two
    samples. Require both *old* tiles to change in both comparisons.
    """
    if len(scores) != 2:
        return False
    reverse = False
    for parts in scores:
        mat = parts[1]  # Face band, clear of the cost and equipment badges.
        (a, b), (c, d) = mat
        if (max(a[0], d[0]) >= .76 or min(a[1], d[1]) <= 26
                or b[0] < .91 or b[1] > 20 or b[0]-a[0] < .20 or a[1]-b[1] < 12):
            return False
        reverse |= c[0] >= .76 and c[1] <= 26 and c[0]-d[0] >= .14 and d[1]-c[1] >= 9
    return reverse


def recover(q, view, roster, path):
    if path["applied"] or path["basis"] != "missing_name":
        return path
    sites = endpoints(q, view)
    if not sites:
        return path
    src, dst, tier = sites
    pre, post, aim = view["before"], view["after"], view["compass"]
    a, b = pre["slots"], post["slots"]
    name = roster.get(src, {}).get("name")
    if (not name or roster[src]["tier"] != tier or path.get("dest") != dst
            or (view.get("title") or {}).get("name") not in (None, name)
            or any(side["names"].get(s, {}).get("name") not in (None, name)
                   for s, side in ((src, pre), (dst, post)))):
        return path
    peer = None
    if dst in a:
        hit = view.get("exchange")
        peer = roster.get(dst, {}).get("name")
        if (not hit or not hit.get("pointed") or pair(q, view) != (src, dst, tier)
                or (hit["src"], hit["dest"], hit["tier"]) != (src, dst, tier)
                or not crossed(hit["scores"]) or not peer or peer == name or roster[dst]["tier"] != tier
                or any(side["names"].get(s, {}).get("name") not in (None, peer)
                       for s, side in ((dst, pre), (src, post)))):
            return path
        basis = "pointed_swap"
    else:
        arrows = aim.get("arrows", [])
        if (src in b or dst in roster or aim.get("landed") != aim["facing"] or len(arrows) < 3
                or not stable([t for t, _ in arrows]) or any(v != aim["facing"] for _, v in arrows)):
            return path
        # Other cost plates can blink out behind a foreground sprite.
        # Accept only a limited number, already known in place, with no
        # competing landing or disappearance of an equal-cost candidate.
        others = [k for k in a.keys() | b.keys() if k not in sites[:2] and a.get(k) != b.get(k)]
        if not 1 <= len(others) <= 2:
            return path
        for k in others:
            old = roster.get(k, {})
            if ("," not in k or not old.get("name") or k in a and k in b
                    or old["tier"] != (a.get(k) or b.get(k)) or a.get(k) == tier
                    or any(v["names"].get(k, {}).get("name") not in (None, old["name"]) for v in (pre, post))):
                return path
        basis = "pointed_landing"
    return dict(path, applied=True, name=name, origin=src, dest=dst, facing=aim["facing"], other=peer,
                basis=basis, verb="swap" if peer else "move",
                flags=sorted(set(path["flags"]) | {"origin_from_pointer", "name_from_queue"}))
