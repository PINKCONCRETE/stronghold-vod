"""Cross-check item identities at every occupied shelf position."""
import unittest

import numpy as np

from vodpipe.prep_shelf_still import confirm, match


class ShelfStillTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = [1., 1.1, 1.2], [1.6, 1.7, 1.8]
        self.old = [None, 3, 3, None, 4]
        self.info = dict(before=self.a, after=self.b, left=self.old, right=list(self.old),
                         origin="t1", layout=506)
        rng = np.random.default_rng(781)
        images = rng.integers(0, 256, (5, 40, 36, 3), np.uint8)
        self.icons = {t: images.copy() for t in self.a+self.b}

    def run_match(self):
        return match(self.icons, self.old, self.a, self.b, 1)

    def test_outline_requires_all_six_reads_and_matching_equipment_counts(self):
        run = self.run_match()
        for row in run["scores"]:
            row[1] = [.855, 22.]
        run["edges"] = [[.91, .93, .44] for _ in range(6)]
        def shots(times):
            return [dict(t=t, units={"h3": dict(tier=3, high=False, count=1)}) for t in times]
        data = dict(before=shots(self.a), after=shots(self.b), icon_run=run)
        self.assertTrue(confirm(data, self.info, None)["outline"])
        for shot in data["before"][:2]:
            shot["units"]["h3"]["count"] = None
        self.assertIsNone(confirm(data, self.info, None))
        data["before"] = shots(self.a)
        data["after"][-1]["units"]["h3"]["count"] = 2
        self.assertIsNone(confirm(data, self.info, None))
        data["after"] = shots(self.b)
        run["edges"][-1][-1] = .80
        self.assertIsNone(confirm(data, self.info, None))
        run["edges"].pop()
        self.assertIsNone(confirm(data, self.info, None))

    def test_skips_a_single_early_occlusion(self):
        self.icons[1.][1] = 0
        run = self.run_match()
        self.assertEqual(confirm(dict(icon_run=run), self.info, None),
                         dict(before=[1.1, 1.2], after=self.b))
        self.icons[1.6][1] = 0
        self.assertIsNone(self.run_match())

    def test_same_tier_exchange_and_unrelated_change_rejected(self):
        for t in self.b:
            self.icons[t][[1, 2]] = self.icons[t][[2, 1]]
        self.assertIsNone(self.run_match())
        for t in self.b:
            self.icons[t][[1, 2]] = self.icons[t][[2, 1]]
            self.icons[t][4] = self.icons[t][2]
        self.assertIsNone(self.run_match())

    def test_no_inference_from_a_flat_crop(self):
        for frame in self.icons.values():
            frame[1] = 30
        self.assertIsNone(self.run_match())

    def test_require_repeated_times_and_every_cross_match(self):
        run = self.run_match()
        self.assertTrue(confirm(dict(icon_run=run), self.info, None))
        for key, bad in (("before", [1.1, 1.1]), ("after", [1.6, 1.7, 1.9]),
                         ("scores", run["scores"][:-1])):
            self.assertIsNone(confirm(dict(icon_run=dict(run, **{key: bad})), self.info, None))
        run["scores"][3][2][0] = .71
        self.assertIsNone(confirm(dict(icon_run=run), self.info, None))

    def test_hover_needs_unchanged_equipment_and_same_unit(self):
        def samples(stamps, count, x=544):
            return [dict(t=t, units={"h1": dict(tier=3, high=False, x=x, count=count)}) for t in stamps]
        data = dict(before=samples(self.a, 1), after=samples(self.b, 1), icon_run=self.run_match())
        hover = dict(slot="h1", pocket=1)
        self.assertTrue(confirm(data, self.info, hover))
        for bad in (samples(self.b, 2), samples(self.b, 1, 562), samples(self.b[1:], 1)):
            self.assertIsNone(confirm(dict(data, after=bad), self.info, hover))
        self.info["right"][1] = None
        self.assertIsNone(confirm(data, self.info, hover))
