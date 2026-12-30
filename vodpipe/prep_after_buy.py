"""Follow a continuous shop confirmation to the first visible new card.

The normal contact ends while the player is still holding the purchase
dialog. Only extend that contact if the same slot flips from covered to
sold, money drops, and there is no other action or automatic promotion.
"""
from __future__ import annotations

import json
from pathlib import Path

from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_inventory import new_slot
from .prep_paths import _view, stable
from .prep_scan import digest


def _item(q, receipt):
    if q.get("name") and q.get("kind_of_card") in ("item", "chess"):
        return q["kind_of_card"] == "item"
    if (receipt and receipt["accepted"] and receipt["name"] and receipt["kind"] in ("item", "chess")
            and receipt["slot"] == q["slot"] and receipt.get("reward_bridge") is not True):
        return receipt["kind"] == "item"


def _limits(row, q, receipt, view):
    if (q["action"] != "buy" or q.get("slot") is None or _item(q, receipt) is None
            or not view or not stable(view["before"]["times"])):
        return
    start, end = q["t_s"], q["after_s"]
    before, after = q.get("before") or {}, q.get("after") or {}
    if (not .60 <= end-start <= 8 or not row["start"]-.05 <= start < end < row["t"]
            or before.get("gold") is None or after.get("gold") is None or before["gold"] <= after["gold"]
            or any(before.get(k) != after.get(k) for k in ("level", "free"))):
        return
    limit = min(row["t"], end+.57)
    for event in row["actions"]+row["automatic"]:
        if event["id"] == q["id"]:
            continue
        if event.get("proof", {}).get("cause") == q["id"]:
            return
        a, b = window(event)
        if b >= start:
            limit = min(limit, a-.04)
    if limit-end >= .13:
        return end, limit


def _strip(frame, index):
    cards = frame.get("cards", [])
    if not 0 <= index < len(cards):
        return None
    return dict(t=frame["t"], segment=frame.get("segment"), gold=frame.get("gold"),
                view=frame["view"], status=cards[index]["status"], width=len(cards),
                rest=[v["status"] for i, v in enumerate(cards) if i != index])


def _sale(q, frames):
    if (len(frames) < 3 or not all(frames) or frames[0]["t"] != q["t_s"]
            or frames[-1]["t"] != q["after_s"] or frames[-1]["width"] not in (4, 5, 6)
            or any(not 0 < b["t"]-a["t"] <= .22 for a, b in zip(frames, frames[1:]))):
        return
    first, last = frames[0], frames[-1]
    if (first["gold"] != q["before"]["gold"] or last["gold"] != q["after"]["gold"]
            or last["status"] != "sold" or last["view"] not in ("shop", "full")
            or any(f["segment"] != last["segment"] or f["width"] != last["width"]
                   or f["rest"] != last["rest"] or len(f["rest"]) != f["width"]-1 for f in frames)
            or not set(last["rest"]) <= {"offer", "sold"}):
        return
    sold = next(i for i, f in enumerate(frames) if f["status"] == "sold")
    if (sold < 2 or any(v["view"] != "confirm" or v["status"] != "cover"
                       or v["gold"] not in (None, first["gold"]) for v in frames[:sold])
            or any(v["view"] not in ("shop", "full") or v["status"] != "sold"
                   or v["gold"] not in (None, last["gold"]) for v in frames[sold:])):
        return
    return frames[sold]["t"]


def _capture(row, get_cap, ui, ranks, end, limit):
    times = [round((end+i/30)*1000) for i in range(17) if end+i/30 < limit-.018]
    result = []
    for _, t, image in sparse(get_cap(), 0, times, end-.05, limit):
        stamp = round(t, 3)
        if not end-.018 <= stamp < limit:
            continue
        obs = read_frame(image, ui, ranks, row["round"] >= 14, ())
        if obs["mode"] != "shop":
            if result:
                break
            continue
        result.append(dict(obs, t=stamp))
    return result


def _summary(row, q, receipt, view, samples):
    span = _limits(row, q, receipt, view)
    if not span:
        return
    closed = _sale(q, samples["shop"])
    frames = samples["frames"]
    times = [f["t"] for f in frames]
    if (not closed or len(frames) < 3 or not stable(times)
            or not span[0]-.018 <= times[0] <= span[0]+.16 or times[-1] >= span[1]
            or any(not 0 < b-a <= .105 for a, b in zip(times, times[1:]))
            or any(v["mode"] != "shop" for v in frames)):
        return
    after = _view(frames, {})
    item = _item(q, receipt)
    dest = new_slot(dict(before=view["before"], after=after), item)
    if not dest:
        return
    if item:
        matches = [v["t"] for v in frames if v["shelf"] == after["shelf"]]
    else:
        expected = after["slots"][dest]
        matches = [v["t"] for v in frames if dest in v["slots"] and v["slots"][dest][0] == expected
                   and v["slots"][dest][2] >= .75]
        if any(dest in v["slots"] and v["slots"][dest][0] != expected for v in frames):
            return
    if len(matches) < 3 or not stable(matches) or len(matches)*3 < 2*len(frames):
        return
    return after, dict(slot=dest, sold=closed, times=matches, paid=q["before"]["gold"]-q["after"]["gold"])


def collect(folder, profile, row, receipts, views, shop, get_cap, ui, ranks):
    for q in row["actions"]:
        key = q["id"]
        view, receipt = views.get(key), receipts.get(key)
        span = _limits(row, q, receipt, view)
        if not span or view["after"]["times"]:
            continue
        badges = [_strip(v, q["slot"]) for v in shop if q["t_s"] <= v["t"] <= q["after_s"]]
        if not _sale(q, badges):
            continue
        tag = field_id([digest(__file__), profile, row["key"], key, span, badges])
        file = Path(folder)/(tag+".json")
        if file.is_file():
            data = json.loads(load(file))
            frames = data["frames"]
            if data["key"] != field_id([tag, frames]):
                raise ValueError("Changed inventory samples after confirmation")
        else:
            frames = _capture(row, get_cap, ui, ranks, *span)
            save(file, json.dumps(dict(key=field_id([tag, frames]), frames=frames), allow_nan=False))
        samples = dict(shop=badges, frames=frames)
        if match := _summary(row, q, receipt, view, samples):
            view["after"], samples["result"] = match
            view["delayed_purchase"] = samples


def validate(row, event, step, receipt):
    view = step.get("evidence") or {}
    data = view.get("delayed_purchase")
    if not data:
        return []
    result = _summary(row, event, receipt, view, data)
    if (not result or result != (view["after"], data["result"])
            or step.get("dest") != data["result"]["slot"] or not step.get("applied")
            or step.get("basis") not in ("hand_gain", "shelf_gain")):
        raise ValueError("Unverified inventory change after confirmation")
    return [["确认框持续", next(v["t"] for v in reversed(data["shop"]) if v["status"] == "cover")], ["同格售罄", result[1]["sold"]],
            ["弹窗关闭后新增格", result[1]["times"][-1]]]
