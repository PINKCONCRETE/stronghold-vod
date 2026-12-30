"""Recover an unread drag header, keeping recognition separate from motion."""
from __future__ import annotations

import cv2
import numpy as np

from . import prep_chevron, prep_labels
from .prep_contacts import window
from .prep_paths import stable


def _valid(q, samples):
    start, end = window(q)
    times = [h["t"] for h in samples]
    if (not 2 <= len(times) <= 8 or times != sorted(set(times))
            or not start-.05 <= times[0] <= times[-1] <= end+.05
            or any(not h["name"] or not h["other"] or h["name"] == h["other"]
                   or not -1 <= h["score"] <= 1 or not 0 <= h["margin"] <= h["score"]+1
                   for h in samples)):
        return False
    return True


def _votes(samples):
    hits = [v for v in samples if v["score"] >= .60 and v["margin"] >= .10]
    if (len(hits) >= 2 and hits[-1]["t"]-hits[0]["t"] >= .06 and max(h["score"] for h in hits) >= .65
            and len({v["name"] for v in hits}) == 1):
        return hits[0]["name"], [v["t"] for v in hits]


def identify(q, samples):
    """Keep one vote per frame. A filtered read cannot overrule an earlier label."""
    if not _valid(q, samples):
        return
    result = _votes(samples)
    if not result or not any("plain" in h for h in samples):
        return result
    raw = [h.get("plain") for h in samples]
    if (all(isinstance(p, dict) and p.get("t") == h["t"] and "plain" not in p
            for p, h in zip(raw, samples)) and _valid(q, raw) and not _votes(raw)
            and all(p["name"] == result[0] or p["score"] < .57 or p["margin"] < .07 for p in raw)):
        return result


def _eligible(q, view):
    return (q["action"] == "drag" and not q.get("name") and not q["proof"].get("name_frames")
            and "conflicting_name" not in q["flags"]
            and not any(view.get(k) for k in ("title", "paired_title", "letter")))


def _strokes(image):
    # Suppress the broad glow behind the much narrower white strokes.
    return cv2.morphologyEx(image.astype(np.float32), cv2.MORPH_TOPHAT, np.ones((7, 7), np.uint8))


def detail_samples(patches, titles, q):
    # These grayscale crops cover the same header as Titles.read().
    fields = [(t, c[67:92, 1:194]) for t, c in patches]
    raw = [dict(t=t, **prep_labels.label(c, titles.patterns)) for t, c in fields]
    if not _valid(q, raw) or _votes(raw):
        return raw
    if not hasattr(titles, "stroke_patterns"):
        titles.stroke_patterns = {
            name: [_strokes(p) for p in versions]
            + [_strokes(cv2.resize(p, (p.shape[1], 18))) for p in versions]
            for name, versions in titles.patterns.items()}
    filtered = [dict(t=t, plain=h, **prep_labels.label(_strokes(c), titles.stroke_patterns))
                for (t, c), h in zip(fields, raw)]
    return filtered if identify(q, filtered) else raw


def collect(row, views, patches, titles):
    for q in row["actions"]:
        key = q["id"]
        if key not in patches or key not in views or not _eligible(q, views[key]):
            continue
        samples = detail_samples(patches[key], titles, q)
        if identify(q, samples):
            views[key]["drag_title"] = samples


def hint(q, step, samples):
    """A title without a proven actor stays separate from the inventory and action."""
    if (not samples or step.get("applied") or step.get("name") or q.get("name")
            or q["action"] not in ("item_drag", "drag") or "conflicting_name" in q["flags"]
            or "panel_conflict" in step["flags"] or q["proof"].get("result")
            or q["proof"].get("name_frames", 0) >= 2):
        return
    found = identify(q, samples)
    if found:
        return dict(name=found[0], times=found[1], samples=samples)


def check_hint(q, step):
    evidence = step["title_hint"]
    if not evidence or hint(q, step, evidence["samples"]) != evidence:
        raise ValueError("Invalid unbound title evidence")
    return [["仅标题 · "+evidence["name"], t] for t in (evidence["times"][0], evidence["times"][-1])]


def _named(side, s, name):
    pose = side["names"].get(s, {})
    return pose.get("name") == name and stable(pose["times"])


