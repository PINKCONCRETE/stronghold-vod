"""Read-only bridge from the trusted studio's optional artwork catalog to item cards."""

from collections import defaultdict
import hashlib
import importlib
import json
from pathlib import Path

import cv2
import numpy as np

from . import item_icons
from .io import field_id, load


class ShopIcons:
    def __init__(self, labels, samples, names):
        self.bank = item_icons.ItemIcons(labels, samples)
        self.names = names
        self.identity = field_id([labels, names, hashlib.sha256(samples).hexdigest(),
                                  load(item_icons.__file__), load(__file__)])

    def lookup(self, card):
        if card.shape != (222, 174, 3):
            return None
        hit = self.bank.match(card, 87, 97, 1.)
        return self.names.get(hit[0]) if hit else None


def from_catalog(records, manifest, resource, vocabulary):
    """Keep unmapped visual competitors, resolve only unique active equipment names."""
    candidates = defaultdict(set)
    for row in records.values():
        if isinstance(row, dict) and not row.get("isGolden") and row.get("iconId") and row.get("name"):
            candidates[row["iconId"]].add(row["name"])
    labels, samples, names = [], [], {}
    for key, url in sorted(manifest.items()):
        if not isinstance(url, str) or not url.lower().endswith(".png"):
            continue
        try:
            data = resource(url).read_bytes()
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        except (OSError, ValueError, cv2.error):
            continue
        if image is None or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 4:
            continue
        labels.append(key)
        samples.append(item_icons.sample_icon(image))
        if len(candidates[key]) == 1:
            name = next(iter(candidates[key]))
            if vocabulary.get(name) is True:
                names[key] = name
    if len(names) < 2:
        return None
    return ShopIcons(labels, np.stack(samples), names)


def load_shop_icons(root, vocabulary):
    module = root / "visual_assets.py"
    if not module.is_file():
        return None
    try:
        assets = importlib.import_module("visual_assets")
        if Path(assets.__file__).resolve() != module:
            raise RuntimeError("Wrong visual_assets module in sys.path")
        records = json.loads(load(assets.DATA / "items.json"))
        manifest = json.loads(load(assets.SIM / "data/assets.json")).get("items")
        if isinstance(manifest, dict) and isinstance(records, dict):
            return from_catalog(records, manifest, assets.resource, vocabulary)
    except (ImportError, AttributeError, OSError, ValueError, TypeError):
        # Older studio installations can still read existing templates and run OCR.
        return None
    return None
