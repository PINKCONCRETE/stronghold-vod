import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from vodpipe.prep_bridges import score, supported
from vodpipe.prep_compass import SIDES, corners, measure, pick
from vodpipe.prep_contacts import schedule
from vodpipe.prep_exits import requests
from vodpipe.prep_gaps import folded_slots, press_glow
from vodpipe.prep_letters import LETTER, match
from vodpipe.prep_paths import _view, compass, evidence, stable
from vodpipe.prep_spots import adjacent, ranks, split


class FoldedPickupTests(unittest.TestCase):
    def setUp(self):
        self.control = {"rest", "ready", "folded"}
        self.ui = SimpleNamespace(bank=SimpleNamespace(hit=lambda _, key: key in self.control),
                                  refs={"back": np.zeros((6, 6), np.uint8)})
        self.img = np.zeros((720, 1280, 3), np.uint8)
        self.img[570:638, 520:995] = (210, 224, 95)
        self.q = dict(action="drag", t_s=4.5, name="A", proof=dict(drag_start=4., name_frames=2))

    def probe(self, t=3.88, score=.2, ranks=False, **kwargs):
        with patch("vodpipe.prep_gaps.standings", return_value=ranks), \
                patch("vodpipe.prep_gaps._score", return_value=score):
            return press_glow(self.img, self.ui, dict(self.q, **kwargs), t)

    def test_only_last_illuminated_pickup(self):
        self.assertEqual(self.probe(), dict(t=3.88, levels=[0]*4+[100]*5+[0]))
        for t in (3.78, 3.95, 4.01):
            self.assertIsNone(self.probe(t=t))
        self.assertIsNone(self.probe(name=None))
        self.assertIsNone(self.probe(proof=dict(drag_start=4., name_frames=1)))
        self.assertIsNone(self.probe(action="item_drag"))

    def test_spectator_and_other_screens_are_still_cuts(self):
        self.assertIsNone(self.probe(score=.9))
        self.assertIsNone(self.probe(ranks=True))
        self.control.add("battle")
        self.assertIsNone(self.probe())
        self.control.difference_update(("battle", "ready"))
        self.assertIsNone(self.probe())

    def test_cyan_requires_correct_spatial_distribution(self):
        self.img[570:638, 140:1090] = (210, 224, 95)
        self.assertIsNone(self.probe())
        self.img[570:638, 140:1090] = 0
        self.img[570:638, 805:995] = (210, 224, 95)
        self.assertIsNone(self.probe())
        self.img[570:638, 520:995] = (210, 224, 220)
        self.assertIsNone(self.probe())


def tile(t, name="A", quality=.86):
    return dict(slot="h0", tier=2, high=False, t=t, passed=True, top=name, score=quality, gap=.3)


def frame(t, side="before", tier=2, mode="shop"):
    return dict(t=t, uses=[["k", side]], mode=mode, slots={"h0": [tier, 200, .96, False]})


def outline(selected=()):
    img = np.zeros((720, 1280), np.uint8)
    vertices = np.rint(corners("5,10")).astype(np.int32)
    cv2.polylines(img, [vertices], True, 1, 2)
    for i in selected:
        shift = np.array([(-20, 0), (0, -20), (20, 0), (0, 20)][i], np.int32)
        for j in ((i-1) % 4, (i+1) % 4):
            tip = vertices[i]+shift
            cv2.line(img, tip, tip+np.rint(.28*(vertices[j]-vertices[i])).astype(np.int32), 1, 6)
    return img


