"""Distinguish a movable shield from an unnamed tier-IV operator."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_grid, prep_guard_cover
from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_paths import stable
from .prep_scan import digest


def adjacent(a, b):
    if not a or not b or "," not in a or "," not in b:
        return False
    return sum(abs(int(i)-int(j)) for i, j in zip(a.split(","), b.split(","))) == 1


def recall(q, path, view, slots):
    """Jessica changes tiles; her adjacent shield returns to an empty hand slot."""
    if (path.get("applied") or path.get("basis") not in ("aim_conflict", "incomplete_transition", "concurrent")
            or q.get("action") != "drag" or q.get("name") != "涤火杰西卡"
            or q["proof"].get("name_frames", 0) < 3):
        return
    pre, post = view["before"], view["after"]
    a, b = pre["slots"], post["slots"]
    press = view.get("press") or {}
    src, dst = press.get("slot"), q.get("dest")
    aim = view["compass"]
    votes = aim.get("prompts", [])
    if (not src or not dst or "," not in src or "," not in dst or dst in a or dst in slots
            or q.get("origin") not in (None, src) or path.get("dest") != dst
            or a.get(src) != 4 or src in b or b.get(dst) not in (None, 4)
            or len(press["times"]) < 3 or not all(stable(v["times"]) for v in (pre, post, press))
            or slots.get(src, {}).get("name") != q["name"] or slots[src]["tier"] != 4
            or any(v["names"].get(s, {}).get("name") not in (None, q["name"])
                   for v, s in ((pre, src), (post, dst)))
            or aim.get("dest") != dst or aim.get("conflict") or not aim.get("selected")
            or len(votes) < 3 or not stable([t for t, _ in votes])
            or any(d != aim["selected"] for t, d in votes) or aim["selected"] != aim.get("facing")):
        return
    lost = [k for k in a if k != src and k not in b]
    new = [k for k in b if k != dst and k not in a]
    if len(lost) != 1 or len(new) != 1 or any(a[k] != b[k] for k in a.keys() & b.keys()):
        return
    shield, back = lost[0], new[0]
    if (not adjacent(src, shield) or not back.startswith("h") or a[shield] != 4 or b[back] != 4
            or shield in pre["names"] or back in post["names"] or shield in slots or back in slots):
        return
    return dict(owner=src, owner_ref=slots[src]["ref"], source=shield, result=back,
                landing=dst, original_basis=path["basis"], source_tier=4)


def _landed(p, observations, after):
    """Price and shield visible together after the landing effect fades."""
    samples = observations.get("arrival", [])
    stamps = [s["t"] for s in samples]
    if (len(samples) < 3 or stamps != sorted(set(stamps))
            or len({s["high"] for s in samples}) != 1
            or max(s["x"] for s in samples)-min(s["x"] for s in samples) > 3
            or any(s["slot"] != p["landing"] or s["tier"] != 4 or s["score"] < .82 for s in samples)):
        return
    # One early glimpse can disappear during landing. Keep the final
    # continuous run, never add the first glimpse to its duration.
    start = max((i for i in range(1, len(stamps)) if stamps[i]-stamps[i-1] > .16), default=0)
    if (len(samples)-start >= 3 and stable(stamps[start:])
            and set(stamps[start:]).issubset(s["t"] for s in after)):
        return samples[start:]


def _held_origin(view, src, name):
    pose = view["before"]["names"].get(src, {})
    press = view.get("press") or {}
    return (pose.get("name") == name and stable(pose["times"]) and press.get("slot") == src
            and len(press["times"]) >= 3 and stable(press["times"]))


def _unseat_owner(q, path, view, slots):
    """Swapping a deployed Jessica can recall her adjacent shield at once."""
    if (path.get("applied") or path.get("basis") != "aim_conflict" or q.get("action") != "drag"
            or not q.get("name") or q["name"] == "涤火杰西卡"
            or q["proof"].get("name_frames", 0) < 3 or q["proof"].get("aim_frames", 0) < 2):
        return
    pre, post, aim = view["before"], view["after"], view["compass"]
    a, b = pre["slots"], post["slots"]
    press = view.get("press") or {}
    s, d = press.get("slot"), q.get("dest")
    label = "涤火杰西卡"
    pose = pre["names"].get(d, {})
    arrows = aim.get("arrows", [])
    if (not s or not d or "," not in s or "," not in d or s == d
            or path.get("dest") != d or q.get("origin") not in (None, s) or path.get("origin") not in (None, s)
            or slots.get(d, {}).get("name") != label or slots.get(s, {}).get("name") != q["name"]
            or any(a.get(k) != 4 or b.get(k) != 4 or slots[k].get("tier") != 4 for k in (s, d))
            or pose.get("name") != label or not stable(pose["times"]) or len(press["times"]) < 3
            or not all(stable(x["times"]) for x in (press, pre, post))
            or pre["names"].get(s, {}).get("name") not in (None, q["name"])
            or post["names"].get(d, {}).get("name") not in (None, q["name"])
            or post["names"].get(s, {}).get("name") not in (None, label)
            or aim.get("dest") != d or aim.get("conflict") or not aim.get("agreed")
            or not aim.get("landed") or aim["landed"] != aim["facing"]
            or len(arrows) < 3 or not stable([t for t, _ in arrows])
            or any(x != aim["facing"] for _, x in arrows)
            or any(view["changes"].get(k, {}).get("same", [1])[0] > .65 for k in (s, d))):
        return
    added = b.keys()-a.keys()
    if len(added) != 1 or any(b.get(k) != rank for k, rank in a.items()):
        return
    back, = added
    if (not back.startswith("h") or back in slots or b[back] != 4 or back in post["names"]
            or q["proof"]["left"] or q["proof"]["right"] != [back]):
        return
    # The old chevron only proposes a place to probe. The image must
    # independently show the shield there, then in the new reserve slot.
    prior = {x for _, x in aim.get("prior", [])}
    if len(prior) != 1:
        return
    dx, dy = {"下": (0, -1), "上": (0, 1), "左": (-1, 0), "右": (1, 0)}[prior.pop()]
    x, y = map(int, d.split(","))
    tile = f"{x+dx},{y+dy}"
    if (tile in slots or tile in a or tile in b or tile in pre["names"]
            or any(k != d and c.get("name") == label and adjacent(k, tile) for k, c in slots.items())):
        return
    return dict(owner=d, owner_ref=slots[d]["ref"], source=tile, result=back, swap_from=s,
                original_basis=path["basis"], source_tier=4)


def _exchange_with_owner(q, path, view, slots):
    """Jessica and her IV shield trade places. Neither price changes."""
    label = "涤火杰西卡"
    if (path.get("applied") or path["basis"] != "aim_conflict" or q.get("action") != "drag"
            or q.get("name") != label or path.get("name") != label or q["proof"].get("name_frames", 0) < 3):
        return
    src = (view.get("press") or {}).get("slot")
    dst = q.get("dest")
    pre, post, aim = view["before"], view["after"], view["compass"]
    if (not adjacent(src, dst) or not _held_origin(view, src, label)
            or q.get("origin") not in (None, src) or path.get("origin") not in (None, src)
            or path.get("dest") != dst or dst in slots or slots.get(src, {}).get("name") != label
            or slots[src]["tier"] != 4 or dst in pre["names"] or src in post["names"]
            or post["names"].get(dst, {}).get("name") != label
            or any(not stable(v["times"]) or any(v["slots"].get(s) != 4 for s in (src, dst))
                   for v in (pre, post))
            or not aim.get("agreed") or aim.get("conflict") or aim.get("dest") != dst
            or not aim.get("selected") or aim.get("landed") != aim["selected"] or aim["facing"] != aim["selected"]
            or len(aim.get("prompts", [])) < 2 or len(aim.get("arrows", [])) < 3
            or any(d != aim["facing"] for _, d in aim["prompts"]+aim["arrows"])):
        return
    return dict(owner=src, owner_ref=slots[src]["ref"], source=dst, result=src,
                owner_exchange=True, original_basis=path["basis"], source_tier=4)


def plan(q, path, view, slots):
    if exchange := _exchange_with_owner(q, path, view, slots):
        return exchange
    if owner := recall(q, path, view, slots):
        return owner
    if swapped := _unseat_owner(q, path, view, slots):
        return swapped
    src, dest = path.get("origin"), path.get("dest")
    if (not src or not dest or "," not in src or "," not in dest or src == dest
            or path["basis"] not in ("unconfirmed_swap", "concurrent", "reciprocal",
                                      "pose_swap", "appearance_swap", "displaced")
            or path.get("other") or not path["name"] or slots.get(dest, {}).get("name")
            or slots.get(src, {}).get("name") != path["name"]):
        return None
    a, b = view["before"], view["after"]
    tier = a["slots"].get(src)
    if (not tier or tier != slots[src].get("tier") or b["slots"].get(dest) != tier
            or a["slots"].get(dest) != 4 or dest in a["names"] or b["slots"].get(src) not in (None, 4)
            or not stable(a["times"]) or not stable(b["times"]) or view["compass"]["conflict"]
            or (view.get("press") or {}).get("slot", src) != src):
        return None
    owners = [s for s, c in slots.items() if c.get("name") == "涤火杰西卡" and adjacent(s, dest)]
    if len(owners) != 1:
        return None
    owner, = owners
    other = dest if owner == src else owner
    if a["slots"].get(owner) != 4 or b["slots"].get(other) != 4:
        return None
    back = path.get("return_to") or (src if b["slots"].get(src) == 4 else None)
    if (back and (back in b["names"] or b["slots"].get(back) != 4
                  or not back.startswith("h") and not adjacent(other, back))):
        return None
    if not path["applied"]:
        aim = view["compass"]
        if (owner == src == back and path["basis"] == "unconfirmed_swap"
                and prep_guard_cover.outline(q, view, src, dest)):
            return dict(owner=owner, owner_ref=slots[owner]["ref"], source=dest, result=back,
                        cover=True, original_basis=path["basis"], source_tier=tier)
        held = _held_origin(view, src, path["name"])
        named = q["proof"].get("name_frames", 0) >= 2 and q.get("name") == path["name"]
        prompts = aim.get("prompts", [])
        # The title can be hidden by a skill icon. Require an explicitly
        # observed move with an independent source pose and stable aim.
        from_pose = (held and not q.get("name") and q["action"] == "move" and q.get("origin") == src
                     and q.get("dest") == dest and tier != 4 and aim.get("selected")
                     and len(prompts) >= 3 and stable([t for t, _ in prompts])
                     and all(d == aim["selected"] for _, d in prompts))
        # A single arrow cannot set facing. The owner and her shield
        # can still exchange places if both shield sightings pass.
        swapped = (held and named and owner == src and back == src and q.get("dest") == dest
                   and prompts and not aim.get("selected") and not aim.get("facing"))
        if (not (named or from_pose) or not (aim.get("agreed") or swapped)
                or aim.get("dest") != dest or "aim_conflict" in q["flags"]
                or not back and (q["action"] != "move" or tier == 4 or adjacent(other, src))):
            return None
        if any(a["slots"].get(k) != b["slots"].get(k) for k in a["slots"].keys() | b["slots"].keys()
               if "," in k and k not in (src, dest)):
            return None
    return dict(owner=owner, owner_ref=slots[owner]["ref"], source=dest, result=back,
                original_basis=path["basis"], source_tier=tier)


def score(gray, slot, plaque, ref):
    y = 410 if slot.startswith("h") else (132, 180, 235, 292)[12-int(slot.split(",")[1])]
    x = plaque[1]
    offset = y-(14 if plaque[3] else 0)
    roi = gray[offset+21:offset+73, x-1:x+54]
    best = None
    for n in range(16, 29):
        for flip in (False, True):
            icon = cv2.resize(ref[:, ::-1] if flip else ref, (n, round(n*ref.shape[0]/ref.shape[1])),
                              interpolation=cv2.INTER_AREA)
            _, c, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(roi, icon, cv2.TM_CCOEFF_NORMED))
            if best is None or c > best[0]:
                best = c, flip, n, x-1+u+round(n/2), offset+21+v+round(icon.shape[0]/2)
    c, flip, size, cx, cy = best
    return dict(score=round(c, 4), flip=flip, size=size, x=cx, y=cy)


def proof(samples):
    good = [v for v in samples if v["score"] >= .80]
    for i, hit in enumerate(good):
        group = [v for v in good[i:] if v["flip"] == hit["flip"] and v["t"]-hit["t"] <= .60
                 and max(abs(v[k]-hit[k]) for k in ("size", "x", "y")) <= 3]
        if stable([v["t"] for v in group]) and max(v["score"] for v in group) >= .86:
            return group
    return []


def _occluded(samples):
    # A boss can cover the lower part of the old shield. Require a
    # stationary, uninterrupted run before a high-quality reverse match.
    for i, first in enumerate(samples):
        group = [v for v in samples[i:] if v["t"]-first["t"] <= .6]
        if (len(group) >= 5 and group[-1]["t"]-first["t"] >= .32
                and all(.014 <= b["t"]-a["t"] <= .15 for a, b in zip(group, group[1:]))
                and all(v["score"] >= .75 and v["flip"] == first["flip"]
                        and max(abs(v[k]-first[k]) for k in ("x", "y", "size")) <= 1 for v in group)):
            return group
    return []


def decide(q, path, view, slots, observations):
    p = plan(q, path, view, slots)
    if not p:
        return None
    if p.get("cover"):
        if prep_guard_cover.consistent(p, observations):
            return dict(p, **{k: observations[k] for k in ("before", "after", "cross")})
        return
    before, after = (proof(observations[k]) for k in ("before", "after"))
    # Early samples can match while the shield is still sliding. For the
    # occlusion fallback require a separate, stationary high-score group.
    settled = proof([v for v in observations["after"] if v["score"] >= .90])
    if (not before and not path["applied"] and p["owner"] == p["result"] == path.get("origin")
            and p["source"] != p["owner"] and not p.get("landing") and len(settled) >= 3
            and view["compass"].get("agreed")
            and _held_origin(view, p["owner"], "涤火杰西卡")):
        before = _occluded(observations["before"])
        if before:
            after = settled
            p["partly_hidden"] = True
    if not before and not (path["applied"] and after and path["basis"] == "reciprocal"):
        return None
    if bool(p["result"]) != bool(after):
        return None
    if p.get("owner_exchange"):
        # Reject the first sliding frames, even if the emblem is already visible.
        after = proof([v for v in observations["after"] if v["t"] >= q["t_s"]+.30 and v["score"] >= .86])
        if min(len(before), len(after)) < 3:
            return
    if p.get("swap_from"):
        # The first two views can be a sliding shield. Require the later,
        # stationary icon throughout a three-frame run.
        if len(before) < 3 or len(settled) < 3:
            return None
        after = settled
    if p.get("landing"):
        # A returning shield slides into the hand before coming to rest.
        # The paired proof must be stationary *during* the visible landing.
        arrivals = _landed(p, observations, observations["after"])
        if not arrivals:
            return
        stamps = {s["t"] for s in arrivals}
        after = proof([s for s in observations["after"] if s["t"] in stamps])
        if {s["t"] for s in after} != stamps:
            return
        return dict(p, before=before, after=after, arrival=arrivals)
    return dict(p, before=before, after=after)


class Reader:
    def __init__(self, cache, signature, get_cap, ranks, ui):
        self.cache = Path(cache)
        self.signature = field_id([signature, digest(__file__), digest(prep_grid.__file__),
                                   digest(prep_guard_cover.__file__)])
        self.get_cap, self.ranks, self.ui = get_cap, ranks, ui
        self.ref = cv2.cvtColor(ui.refs["shield"], cv2.COLOR_BGR2GRAY)

    def capture(self, row, q, p, low, high):
        if p.get("cover"):
            return prep_guard_cover.capture(self.get_cap(), self.ui, self.ranks, q, p, low, high, row["round"] >= 14)
        a, z = window(q)
        times = {}
        for side, slot, anchor, offsets in (
                ("before", p["source"], a, (-1.1, -.93, -.77, -.63, -.53, -.43, -.33, -.23, -.16)),
                ("after", p["result"], z, (.2, .267, .33, .43, .53, .63, .77))):
            if slot:
                for dt in offsets:
                    if low+.04 < anchor+dt < high-.04:
                        times[round((anchor+dt)*1000)] = (side, slot)
        if p.get("swap_from"):
            for dt in (.367, .4, .467, .5):
                if z+dt < high-.04:
                    times[round((z+dt)*1000)] = ("after", p["result"])
        if p.get("landing"):
            for dt in (.6, .667, .70, .733):
                if z+dt < high-.04:
                    times[round((z+dt)*1000)] = ("after", p["result"])
        boss = row["round"] >= 14
        result = dict(before=[], after=[])
        for dt, t, image in sparse(self.get_cap(), 0, sorted(times), low, high):
            side, slot = times[dt]
            f = read_frame(image, self.ui, self.ranks, boss, ())
            if f["mode"] != "shop" or a <= t <= z:
                if p.get("landing") and side == "after":
                    break
                continue
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if boss and prep_grid.left(f):
                f["slots"].update(prep_grid.fill(f, prep_grid.badges(gray, self.ranks)))
            plaque = f["slots"].get(slot)
            if plaque and plaque[0] == 4:
                result[side].append(dict(t=round(t, 3), slot=slot, **score(gray, slot, plaque, self.ref)))
                if side == "after" and p.get("landing"):
                    dest = p["landing"]
                    hit = f["slots"].get(dest)
                    if hit and p["owner"] not in f["slots"] and p["source"] not in f["slots"]:
                        result.setdefault("arrival", []).append(dict(
                            slot=dest, t=round(t, 3), tier=hit[0], x=hit[1], score=hit[2], high=hit[3]))
        return result

    def inspect(self, row, q, view, slots, path, low, high):
        p = plan(q, path, view, slots)
        if not p:
            return path
        key = field_id([self.signature, row["key"], q["id"], low, high, p["source"], p["result"],
                        p.get("landing"), p.get("swap_from"), p.get("cover")])
        f = self.cache/(key+".json")
        if f.exists():
            obj = json.loads(load(f))
            if obj["key"] != key or field_id(obj["data"]) != obj["digest"]:
                raise ValueError("Stale shield evidence")
            obs = obj["data"]
        else:
            obs = self.capture(row, q, p, low, high)
            save(f, json.dumps(dict(key=key, digest=field_id(obs), data=obs), separators=(",", ":")))
        hit = decide(q, path, view, slots, obs)
        if not hit:
            return path
        aim = view["compass"]
        moved = {k: v for k, v in path.items() if k != "return_to"}
        if hit.get("owner_exchange"):
            moved["origin"] = hit["owner"]
        if hit.get("swap_from"):
            return dict(moved, guard=hit, origin=hit["swap_from"], dest=hit["owner"], applied=True,
                        other="涤火杰西卡", name=q["name"], basis="shield_swap", verb="swap", facing=aim["facing"])
        if hit.get("landing"):
            return dict(moved, guard=hit, origin=hit["owner"], dest=hit["landing"], applied=True,
                        other=None, name=q["name"], basis="shield_recall", verb="move", facing=aim["facing"])
        return dict(moved, guard=hit, applied=True, basis="shield_contact", verb="move", facing=aim.get("facing"))


def validate(q, step, low, high):
    hit = step.get("guard")
    if not hit:
        if step.get("basis") in ("shield_contact", "shield_recall", "shield_swap"):
            raise ValueError("Missing shield contact")
        return []
    basis = hit["original_basis"]
    owner = bool(hit.get("landing"))
    swap = bool(hit.get("swap_from"))
    path = dict(step, basis=basis, applied=not owner and not swap
                and basis not in ("unconfirmed_swap", "concurrent", "aim_conflict"))
    if basis == "displaced":
        path["return_to"] = hit["result"]
    expected = "shield_swap" if swap else "shield_recall" if owner else "shield_contact"
    if (not step["applied"] or step["basis"] != expected or step["verb"] != ("swap" if swap else "move")
            or bool(step.get("peer")) != swap or hit != decide(q, path, step["evidence"], step["before"], hit)):
        raise ValueError("Invalid shield displacement")
    if hit.get("owner_exchange"):
        if (step["origin"] != hit["owner"] or step["dest"] != hit["source"]
                or step["ref"] != hit["owner_ref"] or step["facing"] != step["evidence"]["compass"]["facing"]
                or step["after"][hit["source"]]["ref"] != step["ref"] or hit["owner"] in step["after"]):
            raise ValueError("Invalid exchange with owner's shield")
    if swap:
        src, dest = hit["swap_from"], hit["owner"]
        if (step["origin"] != src or step["dest"] != dest or step["ref"] != step["before"][src]["ref"]
                or step["name"] != q["name"] or step["other"] != "涤火杰西卡"
                or step["facing"] != step["evidence"]["compass"]["facing"]
                or step["peer"] != hit["owner_ref"] or step["after"][src]["ref"] != step["peer"]
                or step["after"][dest]["ref"] != step["ref"]
                or any(k in step["after"] for k in (hit["source"], hit["result"]))):
            raise ValueError("Swapped owner and shield mixed")
    a, z = window(q)
    evidence = []
    for key, slot, lower, upper, label in (
            ("before", hit["source"], max(low, a-1.16), a, "原格盾牌"),
            ("after", hit["result"], z, min(high, z+.84), "盾牌新位置")):
        samples = hit[key]
        stamps = [v["t"] for v in samples]
        if (stamps != sorted(set(stamps)) or any(not lower < t < upper for t in stamps)
                or any(v["slot"] != slot for v in samples)):
            raise ValueError("Shield outside its contact")
        if stamps:
            evidence.append([label, stamps[-1]])
    if owner:
        if (step["origin"] != hit["owner"] or step["ref"] != hit["owner_ref"] or step["name"] != q["name"]
                or step["facing"] != step["evidence"]["compass"]["facing"]
                or step["after"][hit["landing"]]["ref"] != step["ref"]
                or any(k in step["after"] for k in (hit["owner"], hit["source"], hit["result"]))):
            raise ValueError("Shield and owner mixed")
        evidence.append(["落地费用牌再现", hit["arrival"][-1]["t"]])
    if hit.get("cover"):
        if (step["ref"] != hit["owner_ref"] or step["name"] != q["name"]
                or step["facing"] != step["evidence"]["compass"]["facing"]
                or step["after"][hit["source"]]["ref"] != step["ref"] or hit["owner"] in step["after"]):
            raise ValueError("Inconsistent covered shield")
        evidence.append(["上沿和血条交叉匹配", hit["before"][0]["t"]])
    if hit.get("partly_hidden"):
        evidence.append(["遮挡中持续可见的盾牌", hit["before"][0]["t"]])
    return evidence
