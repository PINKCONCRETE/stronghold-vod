"""Verify a same-cost hand/board swap before a second gesture can hide it."""
from __future__ import annotations

import cv2

from . import prep_chevron, prep_drag_title, prep_press, prep_release
from .board_frames import sparse
from .prep_contacts import window
from .prep_paths import stable


def _actor(q, v, slot, card):
    name = card["name"]
    panel = v.get("title")
    if panel and panel["name"] != name or v.get("letter"):
        return
    if q.get("name") == name and q["proof"].get("name_frames", 0) >= 3:
        return "direct"
    # A custom unit can cost five or six. Its template is local to this
    # recording, and its observed price belongs to this particular instance.
    if (not q.get("name") and not q["proof"].get("name_frames") and panel and card["tier"] in (5, 6)
            and len(panel["hits"]) >= 3 and v["before"]["slots"][slot] == card["tier"]
            and all(min(h["text"], h["first"], h["icon"]) >= .87 and h["margin"] >= .25
                    for h in panel["hits"])):
        return "panel"


def plan(q, v, roster):
    if (q["action"] != "drag" or {"conflicting_name", "aim_conflict", "concurrent_change"} & set(q["flags"])
            or q["proof"].get("aim_frames", 0) < 2 or v.get("press_glow")):
        return
    pre, post, cue = v["before"], v["after"], v["compass"]
    a, b = pre["slots"], post["slots"]
    press = v.get("press") or {}
    src, dst = press.get("slot"), q.get("dest")
    if (not src or not src.startswith("h") or not dst or "," not in dst or not a.get(src)
            or q.get("origin") not in (None, src) or cue["dest"] != dst or cue["conflict"]
            or any(f.get("camera") or not stable(f["times"]) for f in (pre, post))
            or len(press["times"]) < 3 or not stable(press["times"])
            or prep_press.dwell(press["hits"], {src: press["center"]}, window(q)[0]) != press):
        return
    tier = a[src]
    unit, peer = roster.get(src, {}), roster.get(dst, {})
    if (not all(c.get("ref") and c.get("name") and c.get("tier") == tier for c in (unit, peer))
            or unit["ref"] == peer["ref"]
            or any(f.get(k) != tier for f in (a, b) for k in (src, dst))
            or not prep_drag_title._named(pre, src, unit["name"])
            or pre["names"].get(dst, {}).get("name") not in (None, peer["name"])):
        return
    source = _actor(q, v, src, unit)
    copies = unit["name"] == peer["name"]
    if copies and not source and prep_drag_title._eligible(q, v):
        votes = prep_drag_title.identify(q, v.get("drag_title") or [])
        if votes and votes[0] == unit["name"] and len(votes[1]) >= 3:
            source = "glyph"
    if not source:
        return
    # A single unrelated board plaque may blink under a sprite. Never
    # tolerate an extra hand change or a third change among equal tiers.
    diff = [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)]
    if len(diff) > 1 or any("," not in k or k in a and k in b or tier in (a.get(k), b.get(k)) for k in diff):
        return
    for k in a:
        if a[k] != tier or k in (src, dst):
            continue
        same = v["changes"].get(k, {}).get("same")
        if not same or same[0] < .90 or same[1] > 14:
            return
    incoming = [post["names"].get(k, {}).get("name") for k in (src, dst)]
    if (not diff and not cue.get("prompts") and not cue.get("selected")
            and prep_drag_title._named(pre, dst, peer["name"]) and prep_drag_title._named(post, src, unit["name"])
            and incoming[1] in (None, peer["name"])):
        mode = "held"
    elif (cue.get("selected") and len(cue["prompts"]) >= 2
          and all(face == cue["selected"] for _, face in cue["prompts"])
          and incoming[0] in (None, peer["name"]) and incoming[1] in (None, unit["name"])):
        mode = "swap"
    else:
        return
    result = dict(src=src, dest=dst, name=unit["name"], peer=peer["name"], tier=tier, mode=mode, source=source)
    if copies:
        # A matching name, unchanged heading or identical loadout cannot
        # distinguish re-selection from moving a different copy on top.
        if (mode != "swap" or diff or not prep_drag_title._named(pre, dst, peer["name"])
                or len(cue["prompts"]) < 3 or not stable([t for t, _ in cue["prompts"]])
                or any(face != cue["selected"] for _, face in cue.get("arrows", []))):
            return
        result.update(copies=True, ref=unit["ref"], other_ref=peer["ref"])
    return result


