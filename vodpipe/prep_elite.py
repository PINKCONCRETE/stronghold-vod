"""Bind visual promotion evidence to a consumed set of copies and its new instance."""
from __future__ import annotations

import math
import re

from . import prep_elite_templates as templates
from .board_context import checked_time
from .prep_contacts import window
from .prep_roster import _centers, _match, _votes
from .prep_scan import digest


def _bounds(row, events, i, tokens):
    q = events[i]
    t = q["t_s"]
    left = events[i-1]["t_s"] if i else row["start"]
    end = window(events[i+1])[0] if i+1 < len(events) else row["t"]
    for contact in tokens:
        if contact["end"] <= t:
            left = max(left, contact["end"])
        else:
            end = min(end, contact["start"])
    return left, end


def interval(row, events, i, tokens):
    """The selection can precede the reward panel. Never cross another contact."""
    q = events[i]
    t = q["t_s"]
    left, end = _bounds(row, events, i, tokens)
    offer = q["proof"].get("offer_s", t)
    start = offer if max(t-.45, left) <= offer < t else t
    return start, end


def shifts(row, events, i, tokens):
    start, end = interval(row, events, i, tokens)
    left, _ = _bounds(row, events, i, tokens)
    # Retry on a fixed 10 Hz grid. Stay close enough to overlap the first view.
    starts = [round(start+d/10, 4) for d in (-2, -1, 1, 2, 3, 4, 5)]
    return [t for t in starts if t >= left and t+.7 < end]


class Reader:
    def __init__(self, path, get_cap, get_model, ranks, ui):
        self.bank = templates.load(path)
        self.signature = digest(path)
        self.cap, self.model, self.ranks = get_cap, get_model, ranks
        self.ui = ui
        self.key = self.last = None

    def read(self, row, start, end):
        # An optional action may be replayed more than once. Keep no pixels or identities.
        key = row["key"], start, end
        if self.key != key:
            issue, times, slots, images = templates.burst(self.cap(), start, end, self.ranks, row["round"] >= 14,
                                                         self.ui)
            top, votes = [], []
            if not issue:
                features = templates.encode(templates.crops(images, slots))
                top = templates.rank(self.bank, slots, features)[:2]
                if templates.decision(top) == "match":
                    wall, slot = _centers(slots), top[0]["slot"]
                    votes = [_match(self.model(), image, t, slot, slots, wall)
                             for image, t in zip(images[-3:], times[-3:])]
            self.last = dict(bank=self.signature, start=start, times=times, issue=issue, top=top, votes=votes)
            self.key = key
        return self.last.copy()


def check(step, visual):
    """A flash is not a receipt, a name or permission to displace an existing unit."""
    if visual["issue"]:
        return visual["issue"]
    verdict = templates.decision(visual["top"])
    if verdict != "match":
        return verdict
    winner = visual["top"][0]
    slot = winner["slot"]
    sources = step["sources"]
    previous = step["before"]
    sites = {s["slot"]: s["ref"] for s in sources if s.get("slot") is not None}
    if (len(sources) not in (2, 3) or not sources[-1].get("cause") or not sites
            or any(s.get("slot") is None or "cause" in s for s in sources[:-1])
            or len(sites) != sum(s.get("slot") is not None for s in sources)
            or len({s["ref"] for s in sources}) != len(sources)
            or step["ref"] in {s["ref"] for s in sources}
            or any(previous.get(s, {}).get("ref") != ref or previous[s].get("elite")
                   or previous[s].get("name") != step["name"] for s, ref in sites.items())):
        return "copies"
    if slot not in sites and (not slot.startswith("h") or slot in previous):
        return "occupied"
    if any(previous[s].get("tier") != winner["tier"] for s in sites):
        return "tier"
    pose = _votes(visual["votes"])
    if pose and pose["name"] != step["name"]:
        return "identity"
    return "match"


def can_place(step, visual):
    pose = _votes(visual["votes"])
    return bool(pose and pose["name"] == step["name"] and pose["start"] >= step["t_s"]
                and pose["t"] == visual["times"][-1] and check(step, visual) == "match")


def settle(book, step, visual):
    """Only a current pending survivor and independently repeated name can land early."""
    pending = book.pending.get(step["name"])
    best = visual["top"][0]
    slot = best["slot"]
    if (not pending or pending["card"]["promotion"] != step["id"]
            or pending["card"]["ref"] != step["ref"] or pending["card"]["tier"] != best["tier"]
            or slot in book.slots or slot in pending["existing"]
            or book.seen.get(slot, -1) > step["t_s"] or not can_place(step, visual)):
        return
    times = [v["t"] for v in visual["votes"] if v["passed"]]
    book.settle(step["name"], slot, times[-1], times, "temporal_pose")


