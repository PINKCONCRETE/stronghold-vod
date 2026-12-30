"""Corroborate preparation moves without borrowing a later board or a later action."""
from __future__ import annotations

from collections import defaultdict

from .prep_compass import pick
from .prep_contacts import actions
from .prep_spots import adjacent, ranks, split


def _consistent(v):
    return next(iter(v)) if len(v) == 1 else None


def _stamps(frames):
    return [f["t"] for f in frames]


def stable(times):
    return len(times) >= 2 and .06 <= times[-1]-times[0] <= .62


def _view(frames, poses):
    """A partial board can show an occupant, but cannot prove an empty inventory."""
    times, slots = _stamps(frames), ranks(frames)
    support = defaultdict(list)
    for f in frames:
        for v in poses.get(f["t"], []):
            k = v["slot"]
            if k not in f["slots"] or f["slots"][k][0] != v["tier"]:
                raise ValueError("Pose not attached to its observed plaque")
            if (v["passed"] and v["score"] >= .64 and v["gap"] >= .10
                    and slots.get(k) == v["tier"]):
                support[k].append(v)
    named = {}
    for slot, hits in sorted(support.items()):
        chosen = _consistent({(v["top"], v["high"]) for v in hits})
        if chosen and max(v["score"] for v in hits) >= .70:
            named[slot] = dict(name=chosen[0], times=_stamps(hits))
    shelves = {tuple(v["shelf"]) for v in frames if v.get("shelf") is not None}
    layouts = {v["layout"] for v in frames if v.get("layout") is not None}
    shelf = None
    if (stable(times) and len(shelves) == 1 and len(layouts) <= 1
            and all(v.get("shelf") is not None for v in frames)):
        shelf = list(next(iter(shelves)))
    return dict(times=times, slots=slots, names=named, shelf=shelf, layout=_consistent(layouts))


def _facing(samples, dest):
    """Consecutive decoded frames only. Never assume an absent mark means up."""
    votes = []
    for f in samples:
        if f["mode"] == "gap":
            break
        hit = f.get("arrows", {}).get(dest)
        if hit and hit["passed"]:
            votes.append((f["t"], hit["top"]))
    return votes


def _direction(votes):
    if not votes:
        return None
    pairs = [(t, z, v) for (t, v), (z, d) in zip(votes, votes[1:]) if d == v and .015 <= z-t <= .155]
    latest = votes[-1][1]
    if pairs and pairs[-1][2] == latest and votes[-1][0]-pairs[-1][1] <= .14:
        return latest


def compass(q, pre, post, release):
    dest = q.get("dest")
    outline = defaultdict(set)
    readings = release.get("diamond", [])
    votes = [(v["t"], v["slot"], mark) for v in readings if (mark := pick(v["corners"]))]
    chosen = _consistent({k for _, k, _ in votes})
    if not dest and not votes:
        # A clipped cancel button can lose the target. The *outline*
        # (including all four vertices) localizes a tile, never a facing.
        for v in readings:
            if min(c[0] for c in v["corners"]) >= .38:
                outline[v["slot"]].add(v["t"])
        chosen = _consistent({s for s, stamps in outline.items() if len(stamps) >= 3})
    if dest and chosen and dest != chosen:
        raise ValueError("Direction marker on the wrong tile")
    dest = dest or chosen
    prompts = [(t, side) for t, k, side in votes if k == dest and -.07 <= q["t_s"]-t <= .22]
    old = _facing(pre[::-1], dest)[::-1]
    end = _facing(post, dest)
    start, selected, landed = map(_direction, (old, prompts, end))
    mixed = len({v for _, v in end}) > 1
    if mixed:
        landed = None
    conflict = mixed or bool(prompts and end and prompts[-1][1] != end[-1][1])
    agreed = bool(prompts and end and not conflict)
    final = None if conflict else landed or selected or (end[-1][1] if agreed else None)
    return dict(dest=dest, previous=start, selected=selected, landed=landed, facing=final,
                outline=sorted(outline.get(chosen, ())),
                agreed=agreed, conflict=conflict, prompts=prompts, arrows=end, prior=old)