def _shift(old, new):
    """Motion of the centre of a sprite in normalized 36 × 40 crops."""
    a, b = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (old, new))
    core = a[9:-9, 6:-6]
    if core.std() < 6:
        return [0., 0, 0]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(b, core, cv2.TM_CCOEFF_NORMED))
    return [round(score, 3), x-6, y-9]


def _together(q, v, motion):
    # Both units play the same landing animation. Require a sustained,
    # shared displacement in an already stationary camera, including when
    # the heading and all price plaques are the same before and after.
    if not motion:
        return False
    times, pairs = motion["times"], motion["shifts"]
    if (len(times) != 4 or times != sorted(set(times)) or not stable(times)
            or times[0] <= q["t_s"] or times[-1] > q["t_s"]+.48
            or not set(times).issubset(v["after"]["times"]) or len(pairs) != 3
            or any(not .012 <= b-a <= .11 for a, b in zip(times, times[1:]))):
        return False
    for pair in pairs:
        if (len(pair) != 2 or any(not (.75 <= c <= 1 and abs(x) <= 6 and abs(y) <= 9) for c, x, y in pair)
                or any(abs(a-b) > 1 for a, b in zip(pair[0][1:], pair[1][1:]))):
            return False
    return any(all(sign*pair[j][axis] >= 1 for pair in pairs for j in (0, 1))
               and min(sum(sign*pair[j][axis] for pair in pairs) for j in (0, 1)) >= 6
               for axis in (1, 2) for sign in (-1, 1))


def measure(reader, v, p):
    keys = (p["src"], p["dest"])
    places = {f["t"]: f["slots"] for f in reader.contacts if f["mode"] == "shop"
              and all(f["slots"].get(k, [None])[0] == p["tier"] for k in keys)}
    pre, post = [[t for t in v[side]["times"] if t in places] for side in ("before", "after")]
    if not stable(pre) or len(post) < 3:
        return
    times = [pre[0], pre[-1], *post[-3:]]
    early = post[:4] if p.get("copies") else []
    wanted = sorted(set(times+early))
    for k in keys:
        x = [places[t][k][1] for t in wanted]
        if max(x)-min(x) > 3 or len({places[t][k][3] for t in wanted}) > 1:
            return
    crops = {}
    for _, stamp, image in sparse(reader.get_cap(), 0, [round(t*1000) for t in wanted], times[0]-.04, times[-1]+.04):
        t = round(stamp, 3)
        if t in wanted:
            crops[t] = [prep_release.patch(image, k, places[t][k]) for k in keys]
    if set(crops) == set(wanted):
        def difference(t):
            return [prep_release.compare(a, b) for a, b in zip(crops[times[1]], crops[t])]
        result = dict(before=times[:2], after=times[2:], baseline=difference(times[0]),
                      readings=[difference(t) for t in times[2:]])
        if early:
            shifts = [[_shift(x, y) for x, y in zip(crops[a], crops[b])] for a, b in zip(early, early[1:])]
            result["motion"] = dict(times=early, shifts=shifts)
        return result


