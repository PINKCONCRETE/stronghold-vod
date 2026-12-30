"""Bounded, independent samples for interrupted or visually ambiguous shop transitions."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_counter, prep_contacts, prep_paths, prep_payment
from .board_frames import gray, sparse
from .digits import read_counter
from .io import field_id, load, save
from .prep_obscured import visible
from .prep_scan import digest
from .vision import Scanner, ROI, canonical, crop, viewport


def _read(image, t, count, scanner, ui):
    hd = canonical(image)
    hud = cv2.cvtColor(hd, cv2.COLOR_BGR2GRAY)
    cards = prep_counter.strip(image, count, scanner.r)
    if not cards or not visible(image, ui, gray(image)):
        return None, None
    small = [cv2.resize(card, (58, 74), interpolation=cv2.INTER_AREA) for card in cards]
    state = "".join("c" if scanner.r.sf.is_confirmation(c) else
                    "s" if c[20:64, 5:52].mean() < 56 else "o" for c in small)
    price = crop(hd, ROI["gold"])
    # Avoid the temporal value cache on these short-lived screens.
    scanner.badge = None
    code = scanner.credits(hd, hud, t)
    ink = prep_payment.balance(price)
    single = read_counter(price)
    amount = ink if ink is not None else single
    if ink is not None and single is not None and ink != single:
        amount = None
    return dict(t=t, gold=amount, free=code, frozen=scanner.controls.frozen(hud), cards=state,
                layout=viewport(image)), cards


def _compare(before, after, slot):
    left, right = [[cards[slot] for cards in group] for group in (before, after)]
    return prep_counter.compare(slot, left, right)


def _probe(q, row, amount, get_cap, reader, ui, ranks):
    scanner = Scanner(reader.studio, ROI, ui.bank)
    a, b = q["before_s"], q["after_s"]
    lo = max(a-.54, row["start"]-.04)
    hi = min(b+.49, row["t"])
    # Long gaps usually hide a panel. Never interpolate a transaction in them.
    times = {round(1000*a), round(1000*b)}
    times.update(k for k in range(round(lo*1000)+6, round(hi*1000), 22)
                 if b-a < 3.75 or k < 1000*(a+.42) or k > 1000*(b-.42))
    crops, images, probes = {}, {}, []
    for _, ts, image in sparse(get_cap(), 0, sorted(times), lo, hi):
        t = round(ts, 3)
        stamp, cards = _read(image, t, amount, scanner, ui)
        if not stamp:
            continue
        probes.append(stamp)
        crops[t] = cards
        images[t] = image
    pre = [v for v in probes if a-.24 <= v["t"] <= a+.003 and "c" not in v["cards"]]
    post = [v for v in probes if b-.003 <= v["t"] < b+.24 and "c" not in v["cards"]]
    if not pre or not post:
        return
    pre = [v for v in pre if v["cards"] == pre[-1]["cards"]][-5:]
    post = [v for v in post if v["cards"] == post[0]["cards"]][:5]
    reads = dict(id=q["id"], count=amount, shop_key=row["shop_key"], frames=probes,
                 before=[v["t"] for v in pre], after=[v["t"] for v in post])
    left, right = [[crops[v["t"]] for v in side] for side in (pre, post)]
    reads["comparisons"] = [_compare(left, right, i) for i in range(amount)]
    confirmed = [(v["t"], i) for v in probes if a-.025 < v["t"] < b+.025
                 for i, s in enumerate(v["cards"]) if s == "c"]
    if len({k for _, k in confirmed}) != 1:
        return reads
    first, slot = confirmed[0]
    end = confirmed[-1][0]
    valid = [v["t"] for v in probes if first-.57 <= v["t"] <= first-.14
             and v["cards"][slot] == "o" and "c" not in v["cards"]]
    if len(valid) < 2:
        return reads
    valid = valid[::max(1, len(valid)//5)][:6]
    values = prep_counter._read([dict(cards=[{}]*amount) for _ in valid],
                                [crops[t][slot] for t in valid], slot, reader.studio, reader.bank)

    def view(group):
        frames = []
        for t in group:
            v = prep_contacts.read_frame(images[t], ui, ranks, row["round"] >= 14, ())
            if v["mode"] == "shop":
                frames.append(dict(v, t=t))
        return prep_paths._view(frames, {})

    prior = [v["t"] for v in probes if first-.44 < v["t"] < first-.085 and v["cards"][slot] == "o"]
    limit = min([end+.61, row["t"]]+[prep_contacts.window(v)[0]-.035 for v in row["actions"]+row["automatic"]
                 if v["t_s"] > end and v["id"] != q["id"]])
    later = [v["t"] for v in probes if end+.125 < v["t"] < limit]
    reads["purchase"] = dict(slot=slot, labels=[dict(t=t, **v) for t, v in zip(valid, values, strict=True)],
                             view=dict(before=view(prior[::3]), after=view(later[::3])))
    return reads


def collect(root, tag, row, samples, get_cap, reader, ui, ranks):
    result = {}
    for q in row["actions"]:
        if q["action"] != "refresh" or q.get("payment") != "unknown":
            continue
        a, b = q["before_s"], q["after_s"]
        widths = {s["width"] for s in samples if s["mode"] == "open" and s.get("width")
                  and (a-.32 <= s["t"] <= a+.025 or b-.025 <= s["t"] < b+.32)}
        if len(widths) != 1 or not widths <= {4, 5, 6}:
            continue
        count, = widths
        key = field_id([tag, reader.tag, digest(Path(__file__)), row["key"], q, count])
        file = Path(root)/(key+".json")
        if file.exists():
            payload = json.loads(load(file))
            reads = payload["reads"]
            if payload["key"] != field_id([key, reads]):
                raise ValueError("Unrelated shop transition evidence")
        else:
            reads = _probe(q, row, count, get_cap, reader, ui, ranks)
            save(file, json.dumps(dict(key=field_id([key, reads]), reads=reads), allow_nan=False))
        if reads:
            result[q["id"]] = reads
    return result
