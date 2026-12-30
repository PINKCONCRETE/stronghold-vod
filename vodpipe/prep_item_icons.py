"""Optional local templates for the *resting* item shelf.

Keep the whole recording out when querying. A template must come from an
original multi-frame title paired with an actual, identified item movement.
Neither inferred labels nor the identity of the target are training inputs.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import tempfile

import cv2
import numpy as np

from .board_context import index
from .board_end import source_for
from .board_frames import sparse
from .board_scan import bounded_jobs
from .io import field_id, load, records, save
from .prep_contacts import window
from .prep_loadout import item_rules
from .prep_scan import digest
from .scan import video

SCHEMA = 1
LAYOUTS = (292, 506, 543)
MIN_SCORE = .62
GAP = .16


def recording(row):
    return field_id(["recording", row["source"]])


def _key(v):
    return field_id({k: x for k, x in v.items() if k != "key"})


def _stamps(times):
    return (isinstance(times, (list, tuple)) and len(times) == 2
            and all(type(t) in (int, float) and 0 <= t < 1e8 for t in times)
            and .055 <= times[-1]-times[0] <= 1.2)


def examples(row, ledger, rules):
    """Never use a second pass suggestion to nominate another template."""
    if (row["key"] != _key(row) or ledger["key"] != _key(ledger) or ledger["trace_key"] != row["key"]
            or ledger["source"] != row["source"] or ledger["round"] != row["round"]
            or ledger["game"] != row["game"]):
        raise ValueError("Mismatched item icon sources")
    steps = {s["id"]: s for s in ledger["steps"]}
    for q in row["actions"]:
        s = steps.get(q["id"])
        name = q.get("name")
        if (not s or not s["applied"] or q["action"] not in ("item_drag", "equip")
                or name not in rules or name != s.get("name") or not str(s.get("origin")).startswith("t")
                or q["proof"].get("name_frames", 0) < 3 or {"item_from_icon", "item_detail_check"} & set(s["flags"])
                or not s.get("ref")):
            continue
        t = q["proof"].get("name_times", [])
        start, end = window(q)
        if len(t) < 3 or sorted(set(t)) != t or t[0] < start-.02 or t[-1] > end+.02:
            continue
        a = (s.get("evidence") or {}).get("before") or {}
        shelf, stamps = a.get("shelf"), a.get("times", [])
        if not stamps or not shelf or a.get("layout") not in LAYOUTS:
            continue
        pair = [stamps[0], stamps[-1]]
        i, tier = int(s["origin"][1:]), rules[name][0]
        if (not _stamps(pair) or not row["start"] <= pair[0] < pair[1] < start <= end < row["t"]
                or not 0 <= i < 5 or len(shelf) != 5 or shelf[i] != tier):
            continue
        yield dict(source=recording(row), game=row["game"], round=row["round"], event=q["id"],
                   name=name, tier=tier, layout=a["layout"], index=i, times=pair)


def images(cap, plan):
    if plan["layout"] not in LAYOUTS or not 0 <= plan["index"] < 5 or not _stamps(plan["times"]):
        raise ValueError("Invalid item icon locations")
    a, b = plan["times"]
    x = plan["layout"]+plan["index"]*74
    crops = [im[340:450, x-3:x+75].copy() for _, t, im in sparse(
        cap, 0, [round(a*1000), round(b*1000)], a-.03, b+.03)]
    if len(crops) != 2:
        raise ValueError("Need two distinct item frames")
    return np.stack(crops)


def vector(crop):
    # Keep a border during the high pass. Then remove the cost badge, floor
    # edge and most of the row of operator heads directly underneath.
    values = crop.astype(np.float32)
    detail = values-cv2.GaussianBlur(values, (0, 0), 4)
    cells = cv2.resize(detail[34:72, 16:58], (21, 21), interpolation=cv2.INTER_AREA).reshape(-1)
    return cells / np.sqrt(cells.dot(cells)+.01)


def _identity(rows, version, clips):
    return field_id([SCHEMA, version, rows, hashlib.sha256(np.ascontiguousarray(clips)).hexdigest()])


def _entry(row, rules):
    return (row.get("name") in rules and row.get("tier") == rules[row["name"]][0]
            and row.get("layout") in LAYOUTS and type(row.get("index")) is int and 0 <= row["index"] < 5
            and all(type(row.get(k)) is int and row[k] >= 1 for k in ("game", "round"))
            and isinstance(row.get("source"), str) and len(row["source"]) == 64
            and isinstance(row.get("event"), str) and row["event"] and _stamps(row.get("times", ())))


def _usable(match):
    refs = match["refs"]
    return (len(refs) == 2 and 1 >= match["score"] >= MIN_SCORE and GAP <= match["gap"] <= 2
            and refs[0]["score"] == match["score"] and refs[0]["score"] >= refs[1]["score"] >= .40
            and sum(v["score"] for v in refs) >= 1.20)


def check(hit, source, game):
    """Recheck the temporal pair and the two distinct source events per frame."""
    if (not hit.get("name") or not isinstance(hit.get("key"), str) or len(hit["key"]) != 64
            or not _stamps(hit["times"]) or len(hit["votes"]) != 2
            or type(hit["index"]) is not int or not 0 <= hit["index"] < 5
            or hit["source"] != source or hit["game"] != game or hit["layout"] not in LAYOUTS
            or len(hit["rule"]) != 2 or any(type(x) is not int for x in hit["rule"])
            or hit["rule"][1] not in (-1, 0) or not 1 <= hit["rule"][0] <= 6):
        return False
    for vote in hit["votes"]:
        if (vote["name"] != hit["name"] or not vote["rival"] or vote["rival"] == hit["name"]
                or not _usable(vote) or len({(v["source"], v["event"]) for v in vote["refs"]}) != 2
                or any(not isinstance(v["source"], str) or len(v["source"]) != 64 or v["source"] == source
                       or type(v["game"]) is not int or v["game"] < 1 or v["game"] == game
                       or not isinstance(v["event"], str) or not v["event"] for v in vote["refs"])):
            return False
    return True


class Bank:
    def __init__(self, rows, clips, rules, version, *, disabled=()):
        if (not rows or clips.dtype != np.uint8 or clips.shape != (len(rows), 2, 110, 78, 3)
                or any(not _entry(r, rules) for r in rows)
                or len({(r["source"], r["event"]) for r in rows}) != len(rows)):
            raise ValueError("Invalid or repeated local shelf templates")
        self.rows, self.clips, self.rules, self.version = rows, clips, rules, version
        self.key = _identity(rows, version, clips)
        self.disabled = sorted(disabled)
        if self.disabled:
            if (any(not isinstance(k, str) or len(k) != 64 for k in self.disabled)
                    or len(self.disabled) != len(set(self.disabled))
                    or set(self.disabled).intersection(map(field_id, rows))):
                raise ValueError("Invalid disabled item samples")
            self.key = field_id([self.key, self.disabled])
        self.features = np.stack([vector(crop) for pair in clips for crop in pair])
        self._groups = {}

    def save(self, path):
        file = Path(path)
        if file.suffix.lower() != ".npz":
            raise ValueError("Choose a local .npz item icon bank")
        file.parent.mkdir(parents=True, exist_ok=True)
        meta = dict(schema=SCHEMA, version=self.version, key=self.key, rows=self.rows, disabled=self.disabled)
        with tempfile.NamedTemporaryFile("wb", dir=file.parent, prefix=".", suffix=".part", delete=False) as f:
            np.savez_compressed(f, meta=json.dumps(meta, ensure_ascii=False), clips=self.clips)
        Path(f.name).replace(file)

    @classmethod
    def load(cls, path, items):
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(str(data["meta"].item()))
            if meta["schema"] != SCHEMA or meta["version"] != digest(items):
                raise ValueError("Different version of shelf templates or items")
            bank = cls(meta["rows"], data["clips"], item_rules(items), meta["version"],
                       disabled=meta.get("disabled", ()))
        if meta["key"] != bank.key:
            raise ValueError("Stale item icon bank")
        return bank

    def pool(self, source, game, tier):
        key = (source, game, tier)
        if key not in self._groups:
            out = defaultdict(list)
            for i, r in enumerate(self.rows):
                if r["source"] != source and r["game"] != game and r["tier"] == tier:
                    out[r["name"]].append(i)
            self._groups[key] = dict(out)
        return self._groups[key]

    def match(self, plan, crops):
        source, game = plan["source"], plan["game"]
        groups = self.pool(source, game, plan["tier"])
        if len(groups) < 2:
            return
        votes = []
        for frame in crops:
            scores = cv2.gemm(self.features, vector(frame).reshape(-1, 1), 1, None, 0)
            scores = scores.reshape(-1, 2).max(axis=1)
            ranked = sorted(((float(scores[idx].max()), k) for k, idx in groups.items()), reverse=True)
            (score, name), (other, rival) = ranked[:2]
            refs = []
            for idx in sorted(groups[name], key=lambda j: -scores[j])[:2]:
                r = self.rows[idx]
                refs.append(dict(source=r["source"], game=r["game"], event=r["event"],
                                 score=min(1., round(float(scores[idx]), 4))))
            vote = dict(name=name, score=refs[0]["score"], rival=rival, gap=round(score-other, 4), refs=refs)
            if not _usable(vote) or votes and votes[0]["name"] != name:
                return
            votes.append(vote)
        if len(votes) != 2:
            return
        label = votes[0]["name"]
        hit = dict(key=self.key, source=source, game=game, name=label, rule=list(self.rules[label]),
                   layout=plan["layout"], index=plan["index"], times=plan["times"], votes=votes)
        if check(hit, source, game):
            return hit

    def audit(self):
        totals, names, rejected = Counter(), defaultdict(Counter), []
        for row, clips in zip(self.rows, self.clips):
            # The query carries position and tier only, never its original name.
            query = {k: row[k] for k in ("source", "game", "layout", "index", "tier", "times")}
            hit = self.match(query, clips)
            status = ("agree" if hit["name"] == row["name"] else "different") if hit else "abstain"
            for counter in (totals, names[row["name"]]):
                counter[status] += 1
                counter["total"] += 1
                if row["name"] not in self.pool(row["source"], row["game"], row["tier"]):
                    counter["unrepresented"] += 1
            if status == "different":
                rejected.append(dict(game=row["game"], round=row["round"], event=row["event"],
                                     name=row["name"], predicted=hit["name"]))
        return dict(schema=SCHEMA, bank=self.key, recordings=len({r["source"] for r in self.rows}),
                    totals=totals, by_name=dict(names), disagreements=rejected)


def exclusions(file, version):
    """Ignore only the exact sampled events marked for this item table."""
    if not file:
        return set()
    data = json.loads(load(file))
    keys = data.get("disabled") if isinstance(data, dict) else None
    if (not isinstance(keys, list) or data.get("schema") != SCHEMA or data.get("version") != version
            or any(not isinstance(k, str) or len(k) != 64 for k in keys) or len(keys) != len(set(keys))):
        raise ValueError("Invalid item exclusions or different version")
    return set(keys)


def build(jobs, out, games, items, path, *, batch=False, exclude=None):
    """Read paired, same-version sources. Never follow media links from a generated page."""
    if not games or len(set(games)) != len(games):
        raise ValueError("Choose distinct calibration games")
    rules, version = item_rules(items), digest(items)
    disabled = exclusions(exclude, version)
    ignored = set()
    if exclude and Path(exclude).resolve() in (Path(path).resolve(), Path(path).with_suffix(".audit.json").resolve()):
        raise ValueError("Keep item exclusions separate from generated files")
    tasks, boards = index(list(bounded_jobs(jobs, jobs))), index(records(Path(out)/"boards.jsonl"))
    rows, clips = [], []
    for game in games:
        root = Path(out) if batch else Path(out)/"prep"/f"game-{game}"
        traces = index([q for q in records(root/"prep_trace.jsonl") if q["game"] == game])
        filename = f"prep_ledger-{game}.jsonl" if batch else "prep_ledger.jsonl"
        ledgers = index([q for q in records(root/filename) if q["game"] == game])
        if not traces or traces.keys() != ledgers.keys():
            raise ValueError("Missing item template preparation or ledger")
        cap = current = None
        try:
            for key in sorted(traces):
                row, board = traces[key], boards[key]
                if row["source"] != board["source"] or row["board_key"] != board["key"]:
                    raise ValueError("Different recording for item templates")
                src = source_for(board, tasks[key])
                if current != src:
                    if cap is not None:
                        cap.release()
                    cap, current = video(src), src
                for entry in examples(row, ledgers[key], rules):
                    key_id = field_id(entry)
                    if key_id in disabled:
                        ignored.add(key_id)
                        continue
                    rows.append(entry)
                    clips.append(images(cap, entry))
        finally:
            if cap is not None:
                cap.release()
    if disabled != ignored:
        raise ValueError("Stale exclusions. Check selected games and the original shelf samples")
    if not rows:
        raise ValueError("No multi-frame item titles with a stable shelf")
    bank = Bank(rows, np.stack(clips), rules, version, disabled=ignored)
    report = bank.audit()
    report["disabled"] = sorted(ignored)
    bank.save(path)
    save(Path(path).with_suffix(".audit.json"), json.dumps(report, ensure_ascii=False, indent=2))
    return report["totals"]


def query(q, gear, view, slots, data):
    """Require an unambiguous press on an occupied item cell, before comparing icons."""
    from .prep_rack import _pickup, _stable
    from .prep_shelf_drop import eligible

    if (not eligible(q, gear) or q["proof"].get("name_frames", 0) >= 2
            or len((view.get("title") or {}).get("hits", [])) >= 2):
        return
    frames = [v for v in data["before"] if v.get("shelf") is not None]
    layout = {v.get("layout") for v in frames if any(v["shelf"])}
    reading = _stable(frames)
    if not reading or len(layout) != 1:
        return
    origin, = layout
    shelf, times = reading
    pair = [times[0], times[-1]]
    start = window(q)[0]
    if (origin not in LAYOUTS or len(shelf) != 5 or not _stamps(pair)
            or not 0 < start-pair[-1] <= .4 or view["before"].get("layout") not in (None, origin)):
        return
    hits = [a[0] for tier in set(shelf) if tier and (a := _pickup(origin, data["press"], start, shelf, tier))]
    if len(hits) != 1:
        return
    i, = hits
    old = slots.get(f"t{i}") or {}
    if old.get("tier", shelf[i]) != shelf[i] or not all(
            f["shelf"][i] == shelf[i] for f in frames if f["t"] in pair):
        return
    return dict(index=i, times=pair, layout=origin, tier=shelf[i])


def probe(reader, row, q, gear, view, slots, data):
    bank = getattr(reader, "item_icons", None)
    if bank is None:
        return
    if plan := query(q, gear, view, slots, data):
        plan.update(game=row["game"], source=recording(row))
        if len(bank.pool(plan["source"], plan["game"], plan["tier"])) < 2:
            return
        hit = bank.match(plan, images(reader.get_cap(), plan))
        if hit and bind(q, gear, view, slots, data, hit):
            return hit


def bind(q, gear, view, slots, data, hit):
    plan = query(q, gear, view, slots, data)
    if (not plan or not check(hit, hit["source"], hit["game"]) or hit["rule"][0] != plan["tier"]
            or any(plan[k] != hit[k] for k in ("index", "times", "layout"))):
        return False
    old = slots.get(f"t{plan['index']}") or {}
    if (any(label not in (None, hit["name"]) for label in
            (q.get("name"), gear.get("name"), (view.get("title") or {}).get("name"), old.get("name")))
            or view.get("item_rule") and list(view["item_rule"]) != hit["rule"]):
        return False
    return True


def classify(q, gear, view, slots, data, recent):
    """A suggested icon cannot make an unsupported use into a player action."""
    from . import prep_rack, prep_shelf_drop

    hit = data["item_icon"]
    if not bind(q, gear, view, slots, data, hit):
        return "name_conflict"
    result = prep_shelf_drop.confirm(q, gear, view, slots, data) if data.get("drop") else None
    if not result:
        result = prep_rack._classify(dict(q, name=hit["name"]), dict(gear, name=hit["name"]),
                                    dict(view, item_rule=hit["rule"]),
                                    slots, {k: v for k, v in data.items() if k not in ("item_icon", "drop")},
                                    recent=recent, corroborated=True)
    if not isinstance(result, dict):
        return result
    if (result["origin"] != f"t{hit['index']}" or result["tier"] != hit["rule"][0]
            or result["name"] not in (None, hit["name"])):
        return "origin_conflict"
    return dict(result, name=hit["name"], item_icon=dict(
        times=hit["times"], scores=[v["score"] for v in hit["votes"]],
        gaps=[v["gap"] for v in hit["votes"]], key=hit["key"]))
