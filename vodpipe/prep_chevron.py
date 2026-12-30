"""Supplement an already linked drag. Never use direction as proof of a move."""
from __future__ import annotations

from .prep_compass import SIDES, corners
from .prep_contacts import window


def _read(frame):
    if len(frame["s"]) != 4 or len(frame["corners"]) != 4:
        raise ValueError("Incomplete directional marker")
    values = frame["s"]
    a, b, *_ = sorted(range(4), key=lambda k: -values[k][0])
    score, arm, other = values[a][:3]
    margin = score-values[b][0]
    if score >= .48 and margin >= .23 and min(arm, other) >= .53:
        return SIDES[a], score, margin, min(arm, other)


def _outline(frame):
    return sum(v[0] >= .32 for v in frame["corners"]) >= 3


def _motion(frame, cell, boss, side):
    """The pointer is a second cue, never sufficient without a bright selected V."""
    p = frame.get("pointer")
    if not p or p["score"] < .56 or p["margin"] < .18 or p["gray"] < .26:
        return False
    left, _, right, _ = corners(cell, boss)
    dx = p["x"]-(left[0]+right[0])*.5
    dy = p["y"]-left[1]
    reach = {"左": -dx, "上": -dy, "右": dx, "下": dy}[side]
    across = abs(dy if side in ("左", "右") else dx)
    return max(42, 1.32*across) <= reach <= 330


def _landed(anchors, tier):
    """A stationary orange marker with both arms and a matching cost plaque.

    A black adjacent cost badge can veto an otherwise good single-frame
    fit. Require a run of strong matches with the same offset.
    """
    good = []
    for z in anchors:
        v, p = z["a"], z["p"]
        if (v and p and p[0] == tier and p[2] >= .72 and v["score"] >= .67
                and v["gap"] >= .40 and min(v["arms"]) >= 12 and v["pixels"] >= 52
                and max(map(abs, v["offset"])) <= 5):
            good.append(z)
    if (len(good) < 3 or len({x["a"]["top"] for x in good}) != 1
            or good[0]["t"]+.06 > good[-1]["t"]
            or any(b["t"]-a["t"] > .158 for a, b in zip(good, good[1:]))
            or max(g["p"][1] for g in good)-min(g["p"][1] for g in good) > 3
            or len({g["p"][3] for g in good}) > 1):
        return
    return good[0]["a"]["top"], [g["t"] for g in good], sum(g["a"]["passed"] for g in good)


def _transient(cue, wins, anchors, dest, boss, side, tier, end):
    """An early orange response can belong to a neighbour during the zoom.

    Demand a selected edge on distinct frames, a matching cursor, and the
    actual zoom samples for every veto. A later contrary mark always stands.
    """
    opposing = [(t, label) for t, label in cue["arrows"] if label != side]
    if not opposing or not any(_motion(f, dest, boss, side) for f, _ in wins):
        return
    strong = [f["t"] for f, (_, score, margin, arm) in wins
              if score >= .68 and margin >= .35 and arm >= .63 and _outline(f)]
    if not strong:
        return
    # A second locator can pick the bright rim one frame later even when
    # the cursor is covering one of the broad arms.
    second = [t for t, d in cue["prompts"] if d == side and end-.20 <= t <= end+.06]
    support = sorted(set(strong+second))
    if (not any(.012 <= b-a <= .088 for a, b in zip(support, support[1:]))
            or end-strong[-1] > .12):
        return
    by_time = {v["t"]: v for v in anchors}
    zoom, early, late = [], [], []
    for t, other in opposing:
        label = by_time.get(t)
        if (not label or not end < t <= end+.21 or not label["a"]["passed"]
                or label["a"]["top"] != other or label["a"]["score"] >= .65):
            return
        if label.get("mode") == "zoom" and not label["p"]:
            zoom.append(t)
        elif label.get("mode") == "shop" and label["p"] and label["p"][0] == tier:
            early.append(t)
        else:
            return
    if not zoom:
        return
    for a in anchors:
        marker = a["a"]
        if marker["passed"] and a["t"] > end+.21:
            if marker["top"] != side:
                return
            if (a.get("mode") == "shop" and a["p"] and a["p"][0] == tier
                    and a["p"][2] >= .72 and a["t"] >= end+.32):
                late.append(a["t"])
    if early and not late:
        return
    return dict(zoom=zoom, early=early, later=late, support=support)