def _repeat(q, a, b, poses):
    """Two weak views on each side can agree on one unit despite transient motion."""
    if q["action"] != "move" or q.get("name"):
        return None
    hits = []
    for frames, slot in ((a, q["origin"]), (b, q["dest"])):
        side = [v for f in frames for v in poses.get(f["t"], ()) if v["slot"] == slot]
        if (not stable(_stamps(side)) or any(v["score"] < .51 or v["gap"] < .09 for v in side)
                or max(v["score"] for v in side) < .58):
            return None
        hits.extend(side)
    if not any(v["passed"] for v in hits) or len({(v["top"], v["tier"]) for v in hits}) != 1:
        return None
    return dict(name=hits[0]["top"], times=_stamps(hits), tier=hits[0]["tier"])


def evidence(row, frames, votes, releases, gaps=()):
    groups = split(row, frames)
    poses = defaultdict(list)
    keys = set()
    for v in votes:
        key = (v["t"], v["slot"])
        if key in keys:
            raise ValueError("Duplicate pose at one timestamp")
        keys.add(key)
        poses[v["t"]].append(v)
    if poses.keys()-{f["t"] for f in frames if f["mode"] == "shop"}:
        raise ValueError("Unexpected pose timestamp")
    extra = {(v["id"], v["side"]): v for v in gaps}
    if len(extra) != len(gaps):
        raise ValueError("Repeated camera recheck")
    cues = {r["id"]: r for r in releases}
    expected = {q["id"] for q in actions(row) if q["action"] in ("move", "drag")}
    if cues.keys() != expected or len(cues) != len(releases):
        raise ValueError("Missing or duplicate release evidence")
    result = {}
    for q in actions(row):
        pair = []
        for side in ("before", "after"):
            info = extra.get((q["id"], side))
            grouped = groups[q["id"], side]
            if info:
                grouped = info["frames"]
                stamps = _stamps(grouped)
                if (q["action"] != "drag" or not stable(stamps)
                        or not row["start"] <= stamps[0] < stamps[-1] < row["t"]
                        or (side == "before" and stamps[-1] >= q["proof"]["drag_start"])
                        or (side == "after" and stamps[0] <= q["t_s"])):
                    raise ValueError("Invalid camera recheck")
            pair.append(grouped)
        pre, post = pair
        a, b = adjacent(pre, "before"), adjacent(post, "after")
        view = {}
        for side, span in (("before", a), ("after", b)):
            info = extra.get((q["id"], side))
            if info:
                more = defaultdict(list)
                for hit in info["votes"]:
                    more[hit["t"]].append(hit)
                view[side] = dict(_view(span, more), camera=span[0]["camera"])
            else:
                view[side] = _view(span, poses)
        cue = cues.get(q["id"])
        if cue:
            delta = extra.get((q["id"], "after"), {}).get("changes")
            folded = any(view[s].get("camera") == "folded" for s in ("before", "after"))
            view.update(compass=compass(q, pre, post, cue), changes=(delta or {}) if folded else cue["changes"])
            if not folded and view["changes"] and any("camera" in view[s] for s in ("before", "after")):
                # The appearance pass uses the two original shop windows,
                # even when a missing rank was recovered from an extra frame.
                view["appearance_times"] = {s: _stamps(adjacent(groups[q["id"], s], s))
                                            for s in ("before", "after")}
            repeat = _repeat(q, a, b, poses)
            if repeat:
                view["repeat"] = repeat
        result[q["id"]] = view
    return result


def _name(view, s):
    return view["names"].get(s, {}).get("name")


def _moved(changes, slot):
    value = changes.get(slot)
    return bool(value and value["same"][0] <= .72 and value["same"][1] >= 32)


