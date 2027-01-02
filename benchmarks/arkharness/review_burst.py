"""Compare the full ID resolution of two ArkHarness checkouts on localized screenshot bursts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from collections import Counter

from burst import tracks
from hybrid import load_points, outcome


def field_fingerprints(root):
    """Check the actual files, even when an older checkout has no recognition lock."""
    lock = root / "tools/recognition.json"
    pinned = json.loads(lock.read_text(encoding="utf-8-sig"))["files"] if lock.exists() else None
    result = {}
    for name in ("field_model.onnx", "field_gold.onnx", "field_meta.json"):
        path = root / "integrations/field-recognition" / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if pinned is not None and pinned.get(name) != digest:
            raise ValueError(f"{name} does not match tools/recognition.json. Check the installed field models.")
        result[name] = digest
    return result


def check_field_pair(before, after):
    left, right = field_fingerprints(before), field_fingerprints(after)
    different = [name for name in left if left[name] != right[name]]
    if different:
        raise ValueError("Use identical field models on both sides. Mismatched " + ", ".join(different))
    return left


def address(point):
    if point["region"] == "bench":
        slot = point.get("slot")
        if type(slot) is not int or not 0 <= slot < 10:
            raise ValueError("Supply the actual zero-based hand slot")
        return f"hand:{slot}"
    cell = point.get("cell")
    if not isinstance(cell, list) or len(cell) != 2 or not all(type(x) is int for x in cell):
        raise ValueError("Supply the board cell as [row, column]")
    return f"board:{cell[0]},{cell[1]}"


def worker(root, points):
    from field_worker import load_model, recognize
    from worker import load_image
    model, field = load_model(root, True)
    from tools import replay_vision as replay
    from harness.screen import hand
    reader = replay.Reader(replay.GAME_DATA, replay.load_slots())
    params = dict(occupancy=field.FIELD_CONFIDENCE, identity=field.IDENTITY_CONFIDENCE, direction=.8)
    # Externally located crops exercise the validated branch, not stage detection.
    stage = sorted(model.validated)[0]

    def resolve(image, row, point, key, hint, held):
        reader.ledger_ids = {key: held} if held else {}
        hints = field.ReviewHints({key: hint} if hint else {}, {})
        if point["region"] == "board":
            tile = tuple(point["cell"])
            result = field.field_observation(model, reader, image, stage, {tile: (point["x"], point["y"])},
                                             {}, 1, params, rows=[row], reviewed=hints, view="shopExpanded")
            return (result[1].get(tile) or {}).get("id") if result else None
        # Reuse the actual crop read, as the expanded shop does. Never take a new screenshot.
        reader.bench_frame = image, [row], 0
        found = hand.bench_matches(reader, image, reviewed=hints, view="shopExpanded")
        return found[0].get("id") if found else None

    def lookup(point, gold):
        rows = reader.shop_names.get(field.clean(point["name"]), ())
        ids = [cid for kind, cid, data in rows if kind == "chess"
               and bool(data.get("isGolden")) == gold and data.get("tier") == point["tier"]]
        return ids[0] if len(ids) == 1 else None

    result = []
    for group in tracks(points):
        key = address(points[group[0]])
        previous = None
        for _, i in sorted(group.items()):
            point = points[i]
            if address(point) != key:
                raise ValueError("Split the burst at any position change")
            image = load_image(Path(point["image"]))
            row, _ = recognize(model, image, point)
            if point["region"] == "board":
                row.update(row=point["cell"][0], col=point["cell"][1])
            else:
                row["slot"] = point["slot"]
            plain = resolve(image, row, point, key, None, None)
            proxy = resolve(image, row, point, key, previous, previous)
            if plain and row.get("tier_confidence", 0) >= field.FIELD_CONFIDENCE:
                previous = plain
            # Only the stress tests below inject IDs derived from labels.
            correct, opposite = (lookup(point, v) for v in (point["gold"], not point["gold"]))
            result.append(dict(index=i, plain=plain, prior=proxy, expected=correct, opposite=opposite,
                               oracle=resolve(image, row, point, key, correct, correct),
                               stale=resolve(image, row, point, key, opposite, opposite),
                               mismatch=resolve(image, row, point, key, correct, opposite),
                               missing=resolve(image, row, point, key, correct, None)))
    return sorted(result, key=lambda x: x["index"])


def compare(points, left, right):
    totals = dict(frames=len(points), tracks=sum(1 for _ in tracks(points)), unmapped=0)
    keys = ("plain", "prior", "oracle", "stale", "mismatch", "missing")
    metrics = {k: Counter() for k in keys}
    changed = {k: set() for k in keys}
    for i, (point, a, b) in enumerate(zip(points, left, right, strict=True)):
        if not (i == a["index"] == b["index"] and a["expected"] == b["expected"]
                and a["opposite"] == b["opposite"]):
            raise ValueError("Mismatched checkouts, catalog or point order")
        totals["unmapped"] += int(not a["expected"])
        for name, counts in metrics.items():
            if a[name] != b[name]:
                counts["changed"] += 1
                changed[name].add(point["track"])
                counts[point["region"]] += 1
                if not a["expected"]:
                    counts["changed_unmapped"] += 1
                elif b[name] == a["expected"]:
                    counts["gained"] += 1
                elif b[name] is not None:
                    counts["new_wrong"] += 1
                else:
                    counts["removed"] += 1
            if not a["expected"] or name in ("stale", "mismatch") and not a["opposite"]:
                continue
            counts["before_" + outcome(a["expected"], a[name])] += 1
            counts["after_" + outcome(a["expected"], b[name])] += 1
    return dict(**totals, cases={k: dict(v, tracks_changed=len(changed[k])) for k, v in metrics.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--field", type=Path, required=True)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output file")
    points = load_points(args.field)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")

    def evaluate(root):
        cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--worker", str(root.resolve())]
        return json.loads(subprocess.check_output(cmd, input=json.dumps(points).encode(), env=env))

    fingerprints = check_field_pair(args.before, args.after)
    result = compare(points, evaluate(args.before), evaluate(args.after))
    result["field_sha256"] = fingerprints
    with args.out.open("x", encoding="utf8") as out:
        print(json.dumps(result, indent=2, sort_keys=True), file=out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(Path(sys.argv[2]), json.load(sys.stdin))))
    else:
        main()
