"""Compare the last and first stable shop sprites around a hidden opening."""
from __future__ import annotations

import json
from pathlib import Path
from statistics import median

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import actions
from .prep_paths import stable
from .prep_release import compare, patch
from .prep_scan import digest
from .prep_spots import adjacent, ranks, split


def boundary(row, frames, side):
    events = actions(row)
    if not events:
        return []
    event = events[-1] if side == "after" else events[0]
    group = adjacent(split(row, frames)[event["id"], side], side)
    return [f for f in group if len(f["slots"]) >= 4]


def _observations(row, span, site, tier, others):
    possible = {}
    for f in span:
        s = f["slots"].get(site)
        if not s or s[0] != tier:
            continue
        hints = {k: p for k, p in f["slots"].items() if k in others and p[0] == tier}
        possible[f["t"]] = {site: s, **hints}
    stamps = list(possible)
    if not stable(stamps):
        return []
    return [(t, possible[t]) for t in (stamps[0], stamps[-1])]


def _images(cap, row, sites):
    time = row["start"]
    wanted = {round((t-time)*1000): (t, slots) for t, slots in sites}
    results = []
    for dt, ts, image in sparse(cap, time, sorted(wanted), max(0., time-.04), row["t"]):
        stamp, observations = wanted[dt]
        if abs(stamp-ts) > .002:
            raise ValueError("Boundary timestamp mismatch")
        results.append({s: patch(image, s, plaque) for s, plaque in observations.items()})
    if len(results) != 2:
        raise ValueError("Incomplete boundary read")
    return results


def score(s, a, b):
    # Another unit with the same badge is an explicit negative control.
    direct = [compare(x[s], y[s]) for x in a for y in b]
    rival = [compare(x[s], crop)[0] for x in a for y in b for k, crop in y.items() if k != s]
    rival += [compare(y[s], crop)[0] for x in a for y in b for k, crop in x.items() if k != s]
    return dict(correlation=round(median(v[0] for v in direct), 3),
                difference=round(median(v[1] for v in direct), 2),
                weakest=min(v[0] for v in direct), alternative=max(rival, default=0.))


def supported(proof):
    return (proof["correlation"] >= .90 and proof["difference"] <= 15 and proof["weakest"] >= .78
            and proof["correlation"]-proof["alternative"] >= .07)


def search(cache, profile, previous, current, get_cap, candidates):
    first, frames = previous
    later, following = current
    if (first["game"] != later["game"] or first["source"] != later["source"] or
            first["round"]+1 != later["round"] or later["round"] >= 14):
        return []
    left, right = boundary(first, frames, "after"), boundary(later, following, "before")
    a, b = ranks(left), ranks(right)
    if sum("," in k and a[k] == b.get(k) for k in a) < 4:
        return []
    found = []
    for s, c in sorted(candidates.items()):
        tier = c.get("tier")
        if not tier or tier != a.get(s) or tier != b.get(s):
            continue
        same = {k for k in a.keys() | b.keys() if "," in k and k != s and tier in (a.get(k), b.get(k))}
        before, after = (_observations(row, span, s, tier, same) for row, span in
                         ((first, left), (later, right)))
        if not before or not after:
            continue
        plaques = [v[s] for t, v in before+after]
        if (len({p[3] for p in plaques}) > 1 or max(p[1] for p in plaques)-min(p[1] for p in plaques) > 4
                or any(k not in v for k in same for _, v in before+after)):
            continue
        key = field_id([digest(__file__), profile, first["key"], later["key"], s, before, after])
        file = Path(cache)/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            proof = data["proof"]
            if data["key"] != key or data["digest"] != field_id(proof):
                raise ValueError("Stale continuity check")
        else:
            proof = score(s, _images(get_cap(), first, before), _images(get_cap(), later, after))
            save(file, json.dumps(dict(key=key, proof=proof, digest=field_id(proof)), allow_nan=False))
        found.append(dict(slot=s, ref=c["ref"], name=c["name"], tier=tier,
                          before=[v[0] for v in before], after=[v[0] for v in after],
                          passed=supported(proof), **proof))
    return found
