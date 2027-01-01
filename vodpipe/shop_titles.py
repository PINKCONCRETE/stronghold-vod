"""Optional rendered shop-name templates. No OCR session or copied font data."""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2
import numpy as np

from .io import field_id, load


HEIGHT = 17
FONT_SIZE = 64
RIGHT_PAD = 24


def render(path, names):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Install the labels extra to render --shop-font templates") from exc
    font = ImageFont.truetype(str(Path(path).resolve(strict=True)), FONT_SIZE)
    try:
        axes = font.get_variation_axes()
    except (OSError, AttributeError):
        axes = []
    if len(axes) == 1 and axes[0]["minimum"] <= 600 <= axes[0]["maximum"]:
        font.set_variation_by_axes([600])
    mid = sum(font.getbbox("田")[1:4:2]) / 2
    for name in sorted(set(names)):
        width = round(font.getlength(name))
        if not 0 < width <= 7 * FONT_SIZE:
            continue
        tile = Image.new("L", (width + RIGHT_PAD, FONT_SIZE))
        ImageDraw.Draw(tile).text((0, FONT_SIZE / 2 - mid), name, font=font, fill=255)
        small = tile.resize((round(tile.width * HEIGHT / FONT_SIZE), HEIGHT), Image.Resampling.BILINEAR)
        # Match the soft edges of a resized recording before subsampling.
        pixels = cv2.GaussianBlur(np.asarray(small, np.float32), (5, 5), .5)
        yield name, pixels[:, ::2]


class ShopTitles:
    def __init__(self, path, names):
        entries = list(render(path, names))
        if len(entries) < 2:
            raise ValueError("Shop title matching requires at least two names")
        self.names = [name for name, _ in entries]
        self.widths = np.array([tile.shape[1] for _, tile in entries])
        width = int(self.widths.max())
        vectors = np.zeros((len(entries), HEIGHT, width), np.float32)
        for i, (_, tile) in enumerate(entries):
            tile = tile - tile.mean()
            vectors[i, :, :tile.shape[1]] = tile / max(1, np.linalg.norm(tile))
        self.vectors = vectors.reshape(len(entries), -1)
        self.identity = field_id([self.names, self.widths.tolist(), hashlib.sha256(self.vectors).hexdigest(),
                                  load(__file__)])

    def _scores(self, gray, rows):
        # Compare all title lengths in one matrix multiplication. Templates
        # have zero mean and zero padding. Normalize only the visible prefix.
        width = int(self.widths.max())
        windows = np.lib.stride_tricks.sliding_window_view(gray, (HEIGHT, 2 * width - 1))
        patches = windows[rows, 39:49, :, ::2].astype(np.float32).reshape(-1, HEIGHT, width)
        # Removing the paper color first avoids cancellation on near-flat cards.
        patches -= patches.mean((1, 2), keepdims=True)
        total = np.cumsum(patches.sum(1), 1)
        squares = np.cumsum((patches ** 2).sum(1), 1)
        sizes = np.arange(1, width + 1, dtype=np.float32) * HEIGHT
        norm = np.sqrt(np.maximum(1, squares - total ** 2 / sizes))
        dot = patches.reshape(len(patches), -1) @ self.vectors.T
        scores = np.abs(dot) / norm[:, self.widths - 1]
        peak = scores.max(0)
        pos = np.unravel_index(scores.argmax(), scores.shape)[0]
        return peak, patches[pos]

    def _distinct_suffix(self, best, index, patch):
        # Several equipment families share every character but the last one.
        # Verify the distinguishing glyph at the winning full-title offset.
        name = self.names[index]
        near = np.flatnonzero(best > best[index] - .065)
        if (len(name) < 3 or any(self.names[i][:-1] != name[:-1] or self.widths[i] != self.widths[index]
                                 for i in near)):
            return False
        end = self.widths[index]
        # The samples to the right of the text are blank padding. Including
        # them would reward two otherwise different final glyphs equally.
        scale = HEIGHT / (2 * FONT_SIZE)
        tail = slice(end - round((FONT_SIZE + RIGHT_PAD) * scale), end - round(RIGHT_PAD * scale))
        glyph = patch[:, tail].copy()
        glyph -= glyph.mean()
        vectors = self.vectors[near].reshape(len(near), HEIGHT, -1)[:, :, tail]
        vectors = vectors - vectors.mean((1, 2), keepdims=True)
        norms = np.linalg.norm(vectors, axis=(1, 2)) * np.linalg.norm(glyph)
        scores = np.abs((vectors * glyph).sum((1, 2))) / np.maximum(1e-6, norms)
        winner = scores[near == index][0]
        return winner >= .85 and winner - scores[near != index].max(initial=0) >= .10

    def lookup(self, card):
        if card.shape != (222, 174, 3):
            return None
        gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
        best, patch = self._scores(gray, slice(168, 177))
        first, second = np.argsort(-best)[:2]
        name = self.names[first]
        score, gap = best[first], best[first] - best[second]
        if score >= (.84 if len(name) == 1 else .76) and gap >= .065:
            return name
        # A one-character difference is diluted by the length of the common
        # prefix. Still require a clear win on the isolated final glyph.
        if score >= .84 and gap >= .12 / max(4, len(name)) and self._distinct_suffix(best, first, patch):
            return name
        return None