def consistent(q, v, p, readings):
    if not readings:
        return False
    a, b = readings["before"], readings["after"]
    scores = readings["readings"]
    if (len(a) != 2 or len(b) != 3 or sorted(set(a+b)) != a+b or not stable(a) or not stable(b)
            or not set(a).issubset(v["before"]["times"]) or not set(b).issubset(v["after"]["times"])
            or a[-1] >= window(q)[0] or not q["t_s"] < b[0] < b[-1] <= q["t_s"]+.62
            or len(scores) != 3 or any(len(x) != 2 for x in [readings["baseline"], *scores])
            or any(not (-1 <= c <= 1 and 0 <= delta <= 255)
                   for pair in [readings["baseline"], *scores] for c, delta in pair)
            or not all(c >= .90 and delta <= 15 for c, delta in readings["baseline"])):
        return False
    for k, last in zip((p["src"], p["dest"]), scores[-1]):
        patch = v["changes"].get(k)
        if not patch or (patch["before"], patch["after"], patch["same"]) != (a[-1], b[-1], last):
            return False
    if p["mode"] == "held":
        return all(c >= .85 and delta <= 17 for pair in scores for c, delta in pair)
    if p.get("copies"):
        return (_together(q, v, readings.get("motion"))
                and sum(all(c <= .75 and d >= 22 for c, d in pair) for pair in scores) >= 2)
    # Require both tiles to change throughout, not just in one animation frame.
    return (all(c <= .58 and delta >= 32 for pair in scores for c, delta in pair)
            and sum(all(c <= .32 and delta >= 40 for c, delta in pair) for pair in scores) >= 2)


def recover(reader, row, q, v, roster, path, limit, custom):
    if path["applied"] or path["basis"] not in ("missing_name", "unconfirmed_swap", "ambiguous_origin"):
        return path
    p = plan(q, v, roster)
    if (not p or p["source"] == "panel" and p["tier"] not in custom.get(p["name"], ())
            or path.get("name") not in (None, p["name"])):
        return path
    readings = measure(reader, v, p)
    if not consistent(q, v, p, readings):
        return path
    swap = p["mode"] == "swap"
    if swap and not prep_drag_title.confirm_direction(reader, row, q, v, p["dest"], p["tier"], limit):
        return path
    hit = dict(plan=p, readings=readings)
    if p["source"] == "glyph":
        hit["samples"] = v["drag_title"]
    return dict(path, basis="hand_landing" if swap else "held", applied=swap, name=p["name"],
                verb="swap" if swap else None, origin=p["src"], dest=p["dest"], facing=None,
                other=p["peer"] if swap else None, flags=path["flags"]+["two_slot_check"],
                hand_landing=hit)


def validate(q, step):
    hit = step.get("hand_landing")
    a, b, v = step["before"], step["after"], step["evidence"]
    p = plan(q, dict(v, drag_title=(hit or {}).get("samples")), a)
    if (not p or not hit or hit["plan"] != p or "two_slot_check" not in step["flags"]
            or not consistent(q, v, p, hit["readings"])):
        raise ValueError("Unverified hand and board comparison")
    swap = p["mode"] == "swap"
    src, dst = p["src"], p["dest"]
    if (step["applied"] != swap or step.get("name") != p["name"] or step["origin"] != src or step["dest"] != dst
            or step["basis"] != ("hand_landing" if swap else "held") or step["verb"] != ("swap" if swap else None)
            or b.get(src, {}).get("ref") != a[dst if swap else src]["ref"]
            or b.get(dst, {}).get("ref") != a[src if swap else dst]["ref"]
            or swap and (step.get("ref") != a[src]["ref"] or step.get("peer") != a[dst]["ref"]
                         or step.get("other") != p["peer"]
                         or not prep_drag_title._clear(step.get("aim_check", {}).get("result"), v["compass"]))
            or not swap and any(step.get(k) for k in ("ref", "peer", "other", "facing"))):
        raise ValueError("Hand exchange does not match the original instances")
    times = hit["readings"]
    out = [["两格原始图案", times["before"][-1]], ["松手后两格", times["after"][0]],
           ["两格变化" if swap else "两格均未变", times["after"][-1]]]
    if p.get("copies"):
        if any(a[old].get(key) != b[new].get(key) for old, new in ((src, dst), (dst, src))
               for key in ("name", "tier", "received", "gear", "elite", "promotion")):
            raise ValueError("Swapped copy lost its identity or equipment")
        out.extend(["同名两张同步落位", t] for t in times["motion"]["times"])
        if p["source"] == "glyph":
            out.append(["详情字形 · "+p["name"], prep_drag_title.identify(q, hit["samples"])[1][0]])
    return out
