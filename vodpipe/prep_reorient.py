"""Distinguish a turn in place from confirming an unchanged heading."""
from __future__ import annotations

from .prep_chevron import infer
from .prep_compass import SIDES
from .prep_contacts import window
from .prep_paths import stable
from .prep_press import dwell


def _site(q, view, roster):
    if q["action"] != "drag" or view.get("press_glow") or view.get("letter"):
        return
    cue = view["compass"]
    press = view.get("press") or {}
    dest = cue.get("dest")
    if (not dest or "," not in dest or press.get("slot") != dest or cue["conflict"]
            or q.get("origin") not in (None, dest) or q.get("dest") not in (None, dest)
            or not q.get("dest") and len(cue.get("outline", [])) < 3 and not cue["selected"]):
        return
    pre, post = view["before"], view["after"]
    card = roster.get(dest) or {}
    name, tier, ref = (card.get(k) for k in ("name", "tier", "ref"))
    if (not name or not tier or not ref or q.get("name") not in (None, name)
            or (view.get("title") or {}).get("name") not in (None, name)
            or any(not stable(f["times"]) or f["names"].get(dest, {}).get("name") not in (None, name)
                   for f in (pre, post))
            or any(k != dest and u.get("ref") == ref for k, u in roster.items())):
        return
    a, b = pre["slots"], post["slots"]
    if a.get(dest) != tier or b.get(dest) not in (None, tier):
        return
    # A second *movement* would leave two changed sites. A single plaque
    # can blink in the sprite above it, especially on the top two rows.
    delta = [s for s in a.keys() | b.keys() if a.get(s) != b.get(s)]
    if len(delta) > 1:
        return
    if delta and delta[0] != dest:
        peer = delta[0]
        other = roster.get(peer, {})
        rank = a.get(peer) or b[peer]
        if ("," not in peer or peer in a and peer in b or other.get("tier") not in (None, rank)
                or rank == tier and other.get("name") in (None, name)):
            return
    if dwell(press["hits"], {dest: press["center"]}, window(q)[0]) != press:
        return
    return dest, card


def assess(q, view, roster, boss, frames, limit):
    site = _site(q, view, roster)
    if not site:
        return
    dest, card = site
    cue = view["compass"]
    vote = infer(q, dest, card["tier"], boss, cue, frames, [], limit)
    if not vote or vote["conflict"]:
        return
    side = vote["side"]
    confirmed = cue["landed"] == side and len(cue["arrows"]) >= 3
    if (vote["method"] != "chevron" and not confirmed
            or cue["facing"] not in (None, side) or cue["selected"] not in (None, side)):
        return
    prior = cue["previous"] or card.get("facing")
    if prior and (prior not in SIDES or any(x != prior for _, x in cue["prior"])
                  or card.get("facing") not in (None, prior)):
        return
    pre, post = view["before"], view["after"]
    named = q.get("name") == card["name"] and q["proof"].get("name_frames", 0) >= 2
    pose = any(dest in f["names"] for f in (pre, post))
    count = len(view["press"]["times"])
    if (count < 3 and not (count == 2 and named and cue["selected"] == side
                            and len(cue["prompts"]) >= 3 and pre["slots"] == post["slots"])
            or not named and not pose and (count < 4 or len(vote["times"]) < 3
                                           or not prior and not confirmed)):
        return
    # A back-facing sprite sometimes covers its own badge. Require all
    # three signals in that case and forbid a second change elsewhere.
    if dest not in post["slots"] and not (confirmed and cue["previous"] and named and pose):
        return
    if "aim_conflict" in q["flags"] and not (confirmed or cue["previous"] and pose
                                           or prior and len(vote["times"]) >= 3):
        return
    same = view["changes"].get(dest, {}).get("same")
    changed = same and same[0] <= .71 and same[1] >= 27
    mode = "observed" if not prior else "repeat" if prior == side else "turn"
    if mode == "turn" and not (confirmed or changed or named and cue["selected"] == side
                               and same and same[0] < .86 and same[1] >= 20):
        return
    # When we don't know the old heading this is a state observation only.
    # A selected V without an independent landing must not prime later turns.
    if mode == "observed" and not (confirmed or changed):
        return
    return dict(mode=mode, slot=dest, ref=card["ref"], name=card["name"], prior=prior,
                source="arrow" if cue["previous"] else "queue" if prior else None,
                side=side, method=vote["method"], times=vote["times"], confirmed=confirmed,
                identity="title" if named else "pose" if pose else "queue")


def recover(reader, row, q, view, roster, path, limit):
    if path["applied"] or path["basis"] not in (
            "same_position", "missing_name", "aim_conflict", "incomplete_transition"):
        return path
    site = _site(q, view, roster)
    if not site or path.get("dest") != site[0]:
        return path
    dest = site[0]
    frames = reader.read(row, q, dest, limit)
    result = assess(q, view, roster, row["round"] >= 14, frames, limit)
    if not result:
        return path
    mode = result["mode"]
    flags = path["flags"]+["self_aim"]
    if not q.get("name"):
        flags.append("name_from_"+result["identity"])
    return dict(path, applied=mode == "turn", verb="turn" if mode == "turn" else None,
                basis={"turn": "turned", "repeat": "reselected", "observed": "same_position"}[mode],
                name=result["name"], origin=dest, dest=dest, other=None, facing=result["side"],
                reorient=dict(frames=frames, result=result), flags=sorted(set(flags)))


def validate(q, row, step, limit):
    check = step.get("reorient")
    if not check:
        if "self_aim" in step["flags"]:
            raise ValueError("Missing in-place heading evidence")
        return []
    p = assess(q, step["evidence"], step["before"], row["round"] >= 14, check["frames"], limit)
    if not p or p != check["result"]:
        raise ValueError("Different in-place heading evidence")
    d, changed = p["slot"], p["mode"] == "turn"
    target = step["after"].get(d, {})
    basis = {"turn": "turned", "repeat": "reselected", "observed": "same_position"}[p["mode"]]
    if (step["basis"] != basis or step.get("aim_check") or "self_aim" not in step["flags"]
            or step["origin"] != d or step["dest"] != d or step["name"] != p["name"]
            or step["applied"] != changed or step.get("verb") != ("turn" if changed else None)
            or step.get("ref") != (p["ref"] if changed else None) or target.get("ref") != p["ref"]
            or target.get("tier") != step["before"][d]["tier"] or target.get("name") != p["name"]
            or step.get("facing") != p["side"] or target.get("facing") != p["side"]
            or target.get("facing_basis") != ("release" if changed else "observed_release")):
        raise ValueError("Different in-place heading or instance")
    return [["原格选向 · "+p["side"], p["times"][-1]]]