def infer(q, dest, tier, boss, cue, frames, anchors, limit):
    start, end = window(q)
    ts = [f["t"] for f in frames]
    at = [f["t"] for f in anchors]
    if (not ts or ts != sorted(set(ts)) or not max(start-.018, end-.34) <= ts[0]
            or ts[-1] > end+.09 or ts[-1] >= limit or at != sorted(set(at))
            or any(not end < t < min(end+.62, limit) for t in at)
            or cue.get("dest") not in (None, dest) or q.get("dest") not in (None, dest)):
        return
    late = [f for f in frames if end-.24 <= f["t"] <= end+.07]
    wins = [(f, vote) for f in late if (vote := _read(f))]
    landed = _landed(anchors, tier)
    if not wins:
        if (landed and landed[2] >= 3 and not cue.get("conflict") and not cue.get("prompts")
                and all(side == landed[0] for t, side in cue["arrows"])):
            return dict(method="orange", side=landed[0], times=landed[1], conflict=False)
        return
    last, (side, score, gap, arm) = wins[-1]
    if (end-last["t"] > .145 or len({v[0] for f, v in wins}) != 1
            or any(label != side for t, label in cue["prompts"])):
        return
    outline = [f["t"] for f in frames if _outline(f)]
    times = [f["t"] for f, v in wins]
    if (len(outline) < 2 or not any(abs(u-times[-1]) <= .108 for u in outline)
            or not any(_outline(f) for f, v in wins) and len(wins) < 3):
        return
    repeated = (len(wins) >= 2 and .012 <= times[-1]-times[-2] <= .088
                and max(v[1] for f, v in wins[-2:]) >= .70)
    # A passing cursor can cover an arm on the final two frames. Keep
    # three consecutive, separated peaks if the entire outline is stable.
    if not repeated and len(wins) >= 3:
        repeated = (all(.012 <= b-a <= .075 for a, b in zip(times[-3:], times[-2:]))
                    and max(v[1] for f, v in wins[-3:]) >= .65
                    and all(v[1] >= .55 and v[2] >= .43 and v[3] >= .59 and _outline(f)
                            for f, v in wins[-3:]))
    if repeated:
        method = "chevron"
    elif len(wins) == 1 and score >= .78 and gap >= .48 and arm >= .72 and _outline(last):
        if _motion(last, dest, boss, side):
            method = "pointer"
        elif landed and landed[0] == side:
            method = "landing"
        else:
            return
    else:
        return
    conflict = bool(cue.get("conflict") or landed and landed[0] != side
                    or any(label != side for t, label in cue["arrows"]))
    result = dict(method=method, side=side, times=times, outline=outline, conflict=conflict,
                  landing=landed[1] if method == "landing" else [])
    if conflict and (not landed or landed[0] == side):
        transient = _transient(cue, wins, anchors, dest, boss, side, tier, end)
        if transient:
            result.update(transient=transient, conflict=False)
    return result


def sample(reader, q, row, dest, limit):
    frames = reader.read(row, q, dest, limit)
    anchors = []
    for f in reader.contacts:
        if ([q["id"], "after"] in [list(link) for link in f["uses"]]
                and q["t_s"] < f["t"] < min(q["t_s"]+.62, limit)):
            a = f.get("arrows", {}).get(dest)
            if a:
                anchors.append(dict(t=f["t"], p=f.get("slots", {}).get(dest), a=a, mode=f["mode"]))
    return frames, anchors


