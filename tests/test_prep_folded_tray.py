"""Synthetic tests for the bigger shelf visible when the shop is closed."""
import unittest

import numpy as np

from vodpipe import prep_folded_icons as icons
from vodpipe import prep_folded_tray as tray
from vodpipe import prep_rack as rack


class WideShelfTests(unittest.TestCase):
    def test_reject_duplicate_ambiguous_or_foreign_cost_plaques(self):
        self.assertEqual(tray.shelf([(527, 1, .96), (884, 3, .90)]), [1, None, None, None, 3])
        for row in ([(527, 1, .92), (530, 2, .93)], [(506, 2, .99)], [(616, 4, .62)]):
            self.assertIsNone(tray.shelf(row))

    def test_only_wide_pitch_matches_enlarged_row(self):
        samples = [dict(t=t, x=825, y=489, score=.81, margin=.17, gray=.65) for t in (.78, .85, .89)]
        old = [1, 4, None, 2, 1]
        self.assertEqual(rack._pickup(527, samples, 1., old, 2)[0], 3)
        self.assertIsNone(rack._pickup(506, samples, 1., old, 2))
        self.assertIsNone(rack._pickup(527, samples, 1., old, 4))

    def test_dimming_requires_agreement_across_the_row(self):
        bright = [205]*5
        dark = [149]*5
        self.assertEqual(icons.illumination(bright, bright[:3]+dark[:2]), (1., 1.))
        self.assertEqual(icons.illumination(bright, [22]*5), (1., 1.))
        self.assertEqual(icons.illumination(dark, bright), (1/.72, 1.))
        self.assertEqual(icons.illumination(bright, dark), (1., 1/.72))

    def test_registration_suppresses_pointer_and_rejects_mostly_hidden_patch(self):
        img = np.random.default_rng(71).integers(25, 225, (720, 1280, 3), dtype=np.uint8)
        _, old = icons.capture(img, dict(score=0.))
        img[471:481, 540:549] = 255
        _, new = icons.capture(img, dict(score=.75, x=532, y=468))
        self.assertGreater(icons.match(old[0], new[0])[0], .98)
        self.assertLess(icons.match(old[1], new[0])[0], .5)
        _, obscured = icons.capture(img, dict(score=.75, x=532, y=461))
        self.assertEqual(icons.match(old[0], obscured[0]), [-1., 255.])
        patch, keep = old[0]
        keep[:, 26:] = False
        self.assertEqual(icons.match((patch, keep), new[0]), [-1., 255.])
