import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from vodpipe.prep_band import read_band, resolve as band
from vodpipe.prep_choices import observe, read_templates, resolve, title
from vodpipe.prep_gym import decision


def panel(t, confirm=None, mark=None, kind="bounty"):
    return dict(t=t, panel=kind, confirm=[] if confirm is None else [[confirm, .98]],
                marked=[] if mark is None else [[mark, .74, 156]])


class DraftTests(unittest.TestCase):
    def test_hover_exit_and_auto_assignment_are_not_decisions(self):
        cases = [[panel(.1, 1), panel(.2, 1), panel(.3), panel(.4)],
                 [panel(.1), panel(.2, mark=1), panel(.3, mark=1)],
                 [panel(.1, 1), panel(.2, 1), panel(2., mark=1), panel(2.1, mark=1)],
                 [panel(.1, 1), panel(.2, 1), panel(.3, 3), panel(.4, mark=1), panel(.5, mark=1)],
                 [panel(.1, 1), panel(.2, 1), panel(.3, mark=1), panel(.4, mark=1), panel(.5, mark=5)],
                 [panel(.1, 1), panel(.2, 1), panel(.3, mark=1), panel(.4, mark=1, kind="store")]]
        for rows in cases:
            q = resolve(rows)
            self.assertEqual(q["action"], "choice_window")
            self.assertIsNone(decision(q))

    def test_latest_matching_confirmation_wins_without_guessing_server_index(self):
        rows = [panel(.1, 0), panel(.2, 0), panel(.3, 2), panel(.4, 2),
                panel(.5, 1), panel(.6, 1), panel(.7, 1, 1), panel(.8, mark=1)]
        q = resolve(rows)
        self.assertEqual((q["intent"], q["screen_slot"], q["t_s"]), ("g.choice", 1, .6))
        self.assertEqual(q["proof"]["browsed"], [0, 1, 2])
        projected = decision(q)
        self.assertEqual(projected["intent"], {"t": "g.choice"})
        self.assertEqual(projected["missing"], ["idx"])
        self.assertEqual(projected["observed"]["screen_slot"], 1)
        self.assertIn("verify_draft_order", q["flags"])
        with self.assertRaises(ValueError):
            resolve(rows[::-1])

    def test_header_confirmation_and_teal_rim_not_solid_or_other_portrait(self):
        rng = np.random.default_rng(3)
        pack = {k: rng.integers(0, 256, shape, np.uint8) for k, shape in
                dict(bounty=(38, 141), tactic=(38, 141), store=(38, 141), confirm=(32, 88)).items()}
        base = np.zeros((720, 1280, 3), np.uint8)
        self.assertIsNone(observe(base, 1., pack))
        base[24:62, 205:346] = pack["bounty"][:, :, None]
        base[566:598, 599:687] = pack["confirm"][:, :, None]
        cv2.circle(base, (453, 150), 18, (166, 191, 70), -1)
        cv2.circle(base, (730, 400), 17, (166, 191, 70), 2)
        cv2.circle(base, (1007, 156), 17, (205, 205, 205), 2)
        obs = observe(base, 2., pack)
        self.assertEqual([v[0] for v in obs["confirm"]], [4])
        self.assertEqual([v[0] for v in obs["marked"]], [4])
        with tempfile.TemporaryDirectory() as name:
            f = Path(name)/"a.npz"
            np.savez_compressed(f, **pack)
            self.assertEqual(set(read_templates(f)), set(pack))
            with self.assertRaises(ValueError):
                read_band(f)
            np.savez_compressed(f, **dict(pack, confirm=np.zeros((32, 88), np.uint8)))
            with self.assertRaises(ValueError):
                read_templates(f)

    def test_numerals_count_strokes_separately_from_text(self):
        class Reader:
            def read(self, crops):
                return [("悬赏·折射", .99) for _ in crops]
        def blocks(k):
            crop = np.full((36, 141, 3), 148, np.uint8)
            for x in range(82, 82+k*6, 6):
                crop[12:24, x:x+3] = 7
            return crop
        for n in (1, 2, 3):
            images = [(.1, blocks(n)), (.3, blocks(n))]
            word, times = title(images, Reader(), "bounty")
            self.assertEqual(word, "悬赏·折射"+"I"*n)
            self.assertEqual(times, [.1, .3])
        self.assertEqual(title([(.1, blocks(2)), (.3, blocks(3))], Reader(), "bounty"), (None, []))
        self.assertEqual(title([(.1, blocks(2)), (.3, blocks(2))], None, "bounty"), (None, []))

    def test_band_needs_preview_button_and_stable_result(self):
        before = [dict(t=t, button=True, preview=True, selected=False) for t in (1., 1.05, 1.1)]
        after = [dict(t=t, button=False, preview=False, selected=True) for t in (1.6, 1.8, 2.)]
        self.assertIsNone(band(before, "band_bonus"))
        self.assertIsNone(decision(band(after, "band_bonus")))
        self.assertIsNone(decision(band(before[:1]+after, "band_bonus")))
        q = band(before+after, None)
        self.assertEqual(decision(q)["intent"], {"t": "g.band", "bandId": "band_bonus"})
        self.assertFalse(q["flags"])
        self.assertIn("band_catalog_conflict", band(before+after, "other")["flags"])
