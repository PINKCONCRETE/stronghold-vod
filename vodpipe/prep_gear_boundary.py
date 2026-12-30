"""Carry a verified change of equipment count without inventing an input or a merger."""
from __future__ import annotations

from . import prep_boundary_probe as probe
from .prep_rack import _bar, _repeat, _same_unit


def _same(card, old):
    return card and all(card.get(k) == old.get(k) for k in ("ref", "name", "tier", "gear", "elite"))


def _read(frames, slot, tier, lo, hi):
    times = [f["t"] for f in frames]
    if (not _repeat(times, 3, .115) or not lo-.025 < times[0] < times[-1] < hi+.025
            or any(set(f["units"]) != {slot} or f["shelf"] is not None and (
                not isinstance(f["shelf"], list) or len(f["shelf"]) != 5) for f in frames)):
        return
    bar = _bar(frames, slot)
    if not bar or bar["tier"] != tier or bar["count"] is None or not _repeat(bar["times"], 3, .115):
        return
    # A dim or clipped bar is not evidence that a slot emptied.
    for f in frames:
        unit = f["units"][slot]
        if f["t"] not in bar["times"]:
            continue
        if bar["count"] == 0:
            if not 0 <= unit["score"] < .47:
                return
        elif not .75 <= unit["score"] <= 1 or unit["margin"] < .09:
            return
    return bar


def _aligned(n, slot, old, new, data, camera):
    if n < 14:
        return abs(old["x"]-new["x"]) <= 4
    # A hand is never mirrored. For a board we require the independent
    # roster registration as well as both local appearance matches.
    hand = slot.startswith("h")
    if not hand and (camera or {}).get("mode") != "same":
        return False
    if n >= 15 and abs(old["x"]-new["x"]) <= 4:
        return True
    offsets = []
    for turn, frames in ((n-1, data["before"]), (n, data["after"])):
        layouts = {v["layout"] for v in frames}
        if len(layouts) != 1:
            return False
        layout, = layouts
        shifts = {506: 0} if turn < 14 else {292: 8, 543: 38 if hand else 34}
        if layout not in shifts:
            return False
        offsets.append(shifts[layout])
    return abs((new["x"]-offsets[1])-(old["x"]-offsets[0])) <= 4


def prove(previous, row, steps, card, slot, data, camera=None):
    if (not card or not card.get("ref") or not card.get("name") or not card.get("tier")
            or not card.get("gear") or any(e and e.get("until_next_round") for e in card["gear"])):
        return
    old = _read(data["before"], slot, card["tier"], *probe.limits(previous, True))
    new = _read(data["after"], slot, card["tier"], *probe.limits(row, False))
    if (not old or not new or old["count"] != len(card["gear"])
            or (old["count"], new["count"]) not in ((1, 0), (2, 1))
            or old["high"] != new["high"] or not _aligned(row["round"], slot, old, new, data, camera)):
        return
    # Another operator can keep moving after this sample. The tracked
    # instance may not move, promote, or change its equipment in between.
    for s in steps:
        if s["t_s"] < old["times"][0]:
            continue
        if any(not _same(s[side].get(slot), card) for side in ("before", "after")):
            return
        if s["action"] in ("move", "drag") and slot in (s.get("origin"), s.get("dest")):
            return
    pairs = data["pairs"]
    if (not _same_unit(pairs, slot, True)
            or any(p["before"] != old["times"][i] or p["after"] != new["times"][i]
                   or set(p["units"]) != {slot} for i, p in zip((0, -1), pairs))):
        return
    return dict(slot=slot, holder=card["ref"], name=card["name"], old=old, new=new,
                earlier=[e and e["name"] for e in card["gear"]])


def apply(reader, previous, row, steps, prior, slots, left, right, camera=None):
    candidates = {s: v for s, v in slots.items() if v.get("gear") and _same(prior.get(s), v)}
    if not candidates or not left or not right:
        return []
    samples = probe.observations(reader, previous, row, left, right)
    accepted = []
    for slot in sorted(candidates.keys() & samples.keys()):
        card = slots[slot]
        result = prove(previous, row, steps, card, slot, samples[slot], camera)
        if result:
            # The count alone cannot tell which of two pieces is left.
            card["gear"] = [None]*result["new"]["count"]
            accepted.append(dict(result=result, evidence=samples[slot]))
    return accepted


def _augmented(row, ledger):
    return dict(row, actions=row["actions"]+ledger.get("extra_actions", []),
                automatic=row["automatic"]+ledger.get("extra_automatic", []))


def validate(previous_row, previous, row, ledger):
    if (not previous_row or not previous or previous.get("opening") is None
            or (row["source"], row["game"], row["round"]) != (
                previous_row["source"], previous_row["game"], previous_row["round"]+1)
            or previous_row["t"] >= row["start"] or previous["key"] != ledger["previous_key"]):
        raise ValueError("Equipment comparison crosses an unrelated opening")
    summary = []
    for record in ledger["gear_edges"]:
        slot = record["result"]["slot"]
        before = previous["final"].get(slot)
        after = ledger["initial"].get(slot)
        hit = prove(_augmented(previous_row, previous), _augmented(row, ledger),
                    previous["steps"], before, slot, record["evidence"], ledger.get("camera"))
        if (not hit or hit != record["result"] or not after
                or not _same(after, dict(before, gear=[None]*hit["new"]["count"]))):
            raise ValueError("Unverified equipment count across battle")
        summary.append(hit)
    slots = [p["slot"] for p in summary]
    if not slots or slots != sorted(set(slots)):
        raise ValueError("Duplicated or unordered equipment observations")
    return summary
