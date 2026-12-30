"""Check a one-use item's result independently of the tray and target readings."""
from __future__ import annotations

from .prep_contacts import window
from .prep_targets import locate


# A larger savings-bank payout would need independent proof of a golden
# version. A passbook starts at one and gains at most one per elapsed round.
INCOME = frozenset({"驮兽储蓄罐", "盟约之币", "定期存折"})


def _stamps(times, low, high, count=2, tolerance=.22):
    return (len(times) >= count and times == sorted(set(times)) and low <= times[0] <= times[-1] <= high
            and all(.012 <= b-a <= tolerance for a, b in zip(times, times[1:])))


def brief(samples, q):
    """Only for cash items when receipt and shelf have separate evidence."""
    start, end = window(q)
    if end-start > .23 or any(x["full"] for x in samples):
        return
    hits = [x for x in samples if x["score"] >= .82]
    if (len(hits) != 2 or min(x["score"] for x in hits) < .83 or max(x["score"] for x in hits) < .86
            or not _stamps([x["t"] for x in hits], max(start-.018, end-.11), end+.017, tolerance=.056)
            or max(abs(hits[0][key]-hits[1][key]) for key in ("x", "y")) > 4):
        return
    first, last = (locate(x["x"], x["y"]) for x in hits)
    if first and first == last:
        slot, pocket, high = first
        return dict(slot=slot, pocket=pocket, high=high, start=hits[0]["t"], t=hits[1]["t"], full=False)


def _isolated(row, q, left, right, ignore=None):
    return (row["start"]-.05 <= left < right <= row["t"] and
            not any(v["id"] not in (q["id"], ignore) and window(v)[0] <= right and v["t_s"] >= left
                    for v in row["actions"]+row["automatic"]))


def _cash_limit(row, q):
    """A refresh can debit the wallet before the new shop has settled."""
    edges = [row["t"]]
    for other in row["actions"]+row["automatic"]:
        if other["id"] == q["id"]:
            continue
        start = window(other)[0]
        if start > q["t_s"]:
            if other.get("action") in ("refresh", "buy", "upgrade", "sell"):
                start = min(start, other.get("before_s", start))
            edges.append(start)
    return min(edges)


def income_change(row, name, old, new):
    maximum = {"驮兽储蓄罐": 6, "盟约之币": 2, "定期存折": min(15, row.get("round", 0))}.get(name, 0)
    return type(old) is int and type(new) is int and 0 <= old < new <= min(999, old+maximum)


def _cash(row, q, samples):
    start, end = window(q)
    if not _stamps([t for t, _ in samples], start-.64, end+1.21, 6, .21):
        return
    known = [(t, v) for t, v in samples if v is not None]
    left = [(t, v) for t, v in known if t < start]
    right = [(t, v) for t, v in known if t > end]
    if (len(left) < 3 or len(right) < 3 or start-left[-1][0] > .27 or right[0][0]-end > .96
            or not _stamps([t for t, _ in left[-3:]], start-.64, start, 3, .16)
            or not _stamps([t for t, _ in right[:3]], end, end+1.21, 3, .16)
            or samples[-1][0] >= _cash_limit(row, q)
            or not _isolated(row, q, samples[0][0], samples[-1][0])):
        return
    old, new = left[-1][1], right[0][1]
    if (not income_change(row, q["name"], old, new)
            or any(type(v) is not int or v != (old if t <= end else new) for t, v in known)):
        return
    return dict(kind="income", before=old, after=new, times=[left[-1][0], right[0][0], right[2][0]])


