"""Read-only ingestion of the original local studio, and durable local result files."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def load(path):
    return Path(path).read_text(encoding="utf-8-sig")


def records(path):
    return [json.loads(line) for line in load(path).splitlines() if line.strip()]


def field_id(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def save(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", newline="\n", dir=path.parent,
                                    prefix=".", suffix=".part", delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def jsonl(path, rows):
    save(path, "".join(json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
                       for x in rows))


def valid_id(s):
    if not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,110}", s):
        raise ValueError("Invalid local identifier")
    return s


def catalog(root, *, all_bands=False):
    """Use segment boundaries and band proposals only. No actions or corrections."""
    root = Path(root).resolve()
    bands = json.loads(load(root/"data/desk/band_candidates_v40.json"))
    batch = valid_id(bands["batch"])
    proposals = {x["game"]: (x.get("evidence") or {}).get("band")
                 for x in bands["games"] if not x.get("partial")}
    games = json.loads(load(root/"data/context"/batch/"games.json"))
    games.sort(key=lambda x: bool(x["partial"]))
    for i, g in enumerate(games, 1):
        band = proposals.get(g["game"])
        if g.get("partial") or (not all_bands and band != "band_bonus"):
            continue
        src = valid_id(g["source"])
        path = root/"media/high"/f"{src}_p1.mp4"
        if not path.is_file():
            raise FileNotFoundError(path)
        for r in g["rounds"]:
            # Extend short coarse shop windows into preparation, never past the combat sample.
            battle = (r.get("capture") or {}).get("t")
            stop = min(battle or r["end"], r["end"]+12)
            yield dict(game=i, original=valid_id(g["game"]), source=src,
                       video=str(path), round=r["round"], start=max(0, r["start"]-.65),
                       end=max(stop, r["end"]), band=band,
                       prep_end=r["end"], battle=battle)


def reference(root, original):
    """Load the selected revision only. Timestamp equality is not action simultaneity."""
    path = Path(root).resolve()/"data/desk/game_studio_v1.sqlite"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        run = db.execute("SELECT * FROM games WHERE original=? ORDER BY stamp DESC LIMIT 1",
                         (original,)).fetchone()
        if run is None:
            raise ValueError("No matching local review")
        head = run["head"]
        seen, stack = set(), []
        while head:
            if head in seen:
                raise ValueError("History cycle")
            seen.add(head)
            c = db.execute("SELECT * FROM changes WHERE id=? AND session=?", (head, run["id"])).fetchone()
            if c is None:
                raise ValueError("Incomplete review history")
            diff = json.loads(c["delta"])
            if "set" in diff:
                seq = diff["set"] + stack[::-1]
                break
            stack.append(diff["add"])
            head = c["parent"]
        else:
            seq = stack[::-1]
        return run["rev"], seq
