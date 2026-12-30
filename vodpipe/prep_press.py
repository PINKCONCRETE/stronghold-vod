"""Conservative association of a pre-drag pointer dwell with a visible price badge."""
from __future__ import annotations

from statistics import median

from .prep_contacts import actions, window
from .prep_paths import stable
from .prep_roster import _centers
from .prep_spots import adjacent, ranks, split


def centers(span):
    if not stable([v["t"] for v in span]):
        return {}
    result = {}
    for k, rank in ranks(span).items():
        plaques = [f["slots"][k] for f in span if k in f["slots"] and f["slots"][k][0] == rank]
        if len(plaques) < 2 or len({v[3] for v in plaques}) != 1:
            continue
        x = round(median(p[1] for p in plaques))
        if any(abs(p[1]-x) > 4 for p in plaques):
            continue
        if k.startswith("h"):
            result[k] = (x+23, 487)
        else:
            item = [rank, x, None, plaques[0][3]]
            result[k] = _centers({k: item})[k][:2]
    return result


def nearest(hit, wall, radius=31):
    ranked = []
    for s, (x, y) in wall.items():
        dx, dy = abs(hit["x"]-x), hit["y"]-y
        if dx <= radius and -48 <= dy <= 16:
            ranked.append((dx*dx+(dy+15)**2, s))
    ranked.sort()
    if ranked and (len(ranked) == 1 or ranked[1][0]-ranked[0][0] > 420):
        return ranked[0][1]


def dwell(hits, wall, anchor, *, radius=31):
    candidates = []
    for v in hits:
        if (not .033 <= anchor-v["t"] <= .36 or v["score"] < .56 or v["gray"] < .27
                or v["margin"] < .04):
            continue
        s = nearest(v, wall, radius)
        if s:
            candidates.append((s, v))
    groups = []
    for s, v in candidates:
        group = [u for site, u in candidates if s == site and
                 max(abs(v["x"]-u["x"]), abs(v["y"]-u["y"])) <= 9]
        if (len(group) >= 2 and group[-1]["t"] >= anchor-.19
                and group[-1]["t"]-group[0]["t"] >= .028
                and all(.012 <= b["t"]-a["t"] <= .105 for a, b in zip(group, group[1:]))
                and max(w["score"] for w in group) >= .605):
            groups.append((s, group))
    if len({s for s, _ in groups}) != 1:
        return None
    s, group = max(groups, key=lambda p: (len(p[1]), p[1][-1]["t"]))
    return dict(slot=s, times=[e["t"] for e in group], center=list(wall[s]), hits=group)


def associate(row, frames, matches):
    groups = split(row, frames)
    output = {}
    for q in actions(row):
        data = matches.get(q["id"])
        if not data:
            continue
        start, _ = window(q)
        old = adjacent(groups[q["id"], "before"], "before")
        wall = centers(old)
        evidence = dwell(data["press"], wall, start)
        if evidence:
            output[q["id"]] = evidence
    return output
