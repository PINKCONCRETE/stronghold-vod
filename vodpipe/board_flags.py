"""High-priority checks on named cells. Preserve the unfiltered predictions for scoring."""
from .board_frames import FIXED
from .concealment import paired


def needs_supplement(cell):
    """A later read is not necessarily a later *vote*.

    When the last fixed slot is occluded, the scanner may first check for
    consensus in a later slot even though two fixed observations already fit.
    Count actual timestamps. Ambiguous low-FPS offsets stay out of this tally.
    """
    if not cell["name"] or not cell["battle_pair"] or cell["fixed"]:
        return False
    hits = [e["dt"] for e in cell["evidence"]
            if e["passed"] and e["top"] == cell["name"]]
    initial = [t for t in hits if min(abs(t-slot) for slot in FIXED) < 50]
    return paired(hits) and not paired(initial)


def risks(cell):
    if cell["reason"] != "battle" or not cell["name"]:
        return []
    flags = []
    votes = [v for v in cell["evidence"] if v["passed"]]
    # The alignment search is bounded. A weak fit persistently near its edge
    # often follows an effect or a neighbor rather than the target sprite.
    if (votes and all(max(abs(v["dx"]), abs(v["dy"])) >= 6 for v in votes)
            and max(v["score"] for v in votes) < .84):
        flags.append("offset")
    for bank in (cell["prep"], cell.get("masked_prep", {})):
        hits = bank.get("hits", ())
        rivals = [h for h in hits if h.get("top") and h["top"] != cell["name"]
                  and h["score"] >= .70 and h["gap"] >= .085]
        if (rivals and {h["top"] for h in rivals} == {hits[-1]["top"]}
                and paired([round(h["t"]*1000) for h in rivals])):
            flags.append("other_pose")
            break
    return flags


def alerts(rows):
    for r in rows:
        if r["origin"] == "late_view":
            continue
        for c in r["cells"]:
            flags = risks(c)
            if flags:
                yield dict(key=r["key"], game=r["game"], round=r["round"], cell=c["cell"],
                           name=c["name"], flags=flags)


def snapshots(rows):
    """Yield conservative opening snapshots. No after-the-fact labels or peers.

    Keep raw candidate names and pose scores in the separate review stream.
    A missing cell in a snapshot is not evidence that the tile was empty.
    """
    for row in rows:
        data = {k: row[k] for k in ("key", "game", "round", "source", "t", "origin", "status")}
        seen = row["status"] in ("ok", "partial") and row["origin"] not in ("late_view", "unconfirmed")
        cells = []
        for c in row["cells"] if seen else ():
            flags = risks(c)
            accepted = not flags and not c["review"]
            kind = c["kind"] if accepted else "unknown"
            name = c["name"] if kind == "operator" else None
            cells.append(dict(cell=c["cell"], high=c.get("high"), kind=kind,
                              name=name, facing=c["facing"] if name else None,
                              reason="risk" if flags else c["reason"], flags=flags,
                              review=not accepted))
            if c.get("combat_only") and not accepted:
                cells[-1]["combat_only"] = True
        short = bool(row.get("interrupted") and not row.get("resumed"))
        if not seen:
            warning = "late_view" if row["origin"] == "late_view" else row["status"]
        else:
            warning = "interrupted" if short else None
            if warning or any(c["review"] for c in cells):
                data["status"] = "partial"
        yield dict(**data, schema=1, opening_warning=warning, cells=cells)
