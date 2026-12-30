"""Disambiguate a shop transition after the neighboring actions have been checked."""
from __future__ import annotations

from .prep_contacts import window


def _eligible(state):
    return (state.get("status") == "uncertain" and not state.get("buy") and not state.get("sale")
            and not state.get("sold") and not state.get("cause"))


def _paid_shape(state, data):
    return (_eligible(state) and len(state["changed"]) >= 3
            and len(state["changed"])+len(state["stable"]) == data["count"])


def extend(row, decisions, rolls, get_cap, reader, ui):
    """The pointer can cover the wallet for longer than the usual pre-roll read."""
    from . import prep_roll_probe
    for ident, state in decisions.items():
        data = rolls[ident]
        if not _paid_shape(state, data) or state["after_s"]-state["before_s"] > .65:
            continue
        a = state["before_s"]
        pre = [f for f in data["frames"] if f["t"] in data["before"]]
        if not pre or "s" not in pre[0]["cards"] or any(f["gold"] is not None for f in pre):
            continue
        start = max(row["start"], a-1.05)
        keys = [round((a-i/30)*1000) for i in range(30, 16, -1) if a-i/30 > start+.02]
        if not keys:
            continue
        scanner = prep_roll_probe.Scanner(reader.studio, prep_roll_probe.ROI, ui.bank)
        extra = []
        for _, ts, im in prep_roll_probe.sparse(get_cap(), 0, keys, start, a-.55):
            record, _ = prep_roll_probe._read(im, round(ts, 3), data["count"], scanner, ui)
            if record:
                extra.append(record)
        if extra:
            rolls[ident] = dict(data, lead=extra)


def _run(frames, length=3, gap=.056):
    return len(frames) >= length and all(.012 <= y["t"]-x["t"] <= gap for x, y in zip(frames, frames[1:]))


def _payment(row, q, state, data):
    if not _paid_shape(state, data):
        return
    a, b = state["before_s"], state["after_s"]
    lead = data.get("lead", [])
    if lead:
        if (b-a > .65 or not _run(lead, 5) or not max(row["start"], a-1.03) <= lead[0]["t"]
                or lead[-1]["t"] > a-.54 or any(f["gold"] is not None for f in data["frames"]
                                              if f["t"] in data["before"])):
            return
    elif not 1.3 < b-a <= 3.75:
        return
    frames = lead+[f for f in data["frames"] if (lead or f["t"] >= a-.09) and f["t"] <= b+.12]
    # Stay dense through the debit. A long tail can lose occasional frames,
    # but every visible read up to the original observation must still agree.
    if (not _run(frames, 8, .105) or not _run([f for f in frames if f["t"] <= a+.45], 6)
            or len({f["layout"] for f in frames}) != 1 or frames[-1]["t"] < b
            or any(f["frozen"] is not False or type(f["free"]) is not int or f["free"] != 0
                   or "c" in f["cards"] for f in frames)):
        return
    old = frames[0]["cards"]
    full = "o"*data["count"]
    if "s" not in old or any(f["cards"] != old for f in frames if f["t"] <= a):
        return
    post = [f for f in frames if f["cards"] == full]
    if not _run(post[:4], 4) or not a < post[0]["t"] <= min(a+.28, b) or post[-1] != frames[-1]:
        return
    pre = [f for f in frames if f["t"] < post[0]["t"]]
    if (any(f["cards"] != old for f in pre[:-1]) or any(f["cards"] != full for f in frames[len(pre):])
            or len(pre) < 3 or not all(f["gold"] is not None for f in post[:4])):
        return
    reads = [f for f in pre if f["gold"] is not None]
    if not _run(reads[-3:]) or post[0]["t"]-reads[-1]["t"] > (.86 if lead else .056):
        return
    x, y = reads[-1]["gold"], post[0]["gold"]
    if (type(x) is not int or type(y) is not int or not 0 <= y < x <= 999 or x-y != 1
            or any(type(f["gold"]) is not int or f["gold"] != x for f in reads)
            or any(f["gold"] != y for f in post)):
        return
    first = reads[-3]["t"]
    for other in row["actions"]+row["automatic"]:
        if other["id"] == q["id"]:
            continue
        begin, finish = window(other)
        if other["action"] in ("buy", "sell", "refresh", "upgrade"):
            begin = min(begin, other.get("before_s", begin))
            gain = other.get("proof", {}).get("quick", {}).get("gain")
            finish = max(finish, gain["times"][-1] if gain else other.get("after_s", finish))
        if begin <= frames[-1]["t"] and finish >= first:
            return
    proof = dict(before=x, after=y, times=[f["t"] for f in reads[-2:]+post[:2]])
    return dict(state, status="active", payment="paid", debit=proof, confirmed_s=post[0]["t"],
                context="covered_balance" if lead else "late_shop")


