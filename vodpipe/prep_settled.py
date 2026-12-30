"""Wait out a landing animation without crossing another preparation gesture.

These rules never use the current opening or a later drag title as a label.
Ranks, press, aim, and the two local instances have to agree *before* probing.
"""
from __future__ import annotations

from . import prep_guard, prep_settle_hand, prep_settle_pair
from .prep_contacts import window
from .prep_paths import resolve, stable

BASES = ("settled_swap", "returned_shield", "overflow_move")


def _changed(v, src, dest, tier):
    for k, rank in v["before"]["slots"].items():
        if rank != tier or "," not in k:
            continue
        patch = v["changes"].get(k)
        if not patch:
            return False
        c, err = patch["same"]
        if k in (src, dest):
            if c > .71 or err < 28:
                return False
        elif c < .80 or err > 22:
            return False
    return True


def _peer_tracked(view, src, dest, name):
    """A released peer has a clear sprite both before and after the move."""
    pre, post, aim = view["before"], view["after"], view["compass"]
    old, new = pre["names"].get(dest, {}), post["names"].get(src, {})
    if (pre["slots"] != post["slots"] or old.get("name") != name or new.get("name") != name
            or not stable(old["times"]) or not aim.get("agreed") or not aim.get("facing")
            or aim.get("selected") != aim.get("landed") or aim["landed"] != aim["facing"]
            or len(aim.get("arrows", [])) < 3 or len(aim.get("prompts", [])) < 2):
        return False
    for k, rank in pre["slots"].items():
        if "," not in k or rank != pre["slots"][dest]:
            continue
        change = view["changes"].get(k)
        if not change:
            return False
        c, err = change["same"]
        if k in (src, dest):
            if c > .76 or err < 26:
                return False
        elif c < .8 or err > 22:
            # A cost bar on the next row may cover the neighbouring
            # crop. Check that unit independently on both sides.
            a, b = (v["names"].get(k, {}) for v in (pre, post))
            if (not a.get("name") or a["name"] != b.get("name")
                    or not stable(a["times"]) or not stable(b["times"])):
                return False
    return True


def plan(q, view, slots, path):
    return _standard(q, view, slots, path) or prep_settle_pair.plan(q, view, slots, path)


def _standard(q, view, slots, path):
    if hand := prep_settle_hand.plan(q, view, slots, path):
        return hand
    if (path["applied"] or path["basis"] not in ("ambiguous_origin", "unconfirmed_swap",
                                                 "aim_conflict", "concurrent")
            or not q.get("name") or q["action"] not in ("move", "drag")):
        return
    pre, post = view["before"], view["after"]
    a, b = pre["slots"], post["slots"]
    press, aim = view.get("press") or {}, view["compass"]
    src, dest = press.get("slot"), q.get("dest")
    proof, name = q["proof"], q["name"]
    tier = a.get(src)
    if (not src or not dest or src == dest or "," not in src or "," not in dest
            or q.get("origin") not in (None, src) or path.get("origin") not in (None, src)
            or aim.get("dest") != dest or path.get("dest") != dest or aim.get("conflict")
            or not tier or b.get(dest) != tier or dest not in a
            or slots.get(src, {}).get("name") != name or slots[src]["tier"] != tier
            or len(press["times"]) < 3 or not all(stable(x["times"]) for x in (press, pre, post))
            or proof.get("name_frames", 0) < 3 or proof.get("aim_frames", 0) < 1
            or any(side["names"].get(k, {}).get("name") not in (None, name)
                   for side, k in ((pre, src), (post, dest)))):
        return
    other = slots.get(dest, {})
    peer = other.get("name")
    diff = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    p = dict(src=src, dest=dest, tier=tier, name=name)
    if src not in b:
        if (not prep_guard._held_origin(view, src, name) or proof["aim_frames"] < 2
                or q.get("origin") != src or not aim.get("selected")
                or len(aim["prompts"]) < 2 or any(f != aim["selected"] for _, f in aim["prompts"])):
            return
        if (path["basis"] == "concurrent" and q["action"] == "move" and not q["flags"]
                and diff == {src, dest} and peer and peer != name and other["tier"] == a[dest]
                and aim.get("agreed") and len(aim["prompts"]) >= 3
                and pre["names"].get(dest, {}).get("name") in (None, peer)
                and all("h"+str(i) in a for i in range(10))):
            return dict(p, kind="overflow", displaced=other["ref"])
        # The old shield may be almost entirely behind the front row. Demand
        # an actual return into a free hand slot, plus the operator at dest.
        if (path["basis"] != "aim_conflict" or name == "涤火杰西卡" or len(diff) != 2
                or a[dest] != 4 or tier != 4 or dest in slots or dest in pre["names"]
                or view["changes"].get(dest, {}).get("same", [1])[0] >= .55):
            return
        back, = diff-{src}
        if (back in a or not back.startswith("h") or b.get(back) != 4 or back in slots
                or back in post["names"] or proof["left"] != [src] or proof["right"] != [back]):
            return
        owners = sorted(k for k, card in slots.items() if card.get("name") == "涤火杰西卡"
                        and a.get(k) == b.get(k) == card["tier"] == 4 and prep_guard.adjacent(k, dest))
        if owners:
            return dict(p, kind="shield", shield=back, adjacent=owners)
        return
    if (q["action"] != "drag" or path["basis"] not in ("unconfirmed_swap", "ambiguous_origin")
            or "aim_conflict" in q["flags"] or not peer or peer == name or other["tier"] != tier
            or a[dest] != tier or b[src] != tier or len(diff) > 1
            or any(not k.startswith("h") or k in b for k in diff)
            or any(side["names"].get(k, {}).get("name") not in (None, peer)
                   for side, k in ((pre, dest), (post, src)))):
        return
    tracked = _peer_tracked(view, src, dest, peer)
    if tracked or _changed(view, src, dest, tier):
        return dict(p, kind="swap", peer=peer, missing=sorted(diff), tracked=tracked)


