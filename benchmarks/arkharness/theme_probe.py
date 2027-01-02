"""Offline theme check from two shop controls. Never selects a purchase or layout."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import cv2
import numpy as np

# Centers of the freeze and refresh icons in three registered 1280 x 720 views.
VIEWS = ((995, 505, 1119, 506, .82), (1034, 481, 1172, 481, .91), (1001, 459, 1150, 459, 1.))
VARIANTS = {
    "ac_n_initial": (("frozen_icon", "frozen_icon2"), ("refresh_icon",)),
    "ac_n_iron": (("frozen_bg_normal", "frozen_bg_unlock", "frozen_bg_disable"),
                  ("refresh_bg_normal", "refresh_bg_disable")),
    "ac_s_closur": (("frozen_bg_normal", "frozen_bg_unlock", "frozen_bg_disable"),
                    ("refresh_bg_lock", "refresh_icon_bg")),
}


def sprite(folder, theme, name):
    image = cv2.imdecode(np.frombuffer((folder / (name + ".png")).read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.ndim != 3 or image.shape[2] != 4 or image.dtype != np.uint8:
        raise ValueError(f"Expected a transparent PNG for {theme}/{name}")
    if name == "refresh_icon_bg":
        return 255 - image[:, :, 3]
    bg = 150 if theme == "ac_n_initial" else 52
    bgr = bg + (image[:, :, :3].astype(np.float32) - bg) * (image[:, :, 3:].astype(np.float32) / 255.)
    tile = cv2.cvtColor(bgr.astype(np.uint8), cv2.COLOR_BGR2GRAY)
    # Skip the text and button edges. Some skins store the icon inside its button.
    if theme == "ac_n_initial":
        return tile
    if theme == "ac_n_iron":
        return tile[10:53, 21:62]
    return tile[6:55, 12:67] if name.startswith("refresh") else tile[6:53, 23:79]


def build(folders):
    samples = {}
    for theme, parts in VARIANTS.items():
        entries = [[sprite(folders[theme], theme, name) for name in part] for part in parts]
        for *_, z in VIEWS:
            for side, icons in enumerate(entries):
                tiles = []
                for icon in icons:
                    if not icon.size or icon.std() < 4 or max(icon.shape) > 64 or min(icon.shape) < 16:
                        raise ValueError(f"Invalid control crop for {theme}")
                    for scale in (z - .04, z, z + .04):
                        tiles.append(cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))
                samples[theme, z, side] = tiles
    return samples


def peak(gray, x, y, samples):
    window = gray[y-36:y+36, x-39:x+39]
    result = []
    for tile in samples:
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(window, tile, cv2.TM_CCOEFF_NORMED))
        result.append((float(score), y + dy + tile.shape[0] // 2 - 36))
    return max(result)


def classify(candidates):
    # A close result at another size of the same theme is not a different identity.
    ranked = sorted(candidates, reverse=True)
    score, theme, scale, left, right, dy = ranked[0]
    second = next(q[0] for q in ranked if q[1] != theme)
    accepted = score >= .67 and min(left, right) >= .60 and score - second >= .14 and dy <= 6
    return dict(theme=theme if accepted else None, scale=scale, freeze=round(left, 4), refresh=round(right, 4),
                margin=round(score - second, 4), vertical=dy)


def read(frame, bank):
    if frame.shape != (720, 1280, 3) or frame.dtype != np.uint8:
        raise ValueError("Expected registered 1280 x 720 BGR")
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    candidates = []
    for theme in VARIANTS:
        for x0, y0, x1, y1, z in VIEWS:
            a, y = peak(gray, x0, y0, bank[theme, z, 0])
            b, yy = peak(gray, x1, y1, bank[theme, z, 1])
            candidates.append(((a + b) / 2, theme, z, a, b, abs(y - yy)))
    return classify(candidates)


def load_image(path):
    image = np.frombuffer(path.read_bytes(), np.uint8)
    if path.suffix.lower() in {".bgr", ".pc", ".phone", ".vod"}:
        return image.reshape(720, 1280, 3)
    frame = cv2.imdecode(image, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Unreadable frame")
    return frame


def audit(paths, bank):
    seen = set()
    total = Counter()
    for file in paths:
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            image = (file.parent / row["image"]).resolve(strict=True)
            if image in seen:
                raise ValueError("Repeated image")
            seen.add(image)
            observed = read(load_image(image), bank)["theme"]
            total["frames"] += 1
            total[observed or "abstained"] += 1
            if "theme" in row:
                if row["theme"] is not None and row["theme"] not in VARIANTS:
                    raise ValueError("Unknown theme label")
                if row["theme"] is None:
                    total["negative"] += 1
                    total["false_positive"] += bool(observed)
                else:
                    total["labeled"] += 1
                    total["correct" if row["theme"] == observed else "wrong" if observed else "blank"] += 1
    if not seen:
        raise ValueError("No images")
    return dict(total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append", required=True)
    parser.add_argument("--initial", type=Path, required=True)
    parser.add_argument("--iron", type=Path, required=True)
    parser.add_argument("--closure", type=Path, required=True)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    bank = build(dict(ac_n_initial=args.initial, ac_n_iron=args.iron, ac_s_closur=args.closure))
    print(json.dumps(audit(args.manifest, bank), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
