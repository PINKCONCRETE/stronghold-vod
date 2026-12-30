"""Independently recheck short losses of the ready button inside one's own preparation."""
from __future__ import annotations

from itertools import groupby
import json
from pathlib import Path

import cv2
import numpy as np

from .board_frames import gray, sparse, standings
from .io import field_id, load, save
from .prep_actions import event, moves
from .prep_compass import measure
from .prep_contacts import arrow, window
from .prep_paths import evidence
from .prep_read import face_prompt, positions
from .prep_release import changes, patch
from .prep_roster import _centers, _match
from .prep_scan import digest
from .prep_spots import targets


def intervals(rows):
    """Only gaps bounded on both sides by the player's open controls."""
    spans = [(k, list(g)) for k, g in groupby(rows, key=lambda r: r["mode"])]
    for i, (mode, part) in enumerate(spans):
        if (mode != "other" or not 2 <= len(part) <= 300 or i == 0 or i+1 == len(spans)
                or spans[i-1][0] != "open" or spans[i+1][0] != "open"):
            continue
        left, right = spans[i-1][1], spans[i+1][1]
        selected = [v["t"] for v in left[-7:]+part+right[:7]]
        if all(.02 < b-a < .18 for a, b in zip(selected, selected[1:])):
            yield [left[-1]["t"], right[0]["t"]], selected


def clear(row, a, z):
    """There is no previously seen event to duplicate or to jump over."""
    return all(v["t_s"] < a or window(v)[0] > z for v in row["actions"]+row["automatic"])


def visible(image, ui, hud):
    b = ui.bank
    return (b.hit(hud, "rest") and not ui.spectator(image) and not standings(image)
            and not b.hit(hud, "waiting") and not b.hit(hud, "unready"))


def _local_marker(m):
    return (m["coverage"] >= .65 and m["back"] < .50 and m["rest"] >= .98
            and m["sale"] >= .98 and m["range"] >= .98)


def _covered(image, ui, hud):
    """The local drop zone itself can trip the spectator colour test."""
    from .board_frames import _score
    bank = ui.bank
    if (not ui.spectator(image) or standings(image) or bank.hit(hud, "waiting")
            or bank.hit(hud, "unready") or not bank.hit(hud, "sale")):
        return
    b, g, r = cv2.split(image[621:650, 515:765].astype(np.int16))
    mask = (b > 110) & (g > 100) & (b-r > 65) & (g-r > 50) & (abs(b-g) < 35)
    detail = {k: round(float(bank.score(hud, k)), 4) for k in ("rest", "sale", "range")}
    detail.update(coverage=round(float(mask.mean()), 4),
                  back=round(_score(image[162:454, 70:151], ui.refs["back"]), 4))
    return detail if _local_marker(detail) else None


def _probes(get_cap, pair, times, ui):
    images = {}
    active = []
    for ms, t, image in sparse(get_cap(), 0, [round(t*1000) for t in times], times[0]-.01, times[-1]+.01):
        stamp = round(t, 3)
        if abs(ms/1000-t) > .002:
            raise ValueError("Wrong recording for missing HUD")
        hud = gray(image)
        if not visible(image, ui, hud) and not (
                active and stamp-active[-1] <= .16 and pair[0] < stamp < pair[1] and _covered(image, ui, hud)):
            images.clear()
            active.clear()
            continue
        if len(images) > 8 and not active:
            del images[next(iter(images))]
        images[stamp] = image
        if pair[0] < stamp < pair[1] and ui.bank.hit(hud, "sale"):
            active.append(stamp)
        if active and stamp-active[-1] >= .62:
            if len(active) >= 2:
                yield images, active
            images, active = {t: im for t, im in images.items() if t > active[-1]}, []
    if len(active) >= 2:
        yield images, active


def _panels(images, active, ui, ranks, studio, boss):
    bank = ui.bank
    rows = []
    crops = []
    for t, image in images.items():
        r = dict(t=t, mode="open")
        rows.append(r)
        hud = gray(image)
        if bank.hit(hud, "sale"):
            _, green, red = image[653:674, 1095:1195].mean((0, 1))
            if red > 2.2*green or t not in active:
                r["mode"] = "other"
                continue
            r.update(drag="chess", direction=face_prompt(hud, bank))
            if studio.ocr:
                crops.append((r, image[215:241, 75:302]))
        elif (bank.hit(hud, "collapse") and bank.hit(hud, "level")
              and not bank.hit(hud, "range") and not bank.hit(hud, "health") and not ui.blocked(hud)):
            r["slots"] = {s: p for s, p in positions(image, ranks, boss).items() if p[2] >= .72}
    if crops:
        for (r, _), (text, score) in zip(crops, studio.read([p for _, p in crops]), strict=True):
            name = studio.sf.canonical_name(text)
            if score >= .89 and name in studio.names and not studio.names[name]:
                r["name"] = name
    return rows