def _cross(changes, s, d):
    scores = changes.get(s, {}).get("cross", {}).get(d)
    if not scores:
        return False
    score, delta = scores
    own, old = changes[s]["same"]
    return score >= .58 and (score >= own+.18 or delta <= old-14) and delta <= 44


def _permutations(a, b):
    changed = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    if len(changed) != 2:
        return []
    x, y = changed
    return [(s, d) for s, d in ((x, y), (y, x))
            if s in a and a[s] == b.get(d) and a.get(d) == b.get(s)]


def _changed_path(a, b, src, dest, name, prior, pre, post, aim):
    """An unrelated helper, cost plaque or cursor can also change.

    Require the source to leave and the destination to acquire that tier.
    In a swap the source must receive exactly the displaced occupant's tier.
    """
    if not name:
        return None
    pairs = []
    for s in sorted(a):
        if a[s] == b.get(s) or src not in (None, s):
            continue
        for d in sorted(b):
            if (d == s or b[d] == a.get(d) or dest not in (None, d)
                    or a[s] != b[d] or a.get(d) != b.get(s)):
                continue
            if not dest and not d.startswith("h") and not aim.get("selected"):
                continue
            before, after = _name(pre, s), _name(post, d)
            if before not in (None, name) or after not in (None, name):
                continue
            if name not in (before, after, prior(s)):
                continue
            if before != name and after != name and not ((aim.get("facing") or aim.get("outline")) and dest == d):
                continue
            if d in a and prior(d) and _name(post, s) not in (None, prior(d)):
                continue
            pairs.append((s, d))
    supported = [(s, d) for s, d in pairs if prior(s) == name]
    return _consistent(set(supported or pairs))


def _verb(src, dest, other):
    if src == dest:
        return "turn"
    if other:
        return "swap"
    if src.startswith("h"):
        return "reorder" if dest.startswith("h") else "deploy"
    return "retreat" if dest.startswith("h") else "move"


def _unique_exchange(a, b, changes, src, dest):
    """Same cost and exactly these two sprites changed, with stable alternatives."""
    tier = a[src]
    sites = {s for s in a.keys() | b.keys() if tier in (a.get(s), b.get(s))}
    return (all(a.get(k) == b.get(k) and k in changes for k in sites)
            and all(_moved(changes, k) for k in (src, dest))
            and all(changes[k]["same"][0] >= .85 and changes[k]["same"][1] <= 20
                    for k in sites-{src, dest}))


