"""Read a known drag's title before deriving transactions from the gesture."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_drag_title, prep_labels
from .board_frames import sparse
from .io import field_id, load, save
from .prep_actions import _drags
from .prep_scan import digest


class Glyphs:
    """One competing vocabulary for both sides of the sale-zone colour test."""

    def __init__(self, names, font):
        from PIL import ImageFont
        face = ImageFont.truetype(str(font), 72)
        self.patterns = {name: prep_labels.render(name, face) for name in sorted(names)
                         if 1 <= face.getlength(name)/72 <= 10}
        if len(self.patterns) < 2:
            raise ValueError("Need competing detail titles")
        self.tag = field_id([sorted(self.patterns), digest(font), digest(__file__),
                             digest(prep_drag_title.__file__), digest(prep_labels.__file__)])


def groups(rows):
    """Sample the actual drag frames. No interpolation over a gap or a second pickup."""
    for kind, drag in _drags(rows):
        if (len(drag) < 2 or any(r.get("name") or r.get("mode") != "open" or not r.get("panel")
                                 for r in drag)):
            continue
        count = min(8, len(drag))
        yield kind, [drag[round(i*(len(drag)-1)/(count-1))]["t"] for i in range(count)]


def _event(times):
    return dict(proof=dict(drag_start=times[0]), t_s=times[-1])


def identify(samples, kind, times, names):
    if [s["t"] for s in samples] != times:
        return
    found = prep_drag_title.identify(_event(times), samples)
    if not found:
        return
    name, votes = found
    if name not in names or ("item" if names[name] else "chess") != kind:
        return
    # The detail transition can reveal a different name. Never erase a rival
    # by voting, including a weaker reading near the first or last frame.
    if any(s["name"] != name and s["score"] >= .57 and s["margin"] >= .07 for s in samples):
        return
    return name, votes


def restore(raw, evidence, names):
    planned = {times[0]: (kind, times) for kind, times in groups(raw["rows"])}
    labels = {}
    prior = -1
    for bundle in evidence:
        samples = bundle["samples"]
        first = samples[0]["t"] if samples else -1
        if first <= prior or first not in planned:
            raise ValueError("Unrelated or unordered drag title")
        kind, times = planned[first]
        found = identify(samples, kind, times, names)
        if not found or bundle["name"] != found[0] or bundle["times"] != found[1]:
            raise ValueError("Unconfirmed drag title")
        prior = times[-1]
        for s in samples:
            if s["t"] in found[1]:
                labels[s["t"]] = dict(name=found[0], name_score=s["score"])
    return dict(raw, rows=[dict(r, **labels[r["t"]]) if r["t"] in labels else r for r in raw["rows"]])


def describe(q, evidence):
    """Show only the observations that provided the original name votes."""
    times = q["proof"].get("name_times")
    if not times or "drag_start" not in q["proof"]:
        return
    for bundle in evidence:
        if bundle["times"] != times:
            continue
        samples = bundle["samples"]
        result = prep_drag_title.identify(q, samples)
        if not result or result != (bundle["name"], times):
            raise ValueError("Drag title does not match action evidence")
        hits = [s for s in samples if s["t"] in times]
        return dict(name=result[0], frames=len(hits), first=times[0], last=times[-1],
                    score=min(s["score"] for s in hits), margin=min(s["margin"] for s in hits))


def collect(root, profile, row, raw, glyphs, names, get_cap):
    plan = list(groups(raw["rows"]))
    if not plan:
        return []
    key = field_id([profile, row["key"], glyphs.tag, plan])
    path = Path(root)/"drag_names_cache"/(key+".json")
    if path.exists():
        cached = json.loads(load(path))
        if cached["key"] != key or cached["digest"] != field_id(cached["samples"]):
            raise ValueError("Invalid drag name cache")
        samples = cached["samples"]
    else:
        targets = {round(t*1000): t for _, times in plan for t in times}
        panels = {}
        for tick, t, image in sparse(get_cap(), 0, sorted(targets), min(targets)/1000-.04, max(targets)/1000+.04):
            if abs(t-targets[tick]) > .002:
                raise ValueError("Unexpected drag title frame time")
            panels[targets[tick]] = cv2.cvtColor(image[148:241, 74:290], cv2.COLOR_BGR2GRAY)
        samples = [prep_drag_title.detail_samples([(t, panels[t]) for t in times], glyphs, _event(times))
                   for _, times in plan]
        save(path, json.dumps(dict(key=key, samples=samples, digest=field_id(samples)),
                              allow_nan=False, ensure_ascii=False, separators=(",", ":")))
    evidence = []
    for (kind, times), readings in zip(plan, samples, strict=True):
        found = identify(readings, kind, times, names)
        if found:
            evidence.append(dict(name=found[0], times=found[1], samples=readings))
    return evidence
