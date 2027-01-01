"""Compare two local ArkHarness checkouts on the same labeled screenshots without device input."""
import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUPS = ("main", "early", "late", "extra", "blind", "operator", "single", "item",
          "paid", "native_reward", "native_paid")
SIDES = ("base", "candidate")
ENTRIES = ("cards", "shop")
PAID = {"paid", "native_paid"}


def load_cases(path):
    rows = []
    seen = set()
    for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not text.strip():
            continue
        row = json.loads(text)
        group = row.get("group", "operator")
        device = row.get("device", "mobile" if group.startswith("native_") else "pc")
        level, names = row["level"], row["names"]
        if (group not in GROUPS or device not in ("mobile", "pc") or type(level) is not int
                or level not in range(1, 7)):
            raise ValueError(f"Invalid group/device/level on line {line}")
        n = (4, 5, 5, 6, 6, 6)[level - 1] if group in PAID else 1 if group == "single" else 3
        if (not isinstance(names, list) or len(names) != n or not any(names)
                or any(not (isinstance(s, str) and s and s == s.strip())
                       for s in names if s is not None or group not in PAID)):
            raise ValueError(f"Expected {n} names in screen order on line {line}")
        image = (path.parent / row["image"]).resolve(strict=True)
        if image in seen:
            raise ValueError(f"Repeated image path on line {line}")
        seen.add(image)
        if any(type(row.get("time_" + e, False)) is not bool for e in ENTRIES):
            raise ValueError(f"Timing flags must be booleans on line {line}")
        rows.append(dict(row, image=str(image), group=group, device=device))
    if not rows:
        raise ValueError("No labeled frames")
    return rows


def example(base):
    image = base / "samples/boss-right/shopExpanded.png"
    return [dict(image=str(image.resolve(strict=True)), group="native_paid", level=4, device="mobile",
                 names=["蜂鸣器", "奥斯塔", "复奏", "忍冬", "伺夜", "初雪"])]


def run_worker(root, rows, side, entry, mode, smoke, *, artwork=None, targets=False, taken=False,
               pc_templates=False, alpha_squad=False):
    if taken and not targets:
        raise ValueError("Post-click probes require target checks")
    if targets and entry != "shop":
        raise ValueError("Target checks require the full shop reader")
    requests = []
    for row in rows:
        request = {"image": row["image"]}
        if targets:
            request["targets"] = True
            request["taken"] = taken
        if entry == "cards":
            request.update(level=row["level"], count=len(row["names"]), reward=row["group"] not in PAID)
        requests.append(request)
    device = rows[0]["device"]
    mode = mode or ("mode_multi_hard" if device == "pc" else "mode_single_20")
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
    with tempfile.TemporaryDirectory(prefix="reward-replay-") as directory:
        job = dict(root=str(root), device=device, mode=mode, requests=requests, scratch=directory, artwork=artwork,
                   index=None if smoke else side == "candidate", pc_templates=pc_templates, alpha_squad=alpha_squad)
        flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0
        subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "worker.py")],
                       input=json.dumps(job).encode(), env=env, check=True, creationflags=flags)
        result = json.loads((Path(directory) / "readings.json").read_bytes())
    if len(result["records"]) != len(rows):
        raise ValueError("Missing frames in reader output")
    return result


def score(row, reading):
    names = row["names"]
    offers = reading["cards"]
    if offers and len(offers) < len(names) and row["group"] not in PAID:
        raise ValueError("The returned row cannot hold this many rewards")
    size = len(names)
    # A paid row with a different layout cannot be compared slot by slot.
    cards = offers[-size:] if len(offers) >= size else []
    if row["group"] in PAID and len(offers) != size:
        cards = []
    counts = dict(correct=0, wrong=0, blank=0, weak=0, unresolved=0, observed=0, portrait=0, title=0)
    for actual, expected in zip(cards or [{}] * size, names, strict=True):
        if expected is None:
            continue
        name = actual.get("name")
        counts["correct" if name == expected else "wrong" if name else "blank"] += 1
        if actual.get("source") == "reward_template":
            if actual.get("reason") == "weak_match":
                counts["weak"] += 1
            elif actual.get("reason") == "unresolved_id":
                counts["unresolved"] += 1
            if actual.get("reason") != "weak_match":
                counts[actual["template"]] += 1
    choices = [x["index"] for x in offers if x["chosen"]]
    good = not counts["wrong"] and not counts["blank"]
    whole = (good and bool(cards) and [x["index"] for x in cards] == choices
             and not any(x["name"] for x in offers[:-size]))
    return dict(**counts, all_names=int(good), offered=int(bool(choices)), whole=int(whole),
                phase=int(reading["phase"] is True), level=int(reading["level"] == row["level"]))


