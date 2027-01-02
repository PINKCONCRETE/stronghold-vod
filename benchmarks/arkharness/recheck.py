"""Replay actionable reward IDs on fresh copies of the same frame. No purchase actions."""
import argparse
import json
from collections import Counter
from pathlib import Path

from benchmark import PAID, load_cases, run_worker, score


def summarize(rows, readings):
    result = Counter()
    for row, reading in zip(rows, readings, strict=True):
        checks = reading["targets"]
        result.update(checks)
        result.update(frames=1, complete_rows=score(row, reading)["whole"])
        for card in reading["cards"]:
            if card["chosen"]:
                category = "templates" if card["source"] in ("reward_template", "template") else "other"
                result[category] += 1
    return dict(result)


def select(rows, device, limit=None):
    counts = Counter()
    for row in rows:
        group = row["group"]
        if row["device"] == device and group not in PAID:
            counts[group] += 1
            if limit is None or counts[group] <= limit:
                yield row


def changed_rows(rows, unbound, bound):
    """Select on the two observed name sequences, without consulting the expected names."""
    def names(reading):
        return [card["name"] for card in reading["cards"]]

    return [row for row, first, second in zip(rows, unbound, bound, strict=True)
            if names(first) != names(second)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True, action="append",
                        help="Repeat to pool distinct reward sets on the same device")
    parser.add_argument("--device", choices=("mobile", "pc"), default="mobile")
    parser.add_argument("--taken", action="store_true", help="Also test unchanged vs substituted reward IDs")
    parser.add_argument("--alpha-squad", action="store_true", help="Bind the checkout's AlphaArk squad")
    parser.add_argument("--squad-changes-only", action="store_true",
                        help="Only probe rows whose recognized names changed after --alpha-squad")
    parser.add_argument("--limit-per-group", type=int, help="Take the first N frames per group, in manifest order")
    parser.add_argument("--mode")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.limit_per_group is not None and args.limit_per_group < 1:
        parser.error("Use a positive frame limit")
    if args.squad_changes_only and not args.alpha_squad:
        parser.error("--squad-changes-only requires --alpha-squad")
    if args.out and args.out.exists():
        parser.error("Choose a fresh output path")
    cases = (r for path in args.manifest for r in load_cases(path))
    rows = list(select(cases, args.device, args.limit_per_group))
    if not rows:
        parser.error("No reward frames for this device")
    if len({r["image"] for r in rows}) != len(rows):
        parser.error("Manifest sets share a frame")
    root = args.root.resolve(strict=True)
    if args.squad_changes_only:
        before, after = (run_worker(root, rows, "candidate", "shop", args.mode, True,
                                    alpha_squad=bound)["records"] for bound in (False, True))
        rows = changed_rows(rows, before, after)
        if not rows:
            parser.error("No reward names changed after binding the squad")
    run = run_worker(root, rows, "candidate", "shop", args.mode, True,
                     targets=True, taken=args.taken, alpha_squad=args.alpha_squad)
    result = summarize(rows, run["records"])
    result["reward_index"] = run["index"]
    if args.alpha_squad:
        result["squad"] = "alpha-ark"
    if args.squad_changes_only:
        result["squad_changes_only"] = True
    output = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as stream:
            print(output, file=stream)
    print(output)
    if not result["checked"]:
        raise SystemExit("No candidate ID was checked")
    if result["choices"] != result["matched"] or result["false_accept"]:
        raise SystemExit("ID recheck failed")
    if args.taken and result["false_taken"]:
        raise SystemExit("An unchanged offer appeared to have been taken")
    if result.get("weak_taken"):
        raise SystemExit("An unreadable offer appeared to have been replaced")


if __name__ == "__main__":
    main()
