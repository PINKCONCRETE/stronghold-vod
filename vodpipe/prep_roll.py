"""Separate purchases, freezing, item effects and active rerolls on an ambiguous raw change."""
from __future__ import annotations

from collections import Counter
import json

from .board_context import checked_time
from .io import load
from .prep_actions import event
from .prep_contacts import window
from .prep_icons import valid_label


def miracle_names(file):
    """Use only unambiguous native membership in the selected local ruleset."""
    membership = {}
    for card in json.loads(load(file)).values():
        name = card.get("name")
        if name:
            membership.setdefault(name, set()).add("miraShip" in (card.get("bonds") or ()))
    return sorted(k for k, flags in membership.items() if flags == {True})


def credit_context(state, ledger):
    """Explain a possible same-frame credit grant. It cannot establish a debit."""
    if state.get("status") != "credit_visible" or state.get("credit") != 1 or state.get("payment"):
        return state
    members = ledger.get("miracle_names", ())
    if not members:
        return state
    snapshot = ledger["initial"]
    for step in ledger["steps"]:
        if step["t_s"] > state["after_s"]:
            break
        if max(step["t_s"], step.get("effective_s") or step["t_s"]) >= state["before_s"]:
            return state
        snapshot = step["after"]
    group = [dict(slot=k, ref=c["ref"], name=c["name"]) for k, c in sorted(snapshot.items())
             if (k.startswith("h") or "," in k) and c.get("name") in members and c.get("ref")]
    if len({v["name"] for v in group}) < 2 or len({v["ref"] for v in group}) != len(group):
        return state
    return dict(state, possible_grant=dict(bond="miraShip", members=group))


def _stable(seq, field):
    values = [v[field] for v in seq if v.get(field) is not None]
    if len(values) >= 2 and len(set(values)) == 1:
        return values[0]


def _pair(seq):
    return len(seq) >= 2 and .024 <= seq[-1]["t"]-seq[0]["t"] <= .24


def _frames(row, q, p):
    count = p["count"]
    frames = p["frames"]
    a, b = q["before_s"], q["after_s"]
    times = [v["t"] for v in frames]
    if (p["id"] != q["id"] or row["shop_key"] != p["shop_key"] or count not in (4, 5, 6)
            or q["action"] != "refresh" or q.get("payment") != "unknown"
            or times != sorted(set(times)) or any(not max(row["start"]-.05, a-.55) <= checked_time(t)
                                                 <= min(row["t"], b+.51) for t in times)
            or any(len(v["cards"]) != count or set(v["cards"])-set("ocs")
                   or any(v[k] is not None and (type(v[k]) is not int or not 0 <= v[k] <= 999)
                          for k in ("gold", "free"))
                   or v["frozen"] is not None and type(v["frozen"]) is not bool for v in frames)
            or [v["slot"] for v in p["comparisons"]] != list(range(count))):
        raise ValueError("Invalid shop transition evidence")
    groups = []
    for side, lo, hi in (("before", a-.24, a+.003), ("after", b-.003, b+.24)):
        readings = [v for v in frames if v["t"] in p[side]]
        if ([v["t"] for v in readings] != p[side] or any(not lo <= t <= hi for t in p[side])
                or len({v["cards"] for v in readings}) != 1 or "c" in readings[0]["cards"]):
            raise ValueError("Unstable shop transition samples")
        groups.append(readings)
    return groups


