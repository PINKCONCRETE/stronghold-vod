"""Optional facing for confirmed summons. Do not inherit the owner's direction."""
from __future__ import annotations

import json
from pathlib import Path

from .board_frames import sparse
from .io import field_id, load, save
from .prep_chevron import _motion, _outline, _read
from .prep_chevron_probe import read_frame
from .prep_contacts import arrow
from .prep_scan import digest


def _plates(hit, contact):
    times, dest = hit["after"], hit["dest"]
    return {f["t"]: f["slots"][dest] for f in contact["after"]
            if f["mode"] == "shop" and f["t"] in times and dest in f["slots"]
            and f["slots"][dest][0] == hit["tier"] and f["slots"][dest][2] >= .8}


def _capture(reader, row, hit, plates):
    a, z, dest = hit["start"], hit["end"], hit["dest"]
    begin = max(a, z-.75)
    boss = row["round"] >= 14
    key = field_id([reader.signature, digest(__file__), row["key"], hit["id"], dest, list(plates.items())])
    path = Path(reader.cache)/("summon-"+key+".json")
    if path.is_file():
        data = json.loads(load(path))
        if data["key"] != key or data["digest"] != field_id(data["proof"]):
            raise ValueError("Invalid summon direction evidence")
        return data["proof"]
    times = list(range(round(begin*1000), round(z*1000), 33)) + [round(t*1000) for t in plates]
    frames, markers = [], []
    for _, t, image in sparse(reader.get_cap(), 0, times, a-.02, max(plates)+.02):
        t = round(t, 3)
        if begin <= t <= z:
            frames.append(dict(t=t, **read_frame(image, dest, boss, reader.cue)))
        if t in plates:
            markers.append(dict(t=t, **arrow(image, dest, plates[t])))
    proof = dict(dest=dest, frames=frames, markers=markers)
    save(path, json.dumps(dict(key=key, proof=proof, digest=field_id(proof)), allow_nan=False, ensure_ascii=False))
    return proof


def infer(hit, boss, plates, proof):
    """The panel end can trail the release. Check both sides of this one contact."""
    dest, end = hit["dest"], hit["end"]
    frames, marks = proof["frames"], proof["markers"]
    times = [f["t"] for f in frames]
    if (not times or dest != proof["dest"] or times != sorted(set(times))
            or times[0] < max(hit["start"], end-.75) or times[-1] > end
            or [v["t"] for v in marks] != list(plates) or len(plates) < 3
            or not end < min(plates) < max(plates) < end+.62
            or max(p[1] for p in plates.values())-min(p[1] for p in plates.values()) > 3
            or len({p[3] for p in plates.values()}) != 1):
        return
    wins = [(f, val) for f in frames if (val := _read(f))]
    if len(wins) < 3 or len({v[0] for _, v in wins}) != 1:
        return
    side = wins[-1][1][0]
    last = wins[-3:]
    if (end-last[-1][0]["t"] > .29
            or not all(.012 <= b[0]["t"]-a[0]["t"] <= .065 for a, b in zip(last, last[1:]))
            or not all(_outline(f) and v[1] >= .68 and v[2] >= .32 for f, v in last)
            or sum(_motion(f, dest, boss, side) for f, _ in last) < 2
            or any(m["passed"] and m["top"] != side for m in marks)):
        return
    good = [m["t"] for m in marks if m["passed"] and m["top"] == side and m["score"] >= .6
            and m["gap"] >= .32 and min(m["arms"]) >= 8 and max(map(abs, m["offset"])) <= 4]
    if len(good) >= 3 and good[-1]-good[0] >= .10 and all(b-a < .16 for a, b in zip(good, good[1:])):
        return dict(side=side, ring=[f["t"] for f, _ in last], arrows=good)


def collect(reader, row, ledger):
    contacts = {v["start"]: v for v in ledger["token_contacts"]}
    evidence = {}
    for hit in ledger["token_decisions"]:
        if hit["basis"] != "token_transfer" or "," not in hit["dest"]:
            continue
        plates = _plates(hit, contacts[hit["start"]])
        if len(plates) >= 3:
            proof = _capture(reader, row, hit, plates)
            aim = infer(hit, row["round"] >= 14, plates, proof)
            if aim:
                evidence[hit["id"]] = dict(proof=proof, aim=aim)
    return evidence


def check(row, hit, contact, entry):
    expected = infer(hit, row["round"] >= 14, _plates(hit, contact), entry["proof"])
    if not expected or expected != entry["aim"]:
        raise ValueError("Invalid summon facing on a confirmed transfer")
    return expected
