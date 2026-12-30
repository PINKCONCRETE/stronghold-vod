"""An exact denomination and wallet delta for a short bench use."""
from __future__ import annotations

from . import prep_gear, prep_roll, prep_source_income as income, prep_source_signals as signals
from .prep_contacts import window


def bench(data, q):
    """Match the last expanding prompt. Both pockets must refer to the same unit."""
    hits = []
    for v in data["prompts"]:
        if not v.get("bench"):
            return
        x, y, score, size = v["bench"]
        if size not in (38, 40, 41, 42) or not -1 <= score <= 1:
            return
        if score < .73 or not 485 <= y <= 512:
            continue
        read = prep_gear.from_prompt(x, 506, False)
        if read and read[0].startswith("h"):
            hits.append((read[0], read[1], y, score, v["t"]))
    times = [v[4] for v in hits]
    if (len(hits) < 2 or len({v[0] for v in hits}) != 1
            or not signals._continuous(times) or abs(q["t_s"]-times[-1]) > .105
            or max(v[3] for v in hits) < .85 or hits[-1][2] < 496):
        return
    return dict(slot=hits[-1][0], pocket=hits[-1][1], high=False, full=False, wide=False,
                times=times, score=max(v[3] for v in hits))


def payment(row, q, data, rolls, *, close=None):
    """Cut off the next purchase. A separately verified paid refresh may split the balance."""
    start, release = window(q)
    end = close or release
    stamps = [t for t, _ in data["panel"]]
    wallet = data.get("wallet", [])
    if [t for t, _ in wallet] != [t for t in stamps if start-.48 <= t < start-.04 or end+.285 <= t <= end+.8]:
        return
    amount = None
    if close is None:
        raw = data.get("denomination")
        amount = income.denomination(row["game"], q, raw, independent=True)
        if not amount or [v["t"] for v in raw["hits"]] != [
                t for t in stamps if max(start-.018, release-.17) <= t <= release+.01]:
            return
    hi = min([end+.81]+[v.get("before_s") or v["t_s"] for v in row["actions"]
                        if v["action"] == "buy" and v["t_s"] > release])
    samples = [p for p in wallet if start-.32 <= p[0] < hi]
    decisions, _ = prep_roll.resolve(row, rolls or {})
    cash = income.income(row, dict(q, t_s=end), samples, amount, decisions)
    if cash:
        return dict(wallet=cash, amount=amount)
