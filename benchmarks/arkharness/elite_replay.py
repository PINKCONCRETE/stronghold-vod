"""Compare two full prep-ledger + prep-review runs on identical preparation traces."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path


def records(file):
    return [json.loads(line) for line in file.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def selected(rows, game, keys):
    result = {}
    for row in rows:
        key = tuple(row[k] for k in keys)
        if row["game"] != game or key in result:
            raise ValueError("Unrelated game or duplicate row")
        result[key] = row
    if not result:
        raise ValueError("Empty result")
    return result


def load(root, game):
    choices = [p / "prep" / f"game-{game}" for p in (root, root / str(game))]
    matches = [p for p in choices if (p / "prep_timeline.jsonl").is_file()]
    if len(matches) != 1:
        raise ValueError(f"Expected one timeline for game {game}")
    folder = matches[0]
    rounds = selected(records(folder / "prep_ledger.jsonl"), game, ("round",))
    rows = selected(records(folder / "prep_timeline.jsonl"), game, ("round", "id"))
    for (r, _), row in rows.items():
        record = rounds.get((r,))
        if (not record or row.get("reviewed") is not False or record["key"] != row["ledger_key"]
                or row["trace_key"] != record["trace_key"]):
            raise ValueError("Use fresh candidate timelines from their corresponding ledger runs")
    return rounds, rows


def identity(landing):
    if landing is not None:
        return tuple(landing[k] for k in ("slot", "ref", "name"))


def alignment(reference, candidate):
    """Compare detections across independent scans, without borrowing the reference landing."""
    if reference.keys() != candidate.keys():
        raise ValueError("Reference and replay have different rounds")
    counts = Counter()
    for key, row in reference.items():
        current = candidate[key]
        if (row["game"], row["round"], row["source"]) != (current["game"], current["round"], current["source"]):
            raise ValueError("Reference and replay have different recordings")
        base = [q for q in row["steps"] if q["action"] == "promote" and q["applied"] and q["basis"] == "merge"]
        seen = [q for q in current["steps"] if q["action"] == "promote"]
        pairs = [(i, j) for i, old in enumerate(base) for j, new in enumerate(seen)
                 if old["name"] and old["name"] == new["name"] and abs(old["t_s"] - new["t_s"]) <= .400001]
        left, right = Counter(i for i, _ in pairs), Counter(j for _, j in pairs)
        matches = [(base[i], seen[j]) for i, j in pairs if left[i] == 1 and right[j] == 1]
        counts.update(anchors=len(base), detected=len(seen), paired=len(matches),
                      unmatched_reference=len(base)-len(matches), unmatched_candidate=len(seen)-len(matches),
                      ambiguous_reference=len(left)-len(matches), ambiguous_candidate=len(right)-len(matches))
        for old, new in matches:
            a = [q["slot"] for q in row["landings"] if q["promotion"] == old["id"]]
            b = [q["slot"] for q in current["landings"] if q["promotion"] == new["id"]]
            if len(a) != 1 or len(b) > 1:
                raise ValueError("Ambiguous reference or replay landing")
            counts["same_slot" if a == b else "different_slot" if b else "missing_slot"] += 1
            counts["consumed"] += new["applied"] and new["basis"] == "merge"
            counts["corroborated"] += a == b and new.get("elite_visual", {}).get("status") == "confirmed"
    return counts


def compare(before, after):
    (old_rounds, old), (rounds, rows) = before, after
    if list(old_rounds) != list(rounds) or list(old) != list(rows):
        raise ValueError("Cannot pair different rounds or events")
    stats = Counter(rounds=len(rounds), events=len(rows))
    for key, r in rounds.items():
        other = old_rounds[key]
        if not r.get("trace_key") or any(r.get(k) != other.get(k) for k in ("trace_key", "board_key", "items_key")):
            raise ValueError("Different preparation evidence")
        for k in ("initial", "final", "opening"):
            stats["changed_" + k] += r[k] != other[k]

    for key, y in rows.items():
        x = old[key]
        if any(x.get(k) != y.get(k) for k in ("action", "kind", "t_s", "cause", "trace_key")):
            raise ValueError("Event sequence changed")
        stats["proposals_before"] += bool(x.get("proposal"))
        stats["proposals_after"] += bool(y.get("proposal"))
        stats["changed_proposals"] += x.get("proposal") != y.get("proposal")
        if y["action"] != "promote":
            stats["changed_other_tracks"] += x.get("track") != y.get("track")
            continue
        stats["promotions"] += 1
        a, b = x["track"], y["track"]
        if a.get("elite_visual"):
            raise ValueError("Baseline already uses burst evidence")
        stats["changed_merge"] += any(a.get(f) != b.get(f) for f in ("name", "ref", "sources", "applied", "basis"))
        old_landing, landing = a.get("landing"), b.get("landing")
        if identity(old_landing) != identity(landing):
            if not landing:
                stats["lost_landing"] += 1
            elif not old_landing:
                stats["new_landing"] += 1
            else:
                stats["changed_landing"] += 1
        elif landing:
            advance = float(old_landing["t"]) - float(landing["t"])
            if not math.isfinite(advance):
                raise ValueError("Non-finite observation time")
            if abs(advance) >= .0005:
                stats["earlier" if advance > 0 else "later"] += 1
                stats["net_ms_earlier"] += round(1000 * advance)
        if landing:
            stats["landings"] += 1
            stats["temporal_pose"] += landing["basis"] == "temporal_pose"
        v = b.get("elite_visual")
        if not v:
            stats["queue_only"] += 1
            stats["no_burst_" + b["basis"]] += 1
            continue
        stats["probed"] += 1
        if v["status"] == "confirmed":
            support = v.get("support", [])
            probes = [p for p in v.get("offsets", []) if p["start"] in support] if support else [v]
            if (not landing or not b["applied"] or b["basis"] != "merge"
                    or support and (len(probes) < 2 or [p["start"] for p in probes] != support)
                    or any(not p["top"] or landing["slot"] != p["top"][0]["slot"] for p in probes)):
                raise ValueError("Visual support does not corroborate a tracked merge")
            stats["confirmed"] += 1
            stats["hand" if landing["slot"].startswith("h") else "board"] += 1
            stats["retry"] += bool(v.get("support"))
        else:
            stats["unconfirmed"] += 1
            stats["unconfirmed_" + v["status"]] += 1
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--reference", type=Path, help="Optional independent historical ledger and timeline root")
    parser.add_argument("--games", type=int, nargs="+", required=True)
    args = parser.parse_args()
    if len(set(args.games)) != len(args.games):
        parser.error("List each game once")
    total = Counter()
    check = Counter()
    for g in args.games:
        after = load(args.after, g)
        total.update(compare(load(args.before, g), after))
        if args.reference:
            check.update(alignment(load(args.reference, g)[0], after[0]))
    result = dict(games=len(args.games), **total)
    if args.reference:
        result["reference"] = dict(check)
    print(json.dumps(result, indent=2, sort_keys=True))
    if not total["probed"]:
        raise SystemExit("No promotion bursts in the candidate run")
    if any(total[k] for k in ("changed_proposals", "changed_initial", "changed_final", "changed_opening",
                              "changed_other_tracks", "changed_merge", "changed_landing", "lost_landing", "later")):
        raise SystemExit("Inspect differences before publishing the comparison")


if __name__ == "__main__":
    main()
