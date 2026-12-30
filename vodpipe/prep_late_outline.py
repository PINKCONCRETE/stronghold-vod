"""Recheck an unlocalized board release before a panel transition."""
from __future__ import annotations

import cv2

from .board_frames import sparse
from .prep_compass import measure, pick
from .prep_contacts import window
from .prep_paths import compass, stable


def candidate(q, view):
    # A uniquely pressed, named unit vanished. Propose one empty tile
    # from the price delta; independently test its diamond before release.
    press = view.get("press") or {}
    src = press.get("slot")
    if (q["action"] != "drag" or q.get("dest") or not src or "," not in src
            or q.get("origin") not in (None, src) or not q.get("name")
            or q["proof"].get("name_frames", 0) < 2 or q["proof"].get("aim_frames")
            or "aim_conflict" in q["flags"] or len(press["times"]) < 3 or not stable(press["times"])):
        return
    pre, post = view["before"], view["after"]
    a, b = pre["slots"], post["slots"]
    pose = pre["names"].get(src, {})
    if (src not in a or src in b or a.keys()-b.keys() != {src} or len(b.keys()-a.keys()) != 1
            or not stable(pre["times"]) or not stable(post["times"]) or pose.get("name") != q["name"]
            or not stable(pose["times"]) or any(a[k] != b[k] for k in a.keys() & b.keys())):
        return
    dst, = b.keys()-a.keys()
    if "," in dst and a[src] == b[dst] and post["names"].get(dst, {}).get("name") in (None, q["name"]):
        return src, dst


def confirm(q, view, samples):
    pair = candidate(q, view)
    if not pair or not samples:
        return
    _, dst = pair
    a, z = window(q)
    stamps = [v["t"] for v in samples]
    if (stamps != sorted(set(stamps)) or stamps[0] < max(a, z-.30)-.002 or stamps[-1] > z+.002
            or any(s["slot"] != dst or len(s["corners"]) != 4 for s in samples)):
        return
    marks = {side for s in samples if (side := pick(s["corners"]))}
    if len(marks) > 1:
        return
    outline = []
    for s in samples:
        edges = s["corners"]
        scores = sorted(c[0] for c in edges)
        # Near the HUD one corner can be partially covered. Require a
        # selected edge and all four vertices close to the projected grid.
        aligned = all(max(abs(dx), abs(dy)) <= 5 for _, _, dx, dy in edges)
        if scores[0] >= .38 or marks and aligned and scores[0] >= .35 and scores[1] >= .42:
            outline.append(s["t"])
    if (len(outline) < 3 or not stable(outline)
            or any(y-x > .105 for x, y in zip(outline, outline[1:]))):
        return
    cue = compass(q, [], [], dict(diamond=samples))
    if cue["dest"] == dst:
        # One bright edge can locate the outline, not establish a facing.
        return dict(cue, outline=outline, prompts=[list(v) for v in cue["prompts"]])


def collect(row, views, get_cap):
    for q in row["actions"]:
        if q["action"] != "drag":
            continue
        view = views[q["id"]]
        if view["compass"].get("dest") or not (pair := candidate(q, view)):
            continue
        a, z = window(q)
        cap = get_cap()
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not 10 <= fps <= 120:
            continue
        plan = [round(n*1000/fps) for n in range(round(max(a, z-.30)*fps), round(z*fps)+1)]
        votes = []
        for _, t, image in sparse(cap, 0, plan, max(a, z-.30)-.002, z+.002):
            if t < max(a, z-.30)-.001 or t > z+.001:
                continue
            white = cv2.inRange(image, (175, 216, 222), (255, 255, 255)) // 255
            votes.append(dict(t=round(t, 3), slot=pair[1], corners=measure(white, pair[1], row["round"] >= 14)))
        if cue := confirm(q, view, votes):
            view.update(compass=cue, late_outline=votes)


def validate(q, step):
    view = step["evidence"]
    votes = view.get("late_outline")
    if not votes:
        if "rechecked_outline" in step["flags"]:
            raise ValueError("Missing placement outline")
        return
    cue = confirm(q, view, votes)
    if (not cue or cue != view["compass"] or "rechecked_outline" not in step["flags"]
            or step["applied"] and (
                (step["origin"], step["dest"]) != candidate(q, view) or step["name"] != q["name"]
                or step.get("facing") != cue["facing"] or step["after"][step["dest"]]["ref"] != step["ref"])):
        raise ValueError("Placement outline does not support this move")