def _retry(step, visual, landing):
    return bool(landing and landing["basis"] != "temporal_pose"
                and landing["ref"] == step["ref"] and landing["name"] == step["name"]
                and "," in landing["slot"] and landing["slot"] in {s.get("slot") for s in step["sources"]}
                and check(step, visual) in ("weak", "close", "occupied"))


def support(step, visual, landing):
    """Alternative timings can corroborate an existing landing, never create one."""
    if not landing:
        return []
    matches = []
    for probe in visual.get("offsets", ()):
        if check(step, probe) != "match":
            continue
        if probe["top"][0]["slot"] != landing["slot"]:
            return []
        matches.append(probe)
    if len(matches) >= 2 and matches[-1]["times"][-1]-matches[0]["times"][-1] >= .09:
        return [p["start"] for p in matches]
    return []


def finish(reader, row, events, i, tokens, step, landing):
    visual = step["elite_visual"]
    if _retry(step, visual, landing):
        _, end = interval(row, events, i, tokens)
        visual["offsets"] = [reader.read(row, t, end) for t in shifts(row, events, i, tokens)]
        visual["support"] = support(step, visual, landing)
    visual["status"] = status(step, visual, landing)


def status(step, visual, landing):
    if visual.get("support"):
        return "confirmed"
    verdict = check(step, visual)
    if verdict != "match":
        return verdict
    if not landing:
        return "unplaced"
    if (step["ref"], step["name"], visual["top"][0]["slot"]) != (
            landing["ref"], landing["name"], landing["slot"]):
        return "conflict"
    return "confirmed"


def _validate_burst(visual, start, end):
    times = visual["times"]
    issue, top, votes = visual["issue"], visual["top"], visual["votes"]
    if (not re.fullmatch("[0-9a-f]{64}", visual["bank"])
            or visual["start"] != start or issue not in (None, "short", "cut", "few_cells")
            or len(times) > 6 or times != sorted(set(times)) or issue == "short" and len(times) == 6
            or any(not start <= checked_time(t) < end for t in times)
            or issue != "short" and (len(times) != 6 or any(
                abs(t-start-dt/1000) > .071 for t, dt in zip(times, templates.OFFSETS)))
            or issue and (top or votes) or not issue and (len(top) != 2
                or top[0]["slot"] == top[1]["slot"] or top[0]["score"] < top[1]["score"])):
        raise ValueError("Invalid promotion burst")
    for v in top:
        if (not re.fullmatch(r"h[0-9]|[0-9],(?:9|1[012])", v["slot"])
                or type(v["tier"]) is not int or not 1 <= v["tier"] <= 6
                or not math.isfinite(v["score"]) or v["score"] < 0
                or v["slot"].startswith("h") and (not math.isfinite(v["receipt_delta"])
                    or len(v["band"]) != 3 or any(not 0 <= n <= 1 for n in v["band"]))):
            raise ValueError("Invalid promotion score")
    expected = times[-3:] if not issue and templates.decision(top) == "match" else []
    if [v["t"] for v in votes] != expected:
        raise ValueError("Mismatched promotion pose frames")
    for v in votes:
        if (type(v["passed"]) is not bool or not -1.001 <= v["score"] <= 1.001
                or not 0 <= v["gap"] <= 2.001 or v["passed"] and (
                    not isinstance(v["top"], str) or not v["top"].strip()
                    or v["score"] < .60 or v["gap"] < .08)):
            raise ValueError("Invalid promotion pose evidence")


def validate(step, visual, landing, start, end, offsets=()):
    """Review uses the saved evidence, without loading a private template bank."""
    if not step["applied"] or step["basis"] != "merge" or step["action"] != "promote":
        raise ValueError("Promotion evidence without consumed copies")
    _validate_burst(visual, start, end)
    if _retry(step, visual, landing) or "offsets" in visual or "support" in visual:
        if (not _retry(step, visual, landing) or "offsets" not in visual
                or len(visual["offsets"]) != len(offsets)):
            raise ValueError("Unexpected promotion retries")
        for t, probe in zip(offsets, visual["offsets"]):
            _validate_burst(probe, t, end)
            if visual["bank"] != probe["bank"]:
                raise ValueError("Promotion template bank changed within a burst")
        if visual.get("support") != support(step, visual, landing):
            raise ValueError("Inconsistent promotion retries")
    votes = visual["votes"]
    if (visual["status"] != status(step, visual, landing)
            or landing and landing["basis"] == "temporal_pose" and (
                visual["status"] != "confirmed" or not can_place(step, visual)
                or landing["t"] != visual["times"][-1]
                or landing["times"] != [v["t"] for v in votes if v["passed"]])):
        raise ValueError("Uncorroborated promotion result")
