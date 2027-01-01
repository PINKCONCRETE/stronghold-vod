"""Evaluate short no-action windows around a fixed unit. This is an offline diagnostic only."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from hybrid import load_points, outcome, run_field


def tracks(points):
    groups = defaultdict(dict)
    for i, p in enumerate(points):
        key = p["track"]
        if not isinstance(key, str) or not key or p["frame"] in groups[key]:
            raise ValueError("Expected a nonempty track and distinct offsets")
        groups[key][p["frame"]] = i
    for indices in groups.values():
        if 0 not in indices:
            raise ValueError("Missing anchor")
        anchor = points[indices[0]]
        for i in indices.values():
            p = points[i]
            if any(p[k] != anchor[k] for k in ("region", "name", "tier", "gold")):
                raise ValueError("Split the track at a change of unit or state")
            if max(abs(anchor[k] - p[k]) for k in ("x", "y")) > 6:
                raise ValueError("Track moved away from its anchor")
        yield indices


def fill(anchor, neighbors, minimum=1):
    """Keep a known reading. Require the same identified unit and no conflicting evidence."""
    if not anchor["name"] or anchor["gold"] is not None:
        return anchor
    votes = []
    for other in neighbors:
        if not other["name"]:
            continue
        if other["name"] != anchor["name"]:
            return anchor
        if other["gold"] is not None and other["tier"] is not None:
            votes.append((other["tier"], other["gold"]))
    if len(votes) < minimum or len(set(votes)) != 1:
        return anchor
    tier, gold = votes[0]
    return dict(anchor, tier=tier, gold=gold)


def summarize(points, records):
    if len(records) != len(points):
        raise ValueError("Number of readings differs from number of points")
    result = defaultdict(Counter)
    for indices in tracks(points):
        i = indices[0]
        truth, reading = points[i], records[i]
        others = [records[j] for offset, j in indices.items() if offset]
        family = "elite" if truth["gold"] else "ordinary"
        for key, seen in (("anchor", reading), ("one", fill(reading, others)),
                          ("two", fill(reading, others, 2))):
            group = result[family + "/" + key]
            group["positions"] += 1
            group["reads"] += 1 + (len(others) if key != "anchor" else 0)
            group[outcome(truth["gold"], seen["gold"])] += 1
            group["joint_ok"] += int(all(truth[k] == seen[k] for k in ("name", "tier", "gold")))
            group["changed"] += int(seen["gold"] != reading["gold"])
    return dict(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--field", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if args.out.exists():
        p.error("Choose a new output file")
    points = load_points(args.field)
    list(tracks(points))
    # The worker receives only pixels and geometry. Tracking keys and offsets stay here.
    records = run_field(args.root, points, True)["records"]
    counts = summarize(points, records)
    with args.out.open("x", encoding="utf8", newline="\n") as file:
        print(json.dumps(counts, indent=2, sort_keys=True), file=file)


if __name__ == "__main__":
    main()
