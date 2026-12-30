"""A copier can consume a hand copy during a promotion on the board."""
from __future__ import annotations

import json
import re
from pathlib import Path

import cv2

from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_fringe import search
from .prep_obscured import visible
from .prep_paths import stable
from .prep_pockets import inventory
from .prep_read import positions
from .prep_roster import _centers, _match
from .prep_scan import digest
from .prep_shelf import decode


def _board_drop(row, q, hover):
    """Hypothesis only. Keep the hovered board target distinct from the vanishing hand copy."""
    gone = q["proof"].get("left", [])
    if (len(gone) != 1 or not re.fullmatch(r"h[0-9]", gone[0]) or q["proof"].get("right")
            or hover.get("full") or not re.fullmatch(r"[0-9],(?:9|1[0-2])", hover["slot"])):
        return
    start = window(q)[0]
    seen = [s for s in row["sightings"] if s["slot"] == gone[0] and start-4. <= s["t"] < start]
    times = sorted({s["t"] for s in seen})
    if (not seen or len({s["name"] for s in seen}) != 1 or len({s["tier"] for s in seen}) != 1
            or not stable([t for t in times if times[-1]-t <= .62])):
        return
    name = seen[-1]["name"]
    if not name or hover.get("prior_name") not in (None, name):
        return
    return dict(slot=gone[0], board_target=hover["slot"], name=name, prior_tier=seen[-1]["tier"],
                prior_seen=sorted({s["t"] for s in seen}))


def panel_target(row, q, gear):
    """An identified full hand slot can open a confirmation dialog before an offer."""
    d, h = gear.get("dialog") or {}, gear.get("hover") or {}
    if (q.get("name") != "拟态物质" or q["action"] not in ("item_drag", "equip")
            or q["proof"].get("name_frames", 0) < 2 or gear.get("name") != q["name"]
            or not d.get("target") or d["target"] != h.get("prior_name") or not h.get("full")
            or not re.fullmatch(r"h[0-9]", h.get("slot") or "")
            or q.get("target_name") not in (None, d["target"])
            or not 0 <= q["t_s"]-h["t"] <= .12 or h["t"]-h["start"] < .05
            or not q["t_s"] < d["start"] < d["t"] <= q["t_s"]+2.5
            or len(d.get("options", [])) != 2 or not all(d["options"])
            or any(m["proof"].get("cause") == q["id"] for m in row["automatic"])):
        return
    end = min([row["t"]]+[window(v)[0] for v in row["actions"]+row["automatic"]
                          if v["t_s"] > q["t_s"]])
    offers = [e for e in row["actions"] if e["action"] == "reward"
              and d["t"] < e["before_s"] < min(d["t"]+1.2, end) and e.get("kind_of_card") == "chess"
              and len(e.get("options", [])) == 3 and all(e["options"]) and not e.get("parent")
              and e.get("reason") in ("insufficient_copies", "unbound_chess_offer")]
    if len(offers) != 1 or end <= d["t"]+1.4:
        return
    grant, = offers
    if any(v["proof"].get("grant") == grant["id"] for v in row["automatic"]):
        return
    return dict(slot=h["slot"], name=d["target"], grant=grant["id"], start=grant["before_s"],
                end=end, earned=None, panel_s=d["t"])


