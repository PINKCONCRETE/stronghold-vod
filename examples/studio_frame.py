"""Tiny template-only adapter for the example. Input cards are 74 x 58 BGR."""

from pathlib import Path

import numpy as np


DB = Path(__file__).with_name("cards.npz")
with np.load(DB, allow_pickle=False) as data:
    NAMES = data["names"].tolist()
    CARDS = data["cards"].astype(np.float32)


def dictionary():
    # False denotes a unit and True an item. All sample cards are units.
    return dict.fromkeys(NAMES, False)


def match(images):
    """Reject poor or ambiguous matches instead of guessing a name."""
    result = []
    for image in images:
        errors = np.abs(CARDS - image).mean(axis=(1, 2, 3))
        first, second = np.argsort(errors)[:2]
        confident = errors[first] < 12 and errors[second] - errors[first] > 5
        result.append(NAMES[first] if confident else None)
    return result


def is_confirmation(image):
    # The artificial clip has neither purchase dialogs nor frozen cards.
    return False


def frozen_card(image):
    return False
