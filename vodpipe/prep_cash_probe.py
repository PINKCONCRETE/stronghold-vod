"""Read the short feedback interval around a suspected hand sale."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_cash_before, prep_cashout, prep_cash_pair, prep_cash_reward, prep_cash_twins, prep_pointer
from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_obscured import visible
from .prep_payment import balance
from .prep_read import positions, sale_popup
from .prep_roster import _match
from .prep_scan import digest
from .vision import canonical, crop, ROI


def _inspect(row, q, lo, hi, get_cap, ui, ranks, sell, arrow, get_model):
    start, end = max(row["start"]-.04, lo-.5), min(hi+.36, row["t"])
    data, images = [], {}
    samples = range(round(start*1000), round(end*1000), 16)
    for _, stamp, image in sparse(get_cap(), 0, samples, start, end):
        t = round(stamp, 3)
        slots = positions(image, ranks, row["round"] >= 14)
        data.append(dict(t=t, visible=visible(image, ui, gray(image)),
                         hand={k: v for k, v in slots.items() if k.startswith("h")},
                         gold=balance(crop(canonical(image), ROI["gold"])), box=sale_popup(image, sell)))
        images[t] = image
    twins = prep_cash_twins.requested(row, q)
    gains = (prep_cash_twins.deltas(data, q, lo, hi) if twins
             else prep_cash_pair.deltas(data, q, lo, hi) if prep_cash_pair.eligible(q)
             else prep_cashout.rises(data, lo, hi, q["action"] == "refresh"))
    for gain in gains:
        for f in data:
            if gain["t"]-.365 < f["t"] < gain["t"]:
                hud = cv2.cvtColor(images[f["t"]], cv2.COLOR_BGR2GRAY)
                f["pointer"] = dict(t=f["t"], **prep_pointer.pointer(hud, arrow))
        state = prep_cashout.transition(data, gain, q)
        if not state:
            continue
        times, slot = state["before"]["times"], state["slot"]
        for f in data:
            if f["t"] in times and f["t"] in (times[0], times[len(times)//3], times[len(times)*2//3], times[-1]):
                f["pose"] = _match(get_model(), images[f["t"]], f["t"], slot, f["hand"], {})
                if twins:
                    f["pose_slot"] = slot
    return data


def collect(cache, signature, row, changes, get_cap, ui, ranks, sell, arrow, get_model):
    signature = field_id([signature, digest(Path(__file__)), digest(prep_cashout.__file__), digest(prep_cash_pair.__file__),
                          digest(prep_cash_reward.__file__), digest(prep_pointer.__file__),
                          digest(prep_cash_twins.__file__), digest(prep_cash_before.__file__)])
    outputs = {}
    for q, lo, hi in prep_cashout.plans(row, changes):
        key = field_id([signature, row["key"], q["id"], lo, hi])
        file = Path(cache)/(key+".json")
        if file.exists():
            cached = json.loads(load(file))
            data = cached["data"]
            if cached.get("key") != field_id([key, data]):
                raise ValueError("Mismatched pointer sale cache")
        else:
            data = _inspect(row, q, lo, hi, get_cap, ui, ranks, sell, arrow, get_model)
            save(file, json.dumps(dict(key=field_id([key, data]), data=data), allow_nan=False))
        if prep_cashout.candidate(row, q, data, lo, hi, changes.get(q["id"])):
            outputs[q["id"]] = data
    return outputs