def target(row, q, gear):
    """A hover is a hypothesis only. It must end at release, before the offer."""
    h = gear.get("hover") or {}
    if (q["action"] not in ("item_drag", "equip") or q.get("name") != "拟态物质"
            or q["proof"].get("name_frames", 0) < 2 or gear.get("name") != q["name"]
            or not h.get("slot") or gear.get("dialog")
            or h.get("full") and not (q["action"] == "equip" and q["proof"].get("result"))
            or not 0 <= q["t_s"]-h["t"] <= .12 or h["t"]-h["start"] < .05):
        return
    offers = [e for e in row["actions"] if e["action"] in ("reward", "reward_window")
              and e.get("kind_of_card") == "chess" and len(e.get("options", [])) == 3
              and 0 < e["before_s"]-q["t_s"] < 1.9]
    if not offers:
        return
    grant = min(offers, key=lambda v: v["before_s"])
    if any(e["id"] not in (q["id"], grant["id"]) and q["t_s"] < window(e)[0] <= grant["before_s"]
           for e in row["actions"]):
        return
    if h["slot"].startswith("h"):
        identity = dict(slot=h["slot"], name=h.get("prior_name"))
    else:
        identity = _board_drop(row, q, h)
        if not identity:
            return
    name = identity["name"]
    acquired = None
    if not name:
        start = window(q)[0]
        buys = [v for v in row["actions"] if v["action"] == "buy" and v.get("name")
                and v.get("kind_of_card") == "chess" and 0 < start-v["t_s"] <= .5]
        if len(buys) != 1:
            return
        identity["name"], acquired = buys[0]["name"], buys[0]["id"]
        name = identity["name"]
    if q.get("target_name") not in (None, name):
        return
    return dict(**identity, hover=h["t"], grant=grant["id"], earned=acquired,
                start=grant["before_s"], end=min([grant["t_s"]]+[window(v)[0] for v in row["actions"]
                                if v["id"] not in (q["id"], grant["id"]) and window(v)[0] > q["t_s"]]))


def _hand(frames):
    common = lambda k: all(f["slots"].get(k, [None])[0] == frames[0]["slots"][k][0] for f in frames)
    return {k: v[0] for k, v in frames[0]["slots"].items() if k.startswith("h") and common(k)}


def _seen(model, image, t, slot, slots):
    return _match(model, image, t, slot, slots, _centers(slots))