def signature(reading):
    return {key: value for key, value in reading.items() if key != "ms"}


def write_csv(path, rows):
    with path.open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def save_revisions(roots, output):
    def head(root):
        if not (root / ".git").exists():
            return None
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()

    versions = {}
    for side, root in roots.items():
        versions[side] = head(root)
        versions[side + "_static"] = head(root / "assets/static")
    if all(versions.values()):
        (output / "revisions.json").write_text(json.dumps(versions, indent=2) + "\n", encoding="utf8", newline="\n")


def run(args):
    roots = dict(base=args.base.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
    if roots["base"] == roots["candidate"]:
        raise ValueError("Use two distinct checkouts")
    cases = example(roots["base"]) if args.example else load_cases(args.manifest)
    if args.repeats < 0:
        raise ValueError("--repeats must be nonnegative")
    output = args.out.resolve()
    if any((output / f).exists() for f in ("counts.csv", "trials.csv", "revisions.json", "REPORT.md")):
        raise FileExistsError("Choose a fresh output directory")
    output.mkdir(exist_ok=True, parents=True)
    metrics = Counter()
    trials = []
    for device in ("pc", "mobile"):
        rows = [r for r in cases if r["device"] == device]
        if not rows:
            continue
        for entry in ENTRIES:
            references = {}
            for side in SIDES:
                print(f"Scoring {device} {entry} {side} ({len(rows)} frames)", flush=True)
                result = run_worker(roots[side], rows, side, entry, args.mode, args.example)
                references[side] = {}
                for row, reading in zip(rows, result["records"], strict=True):
                    references[side][row["image"]] = signature(reading)
                    fields = score(row, reading)
                    record = dict(device=device, entry=entry, group=row["group"], side=side, **fields)
                    metrics[tuple(record.items())] += 1
                    if args.example:
                        print(fields, flush=True)
                        if fields["correct"] != 6 or not fields["level"]:
                            raise ValueError("The public shop should contain six known cards at level four")
                        if fields["offered"] or fields["phase"]:
                            raise ValueError("Paid example mistaken for a reward")
            timed = [r for r in rows if r.get("time_" + entry)]
            if not timed:
                continue
            for i in range(args.repeats):
                order = SIDES[::-1] if (i + ENTRIES.index(entry)) % 2 else SIDES
                for side in order:
                    print(f"Timing {device} {entry} {side} {i + 1}/{args.repeats}", flush=True)
                    result = run_worker(roots[side], timed, side, entry, args.mode, False)
                    records = result.pop("records")
                    for row, reading in zip(timed, records, strict=True):
                        if signature(reading) != references[side][row["image"]]:
                            raise RuntimeError(f"Prediction changed in {side} {entry} trial {i + 1}")
                    # The portable files contain no player names, image identifiers or frame order.
                    times = sorted(r["ms"] for r in records)
                    trials.append(dict(device=device, entry=entry, side=side, trial=i+1,
                                       peak_mib=result["peak_mib"], cold_ms=result["cold_ms"],
                                       cpu_cores=result["cpu_cores"], ms=json.dumps(times, separators=(",", ":"))))
    packed = [dict(dict(k), frames=n) for k, n in sorted(metrics.items())]
    write_csv(output / "counts.csv", packed)
    if trials:
        write_csv(output / "trials.csv", trials)
    save_revisions(roots, output)
    subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "report.py"), str(output)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path)
    source.add_argument("--example", action="store_true", help="Run the public paid shop smoke check")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", help="Optional ArkHarness mode ID shared by both sides")
    parser.add_argument("--repeats", type=int, default=5, help="Fresh processes per side on flagged rows")
    run(parser.parse_args())
