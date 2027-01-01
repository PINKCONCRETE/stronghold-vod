"""Crop reviewed cards and PC controls with the candidate's own geometry. Local files only."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

from benchmark import example, load_cases
from worker import load_image


DEMO = {"2": "char_346_aosta", "3": "char_4031_liesel", "4": "char_4026_vulpis",
        "5": "char_427_vigil", "6": "char_174_slbell"}


def verify_example(candidate):
    sys.path.insert(0, str(candidate.resolve()))
    from harness.screen.recognition.reward_templates import RewardTemplates

    shop = json.loads((candidate / "assets/calib/slots.json").read_bytes())["shop"]
    bank = RewardTemplates(shop)
    pixels = load_image(Path(example(candidate)[0]["image"]))
    for slot, expected in DEMO.items():
        hit = bank.identify(pixels, shop["layouts"]["4"][int(slot) - 1])
        if not (hit and hit.accepted and hit.label == expected and hit.template == "observed"):
            raise ValueError(f"Demo index did not match reference slot {slot}")
    print("5/5 demo cards matched their own reference crops. This only checks the index pipeline.")


def rows(args):
    if args.example:
        yield dict(image=example(args.candidate)[0]["image"], device="mobile", level=4, cards=DEMO)
        return
    for line in args.manifest.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            row = json.loads(line)
            row["image"] = args.manifest.parent / row["image"]
            yield row


def region(image, roi, center=0):
    x, y, w, h = roi
    x += center
    if not (0 <= x < x + w <= image.width and 0 <= y < y + h <= image.height):
        raise ValueError("Crop is outside the frame")
    return image.crop((x, y, x + w, y + h))


def digest(pixels):
    return hashlib.blake2b(pixels.tobytes(), digest_size=16).digest()


def prepare(args):
    excluded = {digest(load_image(Path(row["image"]))) for row in load_cases(args.exclude)} if args.exclude else set()
    assets = args.candidate / "assets/calib"
    observations, controls = [], {}
    for row in rows(args):
        pixels = load_image(Path(row["image"]))
        if digest(pixels) in excluded:
            raise ValueError("Calibration frame is also in the evaluation set")
        rgb = Image.fromarray(pixels[:, :, ::-1].copy())
        device, level = row.get("device", "pc"), row["level"]
        if device not in ("pc", "mobile") or type(level) is not int or level not in range(1, 7):
            raise ValueError("Invalid device or level")
        config = assets / ("pc/slots.json" if device == "pc" else "slots.json")
        slots = json.loads(config.read_bytes())
        shop = slots["shop"]
        positions = shop["layouts"][str((1, 2, 2, 4, 4, 4)[level - 1])]

        def center(slot):
            if type(slot) is not int or not 1 <= slot <= len(positions):
                raise ValueError("Use one-based slots in left-to-right order")
            return positions[slot - 1]["center"][0]

        for slot, label in row.get("cards", {}).items():
            if not isinstance(label, str) or not label.startswith("char_"):
                raise ValueError("Expected a charId for each operator")
            if "rewardCardROI" not in shop:
                raise ValueError("Reviewed card crops require the separate reward-template reader")
            tile = region(rgb, shop["rewardCardROI"], center(int(slot)))
            observations.append((label, tile.resize((58, 74), Image.Resampling.BILINEAR)))
        if not any(k in row for k in ("empty", "zero_cost", "tier", "heading", "button")):
            continue
        if device != "pc":
            raise ValueError("This revision only calibrates PC controls")
        geometry = slots.get("shopControls")
        boxes = dict(shop.get("rewardMarkers", {}))
        if geometry:
            boxes.update(empty=geometry["empty"], zero_cost=geometry["zeroCost"],
                         max_level=geometry["maxLevel"], freeze=geometry["freeze"],
                         unfreeze=geometry["freeze"],
                         level=geometry["headings"][(0, 1, 1, 2, 2, 2)[level - 1]])
            boxes[f"tier_{level}"] = geometry["tiers"][level - 1]
        anchors = {k: center(row[k]) for k in ("empty", "zero_cost") if k in row}
        if row.get("heading") is True:
            anchors["level"] = 0
        if "button" in row:
            if row["button"] not in ("freeze", "unfreeze"):
                raise ValueError("Use freeze or unfreeze for the PC button")
            anchors[row["button"]] = 0
        if row.get("tier") is True:
            anchors[f"tier_{level}"] = 0
            if level == 6:
                anchors["max_level"] = 0
        for key, cx in anchors.items():
            if key in controls:
                raise ValueError(f"Select one reference for {key}")
            if key not in boxes:
                raise ValueError(f"No calibration for {key} in this checkout")
            controls[key] = region(rgb, boxes[key], cx)

    if not observations and not controls:
        raise ValueError("No reference crops selected")
    if observations and len({label for label, _ in observations}) < 2:
        raise ValueError("At least two distinct operators are needed")
    if controls:
        missing = {"empty", "zero_cost", "max_level", *(f"tier_{i}" for i in range(1, 7))} - controls.keys()
        buttons = {"level", "freeze", "unfreeze"}
        if buttons.intersection(controls):
            missing.update(buttons - controls.keys())
        if missing:
            raise ValueError(f"Incomplete controls: {sorted(missing)}")
    args.out.mkdir(parents=True, exist_ok=False)
    entries = []
    for i, (label, tile) in enumerate(observations):
        filename = f"card-{i:04d}.png"
        tile.save(args.out / filename)
        entries.append(dict(id=label, file=filename))
    if entries:
        (args.out / "bank.json").write_text(json.dumps(dict(observations=entries), indent=2), encoding="utf8")
    for key, tile in controls.items():
        folder = args.out / "canonical" / ("levels" if key.startswith("tier_") else "shop")
        folder.mkdir(exist_ok=True, parents=True)
        tile.save(folder / (key + ".png"))
    print(f"Prepared {len(entries)} cards and {len(controls)} controls locally")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path)
    source.add_argument("--example", action="store_true", help="Five paid cards from ArkHarness's public sample")
    source.add_argument("--verify-example", action="store_true", help="Check the built demo index on its own source")
    parser.add_argument("--exclude", type=Path, help="Evaluation manifest to check for pixel-identical frames")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.verify_example:
        verify_example(args.candidate)
    elif args.out is None:
        parser.error("Cropping requires --out")
    else:
        prepare(args)
