"""Run with python -m examples.demo from a checkout. All files stay in --out."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np

from vodpipe.io import jsonl, records
from vodpipe.vision import ROI, roman_templates


def label(image, text, origin, size=1, color=(240, 245, 255)):
    cv2.putText(image, text, origin, cv2.FONT_HERSHEY_SIMPLEX, size, color, 2, cv2.LINE_AA)


def fixtures(folder):
    # Simple geometric test patterns. No extracted frames or third-party models.
    colors = [(88, 169, 210), (210, 123, 80), (112, 184, 99), (180, 87, 180),
              (83, 75, 212), (70, 200, 185), (215, 216, 171), (216, 166, 135)]
    cards = {}
    for i, name in enumerate("ABCDEFGH"):
        tile = np.full((222, 174, 3), colors[i], dtype=np.uint8)
        cv2.rectangle(tile, (6, 6), (167, 215), (245, 245, 245), 2)
        cv2.circle(tile, (87, 91), 58, (38, 43, 56), -1)
        label(tile, name, (61, 117), 2.35)
        label(tile, "UNIT " + name, (36, 193), 0.8, (22, 34, 48))
        cards[name] = tile

    adapter = folder / "studio"
    hud = adapter / "cache" / "hud"
    hud.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("studio_frame.py"), adapter / "studio_frame.py")
    tiles = [cv2.resize(c, (58, 74), interpolation=cv2.INTER_AREA) for c in cards.values()]
    np.savez(adapter / "cards.npz", names=list(cards), cards=tiles)

    level = np.full((27, 86), 218, dtype=np.uint8)
    free = np.zeros((30, 62), dtype=np.uint8)
    label(level, "LEVEL", (8, 21), .67, 25)
    label(free, "FREE", (3, 22), .65, 240)
    np.savez(hud / "templates.npz", level=level, free=free)

    frame = np.full((1080, 1728, 3), (31, 33, 42), dtype=np.uint8)
    _, top, right, _ = ROI["shop"]
    center = round(right - 177 * 4.39)
    y = top + 43
    label(frame, "SYNTHETIC SHOP", (168, 197), 2.5)
    label(frame, "Four offers   /   One sale   /   New offers", (170, 270), 1.3)
    frame[y:y+27, center-43:center+43] = cv2.cvtColor(level, cv2.COLOR_GRAY2BGR)
    frame[y+27:y+62, center-43:center+43] = 218
    digits = frame[y+28:y+44, center-29:center+29]
    digits[roman_templates()[0] > 0] = 12

    clip = folder / "shop.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (1728, 1080))
    try:
        if not writer.isOpened():
            raise RuntimeError("This OpenCV build needs an MJPEG video writer.")
        for layout in ("ABCD", "A#CD", "EFGH"):
            image = frame.copy()
            for index, name in enumerate(layout):
                x = right - (4 - index) * 177
                if name == "#":
                    label(image, "SOLD", (x+36, top+124), 1.1)
                else:
                    image[top:top+222, x:x+174] = cards[name]
            for _ in range(10):
                writer.write(image)
    finally:
        writer.release()
    jsonl(folder / "jobs.jsonl", [dict(game=1, round=1, source="synthetic",
                                       video=str(clip), start=0, end=3)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("local/demo"))
    folder = parser.parse_args().out
    if folder.exists():
        parser.error("Choose a new --out directory to keep previous reviews intact.")
    build(folder)


def build(folder, *, pages=True):
    folder.mkdir(parents=True)
    fixtures(folder)

    def run(*args):
        subprocess.run([sys.executable, "-X", "utf8", "-m", "vodpipe", *args,
                        "--jobs", folder / "jobs.jsonl"], check=True)

    if pages:
        run("calibrate", "--game", "1", "--time", "0.5", "--page", folder / "roi.html")
    run("scan", "--game", "1", "--studio", folder / "studio", "--templates-only",
        "--out", folder)
    if pages:
        run("review", "--out", folder)
    events = records(folder / "candidates.jsonl")
    if ([e["action"] for e in events] != ["buy", "refresh"] or events[0]["name"] != "B"
            or events[1]["next_shop"] != list("EFGH")):
        raise RuntimeError("Unexpected sample results. Inspect the generated review page.")
    if pages:
        print("Open review.html to check the sale of B and the refresh. No automatic approvals.")


if __name__ == "__main__":
    main()
