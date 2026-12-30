import unittest

import numpy as np

from vodpipe.io import field_id
from vodpipe.prep_choices import resolve
from vodpipe.prep_draft_titles import DraftTitles, _detail, _numeral, _render, before_pick, consensus, panel_crops
from vodpipe.prep_gym import decision
from vodpipe.prep_review import _choice


def hit(name):
    return dict(name=name, score=.8, margin=.11)


class Reader:
    patterns = {"bounty": {}}

    def read(self, panel, gray):
        return hit(str(int(gray[0, 0]))) if gray[0, 0] else None


def row(t, slot=None, mark=None):
    return dict(t=t, panel="bounty", confirm=[] if slot is None else [[slot, .98]],
                marked=[] if mark is None else [[mark, .76, 150]])


def cards(values):
    return [np.full((36, 141), i, np.uint8) for i in values]


class DraftTitleTests(unittest.TestCase):
    def test_shared_prefix_needs_a_discriminating_last_character(self):
        parts = {}
        def glyph(c):
            if c not in parts:
                a = np.random.default_rng(ord(c)).integers(0, 2, (5, 5), dtype=np.uint8)
                parts[c] = np.repeat(np.repeat(a, 3, axis=0), 3, axis=1)*255
            return parts[c], 0
        reader = DraftTitles.__new__(DraftTitles)
        names = ["甲乙丙"+s for s in ("刀", "弓", "盾")]
        bank = {n: [_detail(_render(n, p, glyph))[:, 3:124] for p in (16., 16.36, 16.53)] for n in names}
        reader.patterns = {"store": bank}
        for name in names:
            mask = _render(name, 16., glyph)
            for gray in (156-mask//2, 12+mask//2):
                match = reader.read("store", gray)
                self.assertEqual(match["name"], name)
                self.assertGreater(match["ending"], .5)
            mask[:, 52:] = 0
            self.assertIsNone(reader.read("store", 156-mask//2))
        bank[names[1]] = bank[names[0]]
        self.assertIsNone(reader.read("store", 156-_render(names[0], 16., glyph)//2))

    def test_reading_needs_agreement_over_time(self):
        self.assertIsNone(consensus([(.1, hit("A")), (.3, hit("B")), (.4, hit("A"))]))
        self.assertIsNone(consensus([(.1, hit("A")), (.1, hit("A")), (.4, hit("A"))]))
        self.assertIsNone(consensus([(.1, hit("A")), (.2, hit("A"))]))
        self.assertEqual(consensus([(.1, hit("A")), (.2, None), (.3, hit("A"))])["times"], [.1, .3])

    def test_dark_and_light_panels_and_independent_tier_marks(self):
        glyph = lambda c: (np.eye(15, dtype=np.uint8)*255, 0)
        reader = DraftTitles.__new__(DraftTitles)
        names = ["悬赏·甲乙"+n for n in ("I", "II", "III")]
        masks = {name: _render(name, 16., glyph) for name in names}
        reader.patterns = {"bounty": {k: [_detail(m)[:, 3:124]] for k, m in masks.items()}}
        for name, mask in masks.items():
            self.assertEqual(_numeral(mask), name[5:])
            for ink in (156-mask//2, 12+mask//2):
                self.assertEqual(reader.read("bounty", ink)["name"], name)
        bad = masks[names[-1]].copy()
        bad[:, 84:95] = 180
        self.assertIsNone(_numeral(bad))
        self.assertIsNone(reader.read("bounty", bad[:20]))
        self.assertIsNone(reader.read("store", bad))
        self.assertIsNone(reader.read("bounty", np.full((36, 141), 125, np.uint8)))

    def test_wrapping_and_raised_selection(self):
        glyph = lambda c: (np.eye(15, dtype=np.uint8)*255, 0)
        mask = _render("甲乙丙丁戊·悬赏", 16., glyph)
        self.assertGreater(mask[0:15].sum(), 0)
        self.assertGreater(mask[22:35].sum(), 0)
        self.assertIsNone(_render("甲"*20, 16., glyph))
        im = np.zeros((720, 1280, 3), np.uint8)
        im[157+240:173+240, 730-105:730+36] = 77
        normal, lifted = panel_crops(im, None), panel_crops(im, 4)
        self.assertEqual(sum(int(c.max()) for c in normal), 0)
        self.assertEqual([int(c.max()) for c in lifted], [0, 0, 0, 0, 77, 0])

    def test_only_earlier_unbroken_panel_can_supply_an_occluded_cell(self):
        rows = [row(t/10, 1) for t in range(1, 10)]
        frames = {q["t"]: cards([1, 2, 0 if q["t"] > .4 else 3, 1, 0, 1]) for q in rows}
        result = before_pick(Reader(), "bounty", frames, rows+[row(1., mark=1)], .9)
        self.assertEqual(result[2]["name"], "3")
        self.assertLess(max(result[2]["times"]), .5)
        self.assertIsNone(result[4])
        self.assertIsNone(before_pick(Reader(), "bounty", frames, rows[:3]+rows[5:], .9)[2])
        self.assertIsNone(before_pick(Reader(), "bounty", frames, rows[:4]+[row(.5, mark=1)]+rows[5:], .9)[2])

    def example(self, after):
        rows = [row(t, 1) for t in (.1, .2, .3)]+[row(t, mark=1) for t in (.4, .5, .6)]
        snapshots = {r["t"]: cards([2, 2, 0, 1, 0, 1]) for r in rows[:3]}
        crops = {1: [(t, np.full((36, 141, 3), after, np.uint8)) for t in (.4, .5, .6)]}
        return resolve(rows, crops, titles=Reader(), snapshots=snapshots)

    def test_duplicate_titles_are_positions_not_ids(self):
        q = self.example(2)
        self.assertEqual(q["screen_names"], ["2", "2", None, "1", None, "1"])
        self.assertEqual(q["proof"]["title_template"]["times"], [.4, .5, .6])
        self.assertEqual(q["name"], "2")
        p = decision(q)
        self.assertEqual(p["observed"]["screen_names"], q["screen_names"])
        self.assertEqual(p["intent"], {"t": "g.choice"})
        self.assertEqual(p["missing"], ["idx"])
        conflict = self.example(3)
        self.assertIsNone(conflict["name"])
        self.assertIn("draft_title_conflict", conflict["flags"])
        self.assertEqual(conflict["action"], "choice")

    def test_even_resigned_choice_must_not_backfill_future_frames(self):
        q = self.example(2)
        data = dict(event=q, source="a", start=.05, end=1., previous_key="p", trace_key="k",
                    projection=decision(q))
        row_now = dict(source="a", round=2, key="k", start=1., t=2.)
        def check():
            return _choice(dict(data, key=field_id(data)), row_now, dict(t=0., key="p"))
        self.assertEqual(check()["screen_names"], q["screen_names"])
        q["proof"]["screen_reads"][0]["times"][-1] = .4
        with self.assertRaises(ValueError):
            check()