def observe(row, q, info, get_cap, ui, ranks, get_model):
    start, t = window(q)
    boss = row["round"] >= 14
    src = info["slot"]
    buy = next((v for v in row["actions"] if v["id"] == info["earned"]), None)
    previous = max([row["start"]]+[v["t_s"] for v in row["actions"] if v["t_s"] < start
                                   and v["id"] != info["earned"]])
    probes = [start-d for d in (.36, .265, .20, .165, .13, .1)]
    if buy:
        probes += [buy["t_s"]+d for d in (-.29, -.21, -.16, -.105, .034, .067, .10, .132)]
        probes += [buy["before_s"]+d for d in (-.22, -.13, -.05, 0.)]
    if "panel_s" in info:
        probes += [info["panel_s"]+d/1000 for d in range(1200, 1501, 33)]
    else:
        probes += [t+d/1000 for d in range(200, 1401, 80)]
    frames, receipt, prior, later = {}, [], [], []
    for _, ts, im in sparse(get_cap(), 0, sorted({round(x*1000) for x in probes}), previous+.02, info["end"]-.04):
        stamp = round(ts, 3)
        hud = gray(im)
        if not visible(im, ui, hud) or not ui.bank.hit(hud, "ready") or ui.bank.hit(hud, "sale"):
            continue
        slots = positions(im, ranks, boss)
        tray = decode(inventory(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), ranks, boss), boss)
        if not slots or not tray:
            continue
        v = dict(t=stamp, slots=slots, layout=tray[0], shelf=list(tray[1]))
        frames[stamp] = im
        if buy and stamp <= buy["before_s"]+.01:
            receipt.append(v)
        elif stamp < start and (not buy or stamp > buy["t_s"]) and src in slots:
            prior.append(v)
        elif stamp > t:
            later.append(v)
    if len(prior) < 2 or len(later) < 2:
        return
    tier = prior[-1]["slots"][src][0]
    # When a very quick purchase is followed by a drag there may be just
    # two post-buy frames. Require the very same previously empty hand slot.
    fresh = None
    if buy:
        if len(receipt) < 2 or any(src in v["slots"] for v in receipt) or not stable([v["t"] for v in prior]):
            return
        left, right = _hand(receipt), _hand(prior)
        # An adjacent plaque can blink during the purchase. Exclude that
        # slot only when it returns unchanged, with every other slot stable.
        blink = left.keys()-right.keys()
        if (len(blink) > 1 or any(v["slots"].get(k, [None])[0] != left[k] for v in later[:2] for k in blink)):
            return
        left = {k: v for k, v in left.items() if k not in blink}
        if len(left) < 3 or right != {**left, src: tier}:
            return
        fresh = dict(before=dict(slots=left, times=[v["t"] for v in receipt]),
                     after=dict(slots=right, times=[v["t"] for v in prior]), obscured=sorted(blink))
    # Discard a partially opened detail pane at the end of the pre-window.
    while (len(prior) > 2 and len(prior[-1]["slots"])+2 <= len(prior[0]["slots"])
           and prior[-1]["shelf"] != prior[0]["shelf"]):
        prior.pop()
    if len(prior) > 3:
        prior = [prior[0], prior[len(prior)//2], prior[-1]]
    stamps = [f["t"] for f in prior]
    if (not stable(stamps) or any(v["slots"][src][0] != tier or v["shelf"] != prior[0]["shelf"]
                                  or v["layout"] != prior[0]["layout"] for v in prior)):
        return
    # Collect independent full-library poses including the edges of a boss map.
    contenders = {k for v in prior for k, p in v["slots"].items() if "," in k and p[0] == tier}
    if boss:
        for v in prior+later:
            for x in (0, 1, 2, 7, 8, 9):
                for y in (9, 10, 11, 12):
                    k = f"{x},{y}"
                    if k in v["slots"]:
                        continue
                    plaque = search(frames[v["t"]], ranks, k, v, True)
                    if plaque and plaque[0] == tier:
                        v["slots"][k] = plaque
                        contenders.add(k)
    def poses(k):
        return [_seen(get_model(), frames[f["t"]], f["t"], k, f["slots"]) for f in prior
                if k in f["slots"] and f["slots"][k][0] == tier]
    def screen(v):
        return dict(t=v["t"], layout=v["layout"], shelf=v["shelf"],
                    plaques={k: p[1:] for k, p in v["slots"].items() if p[2] >= .72},
                    slots={k: p[0] for k, p in v["slots"].items() if p[2] >= .72})
    result = dict(**info, tier=tier, before=[screen(f) for f in prior], after=[screen(f) for f in later],
                  poses={k: poses(k) for k in sorted(contenders | {src})}, fresh=fresh)
    if "keep" in info:
        k = info["keep"]
        result["return_pose"] = [
            _seen(get_model(), frames[f["t"]], f["t"], k, f["slots"]) for f in later
            if t+.66 <= f["t"] < t+1.45 and k in f["slots"] and f["slots"][k][0] == tier]
    if "panel_s" in info:
        result["survivors"] = {
            k: [_seen(get_model(), frames[f["t"]], f["t"], k, f["slots"]) for f in later
                if k in f["slots"] and f["slots"][k][0] == tier]
            for k in sorted(contenders) if any(p["passed"] and p["top"] == info["name"]
                                                for p in result["poses"][k])}
    return result


def collect(cache, signature, row, gear, get_cap, ui, ranks, get_model, *, plans=None):
    result = {}
    items = {v["id"]: v for v in gear.get("items", [])}
    for q in row["actions"]:
        item = items.get(q["id"], {})
        info = (plans or {}).get(q["id"]) or target(row, q, item) or panel_target(row, q, item)
        if not info:
            continue
        key = field_id([signature, row["key"], q["id"], info, digest(Path(__file__))])
        file = Path(cache)/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            check = data["result"]
            if data["key"] != field_id([key, check]):
                raise ValueError("Unrelated copier evidence")
        else:
            check = observe(row, q, info, get_cap, ui, ranks, get_model)
            save(file, json.dumps(dict(key=field_id([key, check]), result=check), allow_nan=False))
        if check:
            result[q["id"]] = check
    return result
