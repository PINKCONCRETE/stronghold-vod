"""Resolve a reserve drag from a dwell, a wide-view drop and the landing frames."""
from __future__ import annotations

from statistics import median

import cv2

from . import prep_drag_title, prep_gaps, prep_press, prep_release, prep_wide_hand
from .board_frames import sparse
from .prep_contacts import window
from .prep_paths import stable


def _eligible(q, v):
    if (q["action"] != "drag" or q.get("dest") or q["proof"].get("aim_frames")
            or {"aim_conflict", "conflicting_name", "concurrent_change"} & set(q["flags"])
            or v.get("press_glow")):
        return False
    aim = v["compass"]
    return (not any(aim.get(k) for k in ("conflict", "dest", "selected", "prompts", "arrows"))
            and all(not s or s.startswith("h") for s in (q.get("origin"), (v.get("press") or {}).get("slot"))))


def _grid(camera, offset):
    if camera == "folded":
        return {f"h{i}": [round(174+93.35*i), 605] for i in range(10)}
    return {f"h{i}": [round(217.5+offset+76.8*i), 487] for i in range(10)}


def _drop(hits, end):
    # The hand opens to the wide pitch during a drag, including when the
    # surrounding shop was open. Never use the pre-drag pitch for release.
    grid = _grid("folded", 0)
    votes = []
    for h in hits:
        if (not end-.16 <= h["t"] <= end or not 545 <= h["y"] <= 652
                or h["score"] < .55 or h["margin"] < .10):
            continue
        matches = [k for k, (x, _) in grid.items() if abs(x-h["x"]) <= 42]
        if len(matches) == 1:
            votes.append((matches[0], h))
    for i in range(len(votes)-1, 1, -1):
        group = votes[i-2:i+1]
        tail = group[-1][1]
        if (len({k for k, h in group}) != 1 or tail["t"] < end-.05
                or tail["score"] < .62 or tail["gray"] < .27 or tail["t"]-group[0][1]["t"] < .052
                or any(max(abs(h[c]-tail[c]) for c in ("x", "y")) > 10 for _, h in group)
                or any(k != group[0][0] for k, _ in votes[i+1:])):
            continue
        return group[0][0], [h["t"] for k, h in group]


def _scene(image, reader, row, stamp):
    result = prep_gaps._frame(image, reader.ui, reader.ranks, row["round"] >= 14)
    if not result or result[0] == "cut" or not result[1]:
        return
    camera, slots = result
    hand = {k: v[0] for k, v in slots.items() if k.startswith("h")}
    offset = 0
    if camera == "shop" and row["round"] >= 14:
        if not hand:
            return
        origin = median(slots[k][1]-76.8*int(k[1:]) for k in hand)
        offset = 8 if origin < 216 else 38
    grid = _grid(camera, offset)
    if any(abs(slots[k][1]+(24 if camera == "folded" else 23)-grid[k][0]) > 6 for k in hand):
        return
    return dict(t=stamp, camera=camera, offset=offset, hand=hand,
                board={k: v[0] for k, v in slots.items() if "," in k})


def _locate(q, data):
    start, end = window(q)
    pre = data["before"]
    if len(pre) < 3:
        return
    grid = _grid(pre[-1]["camera"], pre[-1]["offset"])
    # On the hand rail adjacent centres are at least 76 pixels apart.
    press = prep_press.dwell(data["press"], grid, start, radius=36)
    drop = _drop(data["release"], end)
    if not press or len(press["times"]) < 3 or not stable(press["times"]):
        return
    if not drop:
        return dict(src=press["slot"], dest=None, press=press["times"], release=[])
    return dict(src=press["slot"], dest=drop[0], press=press["times"], release=drop[1])


def _crop(image, scene, key):
    x, y = _grid(scene["camera"], scene["offset"])[key]
    scale = 1.06 if scene["camera"] == "folded" else .94
    w = round(26*scale)
    region = image[y-round(77*scale):y-round(20*scale), x-w:x+w]
    return cv2.resize(region, (36, 40), interpolation=cv2.INTER_AREA)


def _reference(v, roster, src, dst):
    """A still copy is a visual template only. It never supplies the moving ref."""
    card = roster.get(src) or {}
    options = [k for k, u in roster.items() if k.startswith("h") and k not in (src, dst)
               and u.get("name") == card.get("name") and u.get("tier") == card.get("tier")
               and prep_drag_title._named(v["before"], k, card.get("name"))
               and prep_drag_title._named(v["after"], k, card.get("name"))]
    if len(options) == 1:
        return options[0]