def _source(q, v, slots, name):
    pre = v["before"]
    press = v.get("press") or {}
    if not stable(pre["times"]):
        return
    candidates = []
    for s, tier in pre["slots"].items():
        c = slots.get(s, {})
        if (not tier or c.get("name") != name or c.get("tier") != tier or not c.get("ref")
                or pre["names"].get(s, {}).get("name") not in (None, name)):
            continue
        if press:
            if press.get("slot") != s or len(press["times"]) < 2:
                continue
        elif not _named(pre, s, name):
            continue
        candidates.append(s)
    if len(candidates) == 1 and q.get("origin") in (None, candidates[0]):
        return candidates[0]


def _only_pair(v, src, dst):
    """Hand-to-board transfers can briefly hide the card returning to hand."""
    a = v["before"]["slots"]
    for s, tier in a.items():
        if tier != a[src]:
            continue
        score, delta = v["changes"].get(s, {}).get("same", (None, None))
        if score is None:
            return False
        if s in (src, dst):
            if score > .60 or delta < 28:
                return False
        elif score < .75 or delta > 20:
            return False
    return True


def _exchange(q, v, slots, src, dst, previous):
    pre, post, aim = v["before"], v["after"], v["compass"]
    a = pre["slots"]
    if (src == dst or "," not in dst or dst not in slots or a.get(dst) != a[src]
            or slots[dst].get("tier") != a[src] or not slots[dst].get("ref")
            or slots[dst]["ref"] == slots[src]["ref"] or not stable(post["times"])
            or a != post["slots"] or aim["conflict"] or q.get("dest") not in (None, dst)
            or aim.get("dest") not in (None, dst)
            or {"concurrent_change", "aim_conflict"} & set(q["flags"])):
        return
    name, other = slots[src]["name"], slots[dst].get("name")
    if (not other or name == other or any(side["names"].get(s, {}).get("name") not in (None, label)
            for side, s, label in ((pre, dst, other), (post, src, other), (post, dst, name)))):
        return
    seen = _named(pre, src, name)
    if seen and _named(post, src, other) and _named(post, dst, name):
        return "poses"
    if (q.get("dest") != dst or aim.get("dest") != dst or q["proof"].get("aim_frames", 0) < 2
            or pre.get("camera") != post.get("camera")):
        return
    parts = [v["changes"].get(k, {}) for k in (src, dst)]
    (f, err), (r, back) = [p.get("cross", {}).get(k, (0, 255)) for p, k in zip(parts, (dst, src))]
    if (seen and _named(pre, dst, other) and min(f, r) >= .70 and max(err, back) <= 24
            and all(p["same"][0] <= .50 and p["same"][1] >= 36 for p in parts)):
        return "cross"
    press = v.get("press") or {}
    if (not src.startswith("h") or press.get("slot") != src or len(press["times"]) < 3
            or not stable(press["times"]) or not _only_pair(v, src, dst)
            or not aim.get("landed") or len(aim.get("arrows", [])) < 3):
        return
    if (seen and pre["names"].get(dst, {}).get("name") == other and f >= .70 and err <= 21
            and min(p["same"][1] for p in parts) >= 32):
        return "hand"
    # A second equal-price drag may put the same two instances back.
    # Confirm it in its own frames. Never use the second title to fill the first.
    if (previous and previous.get("applied") and previous.get("verb") == "swap"
            and previous.get("detail_name") and previous["origin"] == src and previous["dest"] == dst
            and previous["ref"] == slots[dst]["ref"] and previous["peer"] == slots[src]["ref"]
            and previous["name"] == other and previous["other"] == name
            and 0 < window(q)[0]-previous["t_s"] <= 2.0 and min(f, r) >= .55 and max(err, back) <= 29):
        return "return"


