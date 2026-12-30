"""Check a possible same-price exchange at both endpoints after release."""
from __future__ import annotations

from .prep_paths import stable


def plan(q, view, slots, path):
    """Nominate two specific instances before looking at any delayed sprites."""
    if (q["action"] != "drag" or path["applied"]
            or path["basis"] not in ("unconfirmed_swap", "missing_destination", "missing_name",
                                     "aim_conflict", "ambiguous_origin")
            or {"conflicting_name", "concurrent_change"} & set(q["flags"])):
        return
    press, aim = view.get("press") or {}, view["compass"]
    pre, post = view["before"], view["after"]
    src = press.get("slot")
    a, b = pre["slots"], post["slots"]
    unit = slots.get(src, {})
    name, tier = unit.get("name"), unit.get("tier")
    if (not src or not name or not unit.get("ref") or not tier or a.get(src) != tier or b.get(src) != tier
            or q.get("name") not in (None, name) or path.get("origin") not in (None, src)
            or aim.get("conflict") or pre.get("camera") != post.get("camera")
            or len(press["times"]) < 3 or not all(stable(v["times"]) for v in (press, pre, post))):
        return
    # One unrelated badge can flicker. Never accept a third replacement.
    diff = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    if len(diff) > 1 or any(k in a and k in b for k in diff):
        return
    old = q.get("origin")
    if old not in (None, src) and not (diff == {old} and old not in slots and old not in b
                                      and pre["names"].get(src, {}).get("name") == name
                                      and stable(pre["names"][src]["times"])):
        return
    moved = set()
    for k, patch in view["changes"].items():
        similarity, error = patch["same"]
        if a.get(k) == b.get(k) == tier and similarity <= .70 and error >= 32:
            moved.add(k)
    if src not in moved:
        return
    dest = q.get("dest") or path.get("dest") or aim.get("dest")
    if not dest:
        peers = [k for k in moved if k != src and k.startswith("h")]
        if len(peers) > 1:
            peers = [k for k in peers if view["changes"][k]["same"][1] >= 40]
        if len(peers) != 1:
            return
        dest, = peers
    if (dest == src or dest not in moved or path.get("dest") not in (None, dest)
            or aim.get("dest") not in (None, dest)):
        return
    other = slots.get(dest, {})
    peer = other.get("name")
    if (not peer or peer == name or other.get("tier") != tier or not other.get("ref")
            or unit["ref"] == other["ref"]
            or any(side["names"].get(k, {}).get("name") not in (None, label)
                   for side, k, label in ((pre, src, name), (pre, dest, peer),
                                          (post, src, peer), (post, dest, name)))):
        return
    if not stable(pre["names"].get(dest, {}).get("times", [])):
        return
    if dest.startswith("h"):
        if (not src.startswith("h") or aim.get("prompts") or aim.get("arrows")
                or aim.get("dest") or "aim_conflict" in q["flags"]):
            return
    elif (q.get("dest") != dest or aim.get("dest") != dest
          or not (aim.get("landed") or aim.get("agreed"))
          or "aim_conflict" in q["flags"] and not (aim.get("agreed") and aim.get("selected") == aim.get("landed"))):
        return
    return dict(src=src, dest=dest, name=name, peer=peer, tier=tier, kind="swap",
                reciprocal=True, missing=sorted(diff))


def confirm(plan, before, after):
    """Allow asynchronous settling, with at least one simultaneous pair."""
    src, dest, tier = (plan[k] for k in ("src", "dest", "tier"))

    def stamps(frames, slot, name):
        readings = [f["poses"][slot] for f in frames if f["poses"].get(slot)]
        if any(v["passed"] and v["top"] != name for v in readings):
            return set()
        hits = [v for v in readings if v["top"] == name and v["score"] >= .60 and v["gap"] >= .09]
        if (len(hits) < 2 or hits[-1]["t"]-hits[0]["t"] < .06
                or not any(v["passed"] and v["score"] >= .69 for v in hits)):
            return set()
        return {v["t"] for v in hits}

    if not stamps([f for f in before if f["ranks"].get(src) == tier], src, plan["name"]):
        return
    shots = [f for f in after if f["ranks"].get(src) == f["ranks"].get(dest) == tier]
    actor = stamps(shots, dest, plan["name"])
    peer = stamps(shots, src, plan["peer"])
    if actor & peer and len(actor | peer) >= 3:
        return "reciprocal_poses"