def measure(reader, cue, row, q, v, roster, low, high):
    start, end = window(q)
    pre = [start+i/30 for i in range(-11, -1)]
    release = [end+i/30 for i in range(-4, 1) if end+i/30 >= start]
    after = [end+i/30 for i in (5, 6, 7, 8, 9, 10, 12, 14, 16, 18, 20, 22, 23, 24, 25, 26, 27)]
    times = sorted({round(t*1000) for t in pre+release+after})
    data = dict(press=[], release=[], before=[], after=[])
    before = None
    for _, stamp, image in sparse(reader.get_cap(), 0, times, low+.008, high-.008):
        t = round(stamp, 3)
        if t <= end:
            mark = prep_wide_hand.cursor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cue)
            data["press" if t < start else "release"].append(dict(t=t, **mark))
            if t >= start:
                continue
            scene = _scene(image, reader, row, t)
            if scene:
                data["before"].append(scene)
                before = image
            continue
        if not data["after"]:
            path = _locate(q, data)
            if not path:
                return
            src, dst = path["src"], path["dest"] or path["src"]
            ref = _reference(v, roster, src, dst)
            old = data["before"][-1]
            a, b = (_crop(before, old, k) for k in (src, dst))
        scene = _scene(image, reader, row, t)
        if not scene or (scene["camera"], scene["offset"]) != (old["camera"], old["offset"]):
            if data["after"]:
                break
            continue
        x, y = (_crop(image, scene, k) for k in (src, dst))
        cmp = prep_release.compare
        scene.update(same=[cmp(a, x), cmp(b, y)], cross=[cmp(a, y), cmp(b, x)], pair=cmp(x, y))
        if ref:
            c = _crop(before, old, ref)
            scene.update(control=cmp(c, _crop(image, scene, ref)), template=cmp(c, y))
        data["after"].append(scene)
    return data

def _match(value, score, error):
    return score <= value[0] <= 1 and 0 <= value[1] <= error


def _copies(after, end):
    # Two copies can finish in exactly the same idle poses as before.
    # The independent evidence is both figures animating in sync and
    # then returning to rest, while the pointer moved between their cells.
    active = [f["t"] for f in after if f["t"] < end+.55 and _match(f["pair"], .94, 10)
              and all(c < .65 and d >= 28 for c, d in f["same"])
              and abs(f["same"][0][0]-f["same"][1][0]) <= .10]
    rested = [f["t"] for f in after if f["t"] >= end+.55
              and all(_match(h, .90, 15) for h in f["same"]+f["cross"])]
    if len(active) >= 3 and stable(active) and len(rested) >= 2:
        return active[0], rested[-1]


def _swap(after, ref):
    hits = []
    for f in after:
        if not all(c <= .65 and d >= 30 for c, d in f["same"]):
            continue
        forward, reverse = f["cross"]
        if not _match(reverse, .82, 20):
            continue
        if _match(forward, .82, 20):
            hits.append((f["t"], None))
        elif (ref and _match(f["control"], .92, 12) and _match(f["template"], .85, 19)):
            hits.append((f["t"], ref))
    for a, b in zip(hits, hits[1:]):
        if .025 <= b[0]-a[0] <= .11 and a[1] == b[1]:
            return [a[0], b[0]], a[1]


def _bounded(q, data, low, high):
    start, end = window(q)
    for key, a, b in (("before", max(low, start-.40), start), ("press", max(low, start-.40), start),
                      ("release", max(start, end-.16), end+.001), ("after", end, min(high, end+.93))):
        ts = [h["t"] for h in data[key]]
        if not ts or ts != sorted(set(ts)) or not a <= ts[0] <= ts[-1] < b:
            return False
    return True