def _plan(q, v, slots, samples, previous):
    if samples:
        read = identify(q, samples)
        if not read or not _eligible(q, v):
            return
        name, stamps = read
    elif (previous and previous.get("detail_name") and q["action"] == "drag" and q.get("name")
          and q["proof"].get("name_frames", 0) >= 3 and "conflicting_name" not in q["flags"]):
        name, stamps = q["name"], q["proof"]["name_times"]
    else:
        return
    src = _source(q, v, slots, name)
    if not src:
        return
    dest = q.get("dest") or v["compass"].get("dest")
    pairs = [(k, method) for k in v["before"]["slots"]
             if (method := _exchange(q, v, slots, src, k, previous))]
    if not samples and (len(pairs) != 1 or pairs[0][1] != "return"):
        return
    if len(pairs) == 1:
        dest, method = pairs[0]
    else:
        method = None
    return dict(name=name, origin=src, dest=dest, method=method, times=stamps,
                anchor="press" if v.get("press") else "pose")


def _observation(q, v, p):
    src, dest, name = p["origin"], p["dest"], p["name"]
    if "aim_conflict" in q["flags"] or v["compass"]["conflict"]:
        return "aim_conflict"
    if not dest:
        return "missing_destination"
    if src != dest:
        return "unconfirmed_swap"
    a, b, aim = v["before"], v["after"], v["compass"]
    if (not stable(b["times"]) or a["slots"] != b["slots"]
            or b["names"].get(src, {}).get("name") not in (None, name)):
        return "missing_destination"
    if (aim.get("selected") and aim["selected"] == aim.get("landed")
            and (_named(a, src, name) or _named(b, src, name))):
        return "reselected" if aim.get("previous") == aim["selected"] else "same_position"
    if _named(a, src, name) and _named(b, src, name):
        return "same_position"
    return "missing_destination"


def _clear(result, cue):
    return bool(result and result["method"] == "chevron" and not result["conflict"]
                and not result.get("transient") and len(result["times"]) >= 2
                and all(cue.get(k) in (None, result["side"]) for k in ("selected", "landed", "facing")))


def confirm_direction(reader, row, q, view, dest, tier, limit):
    cue = view["compass"]
    frames, anchors = prep_chevron.sample(reader, q, row, dest, limit)
    result = prep_chevron.infer(q, dest, tier, row["round"] >= 14, cue, frames, anchors, limit)
    return _clear(result, cue)


def _at_origin(q, view, slots, plan, frames):
    """The diamond can localize a drop even when no heading is certified."""
    from .prep_press import dwell
    src = plan["origin"]
    press = view.get("press") or {}
    if (plan["dest"] or plan["method"] or "," not in src or view.get("press_glow")
            or press.get("slot") != src or len(press["times"]) < 4 or not stable(press["times"])
            or len(plan["times"]) < 3 or {"aim_conflict", "concurrent_change"} & set(q["flags"])
            or view["compass"].get("conflict") or not slots[src].get("ref")):
        return
    start, end = window(q)
    if dwell(press["hits"], {src: press["center"]}, start) != press:
        return
    pre, post = view["before"], view["after"]
    a, b, tier = pre["slots"], post["slots"], slots[src]["tier"]
    if (not stable(post["times"]) or a.get(src) != tier or b.get(src) != tier or not tier
            or pre.get("camera") != post.get("camera")
            or post["names"].get(src, {}).get("name") not in (None, plan["name"])):
        return
    # A neighbour's plaque may reappear under a large sprite. It must
    # match a known, differently priced unit and be the only discrepancy.
    changed = [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)]
    if len(changed) > 1 or any("," not in k or k in a or b[k] == tier
                               or slots.get(k, {}).get("tier") != b[k] for k in changed):
        return
    for k in a:
        if a[k] != tier:
            continue
        c, error = view["changes"].get(k, {}).get("same", (0, 255))
        threshold, maximum = (.70, 25) if k == src else (.90, 15)
        if c < threshold or error > maximum:
            return
    ts = [f["t"] for f in frames]
    if not ts or ts != sorted(set(ts)) or ts[0] < max(start, end-.25) or ts[-1] > end:
        return
    votes = [(f["t"], r[0]) for f in frames if (r := prep_chevron._read(f)) and prep_chevron._outline(f)]
    if (len(votes) >= 4 and len({k for _, k in votes}) == 1 and votes[-1][0] >= end-.105
            and votes[-1][0]-votes[0][0] >= .09
            and all(.012 <= b[0]-a[0] <= .07 for a, b in zip(votes, votes[1:]))):
        return dict(slot=src, times=[t for t, _ in votes], selected=votes[0][1])


