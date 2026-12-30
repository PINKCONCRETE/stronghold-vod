"""Reconcile independent views without promoting weak or duplicated timestamps."""
from __future__ import annotations

from .concealment import paired


def _support(hits, score, gap, coverage=0.):
    """Last visible pose must agree with a repeated, separated observation."""
    if not hits:
        return None
    good = [h for h in hits if h.get("top") and h.get("stable", True)
            and h["score"] >= score and h["gap"] >= gap and h.get("coverage", 1.) >= coverage]
    if (not paired([round(h["t"]*1000) for h in good])
            or {h["top"] for h in good} != {hits[-1].get("top")}):
        return None
    return good[-1]["top"]


def crosscheck(name, reason, prep, masked, details, evidence, *, waiting=None):
    """Separate conflicting labels from an isolated weak match under a flash.

    Return the decision and any *diagnostic* challenger. A cross-video neighbor,
    a lone frame and an unconfirmed waiting view can never decide a name alone.
    """
    if reason not in ("battle", "single_vote", "identity_conflict", "weak_pose", "late_bar"):
        return name, reason, None
    if any(d["stable"] for d in details):
        return name, reason, None
    votes = [h for h in evidence if h["passed"]]
    if waiting:
        before = waiting.get("candidate")
        valid = {h["t"] for h in waiting["hits"] if h["passed"] and h["top"] == before}
        # A player can still cancel ready. Only a strong matching combat pose
        # at the same directly observed cell can corroborate this fallback.
        if (not name and before and len(valid) >= 3 and reason in ("single_vote", "late_bar")
                and {h["top"] for h in votes} == {before}
                and any(h["score"] >= .84 and h["gap"] >= .085 and h["coverage"] >= .36
                        for h in votes)):
            return before, "waiting_match", None
        return name, reason, None
    head, body = prep["hits"], masked["hits"]
    hint = _support(body, .65, .05, .36)
    if name:
        # Agreement inside the battle clip is unsafe when the unoccluded
        # locked board repeatedly resembles another actor. Never substitute it.
        if hint and hint != name:
            return None, "identity_conflict", hint
        return name, reason, None
    if reason == "late_bar":
        return name, reason, None
    trusted = {n for n in (prep.get("candidate"), masked.get("candidate")) if n}
    if len(trusted) > 1 or prep.get("reason") == "identity_conflict":
        return name, reason, None
    witness = next(iter(trusted), hint)
    if not witness or (hint and hint != witness):
        return name, reason, None
    if any(h["passed"] and h["top"] != witness for h in head + body):
        return name, reason, None
    matching = [h for h in votes if h["top"] == witness]
    rivals = [h for h in votes if h["top"] != witness]
    if rivals:
        # Never suppress two competing timestamps or a clear counterexample.
        if (not trusted or len({h["dt"] for h in rivals}) != 1
                or any(h["score"] >= .80 or h["gap"] >= .09 for h in rivals)):
            return name, reason, None
        if any(h["dt"] == rivals[0]["dt"] for h in matching):
            return name, reason, None
        both = prep.get("candidate") == masked.get("candidate") == witness
        same = any(h["score"] >= .80 and h["gap"] >= .09 for h in matching)
        if same or (both and _support(body, .80, .10, .4) == witness):
            return witness, "cross_checked", rivals[0]["top"]
        return name, reason, None
    if hint and hint == witness:
        if any(h["score"] >= .78 and h["gap"] >= .08 for h in matching):
            return witness, "cross_checked", None
        if _support(head, .70, .055) == hint or _support(body, .74, .14, .50) == hint:
            return witness, "locked_consensus", None
    return name, reason, None
