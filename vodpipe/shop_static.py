"""Optional shop artwork from a versioned local ArkHarness-static checkout."""
import json
from pathlib import Path
from zipfile import BadZipFile

import numpy as np

from .io import load
from .shop_icons import ShopIcons, equipment_names
from .shop_portraits import ShopPortraits


def _labels(values):
    if (values.ndim != 1 or values.dtype.kind != "U" or len(values) < 2
            or any(not v or v != v.strip() for v in values)):
        raise ValueError("Invalid shop artwork IDs")
    return values.tolist()


def art_files(version):
    """Return the catalog and its sibling static index together."""
    version = Path(version).resolve()
    if version.parent.name != "data":
        raise ValueError("Expected an ArkHarness-static data/<version> directory")
    archive = version.parent.parent/"recognition"/"shop-templates.npz"
    return archive, version/"chess.json", version/"backups.json", version/"items.json"


def load_art(version, vocabulary):
    """Retain all icon competitors and require an explicit identity for each portrait."""
    archive, chess, backup_file, items_file = art_files(version)
    try:
        with np.load(archive, allow_pickle=False) as bank:
            if bank["version"].shape != () or bank["version"].item() != 1:
                raise ValueError("Unsupported shop template version")
            ids, faces = _labels(bank["portrait_ids"]), bank["portrait_cards"]
            labels, items = _labels(bank["item_labels"]), bank["item_cards"]
        if (faces.dtype != np.uint8 or faces.shape != (len(ids), 225, 3)
                or items.dtype != np.uint8 or items.shape != (len(labels), 2, 625, 3)
                or len(labels) != len(set(labels))):
            raise ValueError("Invalid shop template arrays")
        operators = json.loads(load(chess))
        backups = json.loads(load(backup_file))["units"]
        gear = json.loads(load(items_file))
        by_id, needed = {}, set(ids)
        for unit in (*operators.values(), *backups.values()):
            key, name = unit.get("charId"), unit.get("name")
            if key in needed and name and by_id.setdefault(key, name) != name:
                raise ValueError("Conflicting shop portrait names")
        names = [by_id[key] for key in ids]
        active = equipment_names(gear, vocabulary)
    except (KeyError, EOFError, BadZipFile, TypeError, AttributeError) as e:
        raise ValueError("Shop template files do not match the selected game version") from e
    if len(set(names)) < 2 or any(vocabulary.get(s) is not False for s in names):
        raise ValueError("Shop portraits require a matching local operator dictionary")
    resolved = {key: active[key] for key in labels if key in active}
    if len(set(resolved.values())) < 2:
        raise ValueError("Shop icons require a matching local item dictionary")
    return ShopIcons(labels, items, resolved), ShopPortraits.from_samples(names, faces)