def _buy(row, q, p):
    """A single transaction may have a very short sold slot before a new roll."""
    detail = p.get("purchase")
    if not detail:
        return
    a, b = q["before_s"], q["after_s"]
    slot, frames = detail["slot"], p["frames"]
    if type(slot) is not int or slot not in range(p["count"]):
        raise ValueError("Unknown purchase slot")
    confirmed = [(v["t"], i) for v in frames if a-.025 < v["t"] < b+.025
                 for i, k in enumerate(v["cards"]) if k == "c"]
    covers = [t for t, _ in confirmed]
    if (len(covers) < 2 or {i for _, i in confirmed} != {slot} or covers[-1]-covers[0] < .049
            or any(y-x > .085 for x, y in zip(covers, covers[1:]))):
        return
    first, end = covers[0], covers[-1]
    labels = detail["labels"]
    reads = {v["t"]: v for v in frames}
    stamps = [v["t"] for v in labels]
    if (stamps != sorted(set(stamps)) or any(not first-.57 <= t <= first-.14 or t not in reads
            or reads[t]["cards"][slot] != "o" for t in stamps)
            or not all(map(valid_label, labels))):
        raise ValueError("Unrelated pre-reroll card label")
    names = [(v["name"], v["kind"]) for v in labels if v.get("name")]
    prices = [v["price"] for v in labels if v.get("price") is not None]
    if (len(names) < 2 or len(set(names)) != 1 or names[0][1] not in ("chess", "item")
            or len(prices) < 2 or len(set(prices)) != 1 or type(prices[0]) is not int or not 1 <= prices[0] <= 9):
        return
    name, kind = names[0]
    pre = [v for v in frames if first-.19 < v["t"] <= first and v["gold"] is not None][-2:]
    post = [v for v in frames if end < v["t"] <= end+.21 and v["gold"] is not None][:2]
    if not _pair(pre) or not _pair(post):
        return
    old, new = _stable(pre, "gold"), _stable(post, "gold")
    if (old is None or new is None or old-new != prices[0]
            or any(v["cards"][slot] != "s" for v in post)
            or any(v["gold"] not in (None, old) for v in frames if first <= v["t"] < end)
            or any(v["id"] != q["id"] and (first-.1 <= v["t_s"] <= post[-1]["t"] or
                    v["action"] in ("buy", "uncertain") and v["before_s"] <= end and v["after_s"] >= first)
                   for v in row["actions"]+row["automatic"])):
        return
    debit = dict(times=[v["t"] for v in pre+post], before=old, after=new, paid=old-new)
    return event("buy", stamps[0], end, post[-1]["t"], slot=slot, name=name, kind_of_card=kind,
                 flags=["purchase_before_roll"], proof=dict(transition=q["id"], covers=covers,
                 debit=debit, confirm_frames=len(covers)))


def _debit(frames, field):
    """Find a stable *local* -1 between the preceding purchase and the new offers."""
    readings = [v for v in frames if v[field] is not None]
    results = []
    for i in range(2, len(readings)-1):
        left, right = readings[i-2:i], readings[i:i+2]
        a, b = _stable(left, field), _stable(right, field)
        if (not _pair(left) or not _pair(right) or right[0]["t"]-left[-1]["t"] > .14
                or a is None or b is None or a-b != 1 or
                any(v[field] != b for v in readings[i:i+4])):
            continue
        results.append(dict(before=a, after=b, times=[v["t"] for v in left+right]))
    if len(results) == 1:
        return results[0]


def _toggle(frames, a, b):
    old = [v for v in frames if a-.4 <= v["t"] <= a+.003 and v["frozen"] is not None][-4:]
    new = [v for v in frames if b-.003 <= v["t"] <= b+.3 and v["frozen"] is not None][:4]
    x, y = _stable(old, "frozen"), _stable(new, "frozen")
    if not (_pair(old) and _pair(new) and x is not None and y is not None and x != y):
        return
    # OCR of a name can go missing for seconds while the toggle remains readable.
    continuous = [v for v in frames if old[0]["t"] <= v["t"] <= new[-1]["t"]]
    old = [v for v in continuous if v["frozen"] is x][-4:]
    new = [v for v in continuous if v["frozen"] is y][:4]
    if (_pair(old) and _pair(new) and 0 < new[0]["t"]-old[-1]["t"] <= .85
            and all(v["cards"] == old[0]["cards"] for v in continuous
                    if old[0]["t"] <= v["t"] <= new[-1]["t"])):
        return dict(before=x, after=y, times=[v["t"] for v in old+new])


def _effect(row, q):
    a, b = q["before_s"], q["after_s"]
    triggered = [v for v in row["actions"] if v["action"] in ("item_drag", "equip")
                 and v.get("name") == "人事部记录" and v["proof"].get("name_frames", 0) >= 3
                 and a-.05 <= v["t_s"] < b and b-v["t_s"] <= .65]
    if (len(triggered) == 1 and not any(v["id"] not in (triggered[0]["id"], q["id"])
            and triggered[0]["t_s"] <= window(v)[0] <= b for v in row["actions"]+row["automatic"])):
        return triggered[0]["id"]