def _staff(row, q, samples, changes, rolls):
    # A preceding upgrade can change the balance during the original roll
    # window. Use the last readable, *local* balances on each side.
    matches = [k for k, v in changes.items() if v["status"] == "item" and v.get("cause") == q["id"]]
    if len(matches) != 1:
        return
    key, = matches
    change = changes[key]
    start, end = window(q)
    stamp = change["after_s"]
    count = rolls[key]["count"]
    if (change["buy"] or not 0 < stamp-end <= .65 or len(change["changed"]) < 3
            or not _stamps([s["t"] for s in samples], stamp-.002, stamp+.34, 3, .16)
            or not _isolated(row, q, start, samples[-1]["t"], key)
            or any(len(s["cards"]) != count for s in samples)):
        return
    frames = [v for v in rolls[key]["frames"] if v["gold"] is not None and v["free"] is not None]
    pre = [v for v in frames if start-.54 <= v["t"] <= start+.01][-3:]
    post = [v for v in frames if stamp-.002 <= v["t"] <= stamp+.22][:3]
    if (not _stamps([v["t"] for v in pre], start-.54, start+.01, tolerance=.09)
            or not _stamps([v["t"] for v in post], stamp-.002, stamp+.22, tolerance=.09)
            or start-pre[-1]["t"] > .32 or post[0]["t"]-stamp > .12):
        return
    gold, free = pre[-1]["gold"], pre[-1]["free"]
    if any((v["gold"], v["free"]) != (gold, free) for v in frames+samples
           if pre[0]["t"] <= v["t"] <= samples[-1]["t"]):
        return
    names = {name for v in samples for name in v["cards"] if name is not None}
    if len(names) != 1 or not next(iter(names)):
        return
    target, = names
    common = [i for i in change["changed"] if all(s["cards"][i] == target for s in samples)]
    if len(common) >= 3:
        return dict(kind="staff", roll=key, name=target, slots=common, gold=gold, free=free,
                    times=[pre[-1]["t"], samples[0]["t"], samples[-1]["t"]])


def assess(row, q, proof, changes, rolls):
    if q["action"] != "item_drag" or q["proof"].get("name_frames", 0) < 2:
        return
    if q.get("name") == "人事部记录":
        return _staff(row, q, proof, changes, rolls)
    if q.get("name") in INCOME:
        return _cash(row, q, proof)
    if q.get("name") == "随身身份牌" and proof and _isolated(row, q, proof[0]["t"], proof[-1]["t"]):
        from . import prep_bonds
        return prep_bonds.assess(q, proof)


def collect(row, views, raw, shop, changes, rolls, get_cap=None):
    for q in row["actions"]:
        view = views.get(q["id"])
        if (not view or q["action"] != "item_drag" or q["proof"].get("result")
                or not view.get("item_rule") or view["item_rule"][1] != 0):
            continue
        start, end = window(q)
        if q.get("name") == "人事部记录":
            linked = [v for v in changes.values() if v["status"] == "item" and v["cause"] == q["id"]]
            if len(linked) != 1:
                continue
            t = linked[0]["after_s"]
            proof = []
            for v in shop:
                if not t-.002 <= v["t"] <= t+.34:
                    continue
                cards = [c["name"] if c["status"] == "offer" and c.get("kind") == "chess"
                         else None if c["status"] == "offer" and not c.get("name") else False
                         for c in v["cards"]]
                proof.append(dict(t=v["t"], gold=v.get("gold"), free=v.get("free"), cards=cards))
        elif q.get("name") in INCOME:
            # The floating income text can cover the counter for nearly a
            # second. End the read strictly before any following gesture.
            limit = _cash_limit(row, q)
            proof = [[v["t"], v.get("gold")] for v in raw if start-.64 <= v["t"] <= end+1.21 and v["t"] < limit
                     and v["mode"] == "open"]
        elif q.get("name") == "随身身份牌" and view.get("pockets") and get_cap:
            from . import prep_bonds
            proof = prep_bonds.probe(get_cap(), row, q)
        else:
            continue
        if result := assess(row, q, proof, changes, rolls):
            view["activation"] = dict(result=result, samples=proof)


def validate(row, q, step, changes, rolls):
    hit = step.get("rack", {}).get("result", {})
    use = hit.get("kind") == "consume"
    if use != ("activation_confirmed" in step["flags"]):
        raise ValueError("Missing consumable confirmation")
    if not use:
        return []
    proof = step["evidence"]["activation"]
    if bool(proof.get("settled_cash")) != bool(hit.get("detail")):
        raise ValueError("Inconsistent delayed payment evidence")
    if proof.get("settled_cash"):
        from . import prep_item_detail
        result = prep_item_detail.payment(row, q, hit["name"], proof["samples"])
    else:
        result = assess(row, q, proof["samples"], changes, rolls)
    if not result or result != proof["result"] or result != hit["effect"]:
        raise ValueError("Mismatched consumable effect")
    labels = {"staff": ["刷新前余额", "同名商店", "再次核对商店"],
              "income": ["使用前余额", "金币增加", "再次核对余额"],
              "bond": ["原盟约层数", "盟约层数增加", "再次核对层数"]}[result["kind"]]
    return [[label, t] for label, t in zip(labels, result["times"])]
