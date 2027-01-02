"""Score the automatic shop reader with the three published indexes, without device actions."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from benchmark import PAID, example, load_cases, run_worker, score
from hybrid import align, outcome


def summarize(rows, readings, items=None):
    totals = Counter()
    for row, reading in zip(rows, readings, strict=True):
        counts = score(row, reading)
        paid = row["group"] in PAID
        totals["frames"] += 1
        totals["cards"] += sum(name is not None for name in row["names"])
        totals["level"] += counts["level"]
        totals["all_names"] += counts["all_names"]
        for key in ("correct", "wrong", "blank"):
            totals[key] += counts[key]
        for expected, card in zip(row["names"], align(row, reading), strict=True):
            name = card.get("name") if card else None
            if expected is None:
                totals["empty"] += 1
                totals["empty_unobserved"] += int(card is None)
                totals["empty_named"] += int(bool(name))
            elif items is not None:
                kind = "item" if expected in items else "operator"
                totals[kind + "_" + outcome(expected, name)] += 1
        if paid:
            totals["paid"] += 1
            totals["paid_offered"] += counts["offered"]
            totals["paid_as_reward"] += counts["phase"]
        else:
            totals["rewards"] += 1
            totals["reward_phase"] += counts["phase"]
            totals["reward_whole"] += counts["whole"]
    if not rows or totals["cards"] != totals["correct"] + totals["wrong"] + totals["blank"]:
        raise ValueError("Check the frame list and visible card totals")
    return dict(totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="ArkHarness source checkout with static assets")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path, action="append")
    source.add_argument("--example", action="store_true", help="Run only the public paid mobile shop sample")
    parser.add_argument("--device", choices=("mobile", "pc"))
    parser.add_argument("--mode")
    parser.add_argument("--items", type=Path, help="Override the pinned V3_1_2 item dictionary for grouping")
    parser.add_argument("--alpha-squad", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("Choose a new output file")
    root = args.root.resolve(strict=True)
    device = args.device or ("mobile" if args.example else "pc")
    if args.example and device != "mobile":
        parser.error("The public sample uses the mobile layout")
    rows = example(root) if args.example else [
        r for path in args.manifest for r in load_cases(path) if r["device"] == device]
    if not rows or len({r["image"] for r in rows}) != len(rows):
        parser.error("No frames for this device or overlapping manifests")
    catalog = args.items or root / "assets/static/data/act3autochess-v3_1_2/items.json"
    items = {q["name"] for q in json.loads(catalog.read_text(encoding="utf-8-sig")).values() if q.get("name")}
    if not items:
        parser.error("No equipment names in the selected catalog")
    run = run_worker(root, rows, "candidate", "shop", args.mode, False, artwork=True,
                     pc_templates=device == "pc", alpha_squad=args.alpha_squad)
    result = summarize(rows, run["records"], items)
    result.update(device=device, alpha_squad=args.alpha_squad)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as output:
            print(text, file=output)
    print(text)
    if args.example and (result["all_names"] != 1 or not result["level"]
                         or result["paid_as_reward"] or result["paid_offered"]):
        raise SystemExit("Check the sample, shop reader and installed indexes")


if __name__ == "__main__":
    main()
