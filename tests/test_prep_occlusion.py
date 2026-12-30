"""Only one missing plaque, tied to the same gesture, may be repaired."""
from copy import deepcopy
import unittest

from vodpipe import prep_occlusion as oc
from vodpipe.prep_paths import resolve


class PlaqueTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="move", origin="h3", dest="4,11", flags=[], t_s=2.,
                      proof=dict(drag_start=1.5, aim_frames=3, name_frames=0))
        self.slots = {"h3": dict(name="A", tier=5, ref="c1"), "h0": dict(name="B", tier=3, ref="c2")}
        self.view = dict(before=dict(slots={"h3": 5}, names={}, times=[1.1, 1.2, 1.3]),
                         after=dict(slots={"4,11": 5, "h0": 3}, names={}, times=[2.2, 2.3, 2.4]),
                         compass=dict(dest="4,11", facing="右", conflict=False, agreed=True),
                         press=dict(slot="h3", times=[1.25, 1.31, 1.35]), changes={})
        self.votes = [dict(t=t, top="B", gap=.24, passed=True, score=.78,
                           plaque=[3, 140, .91, False] if t > 2 else None)
                      for t in self.view["before"]["times"]+self.view["after"]["times"]]

    def check(self, lo=1., hi=2.6):
        path = resolve(self.q, self.view, self.slots)
        return oc.confirm(self.q, self.view, self.slots, path, self.votes, lo, hi)

    def swap(self):
        self.q["name"] = "A"
        self.q["proof"]["name_frames"] = 4
        self.slots["4,11"] = self.slots.pop("h0")
        self.view["before"].update(slots={"h3": 5, "4,11": 3},
                                   names={"h3": dict(name="A"), "4,11": dict(name="B")})
        self.view["after"]["slots"].pop("h0")
        self.votes = self.votes[3:]

    def test_unrelated_unit_reappears_without_mutating_raw_view(self):
        raw = deepcopy(self.view)
        r = self.check()
        self.assertEqual((r["verb"], r["name"], r["basis"]), ("deploy", "A", "covered_plaque"))
        self.assertEqual(raw, self.view)
        step = dict(r, before=self.slots, ref="c1", after={"4,11": self.slots["h3"], "h0": self.slots["h0"]},
                    evidence=self.view)
        self.assertEqual(len(oc.validate(self.q, step, 1., 2.6)), 2)
        step["after"]["h0"] = dict(self.slots["h0"], ref="c3")
        with self.assertRaises(ValueError):
            oc.validate(self.q, step, 1., 2.6)

    def test_swapped_peer_needs_independent_return_and_label(self):
        self.swap()
        r = self.check()
        self.assertEqual((r["verb"], r["other"]), ("swap", "B"))
        self.votes[0]["plaque"] = None
        self.assertTrue(self.check())
        self.votes[1]["plaque"] = None
        self.assertIsNone(self.check())

    def test_no_swap_when_source_or_direction_is_ambiguous(self):
        self.swap()
        self.view["compass"]["agreed"] = False
        self.assertIsNone(self.check())
        self.view["compass"]["agreed"] = True
        self.view["before"]["names"].pop("4,11")
        self.assertIsNone(self.check())

    def test_reject_mismatched_or_weak_visual_anchor(self):
        for change in (dict(top="C"), dict(plaque=[4, 140, .9, False]),
                       dict(plaque=[3, 156, .9, False]), dict(plaque=[3, 140, .9, True])):
            with self.subTest(change):
                last = self.votes[-1].copy()
                self.votes[-1].update(change)
                self.assertIsNone(self.check())
                self.votes[-1] = last
        for vote in self.votes[:3]:
            vote["score"] = .62
        self.assertIsNone(self.check())

    def test_reject_different_gesture_or_timestamp(self):
        self.assertIsNone(self.check(lo=1.2))
        self.assertIsNone(self.check(hi=2.3))
        self.view["press"]["slot"] = "h4"
        self.assertIsNone(self.check())
        self.view["press"].update(slot="h3", times=[1.4, 1.45, 1.53])
        self.assertIsNone(self.check())
        self.view["press"]["times"] = [1.25, 1.31, 1.35]
        self.votes[0]["t"] = 1.07
        self.assertIsNone(self.check())