def recover(reader, row, q, view, slots, path, limit, previous=None):
    if path["applied"] or q["action"] != "drag" or path["basis"] not in (
            "missing_name", "missing_view", "aim_conflict", "unconfirmed_swap"):
        return path
    samples = view.get("drag_title") or []
    if samples and path.get("name"):
        return path
    plan = _plan(q, view, slots, samples, previous)
    if not plan:
        return path
    src, dest = plan["origin"], plan["dest"]
    swap = False
    if plan["method"] and reader:
        swap = confirm_direction(reader, row, q, view, dest, slots[src]["tier"], limit)
    if not swap and not samples:
        return path
    flag = "name_from_detail" if samples else "exchange_back"
    proof = dict(plan, samples=samples, prior=previous["id"] if plan["method"] == "return" else None)
    if reader and not dest and "," in src and plan["anchor"] == "press":
        frames = [f for f in reader.read(row, q, src, limit)
                  if max(window(q)[0], q["t_s"]-.25) <= f["t"] <= q["t_s"]]
        if hit := _at_origin(q, view, slots, plan, frames):
            return dict(path, name=plan["name"], origin=src, dest=src, basis="same_position", applied=False,
                        facing=None, verb=None, other=None, detail_name=proof, flags=path["flags"]+[flag],
                        self_drop=dict(frames=frames, result=hit))
    return dict(path, origin=src, dest=dest if swap else q.get("dest") or view["compass"].get("dest"),
                name=plan["name"], verb="swap" if swap else None, applied=swap, facing=None,
                basis="detail_swap" if swap else _observation(q, view, plan),
                other=slots[dest]["name"] if swap else None, flags=path["flags"]+[flag], detail_name=proof)


def validate(q, step, previous=None):
    proof = step.get("detail_name")
    if not proof:
        raise ValueError("Missing detail title evidence")
    v, a, b = step["evidence"], step["before"], step["after"]
    samples = proof["samples"]
    p = _plan(q, v, a, samples, previous)
    if (not p or proof != dict(p, samples=samples, prior=previous["id"] if p["method"] == "return" else None)
            or step["name"] != p["name"] or step.get("origin") != p["origin"]
            or ("name_from_detail" in step["flags"]) != bool(samples)
            or ("exchange_back" in step["flags"]) == bool(samples)):
        raise ValueError("Inconsistent detail title or drag source")
    src, dest = p["origin"], p["dest"]
    if self_drop := step.get("self_drop"):
        hit = _at_origin(q, v, a, p, self_drop["frames"])
        if (not hit or hit != self_drop["result"] or step["basis"] != "same_position" or step["applied"]
                or step.get("dest") != src or a[src] != b.get(src)
                or any(step.get(k) for k in ("ref", "peer", "verb", "other", "facing"))):
            raise ValueError("Invalid same-tile observation")
    elif step["applied"]:
        if (not p["method"] or step["basis"] != "detail_swap" or step["verb"] != "swap"
                or step.get("dest") != dest or step.get("other") != a[dest]["name"]
                or step.get("ref") != a[src]["ref"] or step.get("peer") != a[dest]["ref"]
                or b.get(src, {}).get("ref") != step["peer"] or b.get(dest, {}).get("ref") != step["ref"]
                or b[src].get("name") != step["other"] or b[dest].get("name") != step["name"]
                or not _clear(step.get("aim_check", {}).get("result"), v["compass"])):
            raise ValueError("Unverified detail swap")
    elif (not samples or step.get("verb") or step.get("peer") or step.get("ref") or step.get("facing")
          or step.get("dest") != (q.get("dest") or v["compass"].get("dest"))
          or step["basis"] != _observation(q, v, p)):
        raise ValueError("Invalid detail-only observation")
    label = "详情字形" if samples else "换回时的名字"
    out = [[label+" · "+p["name"], p["times"][0]], ["同名复核", p["times"][-1]]]
    if self_drop:
        out.extend([["原格方向圈", hit["times"][-1]], ["原格仍占用", v["after"]["times"][-1]]])
    if step["applied"]:
        out.extend([["互换前两格", v["before"]["times"][-1]], ["互换后两格", v["after"]["times"][-1]]])
    return out
