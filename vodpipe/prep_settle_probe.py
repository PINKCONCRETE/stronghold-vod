"""Small delayed samples after an otherwise ambiguous drag, bounded by the next action."""
from __future__ import annotations

import json
from pathlib import Path

import cv2

from . import prep_guard, prep_replace_probe, prep_settled, prep_shield_route
from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import read_frame, window
from .prep_roster import _centers, _match
from .prep_scan import digest


class Reader:
    def __init__(self, cache, signature, get_cap, get_model, ranks, ui):
        self.cache = Path(cache)
        self.signature = field_id([signature, digest(__file__), digest(prep_guard.__file__),
                                   digest(prep_replace_probe.__file__)])
        self.get_cap, self.get_model, self.ranks, self.ui = get_cap, get_model, ranks, ui
        self.ref = cv2.cvtColor(ui.refs["shield"], cv2.COLOR_BGR2GRAY)

    def capture(self, row, q, plan, low, high):
        start, stop = window(q)
        src, dest, back = plan["src"], plan["dest"], plan.get("shield")
        swap = plan["kind"] == "swap"
        route = plan["kind"] in prep_shield_route.BASES
        times = [start-x for x in (.40, .30, .233, .20, .167, .133, .10)]
        times += [stop+x for x in (.40, .433, .467, .50, .533, .567, .60, .633, .70, .80, .90,
                                    1., 1.1, 1.2, 1.3, 1.4)]
        if route:
            times += [start-.367, start-.267, stop+.666, stop+.733, stop+.767]
            if plan["kind"] == "shield_grant":
                times = [t for t in times if t < stop+.61]
        when = sorted(round(t*1000) for t in times if low+.035 < t < high-.02)
        observations = dict(before=[], after=[])
        for _, ts, image in sparse(self.get_cap(), 0, when, low, high):
            frame = read_frame(image, self.ui, self.ranks, row["round"] >= 14, ())
            if frame["mode"] != "shop":
                if ts > stop and observations["after"]:
                    break
                continue
            before = ts < start
            t, places = round(ts, 3), frame["slots"]
            if start <= t <= stop:
                continue
            keys = (src,) if before else (dest, src) if swap else (dest,)
            wall = _centers(places)
            poses = {k: _match(self.get_model(), image, t, k, places, wall) for k in keys if k in places}
            shot = dict(t=t, ranks={k: v[0] for k, v in places.items()}, poses=poses)
            if route:
                shield = plan["source"] if before else plan["result"]
                if shield in places and places[shield][0] == 4:
                    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                    badge = prep_shield_route.badge(gray, shield, places[shield], self.ref)
                    if badge:
                        shot["emblem"] = dict(slot=shield, t=t, **badge)
            if back and not before and back in places and places[back][0] == 4:
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                shot["shield"] = dict(slot=back, t=t, **prep_guard.score(gray, back, places[back], self.ref))
            if plan["kind"] == "overflow":
                shot["overflow"] = prep_replace_probe.capacity(image, self.ui.bank) == "overflow"
                if shot["overflow"] and not before:
                    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                    shot["shields"] = [dict(t=t, slot=k, **prep_guard.score(gray, k, v, self.ref))
                                       for k, v in places.items() if k.startswith("h") and v[0] == 4]
            observations["before" if before else "after"].append(shot)
        return observations

    def inspect(self, row, q, view, slots, path, low, high):
        plan = prep_settled.plan(q, view, slots, path)
        if not plan:
            return path
        observations = self.read(row, q, plan, low, high)
        return prep_settled.confirm(q, view, slots, path, observations)

    def read(self, row, q, plan, low, high):
        key = field_id([self.signature, row["key"], q["id"], low, high, plan])
        if plan["kind"] in prep_shield_route.BASES:
            key = field_id([key, digest(prep_shield_route.__file__)])
        file = self.cache/(key+".json")
        if file.exists():
            payload = json.loads(load(file))
            observations = payload["data"]
            if payload["key"] != key or field_id(observations) != payload["digest"]:
                raise ValueError("Stale landing observations")
        else:
            observations = self.capture(row, q, plan, low, high)
            save(file, json.dumps(dict(key=key, digest=field_id(observations), data=observations),
                                  separators=(",", ":"), allow_nan=False))
        return observations
