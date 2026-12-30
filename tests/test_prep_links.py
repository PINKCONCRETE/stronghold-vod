import unittest

from vodpipe.prep_actions import event
from vodpipe.prep_links import explain, links, votes


def seen(name, tier=2):
    return dict(name=name, tier=tier, times=[1., 1.2], best=.83)


def sample(slot, t, name):
    return {slot: dict(t=t, passed=True, gap=.17, score=.79, high=False, tier=2, top=name)}


class MotionRecheckTests(unittest.TestCase):
    def setUp(self):
        proof = dict(aim_frames=3, name_frames=4, slot_times=dict(before=[1., 1.2], after=[2., 2.2]))
        self.drag = event("drag", .9, 1.5, 2.3, flags=["unchanged_or_obscured"],
                          name="A", origin=None, dest="6,10", proof=proof)
        self.a, self.b = "5,9", "6,10"
        self.prior = {self.a: seen("A"), self.b: seen("B")}
        self.final = {self.a: dict(name="B", t=5.), self.b: dict(name="A", t=5.)}

    def test_same_price_swap_and_cancelled_drag(self):
        q = explain(self.drag, self.prior, {self.a: seen("B"), self.b: seen("A")})
        self.assertEqual((q["kind"], q["origin"], q["other"]), ("swap", self.a, "B"))
        q = explain(self.drag, self.prior, self.prior, self.final)
        self.assertEqual(q["kind"], "unchanged")
        self.assertIsNone(q["opening"])
        self.assertIsNone(self.drag["intent"])

    def test_two_same_names_never_identify_a_unique_copy(self):
        before = {**self.prior, "h1": seen("A")}
        after = {self.b: seen("A")}
        self.assertIsNone(explain(self.drag, before, after))
        self.assertIsNone(explain(self.drag, self.prior, {**after, "h1": seen("A")}))
        self.assertIsNone(explain(self.drag, self.prior, {self.b: seen("A", 3)}))
        self.assertIsNone(explain(dict(self.drag, origin="h8"), self.prior, self.prior))

    def test_late_endpoint_never_turns_into_a_decision(self):
        q = explain(self.drag, self.prior, {}, self.final)
        self.assertEqual((q["kind"], q["opening"]["t"]), ("end_swap", 5.))
        other = dict(action="move", origin="h0", name="C", dest=self.a)
        self.assertIsNone(explain(self.drag, self.prior, {}, self.final, [other]))
        self.assertIsNone(explain(self.drag, self.prior, {}, self.final, [dict(other, dest="h1", name=None)]))

    def test_ambiguous_moves_preserve_mismatch_and_contradictory_votes(self):
        q = dict(self.drag, action="move", origin=self.a, name=None)
        self.assertEqual(explain(q, self.prior, {self.b: seen("A")})["name"], "A")
        self.assertEqual(explain(q, self.prior, {self.b: seen("C")})["kind"], "conflict")
        self.assertEqual(explain(q, self.prior, {})["kind"], "origin")
        self.assertFalse(votes({1.: sample("a", 1., "A"), 1.2: sample("a", 1.2, "C")}, [1., 1.2]))
        with self.assertRaises(ValueError):
            votes({1.: sample("a", 1.1, "A")}, [1.])

    def test_no_opening_link_from_unreliable_or_combat_only_observation(self):
        row = dict(game=1, round=2, source="a", board_key="b", t=4., actions=[self.drag])
        frames = [dict(t=t, hits={}) for t in (1., 1.2, 2., 2.2)]
        cell = dict(cell=self.b, name="A", kind="operator", review=False)
        shot = dict(game=1, round=2, source="a", key="b", t=4., cells=[cell], opening_warning=False)
        self.assertEqual(next(links(row, frames, shot))["kind"], "end_match")
        self.assertFalse(list(links(row, frames, dict(shot, opening_warning=True))))
        for prop in ("review", "combat_only"):
            self.assertFalse(list(links(row, frames, dict(shot, cells=[dict(cell, **{prop: True})]))))
        with self.assertRaises(ValueError):
            list(links(row, frames, dict(shot, key="wrong")))