class ContactTests(unittest.TestCase):
    def setUp(self):
        self.drag = dict(t_s=3., action="drag", id="k", dest="5,10",
                         proof=dict(drag_start=2.5, right=["5,10"]))
        self.row = dict(start=1., t=5., actions=[self.drag], automatic=[])

    def test_windows_stop_at_next_action_and_previous_release(self):
        self.row["actions"] = [dict(id="a", t_s=2.25, action="buy"), self.drag,
                               dict(id="b", t_s=3.24, action="reward")]
        plan = [(self.row["start"]+dt/1000, side, places)
                for dt, k, side, places in schedule(self.row) if k == "k"]
        self.assertEqual({s for _, s, _ in plan}, {"before", "after"})
        for t, side, places in plan:
            self.assertEqual(places, ["5,10"])
            self.assertTrue(2.32 < t < 2.5 if side == "before" else 3. < t < 3.21)

    def test_dialog_resample_cannot_extend_into_second_seller(self):
        def sale(i, a, z):
            return dict(action="sell", t_s=z, id=i, flags=["shared_income"], proof=dict(panels=[a, z]))
        self.row["actions"] = [sale("a", 1.9, 2.), sale("b", 2.34, 2.45)]
        plan = list(requests(self.row))
        samples = [t for t, q, side in plan if side == "after" and q["id"] == "a"]
        self.assertGreaterEqual(len(samples), 2)
        self.assertLess(max(samples), 2.34)

    def test_vote_times_are_distinct_and_on_correct_side_of_drag(self):
        self.assertFalse(stable([2., 2.]))
        self.assertFalse(stable([1., 1.9]))
        span = [frame(2.1), frame(2.2), frame(2.4)]
        a = evidence(self.row, span, [tile(2.2), tile(2.4)], [dict(id="k", changes={})])
        self.assertEqual(a["k"]["before"]["names"]["h0"]["name"], "A")
        for bad in ([frame(2.2), frame(2.2)], [frame(2.65)], [frame(2., "after")]):
            with self.assertRaises(ValueError):
                split(self.row, bad)
        with self.assertRaises(ValueError):
            evidence(self.row, span, [tile(2.2), tile(2.2)], [])
        with self.assertRaises(ValueError):
            evidence(self.row, span, [], [])
        with self.assertRaises(ValueError):
            evidence(self.row, span, [tile(2.3)], [dict(id="k", changes={})])

    def test_gap_and_ambiguous_slots(self):
        a = [frame(2.1), frame(2.2, mode="gap"), frame(2.3), frame(2.4)]
        self.assertEqual(adjacent(a, "before"), a[-2:])
        self.assertEqual(adjacent(a, "after"), a[:1])
        self.assertEqual(ranks([frame(2.), frame(2.1, tier=3)]), {})
        self.assertFalse(_view(a[-2:], {2.3: [tile(2.3)], 2.4: [tile(2.4, "B")]})["names"])
        with self.assertRaises(ValueError):
            _view([frame(2., tier=3)], {2.: [tile(2.)]})

    def test_synthetic_diamond_edges_distinguish_all_directions(self):
        self.assertIsNone(pick(measure(outline(), "5,10")))
        for i, direction in enumerate(SIDES):
            self.assertEqual(pick(measure(outline([i]), "5,10")), direction)
        self.assertIsNone(pick([(1., .88, 0, 0), (1., .81, 0, 0)]*2))
        self.assertIsNone(pick([(0., .95, 0, 0)] + [(0., .1, 0, 0)]*3))
        with self.assertRaises(ValueError):
            corners("10,11")

    def test_disagreement_and_single_arrow_do_not_create_facing(self):
        def arrow(t, d):
            return dict(mode="shop", t=t, arrows={"5,10": dict(passed=True, top=d)})
        def result(post, release=None):
            return compass(self.drag, [], post, release or {})
        self.assertIsNone(result([arrow(3.1, "上")])["facing"])
        self.assertIsNone(result([arrow(3.1, "上"), dict(mode="gap"), arrow(3.18, "上")])["facing"])
        self.assertEqual(result([arrow(3.1, "右"), arrow(3.2, "右")])["facing"], "右")
        self.assertIsNone(result([arrow(3.1, "右"), arrow(3.2, "上"), arrow(3.3, "上")])["facing"])
        votes = measure(outline([1]), "5,10")
        cue = {"diamond": [dict(slot="5,10", t=t, corners=votes) for t in (2.93, 2.97)]}
        self.assertTrue(result([arrow(3.1, "下")], cue)["conflict"])
        self.assertIsNone(result([arrow(3.1, "下")], cue)["facing"])

    def test_folded_shop_has_its_own_geometry(self):
        hits = {174: [(616, 2, .86)], 357: [(616, 5, .9)], 527: [(150, 1, .76), (170, 2, .96)],
                439: [(616, 3, .91)]}
        with patch("vodpipe.prep_gaps._rank_hits", side_effect=lambda _, r, y, h: hits.get(y, [])):
            slots = folded_slots(np.zeros((720, 1280, 3), np.uint8), None)
        self.assertEqual(set(slots), {"5,12", "5,9", "h0"})
        self.assertTrue(slots["5,9"][3])

    def test_single_glyph_rejects_a_longer_word(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        img[215:239, 75:99] = LETTER[..., None]
        self.assertGreater(match(img), .95)
        img[222:231, 112:116] = 255
        self.assertEqual(match(img), 0.)

    def test_same_tier_duplicate_is_a_negative_control_across_battle(self):
        rng = np.random.default_rng(4242)
        sprite, rival = [rng.integers(0, 255, (40, 36, 3), dtype=np.uint8) for i in range(2)]
        a = [{"5,9": sprite, "6,9": rival}]*2
        self.assertTrue(supported(score("5,9", a, a)))
        other = [{"5,9": sprite, "6,9": sprite}]*2
        self.assertFalse(supported(score("5,9", a, other)))