def _hits(shots, slot, name, score=.60, gap=.09):
    return [f["t"] for f in shots if slot in f["poses"] and
            (h := f["poses"][slot])["top"] == name and h["score"] >= score and h["gap"] >= gap]


def _multiple(times, count=3):
    return len(times) >= count and times[-1]-times[0] >= .06


def _opposes(shots, key, name):
    return any((h := f["poses"].get(key)) and h["passed"] and h["top"] != name for f in shots)


def _swap(q, v, p, pre, post):
    s, d = p["src"], p["dest"]
    a = v["before"]["slots"]
    # A hand badge can blink out during the landing. It must return before
    # the next action with the same rank and both swapped poses still visible.
    pair = [f for f in post if all(f["ranks"].get(k) == a[k] for k in [s, d]+p["missing"])]
    if _opposes(pair, s, p["peer"]):
        return
    if p.get("crossed"):
        if prep_settle_hand.followed(p, pre, pair):
            return "reserve_cross"
        return
    own = _hits(pair, d, p["name"])
    other = _hits(pair, s, p["peer"])
    if _multiple(sorted(set(own) & set(other))):
        return "both_poses"
    if p.get("hand"):
        if (prep_settle_hand.crossing(q, v, p)
                and _multiple(_hits(pair, s, p["peer"], .60, .13))):
            return "hand_cross"
        return
    if p["tracked"] and _multiple(_hits(pair, s, p["peer"], .74, .16)):
        return "peer_tracked"
    aim = v["compass"]
    if p["missing"] or q["proof"]["aim_frames"] < 2:
        return
    # A fast pickup can leave just one clean frame of the dragged unit,
    # but the other unit has to be independently visible at its new tile.
    if (own and _multiple(other) and aim.get("agreed") and
            _multiple(_hits(pair, d, p["name"], .48, .065), 2)):
        return "peer_pose"