def _held(q, v, roster, data, p):
    """Observe an unchanged hand, never infer a successful move from hover."""
    src, dst = p["src"], p["dest"]
    unit = roster[src]
    name, tier = unit["name"], unit["tier"]
    old = data["before"][-1]
    pre, post = v["before"], v["after"]
    if (pre["slots"] != post["slots"] or not all(stable(side["times"]) for side in (pre, post))
            or old["hand"].get(src) != tier or pre["slots"].get(src) != tier
            or dst and dst != src and (dst in roster or dst in old["hand"])
            or post["names"].get(src, {}).get("name") not in (None, name)):
        return
    # A different same-cost piece must not be able to explain the release.
    for k, rank in pre["slots"].items():
        if k == src or rank != tier:
            continue
        same = v["changes"].get(k, {}).get("same")
        label = roster.get(k, {}).get("name")
        confirmed = label and all(prep_drag_title._named(f, k, label) for f in (pre, post))
        if not same or not (_match(same, .80, 22) or confirmed and _match(same, .74, 18)):
            return
    for k, u in roster.items():
        if k != src and u.get("name") == name:
            if k.startswith("h") or not _match(v["changes"].get(k, {}).get("same", [0, 255]), .94, 12):
                return
    before = data["before"][-3:]
    frames = before+data["after"]
    if (not stable([f["t"] for f in before]) or not old["board"] or
            any(any(f[k] != old[k] for k in ("board", "camera", "offset", "hand")) for f in frames)):
        return
    arrived = prep_drag_title._named(post, src, name)
    known = prep_drag_title._named(pre, src, name) or arrived
    stamps = q["proof"].get("name_frames", 0)
    if not known and stamps < 3:
        return
    # The pointer or spawn effect may cover the portrait. In that case
    # require a pose read on the original cell while the rail stays fixed.
    late = [f["t"] for f in data["after"] if f["t"] > q["t_s"]+.36
            and (_match(f["same"][0], .88, 18) or arrived and len(p["press"]) >= 4)]
    if len(late) >= 3 and stable(late):
        return dict(p, method="held", name=name, ref=unit["ref"], camera=old["camera"],
                    before=old["t"], badges=late[:3], times=late)


def resolve(q, v, roster, data, low, high):
    if not data or not _eligible(q, v) or not _bounded(q, data, low, high):
        return
    p = _locate(q, data)
    if not p:
        return
    src, dst = p["src"], p["dest"]
    unit, peer = roster.get(src, {}), roster.get(dst)
    name, tier = unit.get("name"), unit.get("tier")
    title = v.get("title") or {}
    glyph = v.get("drag_title") or []
    votes = prep_drag_title.identify(q, glyph) if glyph and prep_drag_title._eligible(q, v) else None
    letter = v.get("letter") or {}
    if (not name or not tier or not unit.get("ref")
            or (v.get("press") or {}).get("slot", src) != src or q.get("origin") not in (None, src)
            or q.get("name") not in (None, name) or title.get("name") not in (None, name)
            or letter.get("name") not in (None, name) or glyph and (not votes or votes[0] != name)
            or (not q.get("name") and not title and not letter and not votes)
            or v["before"]["names"].get(src, {}).get("name") not in (None, name)):
        return
    if held := _held(q, v, roster, data, p):
        return held
    if not dst or src == dst or letter or glyph:
        return
    pre, post = v["before"], v["after"]
    other = peer.get("name") if peer else None
    for side, k, label in ((pre, src, name), (pre, dst, other), (post, src, other), (post, dst, name)):
        if side["names"].get(k, {}).get("name") not in (None, label):
            return
    if peer and (not other or not peer.get("ref") or peer["ref"] == unit["ref"] or not peer.get("tier")):
        return
    stamps = q["proof"].get("name_frames", 0)
    strong = stamps >= 2 or len(title.get("hits", [])) >= 3
    seen = prep_drag_title._named(pre, src, name)
    if not strong and not (stamps and (seen or peer and tier != peer["tier"])):
        return
    before = data["before"][-3:]
    old = before[-1]
    a = old["hand"]
    if (not old["board"] or not stable([h["t"] for h in before])
            or any(any(f[k] != old[k] for k in ("camera", "offset", "hand", "board")) for f in before)
            or a.get(dst) != (peer["tier"] if peer else None)
            or a.get(src) not in (None, tier) or pre["slots"].get(src) not in (None, tier)
            or post["slots"].get(dst) not in (None, tier)):
        return
    expected = dict(a)
    expected.pop(src, None)
    expected[dst] = tier
    if peer:
        expected[src] = peer["tier"]
    after = []
    for f in data["after"]:
        if any(f[k] != old[k] for k in ("camera", "offset", "board")):
            break
        if any(expected.get(k) != n for k, n in f["hand"].items()):
            return
        after.append(f)
    supported = [f["t"] for f in after if f["hand"] == expected]
    if len(supported) < 3 or not stable(supported[:3]) or supported[0] > q["t_s"]+.36:
        return
    p.update(name=name, ref=unit["ref"], camera=old["camera"], before=before[-1]["t"], badges=supported[:3])
    if not peer:
        if src not in a:
            # A covered price badge is never filled from the name alone.
            # Require the sole prior instance, a displaced portrait and a
            # matching arrival on two separate settled frames.
            hits = [h["t"] for h in after if _match(h["cross"][0], .77, 22)
                    and all(c < .50 and d >= 32 for c, d in h["same"])]
            if (stamps < 3 or len(hits) < 2 or not stable(hits)
                    or [k for k, u in roster.items() if u.get("name") == name] != [src]):
                return
            return dict(p, method="covered", times=hits)
        if not all(all(c < .65 and d >= 30 for c, d in f["same"]) for f in after[:3]):
            return
        return dict(p, method="empty", times=supported[:3])
    if src not in a:
        return
    p.update(other=other, peer=peer["ref"])
    if name == other:
        if not seen or not prep_drag_title._named(pre, dst, name) or not strong:
            return
        moving = _copies(after, q["t_s"])
        if moving:
            return dict(p, method="copies", times=list(moving))
        return
    found = _swap(after, _reference(v, roster, src, dst))
    if not found:
        return
    times, ref = found
    if ref and not prep_drag_title._named(pre, dst, other):
        return
    return dict(p, method="cross", times=times, template=ref)


