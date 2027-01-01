"""Measure mixed shop rows and localized sprites on two or three ArkHarness checkouts."""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from benchmark import HERE, PAID, example, load_cases, run_worker, score, signature


def outcome(expected, actual):
    return "ok" if expected == actual else "blank" if actual is None else "wrong"


def update(out, expected, actual, baseline):
    out[outcome(expected, actual)] += 1
    if baseline != expected and actual == expected:
        out["gained"] += 1
    if baseline == expected and actual != expected:
        out["lost"] += 1
    if outcome(expected, actual) == "wrong" and actual != baseline:
        out["new_wrong"] += 1


def align(row, reading):
    n = len(row["names"])
    offers = reading["cards"]
    if len(offers) < n or (row["group"] in PAID and len(offers) != n):
        return [None] * n
    return offers[-n:]


def shop_metrics(rows, records, baseline, items):
    stats = defaultdict(Counter)
    for row, reading, before in zip(rows, records, baseline, strict=True):
        paid = row["group"] in PAID
        family = "paid" if paid else "free"
        fields = score(row, reading)
        stats[family].update(rows=1, all_names=fields["all_names"], level=fields["level"],
                             whole=fields["whole"], offered=fields["offered"],
                             phase=int(reading["phase"] is (not paid)), no_slots=int(not reading["cards"]))
        for name, card, old in zip(row["names"], align(row, reading), align(row, before), strict=True):
            got, prev = (card or {}).get("name"), (old or {}).get("name")
            if name is None:
                # Count a missing layout separately. It cannot verify a sold slot.
                stats["empty"].update(total=1, unobserved=int(card is None), false_name=int(bool(got)))
                continue
            target = family + ("_item" if name in items else "_operator")
            update(stats[target], name, got, prev)
            if card and card.get("reason") in ("unresolved_id", "weak_match"):
                stats[target][card["reason"]] += 1
    return dict(stats)


def recoveries(rows, records, baseline):
    """Attribute a gain to the final accepted read, keeping upstream layout failures separate."""
    methods = {"portrait", "portrait_edges", "portrait_upper", "title", "item_art", "item_chroma",
               "item_edges", "observed", "model", "ocr"}
    totals = defaultdict(Counter)
    for row, reading, before in zip(rows, records, baseline, strict=True):
        paired = zip(row["names"], align(row, reading), align(row, before), strict=True)
        for name, card, old in paired:
            if not name or (card or {}).get("name") != name or (old or {}).get("name") == name:
                continue
            method = card.get("template") or card.get("source")
            if not before["cards"]:
                reason = "layout"
            elif old is None:
                reason = "width"
            else:
                reason = "wrong" if old.get("name") else "blank"
            totals[method if method in methods else "other"][reason] += 1
    return dict(totals)


def reward_windows(rows, records):
    """Compare early, middle, late and repeated complete offers. Labels only score the selected read."""
    order = ("early", "main", "late")
    windows = defaultdict(dict)
    for row, reading in zip(rows, records, strict=True):
        if "window" not in row:
            continue
        key, when = row["window"], row["group"]
        if not isinstance(key, str) or not key or when not in order or when in windows[key]:
            raise ValueError("Each reward window needs a unique early, main and late frame")
        windows[key][when] = (row, reading)

    def proposal(reading):
        cards = reading["cards"]
        if reading["phase"] is not True or len(cards) < 3:
            return None
        if any(c["chosen"] or c["name"] for c in cards[:-3]):
            return None
        last = cards[-3:]
        if not all(c["chosen"] and c["name"] for c in last):
            return None
        return tuple((c["index"], c["name"]) for c in last)

    counts = defaultdict(Counter)
    for group in windows.values():
        if set(group) != set(order):
            raise ValueError("Incomplete reward window")
        first = group["early"][0]
        if any(r["names"] != first["names"] or r["level"] != first["level"] for r, _ in group.values()):
            raise ValueError("Expected one stable offer per reward window")
        sequence = [group[when][1] for when in order]
        choices = [proposal(reading) for reading in sequence]
        picks = {name: i if choices[i] else None for i, name in enumerate(order)}
        picks["first"] = next((i for i, c in enumerate(choices) if c), None)
        picks["agree"] = next((i for i, c in enumerate(choices) if c and c in choices[:i]), None)
        for method, index in picks.items():
            if index is None:
                counts[method]["blank"] += 1
            else:
                counts[method]["ok" if score(first, sequence[index])["whole"] else "wrong"] += 1
    return dict(counts)


