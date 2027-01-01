"""No game icons, operator art, video, fonts or OCR weights are needed."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

import cv2
import numpy as np

from vodpipe import item_icons, shop_portraits
from vodpipe.shop_icons import from_catalog
from vodpipe.shop_titles import ShopTitles
from vodpipe.vision import Studio


def noise(shape, seed):
    return np.random.default_rng(seed).integers(0, 256, shape, dtype=np.uint8)


def alpha_icon(seed):
    rgba = noise((160, 160, 4), seed)
    y, x = np.ogrid[-80:80, -80:80]
    rgba[:, :, -1] = np.where((x ** 2 + y ** 2) < 72 ** 2, 255, 0)
    return rgba


def render_item(icon):
    frame = np.zeros((222, 174, 3), np.uint8)
    y, x = item_icons.GRID
    frame[100 + y, 85 + x] = item_icons.sample_icon(icon)[1]
    return frame


class ArtworkTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def save(self, key, image):
        path = self.folder / (key + ".png")
        path.write_bytes(cv2.imencode(".png", image)[1].tobytes())
        return path

    def test_workbench_passes_optional_font_to_each_shop_reader(self):
        from vodpipe.desk_jobs import Presets

        for leaf in ("studio_frame.py", "poses.npz", "manifest.json", "cues.npz", "chess.json", "ui font.ttf"):
            (self.folder / leaf).touch()
        paths = dict.fromkeys(("studio", "board", "controls", "version"), self.folder)
        paths["cues"] = self.folder / "cues.npz"
        jobs = [dict(game=1, round=2)]
        for enabled in (False, True):
            if enabled:
                paths["font"] = self.folder / "ui font.ttf"
            with mock.patch("vodpipe.desk_jobs.Library") as library:
                library.return_value.listing.return_value = []
                presets = Presets(self.folder, None, paths)
            for mode in ("shop", "full"):
                stages = dict((cmd[0], cmd) for _, cmd in presets.stages(self.folder, jobs, mode, presets.default))
                wanted = {"scan", "prep-trace", "prep-ledger"} if mode == "full" else {"scan"}
                self.assertTrue(wanted.issubset(stages))
                for step, cmd in stages.items():
                    self.assertEqual(cmd.count("--shop-font"), int(enabled and step in wanted))
                    if "--shop-font" in cmd:
                        self.assertEqual(cmd[cmd.index("--shop-font") + 1], paths["font"].resolve())
                        self.assertIn("--templates-only", cmd)

    def test_catalog_resolves_unique_items_only_and_keeps_negative_examples(self):
        names = ("a", "b", "c", "missing")
        files = {k: self.save(k, alpha_icon(i)).name for i, k in enumerate(names)}
        (self.folder / "corrupt.png").write_bytes(b"bad")
        files["bad"] = "corrupt.png"
        records = {k: dict(name=k, iconId=k) for k in names[:3]}
        records.update(clash=dict(name="other", iconId="c"), gold=dict(name="rare", iconId="b", isGolden=True))
        bank = from_catalog(records, files, self.folder.joinpath, dict.fromkeys(names, True))
        self.assertEqual(bank.lookup(render_item(alpha_icon(0))), "a")
        self.assertEqual(bank.lookup(render_item(alpha_icon(1))), "b")
        self.assertEqual(set(bank.bank.labels), set(names))
        self.assertIsNone(bank.lookup(render_item(alpha_icon(2))))
        self.assertIsNone(bank.lookup(render_item(alpha_icon(3))))
        self.assertIsNone(bank.lookup(np.zeros((222, 174, 3), np.uint8)))
        self.assertIsNone(bank.lookup(np.zeros((220, 170, 3), np.uint8)))

    def test_ambiguous_art_does_not_win_and_malformed_index_is_rejected(self):
        art = alpha_icon(7)
        samples = np.stack([item_icons.sample_icon(art)] * 2)
        bank = item_icons.ItemIcons(["a", "b"], samples)
        self.assertIsNone(bank.match(render_item(art), 87, 97, 1.))
        self.assertIsNone(bank.match(render_item(art), 2, 3, 1.))
        with self.assertRaises(ValueError):
            item_icons.ItemIcons(["a", "a"], samples)
        with self.assertRaises(ValueError):
            item_icons.ItemIcons(["a", "b"], samples[..., :2])

    def test_skin_variants_of_one_name_do_not_compete_for_margin(self):
        a, b = [noise((360, 180, 4), seed) for seed in (10, 11)]
        a[:, :, 3] = b[:, :, 3] = 255
        first, second = self.save("one", a), self.save("two", b)
        poses = shop_portraits.ShopPortraits([("A", first), ("A", first), ("B", second)])
        card = np.zeros((222, 174, 3), np.uint8)
        card[shop_portraits.Y[0], shop_portraits.X[0]] = shop_portraits.sample(a)
        self.assertEqual(poses.lookup(card), "A")
        ambiguous = shop_portraits.ShopPortraits([("A", first), ("B", first)])
        self.assertIsNone(ambiguous.lookup(card))
        self.assertIsNone(shop_portraits.ShopPortraits([("A", first)]).lookup(card))
        self.assertIsNone(poses.lookup(card[:200]))

    def test_name_lengths_background_polarity_and_ambiguous_titles(self):
        a, b = [noise((17, width), width).astype(np.float32) for width in (20, 29)]
        with mock.patch("vodpipe.shop_titles.render", return_value=[("AB", a), ("XYZ", b)]):
            bank = ShopTitles(None, ())
        card = np.full((222, 174, 3), 240, np.uint8)
        self.assertIsNone(bank.lookup(card))
        for name, tile in (("AB", a), ("XYZ", b)):
            for pixels in (tile, 255 - tile):
                card.fill(16)
                card[173:190, 43:43+2*tile.shape[1]:2] = pixels[:, :, None]
                self.assertEqual(bank.lookup(card), name)
        with mock.patch("vodpipe.shop_titles.render", return_value=[("ABC", b), ("ABD", b)]):
            self.assertIsNone(ShopTitles(None, ()).lookup(card))
        self.assertIsNone(bank.lookup(card[8:]))

    def test_similar_titles_require_evidence_in_the_last_glyph(self):
        # A high-contrast prefix makes the full-title margin small. Only the
        # final glyph can tell the two blacksmith items apart.
        a = noise((17, 42), 101).astype(np.float32)
        a[:, -11:] = 100 + noise((17, 11), 102) // 3
        b = a.copy()
        b[:, -11:] = 100 + noise((17, 11), 103) // 3
        card = np.full((222, 174, 3), 120, np.uint8)
        card[172:189, 44:128:2] = a[:, :, None]
        with mock.patch("vodpipe.shop_titles.render", return_value=[("ABCDE", a), ("ABCDF", b)]):
            titles = ShopTitles(None, ())
        best, _ = titles._scores(card[:, :, 0], slice(168, 177))
        self.assertTrue(.03 <= best[0] - best[1] < .065)
        self.assertEqual(titles.lookup(card), "ABCDE")
        with mock.patch("vodpipe.shop_titles.render", return_value=[("ABCDE", a), ("XBCDF", b)]):
            self.assertIsNone(ShopTitles(None, ()).lookup(card))
        card[172:189, 106:128] = 120
        self.assertIsNone(titles.lookup(card))

    def test_auxiliary_sources_only_fill_misses_before_ocr(self):
        studio = Studio.__new__(Studio)
        studio.labels = None
        studio.stats = Counter()
        studio.ocr = False
        studio.sf = SimpleNamespace(match=lambda cards: ["known", None, None, None, None])
        def bank(code):
            return SimpleNamespace(lookup=lambda c: code if c in ("known", code) else None)
        studio.item_cards, studio.skin_cards, studio.title_cards = map(bank, ("hammer", "face", "letters"))
        readings = studio.cards(["known", "hammer", "face", "letters", None], [np.zeros((2, 2))] * 5)
        self.assertEqual(readings, [("known", "template"), ("hammer", "item_template"),
                                    ("face", "skin_template"), ("letters", "title_template"), (None, "unknown")])