def confirm(q, view, slots, path, samples):
    p = plan(q, view, slots, path)
    if not p:
        return path
    src, dest, name = p["src"], p["dest"], p["name"]
    before, after = samples["before"], samples["after"]
    pre = [f for f in before if f["ranks"].get(src) == p["tier"]]
    post = [f for f in after if f["ranks"].get(dest) == p["tier"]]
    if _opposes(pre, src, name) or _opposes(post, dest, name):
        return path
    aim = view["compass"]
    result = dict(path, applied=True, origin=src, dest=dest, name=name, other=None, verb="move",
                  facing=aim.get("facing") if aim.get("agreed") or aim.get("landed") else None)
    if p["kind"] == "swap":
        if p.get("reciprocal"):
            method = prep_settle_pair.confirm(p, pre, post)
        else:
            method = _swap(q, view, p, pre, post)
        if not method:
            return path
        result.update(verb="swap", other=p["peer"], basis="settled_swap")
        if method == "reserve_cross":
            result["flags"] = path["flags"]+["peer_from_queue"]
    elif p["kind"] == "shield":
        post = [f for f in post if src not in f["ranks"] and f["ranks"].get(p["shield"]) == 4]
        hits = _hits(post, dest, name, .58, .09)
        shields = prep_guard.proof([f["shield"] for f in post if f.get("shield") and
                                    f["shield"]["slot"] == p["shield"] and f["shield"]["score"] >= .90])
        if (not _multiple(hits) or not _hits(post, dest, name, .63, .13)
                or len(shields) < 3 or not set(hits).intersection(s["t"] for s in shields)):
            return path
        result["basis"] = "returned_shield"
        method = "hand_shield_and_pose"
    else:
        if (any(f["overflow"] for f in before)
                or not _multiple(_hits(pre, src, name, .62, .12))):
            return path
        landed = [f for f in post if f["overflow"] and src not in f["ranks"] and
                  all(f["ranks"].get(k) == rank for k, rank in view["after"]["slots"].items()
                      if k.startswith("h"))]
        if not _multiple(_hits(landed, dest, name, .65, .12)):
            return path
        result.update(basis="overflow_move", flags=path["flags"]+["displaced_unlocated"])
        method = "overflow_and_pose"
    return dict(result, settled=dict(plan=p, method=method, before=before, after=after))


def validate(q, step, low, high):
    hit = step.get("settled")
    if not hit:
        raise ValueError("Missing delayed observations")
    start, stop = window(q)
    view, slots = step["evidence"], step["before"]
    for side, lower, upper in (("before", max(low, start-.45), start), ("after", stop+.36, min(high, stop+1.44))):
        times = [v["t"] for v in hit[side]]
        if times != sorted(set(times)) or any(not lower < t < upper for t in times):
            raise ValueError("Delayed pose outside contact")
        for v in hit[side]:
            if (not set(v["poses"]).issubset(v["ranks"]) or
                    any(h["t"] != v["t"] for h in v["poses"].values()) or
                    (v.get("shield") and v["shield"]["t"] != v["t"])):
                raise ValueError("Unrelated pose sample")
    expected = confirm(q, view, slots, resolve(q, view, slots), hit)
    src, dest = step["origin"], step["dest"]
    end = step["after"]
    if (not step["applied"] or step["basis"] not in BASES or
            ("peer_from_queue" in step["flags"]) != (hit["method"] == "reserve_cross") or
            any(step.get(k) != expected.get(k) for k in
                ("settled", "basis", "origin", "dest", "verb", "other", "name", "facing", "applied"))
            or step["ref"] != slots[src]["ref"] or end[dest]["ref"] != step["ref"]
            or end[dest].get("name") != step["name"] or end[dest].get("facing") != step["facing"]):
        raise ValueError("Inconsistent delayed movement")
    if step["verb"] == "swap":
        if (step["peer"] != slots[dest]["ref"] or end[src]["ref"] != step["peer"]
                or end[src]["name"] != step["other"]):
            raise ValueError("Inconsistent exchange peer")
    elif (src in end or step.get("peer") or step.get("return_to") or hit["plan"].get("shield") in end
          or any(v["ref"] == hit["plan"].get("displaced") for v in end.values())):
        raise ValueError("Unseen displaced unit assigned a position")
    label = {"swap": "同费换位复查", "overflow": "满手牌与溢出提示", "shield": "盾牌回手与落点"}
    return [[label[hit["plan"]["kind"]], hit["after"][-1]["t"]]]