def apply(reader, row, q, view, outcome, book, limit):
    if (not outcome.get("applied") or not outcome.get("ref") or "," not in (outcome.get("dest") or "")
            or outcome.get("verb") not in ("deploy", "move", "turn", "swap")):
        return
    cue = view["compass"]
    dest = outcome["dest"]
    prior = outcome.get("facing")
    if (prior and cue.get("prompts") or cue.get("dest") not in (None, dest)
            or q.get("dest") not in (None, dest)
            or "aim_conflict" in q.get("flags", ()) and outcome["basis"] != "returned_shield"):
        return
    target = book.slots.get(dest, {})
    if target.get("ref") != outcome["ref"] or not target.get("tier"):
        return
    frames, anchors = sample(reader, q, row, dest, limit)
    result = infer(q, dest, target["tier"], row["round"] >= 14, cue, frames, anchors, limit)
    if "aim_conflict" in q.get("flags", ()) and not _confirmed_shield(outcome, cue, result):
        return
    samples = None
    if not result and not prior or result and result["conflict"]:
        from . import prep_release_path
        boss = row["round"] >= 14
        path = prep_release_path.plan(q, dest, target["tier"], boss, cue, frames, anchors, limit, result, prior)
        data = prep_release_path.read(reader, dest, *path)
        check = prep_release_path.resolve(data, dest, boss, cue, anchors, result, *path)
        if check:
            samples, result = data, check
    if not result or prior == result["side"] and not result["conflict"]:
        return
    if prior and not result["conflict"] and not result.get("faded"):
        return
    outcome["aim_check"] = dict(prior=prior, dest=dest, frames=frames, anchors=anchors, result=result)
    if samples:
        outcome["aim_check"]["samples"] = samples
    if result["conflict"]:
        if "direction_conflict" not in outcome["flags"]:
            outcome["flags"].append("direction_conflict")
        outcome["facing"] = None
        target.pop("facing", None)
        target.pop("facing_basis", None)
    else:
        if (result.get("transient") or samples) and "direction_conflict" in outcome["flags"]:
            outcome["flags"].remove("direction_conflict")
        outcome["flags"].append("direction_recheck")
        outcome["facing"] = target["facing"] = result["side"]
        target["facing_basis"] = "verified_release"


def _confirmed_shield(step, cue, result):
    # An independent, delayed pose match settled the destination of the
    # operator and the shield in hand. Verify direction on that tile alone.
    return (step.get("basis") == "returned_shield" and step.get("settled")
            and result and result["method"] == "chevron" and not result["conflict"]
            and cue.get("selected") == cue.get("facing") == result["side"]
            and cue["dest"] == step["dest"] and len(cue["prompts"]) >= 2)


def validate(q, row, step, limit):
    """Validate the new heading separately, then check the original motion as recorded."""
    hit = step.get("aim_check")
    if not hit:
        if "direction_recheck" in step["flags"]:
            raise ValueError("Missing release evidence")
        return step, []
    dest = hit["dest"]
    unit = step["after"].get(dest, {})
    if (step["action"] not in ("move", "drag") or not step["applied"] or dest != step["dest"]
            or not unit.get("ref") or unit["ref"] != step["ref"] or not unit.get("tier")):
        raise ValueError("Different placement instance")
    expected = infer(q, dest, unit["tier"], row["round"] >= 14, step["evidence"]["compass"],
                     hit["frames"], hit["anchors"], limit)
    if "samples" in hit:
        from . import prep_release_path
        boss, cue = row["round"] >= 14, step["evidence"]["compass"]
        path = prep_release_path.plan(q, dest, unit["tier"], boss, cue, hit["frames"], hit["anchors"],
                                      limit, expected, hit["prior"])
        expected = prep_release_path.resolve(hit["samples"], dest, boss, cue, hit["anchors"], expected, *path)
    if (not expected or expected != hit["result"] or "aim_conflict" in q.get("flags", ())
            and not _confirmed_shield(step, step["evidence"]["compass"], expected)):
        raise ValueError("Different placement evidence")
    face = None if expected["conflict"] else expected["side"]
    if (step.get("facing") != face or unit.get("facing") != face
            or bool(face) != ("direction_recheck" in step["flags"])
            or expected["conflict"] != ("direction_conflict" in step["flags"])
            or face and hit["prior"] and not expected.get("faded")
            or face and unit.get("facing_basis") != "verified_release"
            or hit["prior"] not in (None, step["evidence"]["compass"].get("facing"))):
        raise ValueError("Different placement heading")
    name = {"chevron": "方向环双臂", "pointer": "亮边与指针", "landing": "方向亮边", "orange": "落地橙色箭头",
            "swipe": "方向框内快速横拖"}
    times = expected["times"]
    evidence = [[name[expected["method"]]+" · "+expected["side"], times[0]]]
    if len(times) > 1:
        evidence.append(["连续帧复核", times[-1]])
    if expected.get("landing"):
        label = "落地同侧橙色轮廓" if expected["method"] == "swipe" else "落地箭头再次确认"
        evidence.append([label, expected["landing"][-1]])
    if expected.get("faded"):
        evidence.append(["疑似地形或落地光效", expected["faded"][0]])
    if extra := expected.get("transient"):
        evidence.append(["缩放中 · 排除瞬时箭头", extra["zoom"][0]])
        if extra["later"]:
            evidence.append(["稳定后方向一致", extra["later"][-1]])
    original = dict(step, facing=hit["prior"], after={**step["after"], dest: dict(unit, facing=hit["prior"])})
    return original, evidence