def _ice(row, state, data):
    a, b = state["before_s"], state["after_s"]
    frames = data["frames"]
    if (b-a > .35 or state["changed"] or not frames
            or any(v["matches"] != 2 or v["art"] < .68 or v["detail"] < .90 for v in data["comparisons"])
            or any(v["cards"] != "o"*data["count"] or v["gold"] != 0 or v["free"] != 0 for v in frames)):
        return
    locks = [e for e in row["actions"] if e["action"] == "freeze" and a-.17 <= e["t_s"] <= b+.17
             and e.get("proof", {}).get("trigger", {}).get("to_frozen") is True]
    if len(locks) != 1:
        return
    old = [f for f in frames if f["frozen"] is False]
    new = [f for f in frames if f["frozen"] is True]
    if (_run(old[-3:]) and _run(new[-3:]) and old[-1]["t"] < new[0]["t"]
            and new[0]["t"]-old[-1]["t"] <= .10 and old[-1]["t"] <= locks[0]["t_s"] <= new[-1]["t"]):
        return dict(state, status="same", context="ice", linked=[locks[0]["id"]],
                    frozen_matches=[i for i in range(data["count"]) if i not in state["stable"]])


def _reward(row, state, data):
    """A right-aligned reward selection can look like a mostly sold-out shop."""
    a, b = state["before_s"], state["after_s"]
    count = data["count"]
    rewards = sorted((e for e in row["actions"] if e["action"] == "reward" and a <= e["t_s"] <= b),
                     key=lambda e: e["t_s"])
    if (not rewards or not rewards[0]["before_s"] <= a or not 0 <= b-rewards[-1]["after_s"] <= .55
            or any(e["action"] in ("buy", "sell", "upgrade", "freeze", "unfreeze", "item_drag", "equip")
                   and a <= e["t_s"] <= b for e in row["actions"])):
        return
    frames = [v for v in data["frames"] if a <= v["t"] <= b]
    if (not frames or len({v["gold"] for v in frames}) != 1 or frames[0]["gold"] is None
            or any(v["free"] not in (0, None) for v in frames)):
        return
    confirmed = [f for f in frames if "c" in f["cards"]]
    seen = []
    for event in rewards:
        size, idx = len(event.get("options", [])), event.get("slot")
        covers = event["proof"].get("covers", [])
        if size not in (1, 3) or type(idx) is not int or not 0 <= idx < size or len(covers) < 2:
            return
        mask = "s"*(count-size)+"o"*idx+"c"+"o"*(size-idx-1)
        marks = [f for f in confirmed if covers[0]-.06 <= f["t"] <= covers[-1]+.06 and f["cards"] == mask]
        if (not _run(marks) or not all(any(abs(f["t"]-t) <= .019 for f in marks) for t in covers)):
            return
        seen.extend(marks)
    size = len(rewards[0]["options"])
    if (seen == confirmed and frames[0]["cards"] == "s"*(count-size)+"o"*size
            and frames[-1]["cards"] == "o"*count and frames[-1]["frozen"] is True):
        return dict(state, status="reward_return", context="reward_return", linked=[e["id"] for e in rewards])


def settle(row, q, state, data):
    if not _eligible(state):
        return state
    return (_payment(row, q, state, data) or _ice(row, state, data) or _reward(row, state, data) or state)
