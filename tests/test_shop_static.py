"""Small anonymous artwork sets exercise the static bridge without game assets."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from vodpipe.item_icons import offsets
from vodpipe.shop_portraits import X, Y
from vodpipe.shop_static import load_art


class StaticShopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.version = root/"data"/"current"
        self.version.mkdir(parents=True)
        self.bank = root/"recognition"/"shop-templates.npz"
        self.bank.parent.mkdir()
        self.catalog = {"A": False, "B": False, "C": True, "D": True}
        self.write("chess", {"a": dict(charId="a", name="A")})
        self.write("backups", dict(units={"b": dict(charId="b", name="B")}))
        self.write("items", {"c": dict(iconId="i", name="C"),
                             "d": dict(iconId="j", name="D", isGolden=True, id="d", baseId="d"),
                             "f": dict(iconId="k", name="C", isGolden=True, id="f", baseId="c")})
        rng = np.random.default_rng(42)
        self.contents = dict(version=1, portrait_ids=["a", "a", "b"], item_labels=["i", "j", "k"],
                             portrait_cards=rng.integers(0, 255, (3, 225, 3), np.uint8),
                             item_cards=rng.integers(0, 255, (3, 2, 625, 3), np.uint8))
        np.savez(self.bank, **self.contents)

    def write(self, key, data):
        (self.version/(key+".json")).write_text(json.dumps(data), encoding="utf8")

    def test_workbench_requires_the_complete_static_directory_and_routes_only_relevant_flags(self):
        from vodpipe.desk_jobs import Presets
        root = self.version.parent.parent
        for name in ("studio_frame.py", "manifest.json", "poses.npz", "cues.npz", "labels.ttf", "elite.npz"):
            (root/name).touch()
        paths = dict(studio=root, controls=root, board=root, version=self.version, cues=root/"cues.npz",
                     font=root/"labels.ttf", elite=root/"elite.npz", shopArt=self.version)
        with patch("vodpipe.desk_jobs.Library") as library:
            library.return_value.listing.return_value = []
            presets = Presets(root, None, paths)
        self.assertTrue(presets.has("shopArt", "elite"))
        for pure in (False, True):
            config = dict(presets.default, templatesOnly=pure)
            stages = {cmd[0]: cmd for _, cmd in presets.stages(root, [dict(game=1, round=5)], "full", config)}
            for stage, cmd in stages.items():
                self.assertEqual(cmd.count("--shop-art"), int(stage in ("scan", "prep-trace", "prep-ledger")))
                self.assertEqual(cmd.count("--elite-templates"), int(stage == "prep-ledger"))
            self.assertEqual("--panel-font" in stages["prep-trace"], pure)
        for missing in (self.bank, self.version/"items.json", self.version/"backups.json", self.version/"chess.json"):
            data = missing.read_bytes()
            missing.unlink()
            self.assertFalse(Presets(root, None, {"shopArt": self.version}).has("shopArt"))
            missing.write_bytes(data)
        self.assertFalse(Presets(root, None, {"shopArt": root}).has("shopArt"))

    def test_compete_across_identities_and_keep_unmapped_items_as_distractors(self):
        icons, portraits = load_art(self.version, self.catalog)
        for i, expected in enumerate(["A", "A", "B"]):
            card = np.zeros((222, 174, 3), np.uint8)
            card[Y[0], X[0]] = self.contents["portrait_cards"][i]
            self.assertEqual(portraits.lookup(card), expected)
        dy, dx = offsets(1.)
        for i, expected in enumerate(["C", "D", None]):
            card = np.zeros((222, 174, 3), np.uint8)
            card[97+dy[0], 87+dx[0]] = self.contents["item_cards"][i, 1]
            self.assertEqual(icons.lookup(card), expected)
        self.contents["portrait_cards"][2] = self.contents["portrait_cards"][1]
        np.savez(self.bank, **self.contents)
        changed = load_art(self.version, self.catalog)[1]
        self.assertNotEqual(changed.identity, portraits.identity)
        card = np.zeros((222, 174, 3), np.uint8)
        card[Y[0], X[0]] = self.contents["portrait_cards"][1]
        self.assertIsNone(changed.lookup(card))

    def test_invalid_archive_lookup_or_version_does_not_silently_fall_back(self):
        for update in (dict(version=2), dict(item_labels=["i", "i", "j"]),
                       dict(portrait_ids=["a", "b", "z"]), dict(portrait_cards=np.zeros((3, 225, 3))),
                       dict(item_labels=np.asarray(["i", "j", "k"], dtype=object))):
            np.savez(self.bank, **dict(self.contents, **update))
            with self.assertRaises(ValueError):
                load_art(self.version, self.catalog)
        np.savez(self.bank, **self.contents)
        with self.assertRaises(ValueError):
            load_art(self.version, dict(self.catalog, B=True))
        self.write("backups", dict(units={"b": dict(charId="a", name="B")}))
        with self.assertRaises(ValueError):
            load_art(self.version, self.catalog)
