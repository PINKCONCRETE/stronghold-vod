"""Local skin portraits for shop slots not covered by the observed-card index."""

from functools import cached_property
import hashlib
import importlib
from pathlib import Path

import cv2
import numpy as np

from .io import field_id, load


# The shop displays only part of a portrait. Sample the face clear of the price,
# title and bonds, with small shifts for the snap-to-slot animation.
GRID = np.mgrid[-28:29:4, -28:29:4].reshape(2, -1)
DY, DX = np.mgrid[-4:3, -6:7].reshape(2, -1, 1)
Y, X = np.rint(GRID * (2 / 3) / .625).astype(int)
Y, X = Y + 103 + DY, X + 121 + DX
SMOOTH = cv2.sepFilter2D(np.eye(15, dtype=np.float32), -1, np.ones(1, np.float32),
                         cv2.getGaussianKernel(7, 0, cv2.CV_32F), borderType=cv2.BORDER_REPLICATE)


def normalized(values):
    flat = values.reshape(len(values), -1)
    return flat / np.maximum(1, np.linalg.norm(flat, axis=1, keepdims=True))


def features(patches):
    color = patches.astype(np.float32).reshape(-1, 15, 15, 3).transpose(0, 3, 1, 2)
    # Suppress the background gradient in the same way for the art and the card.
    smooth = SMOOTH @ color @ SMOOTH.T
    vectors = (color - .65 * smooth).transpose(0, 2, 3, 1).reshape(len(color), -1, 3)
    vectors -= vectors.mean(1, keepdims=True)
    return normalized(vectors)


def edges(patches):
    """Opposite diagonal gradients retain fine facial features under a gold flash."""
    c = patches.astype(np.float32).reshape(-1, 15, 15, 3)
    return normalized(np.stack((c[:, 1:, 1:] - c[:, :-1, :-1], c[:, 1:, :-1] - c[:, :-1, 1:]), axis=1))


def sample(image):
    alpha = image[:, :, 3:].astype(np.float32) / 255
    bgr = 120 + (image[:, :, :3].astype(np.float32) - 120) * alpha
    y, x = GRID / .625
    return cv2.GaussianBlur(bgr, (7, 7), 1.5)[np.rint(y + 179.5).astype(int), np.rint(x + 89.5).astype(int)]


class ShopPortraits:
    def __init__(self, entries):
        self.entries = entries
        self.identity = field_id([load(__file__), [(name, path.name, path.stat().st_size, path.stat().st_mtime_ns)
                                                  for name, path in entries]])

    @classmethod
    def from_samples(cls, names, pixels):
        """Use the same registered BGR grid as local 180 × 360 art."""
        bank = cls([])
        bank.identity = field_id([load(__file__), names, hashlib.sha256(pixels.tobytes()).hexdigest()])
        bank.bank = np.asarray(names), features(pixels), edges(pixels)
        return bank

    @cached_property
    def bank(self):
        names, images = [], []
        for name, path in self.entries:
            try:
                image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
            except (OSError, cv2.error):
                continue
            if image is not None and image.shape == (360, 180, 4) and image.dtype == np.uint8:
                names.append(name)
                images.append(sample(image))
        if len(set(names)) < 2:
            return None
        pixels = np.stack(images)
        return np.asarray(names), features(pixels), edges(pixels)

    def lookup(self, card):
        if card.shape != (222, 174, 3) or self.bank is None:
            return None
        names, vectors, gradients = self.bank
        pixels = card[Y, X]
        scores = features(pixels) @ vectors.T
        shift, i = np.unravel_index(scores.argmax(), scores.shape)
        score = float(scores[shift, i])
        other = names != names[i]
        margin = score - float(scores[:, other].max())
        if score >= .75 and margin >= .12:
            return str(names[i])
        if score >= .55 and margin >= .11:
            # Demand the same skin and alignment. Other shifts of every
            # different operator still compete for the margin.
            fine = edges(pixels) @ gradients.T
            value = float(fine[shift, i])
            if value >= .58 and value - float(fine[:, other].max()) >= .11:
                return str(names[i])
        return None


def load_shop_portraits(root, vocabulary):
    module = root / "visual_assets.py"
    if not module.is_file():
        return None
    try:
        assets = importlib.import_module("visual_assets")
        if Path(assets.__file__).resolve() != module:
            raise RuntimeError("Wrong visual_assets module in sys.path")
        entries = [(name, path) for name, _, kind, path in assets.variants()
                   if kind in ("portrait", "portraitE2") and vocabulary.get(name) is False]
        if entries:
            return ShopPortraits(entries)
    except (ImportError, AttributeError, OSError, KeyError, ValueError, TypeError):
        return None
    return None