def load_points(path):
    rows = []
    seen = set()
    for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not text.strip():
            continue
        r = json.loads(text)
        image = (path.parent / r["image"]).resolve(strict=True)
        if (r["region"] not in ("bench", "board") or type(r["x"]) is not int or not 0 <= r["x"] < 1280
                or type(r["y"]) is not int or not 0 <= r["y"] < 720
                or type(r["scale"]) not in (int, float) or not .25 <= r["scale"] <= 4
                or not isinstance(r["name"], str) or not r["name"].strip() or type(r["gold"]) is not bool
                or type(r["tier"]) is not int or not 1 <= r["tier"] <= 6 or type(r["frame"]) is not int):
            raise ValueError(f"Invalid operator point on line {line}")
        key = (image, r["x"], r["y"])
        if key in seen:
            raise ValueError(f"Duplicate point on line {line}")
        seen.add(key)
        rows.append(dict(r, image=str(image)))
    if not rows:
        raise ValueError("No operator points")
    return rows


def run_field(root, rows, enabled):
    requests = [{k: row[k] for k in ("image", "region", "x", "y", "scale")} for row in rows]
    job = dict(requests=requests, root=str(root.resolve()), artwork=enabled)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
    flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0
    output = subprocess.check_output([sys.executable, "-B", "-X", "utf8", str(HERE / "field_worker.py")],
                                     input=json.dumps(job).encode(), env=env, creationflags=flags)
    return json.loads(output)


def field_metrics(rows, records, baseline):
    result = defaultdict(Counter)
    for q, reading, before in zip(rows, records, baseline, strict=True):
        phase = "before" if q["frame"] < 0 else str(q["frame"])
        for region in ("all", q["region"]):
            target = result[phase + "/" + region]
            update(target, q["name"], reading["name"], before["name"])
            target["verified"] += int(reading["verified"])
            target["gold_" + outcome(q["gold"], reading["gold"])] += 1
            target["joint_ok"] += int(all(reading[k] == q[k] for k in ("name", "tier", "gold")))
            target["changed_tier_or_gold"] += int(any(reading[k] != before[k] for k in ("gold", "tier")))
    return dict(result)


def time_rows(rows, entry):
    """Fixed sample by input order. Timing does not depend on either reader's results."""
    if entry == "field":
        return rows
    limits = {"early": 6, "main": 6, "late": 4, "item": 4, "paid": 6}
    counts = Counter()
    selected = []
    for row in rows:
        group = row["group"]
        counts[group] += 1
        if counts[group] <= limits.get(group, 0):
            selected.append(row)
    return selected


def trial(run):
    # Sort latency samples before publication to discard the frame order.
    time = sorted(record["ms"] for record in run["records"])
    if not time or any(not math.isfinite(v) or v < 0 for v in time):
        raise ValueError("Invalid timing observations")
    return dict(ms=time, **{k: run[k] for k in ("cold_ms", "peak_mib", "cpu_cores")})


def measure(roots, rows, entry, mode, items, repeats, *, smoke=False, alpha_squad=False):
    def execute(side, batch):
        print(f"{entry} {side} ({len(batch)})", flush=True)
        if entry == "field":
            return run_field(roots[side], batch, side != "base")
        # The original worker's side flag checks the separate reward index.
        reward_side = "candidate" if side == "combined" else "base"
        return run_worker(roots[side], batch, reward_side, entry, mode, smoke,
                          artwork=None if smoke else side != "base", alpha_squad=alpha_squad,
                          pc_templates=not smoke and batch[0]["device"] == "pc" and side != "base")

    references = {}
    scores = {}
    windows = {}
    repairs = {}
    trials = defaultdict(list)
    sides = [s for s in roots if entry != "field" or s != "combined"]
    timed = time_rows(rows, entry) if repeats else []
    for side in sides:
        result = execute(side, rows)
        if not smoke and entry != "field" and result["index"] != (side == "combined"):
            raise ValueError("Check which reader has the reward index")
        records = result["records"]
        if side == "base":
            baseline = records
        scores[side] = (field_metrics(rows, records, baseline) if entry == "field"
                        else shop_metrics(rows, records, baseline, items))
        if entry != "field" and (metrics := reward_windows(rows, records)):
            windows[side] = metrics
        if entry != "field" and side != "base":
            repairs[side] = recoveries(rows, records, baseline)
        references[side] = [signature(v) for r, v in zip(rows, records, strict=True) if r in timed]
    if timed:
        for i in range(repeats):
            for side in sides[i % len(sides):] + sides[:i % len(sides)]:
                result = execute(side, timed)
                if [signature(r) for r in result["records"]] != references[side]:
                    raise ValueError(f"Non-repeatable predictions in {entry} {side}")
                trials[side].append(trial(result))
    result = dict(counts=scores, trials=dict(trials))
    if windows:
        result["windows"] = windows
    if repairs:
        result["recoveries"] = repairs
    return result