def _recover(row, pair, images, active, ui, ranks, studio, get_model):
    boss = row["round"] >= 14
    panels = _panels(images, active, ui, ranks, studio, boss)
    for drag in moves(panels, boss):
        proof, dest = drag["proof"], drag.get("dest")
        if (not dest or "," not in dest or proof["aim_frames"] < 2 or "aim_conflict" in drag["flags"]
                or not pair[0] < proof["drag_start"] < drag["t_s"] < pair[1]
                or not clear(row, drag["before_s"], drag["after_s"])):
            continue
        stamps = {side: [t for t in ts if abs(t-(proof["drag_start"] if side == "before" else
                  drag["t_s"])) <= .62] for side, ts in proof["slot_times"].items()}
        if min(map(len, stamps.values())) < 2:
            continue
        frames = []
        marker = dict(diamond=[], changes={})
        proof = dict(proof, slot_times=stamps, missing_ready=pair, sale_times=[
            t for t in active if proof["drag_start"] <= t <= drag["t_s"]])
        hidden = [dict(t=t, **_covered(images[t], ui, gray(images[t]))) for t in proof["sale_times"]
                  if ui.spectator(images[t])]
        if hidden:
            # Accept a continuation between two ordinary drag frames,
            # never an entire drag visible only through the colour fallback.
            if not proof["drag_start"] < hidden[0]["t"] <= hidden[-1]["t"] < drag["t_s"]:
                continue
            proof["covered_drag"] = hidden
        q = event("drag", stamps["before"][0], drag["t_s"], stamps["after"][-1],
                  flags=["hud_recheck"], name=drag["name"], dest=dest, origin=None, verb="aim", proof=proof)
        crops = {}
        for p in panels:
            t = p["t"]
            for side in ("before", "after"):
                if t not in stamps[side]:
                    continue
                slots = p["slots"]
                arrows = {dest: arrow(images[t], dest, slots[dest])} if dest in slots else {}
                frames.append(dict(t=t, mode="shop", uses=[[q["id"], side]], slots=slots,
                                   arrows=arrows, shelf=None, layout=None))
                for k, plaque in slots.items():
                    crops[t, k] = patch(images[t], k, plaque)
            if t in proof["sale_times"] and t >= q["t_s"]-.3:
                white = cv2.inRange(images[t], (175, 216, 222), (255, 255, 255)) // 255
                marker["diamond"].append(dict(t=t, slot=dest, corners=measure(white, dest, boss)))
        cut = len(stamps["before"])
        marker.update(id=q["id"], changes=changes(frames[:cut], frames[cut:], crops))
        small = dict(row, actions=[q])
        votes = []
        by_time = {f["t"]: f["slots"] for f in frames}
        for t, cells in targets(small, frames).items():
            slots = by_time[t]
            wall = _centers(slots)
            for k in sorted(cells):
                vote = _match(get_model(), images[t], t, k, slots, wall)
                votes.append(dict(vote, slot=k, tier=slots[k][0], high=slots[k][3]))
        view = evidence(small, frames, votes, [marker])[q["id"]]
        if dest not in view["after"]["slots"]:
            continue
        # An aim alone is not enough. An independent title or pose must be visible.
        named = view["after"]["names"].get(dest)
        if (proof["name_frames"] < 2 and not (named and len(named["times"]) >= 2)
                or named and q["name"] and named["name"] != q["name"]):
            continue
        yield q, view


def profile(contact, poses):
    return field_id([contact, poses, [digest(Path(__file__).with_name(k+".py")) for k in
                     ("prep_obscured", "prep_compass", "prep_actions", "prep_paths", "prep_release")]])


def cached(root, signature, row, raw, get_cap, ui, ranks, studio, get_model):
    plan = list(intervals(raw["rows"]))
    if not plan:
        return []
    key = field_id([signature, row["key"], plan])
    file = Path(root)/(key+".json")
    if file.exists():
        data = json.loads(load(file))
        result = data["patches"]
        if data["key"] != field_id([key, result]):
            raise ValueError("Mismatched obscured actions")
        return result
    result = []
    for pair, times in plan:
        for images, active in _probes(get_cap, pair, times, ui):
            result.extend(_recover(row, pair, images, active, ui, ranks, studio, get_model))
    save(file, json.dumps(dict(key=field_id([key, result]), patches=result), allow_nan=False))
    return result


def validate(q, row):
    proof = q["proof"]
    pair, stamps = proof["missing_ready"], proof["sale_times"]
    if "covered_drag" in proof:
        detail = proof["covered_drag"]
        times = [x["t"] for x in detail]
        if (not times or times != sorted(set(times)) or not set(times) <= set(stamps[1:-1])
                or any(not _local_marker(v) for v in detail)):
            raise ValueError("Invalid local drag behind a missing ready button")
    if (q["action"] != "drag" or q.get("intent") or q.get("origin") or q["flags"] != ["hud_recheck"]
            or field_id({k: v for k, v in q.items() if k != "id"})[:20] != q["id"]
            or len(stamps) < 2 or stamps != sorted(set(stamps)) or stamps[0] != proof["drag_start"]
            or stamps[-1] != q["t_s"] or not row["start"]-.05 <= pair[0] < stamps[0] < stamps[-1] < pair[1] <= row["t"]
            or not q["before_s"] < stamps[0] or not stamps[-1] < q["after_s"]
            or any(b-a > .21 for a, b in zip(stamps, stamps[1:]))
            or proof["aim_frames"] != len(set(proof["aim_times"])) or proof["aim_frames"] < 2
            or not set(proof["aim_times"]+proof["name_times"]).issubset(stamps)
            or not clear(row, q["before_s"], q["after_s"])):
        raise ValueError("Invalid covered-HUD drag")
