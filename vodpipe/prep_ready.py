"""Recheck broken ready/cancel chains without touching the unit queue.

An arrow is also shown after timeout. It is never a positive label on its
own, and a cursor at the timer is not a read of the button.
"""
from __future__ import annotations

from itertools import groupby
import math

from .prep_actions import event


def gaps(row):
    """Bound a possible missing change by consecutive explicit decisions."""
    previous, lower = False, row["start"]
    for q in sorted((v for v in row["actions"] if v["action"] == "ready"), key=lambda q: q["t_s"]):
        if q["ready"] == previous and q["before_s"]-lower > .18:
            yield lower, q["before_s"], not previous, False
        lower = q["after_s"]
        previous = q["ready"]
    if not previous and row["t"]-lower > .18:
        yield lower, row["t"], True, True


def windows(row, raw):
    for lo, hi, want, terminal in gaps(row):
        source, target = ("open", "waiting") if want else ("waiting", "open")
        seen = [f for f in raw if lo < f["t"] < hi and f["mode"] in (source, target)]
        first = next((v["t"] for v in seen if v["mode"] == target), None)
        eligible = [f["t"] for f in seen if f["mode"] == source and (first is None or f["t"] < first)]
        if not eligible:
            continue
        if first is not None:
            a, z = max(lo, first-3.2, eligible[-1]-1.15), min(hi, first+.65)
            if not terminal and hi-first < 8:
                z = hi
        elif terminal:
            a, z = max(lo, eligible[-1]-1.15), min(hi, eligible[-1]+2.25)
        else:
            continue
        if z-a > .18:
            yield [lo, hi, want, terminal], [a, z]


def _own(f):
    if "hand_light" in f:
        from .prep_wide_hand import valid_light
        if f["folded"] < .94 or not valid_light(f["hand_light"]):
            raise ValueError("Inconsistent hand light at a ready transition")
    return f["own"] and f["rest"] >= .90 and f["round_label"] >= .86


def _mode(f):
    if not _own(f):
        return "away"
    if min(f["unready"], f["waiting"]) >= .85 and f["ready"] < .72:
        return "waiting"
    if f["ready"] >= .85 and f["unready"] < .73:
        return "open"
    if (f["folded"] >= .92 and max(f["ready"], f["unready"], f["waiting"]) < .75
            and f["blue"] >= .38 and f["light"] >= .45):
        return "locked"
    return None


def _long(block, n=3, span=.06):
    return (len(block) >= n and block[-1]["t"]-block[0]["t"] >= span
            and all(.004 < b["t"]-a["t"] < .09 for a, b in zip(block, block[1:])))


def _touch(frames, end):
    samples = []
    for f in frames:
        p = f.get("pointer")
        if (p and 0 < end-f["t"] <= .65 and 1084 <= p["x"] <= 1181 and 73 <= p["y"] <= 111
                and p["score"] >= .55 and p["margin"] >= .08 and p["raw"] >= .31):
            samples.append(f)
    for ref in reversed(samples):
        p = ref["pointer"]
        block = [v for v in samples if max(abs(p[k]-v["pointer"][k]) for k in ("x", "y")) <= 9]
        if (_long(block) and end-block[-1]["t"] <= .30 and max(f["pointer"]["score"] for f in block) >= .61):
            return [f["t"] for f in block]
    return []


def interpret(gap, frames):
    lo, hi, want, terminal = gap
    source, target = ("open", "waiting") if want else ("waiting", "open")
    states = [(mode, list(values)) for mode, values in groupby(frames, _mode)]
    stable = [(mode, block) for mode, block in states if mode and _long(block)]
    last, hits = None, []
    for mode, block in stable:
        if mode == source:
            last = block
            continue
        if not last:
            continue
        at = block[0]["t"]
        start = last[-1]["t"]
        transition = [f for f in frames if start <= f["t"] <= at]
        visible = all(_own(f) for f in transition) and _long(transition, 2, .01)
        earlier = [f for f in frames if last[0]["t"] <= f["t"] < at]
        touch = _touch(earlier, at)
        cue = dict(from_s=start, to_s=at, sustained_s=block[2]["t"])
        if visible and mode == target and (at-start <= .66 or at-start <= 2.6 and touch):
            hits.append(event("ready", start, at, block[2]["t"], ready=want, flags=["brief_button"],
                              proof=dict(cue, basis="button_recheck", touch=touch)))
        elif (visible and terminal and mode == "locked" and at-start <= 1.55 and _long(block, 4, .09)
              and not any(_mode(f) == "waiting" for f in transition)):
            # A white countdown had time left. The amber final seconds,
            # including zero, are never enough to infer a click.
            white = [f for f in earlier if at-f["t"] <= .58 and f["light"] >= .56 and f["blue"] < .26]
            live = _long(white)
            if touch and live:
                hits.append(event("ready", min(touch[0], start), touch[-1], block[3]["t"], ready=True,
                                  flags=["ready_from_lock"], proof=dict(cue, basis="direct_lock", touch=touch)))
            else:
                hits.append(event("ready_window", start, at, block[3]["t"], flags=["lock_only"],
                                  proof=dict(cue, basis="lock_only", touch=touch, live=live)))
        last = None
    return hits[0] if len(hits) == 1 else None


def transitions(row, gap, frames):
    """Resolve rapid toggles only inside a broken chain of observed decisions."""
    lo, hi, want, terminal = gap
    states = [(mode, list(group)) for mode, group in groupby(frames, _mode)]
    stable = [(mode, block) for mode, block in states if mode in ("open", "waiting") and _long(block)]
    pairs = [(a, b) for a, b in zip(stable, stable[1:]) if a[0] != b[0]]
    if terminal or len(pairs) < 2:
        found = interpret(gap, frames)
        if found and found["proof"]["basis"] in ("direct_lock", "lock_only") and any(
                q["t_s"] >= found["before_s"] for q in row["actions"]):
            return []
        return [found] if found else []
    if (not len(pairs) % 2 or (stable[0][0] == "open") != want
            or any(_mode(f) in ("away", "locked") for f in frames)
            or any(lo < q["t_s"] < hi for q in row["actions"])):
        return []
    series = []
    for (_, source), (end_state, dest) in pairs:
        prior, after = source[-1]["t"], dest[0]["t"]
        segment = [v for v in frames if prior <= v["t"] <= after]
        if after-prior > .65 or not _long(segment, 2, .01):
            return []
        cue = dict(from_s=prior, to_s=after, sustained_s=dest[2]["t"], touch=[],
                   basis="button_recheck", series=True)
        series.append(event("ready", prior, after, dest[2]["t"], ready=end_state == "waiting",
                            flags=["brief_button", "ready_series"], proof=cue))
    return series


def reconstruct(row, packages):
    missing = [list(g) for g in gaps(row)]
    for p in packages:
        gap, frames = list(p["gap"]), p["samples"]
        if gap not in missing or not frames:
            raise ValueError("Unrelated or duplicate ready check")
        missing.remove(gap)
        lo, hi = gap[:2]
        times = [f["t"] for f in frames]
        if (times != sorted(set(times)) or any(not lo < t < hi for t in times)
                or times[-1]-times[0] > 12 or any(not math.isfinite(f[k]) or not -1 <= f[k] <= 1.001
                   for f in frames for k in ("rest", "round_label", "ready", "unready", "waiting",
                                            "folded", "blue", "light"))):
            raise ValueError("Invalid button samples")
        found = transitions(row, gap, frames)
        if not found or found != [p["result"]]+p.get("further", []):
            raise ValueError("Uncorroborated ready decision")
        yield from found