def check_models(roots):
    hashes = {}
    for filename in ("field_model.onnx", "field_gold.onnx", "field_meta.json"):
        values = set()
        for root in roots.values():
            with (root / "integrations/field-recognition" / filename).open("rb") as stream:
                values.add(hashlib.file_digest(stream, "sha256").hexdigest())
        if len(values) != 1:
            raise ValueError(f"Use the same {filename} on both sides")
        hashes[filename] = values.pop()
    return hashes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for side in ("base", "candidate", "combined"):
        p.add_argument("--" + side, type=Path, required=side != "combined")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--reserve", type=Path)
    p.add_argument("--holdout", type=Path)
    p.add_argument("--field", type=Path)
    p.add_argument("--example", action="store_true")
    p.add_argument("--alpha-squad", action="store_true", help="Use the checkout's AlphaArk squad for both readers")
    p.add_argument("--items", type=Path, help="Season items.json used only by the scorer")
    p.add_argument("--mode")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--repeats", type=int, default=0)
    p.add_argument("--entries", nargs="+", choices=("cards", "shop"), default=("cards", "shop"))
    args = p.parse_args()
    roots = {s: getattr(args, s).resolve(strict=True) for s in ("base", "candidate", "combined") if getattr(args, s)}
    if len(set(roots.values())) != len(roots):
        p.error("Choose separate checkouts")
    provided = args.manifest or args.reserve or args.holdout or args.field
    if (args.example and (provided or args.repeats)
            or args.repeats < 0 or not (args.example or provided)):
        p.error("Supply data or use --example alone. Repeats must be nonnegative.")
    if args.out.exists():
        p.error("Choose a fresh output path")
    results = {}
    if args.alpha_squad:
        if args.example or not (args.manifest or args.reserve or args.holdout):
            p.error("--alpha-squad requires a shop manifest")
        results["squad"] = "alpha-ark"
    if args.field:
        results["models"] = check_models({s: roots[s] for s in ("base", "candidate")})
        results["field"] = measure(roots, load_points(args.field), "field", None, None, args.repeats)
    sets = {}
    if args.example:
        sets["example"] = example(roots["base"])
    if args.manifest:
        sets["original"] = load_cases(args.manifest)
    if args.reserve:
        sets["reserve"] = load_cases(args.reserve)
    if args.holdout:
        sets["holdout"] = load_cases(args.holdout)
    if sets:
        images = [r["image"] for batch in sets.values() for r in batch]
        if len(set(images)) != len(images):
            raise ValueError("Manifest sets share a frame")
        path = args.items or roots["base"] / "assets/static/data/act3autochess-v3_1_2/items.json"
        items = {v["name"] for v in json.loads(path.read_bytes()).values() if not v.get("isGolden")}
        for label, cases in sets.items():
            for device in ("pc", "mobile"):
                group = [r for r in cases if r["device"] == device]
                if not group:
                    continue
                for entry in args.entries:
                    repeats = args.repeats if (label, device) == ("original", "pc") else 0
                    result = measure(roots, group, entry, args.mode, items, repeats, smoke=args.example,
                                     alpha_squad=args.alpha_squad)
                    results[f"{label}/{device}/{entry}"] = result
                    if args.example:
                        for counts in result["counts"].values():
                            if (counts["paid"]["all_names"] != 1 or counts["paid"]["offered"]
                                    or counts["paid_item"].get("ok") != 1):
                                raise ValueError("Public paid shop example failed")
    with args.out.open("x", encoding="utf-8", newline="\n") as output:
        print(json.dumps(results, indent=2, sort_keys=True, allow_nan=False), file=output)


if __name__ == "__main__":
    main()
