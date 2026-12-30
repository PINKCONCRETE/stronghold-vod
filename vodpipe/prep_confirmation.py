"""Probe short confirmation overlays missing between two stable shop samples."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_counter import strip
from .prep_obscured import visible
from .prep_payment import sample
from .prep_receipts import interpret, late_purchase, reward_after, validate
from .prep_scan import digest


def eligible(q, row, receipt):
    proof = receipt["proof"]
    if (proof["covers"] or not receipt.get("price") or receipt["kind"] != "chess"
            or not receipt["name"] or proof["linked"] or proof["different"]):
        return None
    if q["action"] == "uncertain":
        # A reward strip may hide the entire confirmation from coarse shop
        # reads. Only the same single sale and an otherwise unchanged strip
        # qualify. Recompute payment and the reward edge from native frames.
        names = [v.get("name") for v in proof["before"][-3:]]
        if (set(q["flags"]) != {"conflicting_changes", "interrupted_view"}
                or q.get("name") or names != [receipt["name"]]*3
                or set(receipt["reasons"]) - {"shop_interrupted", "no_confirmation"}
                or receipt.get("paid") != receipt["price"] or not proof["other"]
                or set(proof["other"]) - {v["id"] for v in row["actions"]
                                         if v["action"] in ("reward", "reward_window")}):
            return None
    elif (q["action"] != "buy" or receipt["name"] != q.get("name")
          or not ("interrupted_view" in q["flags"] or late_purchase(q, row))):
        return None
    return min((e["before_s"] for e in row["actions"] if e["action"] in ("reward", "reward_window")
                and e.get("kind_of_card") == "chess" and len(e.get("options", [])) == 3
                and q["before_s"] < e["before_s"] < min(q["before_s"]+2.4, q["after_s"])), default=None)


def _inspect(row, q, rc, end, get_cap, ui, studio):
    lower = q["before_s"]
    stamps = range(round(lower*1000)+15, round(end*1000), 14)
    covers = []
    for _, t, img in sparse(get_cap(), 0, stamps, lower+.001, end):
        cards = strip(img, rc["proof"]["count"], studio)
        if not cards:
            continue
        hits = [i for i, card in enumerate(cards)
                if studio.sf.is_confirmation(cv2.resize(card, (58, 74), interpolation=cv2.INTER_AREA))]
        if not hits:
            continue
        if hits != [rc["slot"]] or not visible(img, ui, gray(img)):
            return None
        covers.append(round(t, 3))
    if (len(covers) < 2 or covers[-1]-covers[0] < .05 or
            any(y-x > .135 for x, y in zip(covers, covers[1:]))):
        return None
    reward = reward_after(q, row, covers)
    if not reward or reward["t"] != end:
        return None
    payment = sample(get_cap, row, q, covers)
    proof = dict(rc["proof"], covers=covers, payment=payment, reward=reward, dense_confirm=True)
    result = interpret(q, proof)
    if result["reward_bridge"]:
        return check(q, row, result)
    return None


def check(q, row, receipt):
    proof = receipt["proof"]
    covers = proof["covers"]
    if (not proof.get("dense_confirm") or not receipt.get("reward_bridge")
            or len(covers) < 2 or covers[-1]-covers[0] < .05
            or any(y-x > .135 for x, y in zip(covers, covers[1:]))
            or eligible(q, row, dict(receipt, proof=dict(proof, covers=[]))) != proof["reward"]["t"]):
        raise ValueError("Invalid supplemental purchase confirmation")
    return validate(q, receipt, row)


def recover(cache, profile, row, receipts, get_cap, ui, studio):
    for q in row["actions"]:
        rc = receipts.get(q["id"])
        if not rc or not (end := eligible(q, row, rc)):
            continue
        key = field_id([profile, digest(Path(__file__)), row["key"], rc, end])
        file = Path(cache)/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            result = data["item"]
            if data["digest"] != field_id([key, result]):
                raise ValueError("Stale confirmation observation")
        else:
            result = _inspect(row, q, rc, end, get_cap, ui, studio)
            save(file, json.dumps(dict(digest=field_id([key, result]), item=result), allow_nan=False))
        if result:
            receipts[q["id"]] = check(q, row, result)
