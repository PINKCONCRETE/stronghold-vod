"""Compare an already finished scan with sparse, explicitly sourced references."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re

from .io import field_id, jsonl, records, save


def _id(row):
    if not all(type(row[k]) is int and row[k] > 0 for k in ("game", "round")):
        raise ValueError("Invalid reference game or round")
    return row["game"], row["round"]


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def compare(boards, refs, tolerance=3.):
    """Keep manual, visual and weak evidence separate. Sparse extras are unscored."""
    if not _time(tolerance):
        raise ValueError("Expected a nonnegative time tolerance")
    index = {}
    for r in boards:
        k = _id(r)
        cells = {c["cell"]: c for c in r["cells"]}
        if k in index or len(cells) != len(r["cells"]):
            raise ValueError("Duplicate snapshot or cell")
        index[k] = r, cells
    seen, pairs = set(), []
    groups = defaultdict(Counter)
    for ref in refs:
        basis, cell = ref["basis"], ref["cell"]
        name, facing = ref.get("name"), ref.get("facing")
        kind = ref.get("kind", "operator")
        if (basis not in ("manual", "visual", "weak") or kind not in ("operator", "shield", "empty")
                or not isinstance(cell, str) or not re.fullmatch(r"[0-9],(9|10|11|12)", cell)
                or not _time(ref["t"]) or not isinstance(ref.get("source"), str) or not ref["source"].strip()
                or (name is not None and (not isinstance(name, str) or not name.strip()))
                or facing not in (None, "左", "右", "上", "下")
                or (kind != "operator" and (facing or name))):
            raise ValueError("Invalid board reference")
        k = _id(ref)
        unique = (basis, k, cell)
        if unique in seen:
            raise ValueError("Duplicate cell within one reference group")
        seen.add(unique)
        row, cells = index.get(k, ({}, {}))
        if row and row["source"] != ref["source"]:
            raise ValueError("Reference and board come from different recordings")
        c = cells.get(cell, {})
        stats = groups[basis]
        stats["references"] += 1
        if not row:
            state = "missing_round"
        elif row["origin"] == "late_view":
            state = "late_view"
        elif not _time(row.get("t")) or row["status"] not in ("ok", "partial"):
            state = "no_board"
        elif abs(row["t"]-ref["t"]) > tolerance:
            state = "time_mismatch"
        elif not c:
            state = "empty" if kind == "empty" else "miss"
        elif c["review"] or c["kind"] == "unknown":
            state = "pending" if kind != "empty" else "extra"
        elif c["kind"] != kind:
            state = "extra" if kind == "empty" else "wrong_kind"
        else:
            state = "matched"
        stats[state] += 1
        # With an incomplete board, only explicitly marked empty cells can score extras.
        if kind != "empty":
            stats["occupied_refs"] += 1
            stats["located"] += int(state in ("matched", "wrong_kind", "pending"))
        observed = c.get("name") if state == "matched" else None
        # A pending identity does not invalidate an independently visible arrow.
        arrow = c.get("facing") if state in ("matched", "pending") and kind == "operator" else None
        for task, wanted, got in (("identity", name, observed), ("facing", facing, arrow)):
            if wanted is not None:
                stats[task+"_refs"] += 1
                stats[task+"_answered"] += int(bool(got))
                stats[task+"_same"] += int(got == wanted)
        pairs.append(dict(game=k[0], round=k[1], cell=cell, basis=basis, source=ref["source"],
                          state=state, t=row.get("t"), reference_t=ref["t"], expected_kind=kind,
                          observed_kind=c.get("kind"), expected=name, observed=observed,
                          expected_facing=facing, observed_facing=arrow, reason=c.get("reason")))
    if not pairs:
        raise ValueError("No board references")
    return {k: dict(v) for k, v in groups.items()}, pairs


def audit(out, reference, tolerance=3., *, screened=False):
    out = Path(out)
    boards, refs = records(out/"boards.jsonl"), records(reference)
    prefix = "board"
    if screened:
        from .board_flags import snapshots
        safe = records(out/"board_snapshots.jsonl")
        if safe != list(snapshots(boards)):
            raise ValueError("Screened snapshots do not match the raw scan. Rebuild the review batch.")
        boards, prefix = safe, "snapshot"
    groups, pairs = compare(boards, refs, tolerance)
    summary = dict(boards_digest=field_id(boards), reference_digest=field_id(refs),
                   tolerance=tolerance, groups=groups)
    jsonl(out/f"{prefix}_pairs.jsonl", pairs)
    save(out/f"{prefix}_audit.json", json.dumps(summary, ensure_ascii=False, indent=2))
    return groups