def resolve(q, view, roster):
    """Return a separate queue hypothesis. The original observation stays intact."""
    pre, post, aim, changes = (view[k] for k in ("before", "after", "compass", "changes"))
    a, b = pre["slots"], post["slots"]
    ready = stable(pre["times"]) and stable(post["times"]) and bool(a and b)
    src, dest = q.get("origin"), q.get("dest") or aim["dest"]
    name = q.get("name")
    flags = ["direction_conflict"] if aim["conflict"] else []
    press = view.get("press") or {}
    pressed = press.get("slot")
    if not ready or pressed not in a:
        pressed = None

    def prior(slot):
        seen = _name(pre, slot)
        card = roster.get(slot, {})
        if seen:
            return seen
        if slot in a and card.get("tier") not in (None, a[slot]):
            return None
        return card.get("name")

    def result(reason, apply=False, swapped=False):
        if apply and pressed and src != pressed:
            # Keep the discrepancy visible even if the independent price
            # and pose checks would have been enough to reconstruct a path.
            flags.append("pointer_conflict")
            if q["action"] == "drag":
                apply, reason = False, "pointer_conflict"
        verb = _verb(src, dest, swapped) if apply else None
        return dict(origin=src, dest=dest, name=name, verb=verb, basis=reason, applied=apply,
                    other=prior(dest) if swapped else None, facing=aim["facing"] if apply and "," in dest else None,
                    flags=sorted(set(flags)))

    if "aim_conflict" in q["flags"]:
        if not (pressed and pressed == dest and prior(dest) == name and name and
                a[dest] == b.get(dest) and _name(post, dest) in (None, name)):
            return result("aim_conflict")
        flags.append("aim_conflict")
    if ready:
        if q["action"] == "drag" and src and dest and a.get(dest) == b.get(dest) and dest in a:
            # The original rank-only origin may be a disappearing extra
            # unit. It did not establish a path into this unchanged badge.
            src = None
        options = _permutations(a, b)
        # Hand exchanges with two occupied endpoints leave no direction
        # prompt. Use a name to distinguish the dragged side from its peer.
        possible = [(s, d) for s, d in options if src in (None, s) and dest in (None, d)
                    and (dest or d.startswith("h"))
                    and (src == s and dest == d or not name or prior(s) in (None, name))]
        if (len(possible) == 2 and pressed and all(s.startswith("h") for s, d in possible)
                and pressed in {s for s, _ in possible} and prior(pressed)
                and name in (None, prior(pressed))):
            possible = [(s, d) for s, d in possible if s == pressed]
            flags.append("origin_from_pointer")
        if len(possible) > 1 and name:
            possible = [(s, d) for s, d in possible if prior(s) == name]
        if len(possible) == 2 and not name and not src and not dest:
            x, y = possible[0]
            if (x.startswith("h") and y.startswith("h") and prior(x) and prior(y)
                    and prior(x) != prior(y) and _name(post, x) in (None, prior(y))
                    and _name(post, y) in (None, prior(x))):
                # The hand changed order, but either card could have been
                # dragged. Do not invent a direction for a Gym move.
                return dict(result("hand_pair"), applied=True, pair=[x, y], verb="pair",
                            names=[prior(x), prior(y)], flags=["unordered"])
        if len(possible) == 1:
            src, dest = possible[0]
        elif options and (src or dest) and dest not in a.keys() & b.keys():
            return result("path_conflict")
        if not options and len(a.keys() | b.keys()) >= 3:
            pair = _changed_path(a, b, src, dest, name, prior, pre, post, aim)
            if pair:
                src, dest = pair
                flags.append("extra_change")
                return result("reciprocal_extra" if dest in a else "other_changes", True, dest in a)

    if src and dest and src != dest:
        seen = {_name(pre, src), _name(post, dest), name}-{None}
        if len(seen) > 1:
            return result("name_conflict")
        if ready and (src not in a or dest not in b or a[src] != b[dest]):
            return result("path_conflict")
        known = prior(src)
        if name and known and known != name and not _name(pre, src):
            flags.append("prior_conflict")
            if _name(post, dest) != name and q["proof"]["name_frames"] < 2:
                return result("name_conflict")
        name = name or _consistent(seen) or known
        repeated = view.get("repeat")
        if not name and repeated and a.get(src) == repeated["tier"] == b.get(dest):
            name = repeated["name"]
            flags.append("repeated_pose")
        if not q.get("name") and name:
            if "repeated_pose" not in flags:
                flags.append("name_from_pose" if seen else "name_from_queue")
        if not name:
            return result("missing_name")
        if ready and (src, dest) in _permutations(a, b):
            swapped = dest in a
            if swapped and prior(dest) and _name(post, src) not in (None, prior(dest)):
                return result("peer_conflict")
            return result("reciprocal" if swapped else "transfer", True, swapped)
        # A rank fit with additional changes can involve summons. Do not
        # displace an occupied slot unless the reverse transfer is visible.
        if q["action"] == "move" and "concurrent_change" not in q["flags"] and not ready:
            swapped = src in q["proof"]["right"] and dest in q["proof"]["left"]
            flags.append("sparse_contact")
            return result("original", True, swapped)
        if (ready and dest not in a and src not in b and name and
                (_name(pre, src) == name or _name(post, dest) == name or
                 q["proof"]["name_frames"] >= 2 and prior(src) == name)):
            flags.append("extra_change")
            return result("other_changes", True)
        if (ready and src in b and b[src] != a[src] and dest not in a
                and _name(pre, src) == name and name and aim.get("landed")):
            flags.append("extra_change")
            return result("source_refilled", True)
        if (ready and src not in b and dest in a and name and _name(pre, src) == name
                and a[dest] != b[dest] and q["proof"]["name_frames"] >= 2):
            # An automatic unit may go back to the hand rather than take
            # the old board slot. Record this only with one visible return.
            returns = [s for s in b if s not in a and s.startswith("h") and b[s] == a[dest]]
            if len(returns) == 1:
                flags.append("extra_change")
                return dict(result("displaced", True, True), return_to=returns[0])
        return result("concurrent")

    if not ready:
        return result("missing_view")
    if not dest:
        # Retreat can remove a separately displayed helper as well as the
        # operator. Require two independent matches at each end of the path.
        paths = [(s, d) for s in a if s not in b for d in b if d not in a and d.startswith("h")
                 and a[s] == b[d] and _name(pre, s) and _name(pre, s) == _name(post, d)
                 and name in (None, _name(pre, s))
                 and stable(pre["names"][s]["times"]) and stable(post["names"][d]["times"])]
        if len(paths) == 1:
            src, dest = paths[0]
            name = _name(pre, src)
            flags.append("extra_change")
            return result("visible_path", True)
        if pressed and pressed not in b and prior(pressed) and name in (None, prior(pressed)):
            # A second badge can blink out during the release. The pointer
            # may identify which duplicate moved, never the destination.
            arrivals = [s for s in b if s.startswith("h") and s not in a and b[s] == a[pressed]]
            if len(arrivals) == 1:
                d = arrivals[0]
                person = prior(pressed)
                if (_name(post, d) in (None, person) and
                        (person == _name(pre, pressed) or person == _name(post, d))):
                    name, src, dest = person, pressed, d
                    flags.extend(["origin_from_pointer", "extra_change"])
                    return result("pointed_transfer", True)
        if pressed and name in (None, prior(pressed)) and prior(pressed) and a[pressed] == b.get(pressed):
            same = changes.get(pressed, {}).get("same")
            if same and same[0] >= .86 and same[1] <= 19 and _name(post, pressed) in (None, prior(pressed)):
                src, name = pressed, prior(pressed)
                return result("held")
    if not name:
        return result("missing_name")
    # Same-cost hand exchanges can have no prompt and no rank change.
    if not dest:
        changed = [k for k in a if k.startswith("h") and a[k] == b.get(k) and _moved(changes, k)]
        origins = [k for k in changed if prior(k) == name]
        if len(origins) == 1:
            src = origins[0]
            peers = [k for k in changed if k != src and a[k] == a[src]
                     and _name(post, k) in (None, name)
                     and (_name(post, k) == name or _cross(changes, src, k))]
            if not peers and _name(pre, src) == name:
                peers = [k for k in changed if k != src and a[k] == a[src]
                         and _name(pre, k) and _name(pre, k) != name
                         and _name(post, k) in (None, name) and _name(post, src) in (None, _name(pre, k))
                         and changes[k]["same"][1] >= 45 and changes[src]["same"][1] >= 45]
            if len(peers) == 1:
                dest = peers[0]
        if not dest:
            return result("missing_destination")

    # A visible path can still be valid if the source is filled by a new
    # unit during the same operation. Keep the extra change explicit.
    if dest not in a and dest in b and _name(post, dest) == name:
        prior_sites = [k for k in a if a[k] == b[dest] and _name(pre, k) == name
                       and (k not in b or _moved(changes, k))]
        if len(prior_sites) > 1:
            still = {v["slot"] for v in view.get("retained", ()) if v["name"] == name}
            if len(set(prior_sites)-still) == 1 and aim.get("selected"):
                src, = set(prior_sites)-still
                flags.extend(["extra_change", "peer_retained"])
                return result("delayed_peer", True)
        if len(prior_sites) == 1:
            src = prior_sites[0]
            flags.append("extra_change")
            return result("visible_path", True)

    if dest not in a or a[dest] != b.get(dest):
        if pressed and pressed != dest and prior(pressed) == name and a[pressed] == b.get(pressed):
            same = changes.get(pressed, {}).get("same")
            if same and same[0] >= .86 and same[1] <= 19 and dest not in a and dest not in b:
                src = pressed
                return result("held")
        return result("incomplete_transition")
    peer, arrived = prior(dest), _name(post, dest)
    sources = [k for k in a if a[k] == a[dest] and prior(k) == name and b.get(k) == a[k]]
    at_tile = pressed == dest and len(press.get("times", ())) >= 3
    if peer == name and (sources == [dest] or at_tile):
        src = dest
        if len(sources) > 1:
            flags.append("origin_from_pointer")
        old = aim["previous"] or roster.get(dest, {}).get("facing")
        if arrived and arrived != name:
            return result("name_conflict")
        if aim["facing"] and old and old != aim["facing"] and not aim["conflict"]:
            changed = changes.get(dest, {}).get("same")
            point_delta = (at_tile and changed and changed[0] < .70 and changed[1] >= 28
                           and q["proof"]["name_frames"] >= 2)
            strong_arrow = (aim["previous"] and aim["landed"] and len(aim["arrows"]) >= 3
                            and _moved(changes, dest) and _name(pre, dest) == name)
            if (strong_arrow or aim["selected"] and (aim["agreed"] or point_delta or
                    _moved(changes, dest) and _name(pre, dest) == name)):
                return result("turned", True)
        if old and aim["facing"] == old and not _moved(changes, dest):
            return result("reselected")
        return result("same_position")
    if arrived and arrived != name:
        return result("unchanged" if arrived == peer else "name_conflict")
    sources = [k for k in sources if k != dest and _name(post, k) != name]
    if len(sources) > 1:
        visible = [k for k in sources if _moved(changes, k) and
                   (_cross(changes, k, dest) or _cross(changes, dest, k) or
                    peer and peer == _name(post, k) and _unique_exchange(a, b, changes, k, dest))]
        if len(visible) == 1:
            sources = visible
    if len(sources) != 1 or peer == name:
        return result("ambiguous_origin")
    src = sources[0]
    returned = _name(post, src)
    if peer and returned and returned != peer:
        return result("peer_conflict")
    path = arrived == name and _name(pre, src) == name
    reverse = bool(peer and peer == returned and _name(pre, dest) == peer)
    both = _moved(changes, src) and _moved(changes, dest)
    cross = _cross(changes, src, dest) or _cross(changes, dest, src)
    if both and not cross:
        two = [changes[k].get("cross", {}).get(other, [0, 255]) for k, other in ((src, dest), (dest, src))]
        cross = min(v[0] for v in two) >= .55 and min(v[1] for v in two) <= 28 and aim["agreed"]
    if path and (reverse or both or q["proof"]["name_frames"] >= 2):
        return result("pose_swap", True, True)
    hand = (both and src.startswith("h") and dest.startswith("h") and _name(pre, src) == name
            and _name(pre, dest) == peer and changes[src]["same"][1] >= 45 and changes[dest]["same"][1] >= 45)
    folded = (pre.get("camera") == post.get("camera") == "folded" and aim["selected"]
              and _name(pre, src) == name and _name(pre, dest) == peer and both
              and min(changes[s]["same"][1] for s in (src, dest)) >= 42
              and all(not _moved(changes, k) for k in a if k not in (src, dest) and a[k] == a[dest]))
    exclusive = (aim["selected"] and q["proof"]["name_frames"] >= 3
                 and _unique_exchange(a, b, changes, src, dest)
                 and (peer == returned or _name(pre, dest) == peer and
                      (aim["agreed"] or _name(pre, src) == name)))
    if (both and peer and q["proof"]["name_frames"] >= 1 and
            (cross or reverse or hand or folded or exclusive or
             (aim["agreed"] and _name(pre, src) == name and _name(pre, dest) == peer))):
        flags.append("appearance_check")
        return result("appearance_swap", True, True)
    return result("unconfirmed_swap")
