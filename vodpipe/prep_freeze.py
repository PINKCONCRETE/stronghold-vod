"""Supplement freeze toggles with the delayed ice layer on a stable shop.

Other operations can remove the ice too. Require the same occupied and
sold slots, agreement of the readable names, and a separate button change.
"""
from __future__ import annotations

from itertools import groupby

from .board_context import checked_time
from .prep_actions import event


def _sample(frame):
    cards = frame.get("cards", [])
    if (frame.get("view") not in ("shop", "full") or frame.get("anchor", 0) < .84 or len(cards) not in (4, 5, 6)
            or any(c["status"] not in ("offer", "sold") for c in cards)):
        return None
    slots = [i for i, v in enumerate(cards) if v["status"] == "offer"]
    if not slots:
        return None
    return dict(t=frame["t"], segment=frame.get("segment"), button=frame.get("button_frozen"),
                level=frame.get("level"), gold=frame.get("gold"), width=len(cards), slots=slots,
                names=[cards[i].get("name") for i in slots], ice=[cards[i].get("frozen") for i in slots])


def _pair(frames, status, reverse=False, prior=None):
    pairs = zip(frames, frames[1:])
    for a, b in reversed(list(pairs)) if reverse else pairs:
        if (a and b and .025 <= b["t"]-a["t"] <= .22 and a["slots"] == b["slots"]
                and all(v is status for v in a["ice"]+b["ice"])):
            if prior is None or _same(prior, [a, b]):
                return [a, b]
    return []


def _same(a, b):
    samples = a+b
    if (len(a) != 2 or len(b) != 2 or b[0]["t"]-a[1]["t"] > .95
            or any(f["slots"] != a[0]["slots"] or f["width"] != a[0]["width"] for f in samples)
            or any(len({f[k] for f in samples if f[k] is not None}) > 1 for k in ("gold", "level", "segment"))):
        return None
    shared = []
    for j, slot in enumerate(a[0]["slots"]):
        names = [{f["names"][j] for f in side if f["names"][j]} for side in (a, b)]
        if len(set.union(*names)) > 1:
            return None
        if set.intersection(*names):
            shared.append(slot)
    return shared if len(shared) >= min(2, len(a[0]["slots"])) else None


def _resolve(row, p, corrections):
    if p["shop_key"] != row["shop_key"]:
        raise ValueError("Different freeze observation window")
    frames = p["frames"]
    times = [v["t"] for v in frames]
    if (not frames or times != sorted(set(times)) or times[-1]-times[0] > 3.5
            or any(not row["start"]-.05 <= checked_time(t) < row["t"] for t in times)):
        raise ValueError("Invalid freeze times")
    for v in frames:
        if (v["width"] not in (4, 5, 6) or not v["slots"] or v["slots"] != sorted(set(v["slots"]))
                or not set(v["slots"]) <= set(range(v["width"]))
                or not len(v["names"]) == len(v["ice"]) == len(v["slots"])
                or any(x is not None and type(x) is not bool for x in v["ice"]+[v["button"]])):
            raise ValueError("Invalid frozen shelf")
    i = p["split"]
    if not 2 <= i <= len(frames)-2:
        return None
    t = times[i]
    target = frames[i]["button"]
    if type(target) is not bool:
        return None
    seen = [v for v in frames[:i] if v["button"] is not None][-2:]
    post = [v for v in frames[i:] if v["button"] is not None][:2]
    if (len(seen) != 2 or len(post) != 2 or any(v["button"] is target for v in seen)
            or any(v["button"] is not target for v in post)
            or seen[1]["t"]-seen[0]["t"] > .32 or post[1]["t"]-t > .32 or t-seen[1]["t"] > 2.):
        return None
    left = _pair([v for v in frames[:i] if v["t"] >= t-1.15], not target, True)
    right = _pair([v for v in frames[i:] if v["t"] <= t+1.12], target, prior=left)
    slots = _same(left, right)
    if not slots or any(v["button"] is not None and v["button"] is not target for v in frames[i:]
                        if v["t"] <= right[-1]["t"]):
        return None
    a, z = left[0]["t"], right[-1]["t"]
    core = [v for v in frames if a <= v["t"] <= z]
    if (any(v["slots"] != left[0]["slots"] or v["width"] != left[0]["width"]
            or v["segment"] != left[0]["segment"] for v in core)
            or any(y["t"]-x["t"] > .26 for x, y in zip(core, core[1:]))):
        return None
    # During the first sweep of ice several portraits can look like the
    # same unrelated card. Exclude that transient, low-visibility strip from
    # the name comparison only. Both settled pairs must still match.
    clear = [v for v in core if not (target and 0 <= v["t"]-t <= .18
             and sum(bool(n) for n in v["names"])*2 < len(v["slots"]))]
    if any(len({f["names"][j] for f in clear if f["names"][j]}) > 1 for j in range(len(left[0]["slots"]))):
        return None
    start, end = min(a, seen[0]["t"]), max(z, post[1]["t"])
    for q in row["actions"]:
        action = corrections.get(q["id"], {}).get("status", q["action"])
        if action in ("freeze", "unfreeze") and start-.15 <= q["t_s"] <= end+.15:
            return None
        if q["action"] in ("refresh", "buy", "upgrade", "reward") and a-.04 <= q["t_s"] <= z+.04:
            return None
    proof = dict(basis="button_ice", before_ice=[f["t"] for f in left], after_ice=[f["t"] for f in right],
                 button=[f["t"] for f in seen+post], matching=slots)
    return event("freeze" if target else "unfreeze", start, t, end, flags=["ice_recheck"], proof=proof)


def collect(row, raw, corrections):
    frames = [v for f in raw if row["start"]-.05 <= f["t"] < row["t"] and (v := _sample(f))]
    known = [(i, v["button"]) for i, v in enumerate(frames) if v["button"] is not None]
    runs = [(k, list(bits)) for k, bits in groupby(known, key=lambda x: x[1])]
    result = []
    for (_, before), (_, after) in zip(runs, runs[1:]):
        if min(len(before), len(after)) < 2:
            continue
        i = after[0][0]
        t = frames[i]["t"]
        pre = [v for v in frames[:i] if v["t"] >= t-2.35]
        post = [v for v in frames[i:] if v["t"] <= t+1.12]
        p = dict(shop_key=row["shop_key"], frames=pre+post, split=len(pre))
        if (q := _resolve(row, p, corrections)) is not None:
            result.append(dict(p, result=q))
    return result


def reconstruct(row, packages, corrections):
    last = None
    for p in packages:
        q = _resolve(row, p, corrections)
        if not q or q != p["result"] or last is not None and q["t_s"] <= last:
            raise ValueError("Uncorroborated or repeated freeze event")
        last = q["t_s"]
        yield q
