"""Discard isolated flashes unless a complete hand transition can be reconstructed."""
from copy import deepcopy
import unittest

from vodpipe import prep_brief_move as drag
from vodpipe.prep_paths import resolve


class BriefMoveTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(start=1., t=5., actions=[], automatic=[])
        self.old = {"h6": [4, 655, .9, False], "6,11": [2, 675, .9, True]}
        self.new = {"h5": [4, 578, .9, False], "6,11": [2, 675, .9, True]}
        self.probe = dict(anchor=2., panels=[dict(t=t, local=True, detail=True) for t in (2., 2.033, 2.067)],
                          hits=[dict(t=t, x=676, y=481, score=.72, gray=.6, margin=.2)
                                for t in (1.80, 1.86, 1.93)],
                          before=[dict(t=t, slots=self.old) for t in (1.7, 1.8, 1.93)],
                          after=[dict(t=t, slots=self.new) for t in (2.2, 2.3, 2.4)])

    def test_supplement_does_not_borrow_identity_or_direction(self):
        q, view = drag.recover(self.probe)
        drag.validate(q, self.row, view)
        self.assertEqual((q["origin"], q["dest"]), ("h6", "h5"))
        self.assertIsNone(q["name"])
        self.assertFalse(resolve(q, view, {})["applied"])
        hit = resolve(q, view, {"h6": dict(name="甲", tier=4)})
        self.assertTrue(hit["applied"])
        self.assertEqual(hit["name"], "甲")
        self.assertIsNone(hit["facing"])
        self.assertIn("name_from_queue", hit["flags"])

    def test_wide_hand_coordinates_avoid_the_shop_or_item_tray(self):
        probe = self.probe
        for f in probe["before"]+probe["after"]:
            f["camera"] = "folded"
        probe["panels"][0]["light"] = [0, 0, 8, 63, 61, 94, 99, 99, 99, 36]
        self.assertIsNone(drag.recover(probe))
        for p in probe["hits"]:
            p["y"] = 580
        q, view = drag.recover(probe)
        drag.validate(q, self.row, view)
        self.assertEqual((q["origin"], q["dest"]), ("h6", "h5"))
        self.assertEqual(view["before"]["camera"], "folded")
        invalid = deepcopy(probe)
        invalid["panels"][0]["light"][7] = 21
        self.assertIsNone(drag.recover(invalid))
        probe["after"][-1].pop("camera")
        self.assertIsNone(drag.recover(probe))

    def test_two_way_badge_exchange(self):
        self.old["h5"] = [2, 578, .9, False]
        self.new["h6"] = [2, 655, .9, False]
        q, view = drag.recover(self.probe)
        hit = resolve(q, view, {"h5": dict(name="甲", tier=2), "h6": dict(name="乙", tier=4)})
        self.assertEqual((hit["name"], hit["other"]), ("乙", "甲"))
        self.assertEqual(hit["basis"], "reciprocal")

    def test_no_foreign_screen_no_single_frame_and_no_missing_press(self):
        for key in ("hits", "before", "after", "panels"):
            part = self.probe[key][:1]
            self.assertIsNone(drag.recover(dict(self.probe, **{key: part})))
        self.probe["panels"][0]["local"] = False
        self.assertIsNone(drag.recover(self.probe))

    def test_no_disappearance_or_ambiguous_third_change(self):
        self.new["h7"] = self.old["h6"]
        self.assertIsNone(drag.recover(self.probe))
        del self.new["h7"]
        self.new["h6"] = self.old["h6"]
        self.assertIsNone(drag.recover(self.probe))

    def test_stale_view_or_competing_action(self):
        q, view = drag.recover(self.probe)
        wrong = deepcopy(view)
        wrong["after"]["slots"]["h3"] = 2
        with self.assertRaises(ValueError):
            drag.validate(q, self.row, wrong)
        self.row["actions"].append(dict(t_s=2.1))
        with self.assertRaises(ValueError):
            drag.validate(q, self.row, view)

    def test_only_untracked_single_operator_bin_is_revisited(self):
        samples = [dict(t=t, drag=k) for t, k in [(1.2, "item"), (1.6, "chess"), (2., "chess"),
                                                  (2.1, "chess"), (3., "chess")]]
        self.row["actions"] = [dict(t_s=3.1, proof=dict(drag_start=2.9))]
        self.assertEqual(list(drag.isolated(self.row, samples)), [1.6])