def recover(reader, cue, row, q, v, roster, path, low, high):
    if (path["applied"] or path["basis"] not in ("missing_name", "missing_view", "missing_destination")
            or not _eligible(q, v) or cue is None):
        return path
    data = measure(reader, cue, row, q, v, roster, low, high)
    p = resolve(q, v, roster, data, low, high)
    if not p or path.get("name") not in (None, p["name"]) or path.get("origin") not in (None, p["src"]):
        return path
    if p["method"] == "held":
        return dict(path, basis="held", applied=False, origin=p["src"], dest=None, name=p["name"],
                    verb=None, other=None, facing=None, flags=path["flags"]+["bench_checked"],
                    bench=dict(result=p, samples=data, glyph=v.get("drag_title")))
    return dict(path, basis="bench_drop", applied=True, origin=p["src"], dest=p["dest"], name=p["name"],
                verb="swap" if p.get("peer") else "reorder", other=p.get("other"), facing=None,
                flags=path["flags"]+["bench_checked"], bench=dict(result=p, samples=data))


def validate(q, step, low, high):
    proof = step.get("bench")
    a, b = step["before"], step["after"]
    p = proof and resolve(q, dict(step["evidence"], drag_title=proof.get("glyph")), a, proof["samples"], low, high)
    if p and p["method"] == "held":
        if (p != proof["result"] or step["applied"] or step.get("basis") != "held"
                or step.get("name") != p["name"] or step.get("origin") != p["src"]
                or "bench_checked" not in step["flags"] or b.get(p["src"]) != a[p["src"]]
                or any(step.get(k) for k in ("ref", "peer", "verb", "other", "dest", "facing"))):
            raise ValueError("Invalid unchanged hand observation")
        return [["按下备战区", p["press"][-1]], ["原格小人复核", p["times"][-1]]]
    if (not p or proof["result"] != p or "bench_checked" not in step["flags"]
            or not step["applied"] or step["basis"] != "bench_drop" or step.get("facing")
            or step.get("verb") != ("swap" if p.get("peer") else "reorder")
            or step.get("origin") != p["src"] or any(step.get(k) != p.get(k) for k in (
                "dest", "ref", "name", "peer", "other"))):
        raise ValueError("Invalid reserve drag evidence")
    src, dst = p["src"], p["dest"]
    if b.get(dst) != a[src] or b.get(src) != a.get(dst) or p.get("template") and b.get(p["template"]) != a[p["template"]]:
        raise ValueError("Reserve move did not preserve both instances")
    return [["备战区按下", p["press"][-1]], ["宽视角松手", p["release"][-1]],
            ["松手后占位", p["badges"][0]], ["落位复核", p["times"][-1]]]
