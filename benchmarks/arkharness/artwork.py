"""Replay only the public VOD artwork readers on labeled rows, without a Studio adapter."""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from benchmark import PAID, load_cases

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from vodpipe.controls import Controls
from vodpipe.shop_icons import from_catalog
from vodpipe.shop_portraits import ShopPortraits
from vodpipe.shop_titles import ShopTitles
from vodpipe.templates import Library
from vodpipe.vision import ROI, canonical


def banks(catalog, assets, library, font):
    # Display names are useful for annotation even when an actionable squad ID
    # is not available. None of the evaluation labels are used as a vocabulary.
    by_id = defaultdict(set)
    for row in json.loads((catalog / "chess.json").read_bytes()).values():
        if row.get("charId") and row.get("name") and not row.get("isGolden"):
            by_id[row["charId"]].add(row["name"])
    if (catalog / "backups.json").is_file():
        for key, row in json.loads((catalog / "backups.json").read_bytes())["units"].items():
            if row.get("name"):
                by_id[key].add(row["name"])
    equipment = json.loads((catalog / "items.json").read_bytes())
    items = {row["name"] for row in equipment.values() if row.get("name")}
    vocabulary = items | {v for group in by_id.values() for v in group}
    entries = []
    for row in json.loads(library.read_text(encoding="utf-8-sig"))["portraits"]:
        labels = by_id.get(row["id"])
        if labels and len(labels) == 1:
            entries.append((next(iter(labels)), library.parent / row["file"]))
    portraits = ShopPortraits(entries)
    if portraits.bank is None:
        raise ValueError("Need readable 180x360 RGBA portraits for at least two names")
    files = {p.stem: p.name for p in (assets / "item").glob("*.png")}
    icons = from_catalog(equipment, files, (assets / "item").joinpath, dict.fromkeys(items, True))
    if icons is None:
        raise ValueError("No usable catalog of transparent item icons")
    readers = {"icon": icons, "portrait": portraits}
    if font:
        readers["title"] = ShopTitles(font, vocabulary)
    return readers, items


def load_frame(path, layout):
    path = Path(path)
    if path.suffix.lower() in (".vod", ".pc", ".bgr"):
        frame = np.fromfile(path, dtype=np.uint8).reshape(720, 1280, 3)
    else:
        frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if frame is None or frame.shape != (720, 1280, 3):
        raise ValueError("Expected a 1280x720 BGR frame")
    if layout == "pc":
        # Invert the PC crop on a registered broadcast canvas. Resampling
        # twice can lose detail, so report this separately from original VOD.
        canvas = np.zeros_like(frame)
        canvas[72:, 64:1216] = cv2.resize(frame, (1152, 648))
        frame = canvas
    return canonical(frame, "canvas_16x9")


def read_row(image, controls, readers, n, paid):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    dx = dy = 0
    if controls and not paid and n == 3:
        offset = controls.reward_offset(gray)
        if offset is None:
            return [(None, "no_badges")] * n
        dx, dy = offset
    result = []
    for i in range(n):
        x = 1440 - 177 * (n - i) + dx
        tile = image[798 + dy:1020 + dy, x:x+174]
        confirmation = controls and any(controls.slot(gray, k, i, n, dx, dy) for k in ("confirm", "confirm_text"))
        if confirmation:
            result.append((None, "confirmation"))
            continue
        if paid and cv2.resize(tile, (58, 74), interpolation=cv2.INTER_AREA)[20:64, 5:52].mean() < 62:
            result.append((None, "dim"))
            continue
        for key, reader in readers.items():
            if name := reader.lookup(tile):
                result.append((name, key))
                break
        else:
            result.append((None, "unknown"))
    return result


def evaluate(rows, readers, items, controls, layout):
    counts = defaultdict(Counter)
    sources = Counter()
    for row in rows:
        if row["device"] != "pc":
            raise ValueError("Use a PC-only manifest for VOD artwork")
        paid = row["group"] in PAID
        image = load_frame(row["image"], layout)
        predictions = read_row(image, controls, readers, len(row["names"]), paid)
        for expected, (got, via) in zip(row["names"], predictions, strict=True):
            if expected is None:
                counts["empty"].update(total=1, false_name=int(got is not None))
                continue
            sources[via] += 1
            family = ("paid" if paid else "free") + ("_item" if expected in items else "_operator")
            counts[family]["ok" if expected == got else "wrong" if got else "blank"] += 1
    return dict(layout=layout, frames=len(rows), counts=dict(counts), sources=dict(sources))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("catalog", "assets", "library", "manifest", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--layout", choices=("vod", "pc"), required=True)
    parser.add_argument("--controls", type=Path, help="Optional VOD template directory with its manifest")
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--shop-font", type=Path)
    args = parser.parse_args()
    if args.out.exists() or (args.settings and not args.controls):
        parser.error("Use a fresh output path. Settings require controls.")
    cv2.setNumThreads(1)
    readers, items = banks(args.catalog, args.assets, args.library, args.shop_font)
    controls = Controls(Library(args.controls, args.settings), ROI) if args.controls else None
    result = evaluate(load_cases(args.manifest), readers, items, controls, args.layout)
    if controls and controls.bank.has("zero_cost"):
        result["badge_threshold"] = controls.bank.threshold["zero_cost"]
    with args.out.open("x", encoding="utf8", newline="\n") as stream:
        print(json.dumps(result, indent=2, sort_keys=True), file=stream)


if __name__ == "__main__":
    main()
