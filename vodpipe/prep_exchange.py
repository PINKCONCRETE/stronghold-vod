"""Cross-check equal-cost exchanges against fixed crops above front-row occlusion."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from .board_frames import sparse
from .board_prep import locate
from .io import field_id, load, save
from .prep_paths import stable
from . import prep_pointed
from .prep_release import compare
from .prep_scan import digest


def _agree(aim):
    return bool(aim.get("agreed") and aim.get("selected") == aim.get("landed") == aim.get("facing")
                and aim.get("facing") and not aim.get("conflict"))


def plan(row, frames, views):
    shots = {v["t"]: v["slots"] for v in frames if v["mode"] == "shop"}
    for q in row["actions"]:
        d = q.get("dest")
        if q["action"] != "drag" or not d or "," not in d or "aim_conflict" in q["flags"]:
            continue
        v = views[q["id"]]
        pointed = prep_pointed.pair(q, v)
        if not pointed and (not q.get("name") or q["proof"].get("name_frames", 0) < 2):
            continue
        a, b = v["before"], v["after"]
        tier = a["slots"].get(d)
        if (not tier or tier != b["slots"].get(d) or not (pointed or _agree(v["compass"]))
                or v.get("press", {}).get("slot") == d or not stable(a["times"]) or not stable(b["times"])):
            continue
        for s in sorted(a["slots"]):
            if (s == d or "," not in s or pointed and s != pointed[0]
                    or not pointed and s.split(",")[1] != d.split(",")[1]
                    or a["slots"][s] != tier or b["slots"].get(s) != tier):
                continue
            def aligned(side):
                return [t for t in side["times"] if all(
                    k in shots.get(t, {}) and shots[t][k][0] == tier and shots[t][k][2] >= .78
                    for k in (s, d))]
            pre, post = aligned(a)[-2:], aligned(b)[-2:]
            if not stable(pre) or not stable(post):
                continue
            plaques = [[shots[t][k] for k in (s, d)] for t in pre+post]
            if (len({f[3] for p in plaques for f in p}) != 1 or
                    any(max(p[i][1] for p in plaques)-min(p[i][1] for p in plaques) > 3 for i in (0, 1))):
                continue
            yield dict(id=q["id"], src=s, dest=d, tier=tier, before=pre, after=post, plaques=plaques,
                       pointed=bool(pointed))


def _crops(image, slot, plaque):
    _, y, scale = locate("shop", slot, plaque[3])
    x = plaque[1]+round(32*scale)
    w = round(26*scale)
    # Use independent vertical bands. The lower body may contain a completely
    # different unit in front, with its own large cost and health badges.
    return [cv2.resize(image[y-round(top*scale):y-round(bottom*scale), x-w:x+w],
                       (36, 40), interpolation=cv2.INTER_AREA)
            for top, bottom in ((110, 78), (87, 54))]


def scores(frames, task):
    pre, post = task["before"], task["after"]
    parts = [[_crops(frames[t], k, plaque)
              for k, plaque in zip((task["src"], task["dest"]), positions)]
             for t, positions in zip(pre+post, task["plaques"])]
    return [[[[compare(parts[i][k][band], parts[i+2][z][band]) for z in range(2)]
              for k in range(2)] for band in range(2)] for i in range(2)]


def strong(scores):
    """Both units must match the opposite position better than their own."""
    def both(mat):
        for i in (0, 1):
            own = mat[i][i]
            cross = mat[i][1-i]
            if cross[0] < .83 or cross[0]-own[0] < .095 or cross[1] > 24 or cross[1] >= own[1]:
                return False
        return True
    return (len(scores) == 2 and all(both(pair[0]) for pair in scores)
            and both(scores[-1][1]))


def collect(root, signature, row, frames, views, get_cap):
    tasks = list(plan(row, frames, views))
    if not tasks:
        return
    key = field_id([signature, row["key"], tasks, digest(Path(__file__)), digest(prep_pointed.__file__),
                    digest(Path(__file__).with_name("prep_release.py"))])
    file = Path(root)/(key+".json")
    if file.exists():
        payload = json.loads(load(file))
        hits = payload["hits"]
        if payload["key"] != field_id([key, hits]):
            raise ValueError("Invalid exchange patch observations")
    else:
        hits = []
        for p in tasks:
            stamps = p["before"]+p["after"]
            images = {round(ts, 3): img for _, ts, img in sparse(
                get_cap(), 0, [round(t*1000) for t in stamps], stamps[0]-.003, stamps[-1]+.003)}
            if set(stamps) != images.keys():
                raise ValueError("Unrelated exchange frame")
            reading = scores(images, p)
            if (prep_pointed.crossed(reading) if p["pointed"] else strong(reading)):
                hits.append(dict(id=p["id"], src=p["src"], dest=p["dest"], tier=p["tier"],
                                 before=p["before"], after=p["after"], scores=reading, pointed=p["pointed"]))
        save(file, json.dumps(dict(hits=hits, key=field_id([key, hits])), allow_nan=False))
    for hit in hits:
        if sum(v["id"] == hit["id"] for v in hits) == 1:
            views[hit["id"]]["exchange"] = hit


def directed(q, view, src, dest):
    """A cursor-anchored swap on different rows, including dissimilar occlusion."""
    pre, post = view["before"], view["after"]
    press, aim = view.get("press", {}), view["compass"]
    arrows = aim.get("arrows", [])
    if ("," not in src or "," not in dest or src.split(",")[1] == dest.split(",")[1]
            or press.get("slot") != src or len(press.get("times", [])) < 3
            or aim.get("dest") != dest or aim.get("conflict") or not aim.get("landed")
            or aim["landed"] != aim.get("facing") or aim.get("selected") not in (None, aim["landed"])
            or len(arrows) < 3 or any(face != aim["landed"] for _, face in arrows)
            or not stable([t for t, _ in arrows]) or pre["slots"] != post["slots"]):
        return False
    count = q["proof"].get("name_frames", 0)
    title = view.get("title") or {}
    if count < 3:
        if (not count or title.get("name") != q["name"] or len(title["hits"]) < 3
                or not _agree(aim) or not stable(pre["names"].get(src, {}).get("times", []))):
            return False
    if (not _agree(aim) and q["proof"].get("aim_frames", 0) < 2
            or not any(stable(pre["names"].get(k, {}).get("times", [])) for k in (src, dest))):
        return False
    # The camera and both tiers stay fixed. Only these two same-cost
    # positions change, and one old sprite must reappear at the other cell.
    crossed = False
    for k, tier in pre["slots"].items():
        if tier != pre["slots"][dest]:
            continue
        change = view.get("changes", {}).get(k)
        if not change:
            return False
        same, old = change["same"]
        if k not in (src, dest):
            if same < .80 or old > 20:
                return False
            continue
        if same > .70 or old < 30:
            return False
        other = dest if k == src else src
        score, error = change.get("cross", {}).get(other, (0, 255))
        crossed |= score >= .78 and score-same >= .14 and error <= 26 and old-error >= 9
    return crossed


def confirm(q, view, roster, path):
    """Use a matched earlier title plus two before poses, or a two-way sprite match."""
    if path["basis"] == "missing_name":
        hit = view.get("exchange")
        if hit and hit.get("pointed") and not valid(q, view, hit):
            return path
        return prep_pointed.recover(q, view, roster, path)
    s, d = path.get("origin"), path.get("dest")
    name = q.get("name")
    pre, post = view["before"], view["after"]
    aim = view.get("compass", {})
    if (q["action"] != "drag" or path["applied"] or path["basis"] != "unconfirmed_swap"
            or not s or not d or s == d or not name or q.get("dest") != d
            or "aim_conflict" in q["flags"] or view.get("press", {}).get("slot", s) != s
            or not stable(pre["times"]) or not stable(post["times"])):
        return path
    peer = roster.get(d, {}).get("name")
    tier = pre["slots"].get(d)
    if (not peer or peer == name or not tier or roster.get(s, {}).get("name") != name
            or any(side["slots"].get(k) != tier or roster[k].get("tier") != tier
                   for k in (s, d) for side in (pre, post))
            or any(side["names"].get(k, {}).get("name") not in (None, label)
                   for side, k, label in ((pre, s, name), (pre, d, peer), (post, s, peer), (post, d, name)))):
        return path
    title = view.get("title", {})
    patch = view.get("exchange")
    if directed(q, view, s, d):
        basis = "directed_swap"
    elif (_agree(aim) and title.get("name") == name and len(title["hits"]) >= 2
            and len(view.get("press", {}).get("times", [])) >= 3
            and all(stable(pre["names"].get(k, {}).get("times", [])) for k in (s, d))
            and all(k in view["changes"] and view["changes"][k]["same"][0] < .50
                    and view["changes"][k]["same"][1] > 40 for k in (s, d))):
        basis = "title_swap"
    elif (patch and patch["src"] == s and q["proof"].get("name_frames", 0) >= 2
          and valid(q, view, patch)):
        basis = "template_swap"
    else:
        return path
    return dict(path, name=name, other=peer, basis=basis, verb="swap", applied=True, facing=aim["facing"])


def valid(q, view, p):
    if p.get("pointed"):
        matched = (prep_pointed.pair(q, view) == (p["src"], p["dest"], p["tier"])
                   and prep_pointed.crossed(p["scores"]))
    else:
        matched = _agree(view["compass"]) and strong(p["scores"])
    return (q["id"] == p["id"] and p["dest"] == q["dest"] and p["src"] != p["dest"] and
            matched and
            all(stable(p[side]) and len(p[side]) == 2 and set(p[side]).issubset(view[side]["times"])
                and all(view[side]["slots"].get(s) == p["tier"] for s in (p["src"], p["dest"]))
                for side in ("before", "after")))