def analyze(row, q, p):
    """Returns a review decision and optionally one additional purchase."""
    pre, post = _frames(row, q, p)
    frames = p["frames"]
    if (not _pair(pre) or not _pair(post) or len({v["layout"] for v in frames}) != 1
            or any(v["matches"] not in (0, 2) for v in p["comparisons"])):
        return None, None
    a, b = q["before_s"], q["after_s"]
    buy = _buy(row, q, p)
    left, right = pre[-1]["cards"], post[0]["cards"]
    old_ice = _stable(pre, "frozen")
    icy = old_ice is True and _stable(post, "frozen") is True
    stable, weak, changed, sold = [], [], [], []
    for i, v in enumerate(p["comparisons"]):
        if left[i] == right[i] == "s":
            stable.append(i)
        elif right[i] == "s":
            sold.append(i)
        elif left[i] == "s":
            changed.append(i)
        elif v["matches"] == 2 and (v["art"] >= .84 and v["detail"] >= .69 or
                                   v["title"] >= .94 and v["symbol"] >= .92):
            stable.append(i)
        elif icy and v["matches"] == 2 and v["art"] >= .65 and v["detail"] >= .78:
            weak.append(i)
        elif v["matches"] == 2 and v["detail"] < .60 and v["title"] < .82:
            changed.append(i)
    result = dict(stable=stable, frozen_matches=weak, changed=changed, sold=sold,
                  before_s=pre[-1]["t"], after_s=post[0]["t"], buy=buy["id"] if buy else None)
    if not changed and len(stable) >= 3 and len(stable+weak+sold) == p["count"]:
        if not sold:
            toggle = _toggle(frames, a, b)
            if toggle and not any(v["action"] in ("freeze", "unfreeze")
                                  and a-.5 <= v["t_s"] <= b+.5 for v in row["actions"]):
                return dict(result, status="freeze" if toggle["after"] else "unfreeze", toggle=toggle), buy
            return dict(result, status="same"), buy
        if buy and sold == [buy["slot"]]:
            return dict(result, status="purchase_only"), buy
    if len(changed) < 2 or sold:
        return dict(result, status="uncertain"), buy
    if not buy and (source := _effect(row, q)):
        return dict(result, status="item", cause=source), None
    start = buy["proof"]["debit"]["times"][2] if buy else a-.16
    if not buy and (b-a > 1.3 or any("c" in v["cards"] for v in frames if a < v["t"] < b)):
        return dict(result, status="uncertain"), None
    windowed = [v for v in frames if start <= v["t"] <= b+.13]
    gold, free = (_debit(windowed, k) for k in ("gold", "free"))
    if bool(gold) != bool(free):
        payment = gold or free
        if (not buy or payment["times"][1] >= buy["after_s"]) and a-.035 <= payment["times"][2] <= b+.05:
            return dict(result, status="active", payment="paid" if gold else "free", debit=payment), buy
    credit = _stable(pre+post, "free")
    if (not buy and credit and len(changed) >= 3 and _stable(pre, "free") == _stable(post, "free") == credit
            and _stable(pre+post, "gold") is not None and b-a <= .65 and not free and not gold):
        # A new free credit can be granted on the same frame. Visible FREE
        # alone is not proof of a decrement or a specific passive effect.
        return dict(result, status="credit_visible", credit=credit), None
    return dict(result, status="uncertain"), buy


def resolve(row, observations):
    changes = {v["id"]: v for v in row["actions"] if v["action"] == "refresh"}
    if not observations.keys() <= changes.keys():
        raise ValueError("Unrelated shop transition")
    decisions, buys = {}, []
    for key, data in observations.items():
        state, buy = analyze(row, changes[key], data)
        if state:
            decisions[key] = state
        if buy:
            buys.append((buy, data["purchase"]["view"]))
    if any(n > 1 for n in Counter(v["t_s"] for v, _ in buys).values()):
        raise ValueError("One confirmation assigned to multiple purchases")
    return decisions, buys
