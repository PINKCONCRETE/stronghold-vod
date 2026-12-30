"""Bright cyan terrain must not swallow the middle of a drag."""
from copy import deepcopy
import unittest

from vodpipe.prep_actions import moves
from vodpipe.prep_drag_repair import plan, restore


def live(t):
    return dict(t=t, mode="open", drag="chess", name="A", direction=None)


def recovered(t):
    scores = dict(cyan=.71, rest=.99, ready=.94, sale=.92, range=.9, back=.28)
    return dict(live(t), panel=True, panel_scores=scores, name_score=.95)


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(mode="open", t=.9), live(1.), dict(t=1.1, mode="other"),
                     dict(t=1.2, mode="other"), live(1.3), live(1.4), dict(t=1.5, mode="open")]
        self.raw = dict(rows=self.rows)
        self.hits = [recovered(1.1), recovered(1.2)]

    def test_bridge_contiguous_frames_without_creating_two_drags(self):
        initial = deepcopy(self.raw)
        self.assertEqual(list(plan(self.rows)), [[1.1, 1.2]])
        merged = restore(self.raw, self.hits)
        action, = moves(merged["rows"])
        self.assertEqual(action["proof"]["drag_start"], 1.)
        self.assertEqual(action["proof"]["name_frames"], 5)
        self.assertEqual(self.raw, initial)

    def test_reject_true_spectator_or_no_local_bin(self):
        for key, value in (("back", .9), ("sale", .75), ("cyan", .3), ("range", .7),
                           ("ready", .1), ("rest", .47)):
            hit = recovered(1.1)
            hit["panel_scores"][key] = value
            with self.assertRaises(ValueError):
                restore(self.raw, [hit])

    def test_waiting_and_cuts_break_the_window(self):
        for j in [1, 4]:
            rows = deepcopy(self.rows)
            rows[j]["mode"] = "waiting"
            self.assertEqual(list(plan(rows)), [])
        rows = deepcopy(self.rows)
        rows[2]["t"] = 1.01
        self.assertEqual(list(plan(rows)), [])
        with self.assertRaises(ValueError):
            restore(self.raw, [recovered(1.)])

    def test_no_unrelated_injection_or_singleton(self):
        self.assertEqual(restore(self.raw, [dict(recovered(1.1), drag="item")]), self.raw)
        with self.assertRaises(ValueError):
            restore(self.raw, [dict(recovered(1.1), slots={"h0": 3})])
        with self.assertRaises(ValueError):
            restore(self.raw, self.hits+self.hits)
        self.rows[1] = dict(t=1., mode="open")
        self.rows[4] = dict(t=1.3, mode="open")
        self.assertEqual(list(plan(self.rows)), [])

    def test_tinted_range_label_can_only_extend_an_existing_drag(self):
        for h in self.hits:
            h["panel_scores"].update(rest=.99, ready=.995, sale=.99, range=.69)
        self.assertEqual(restore(self.raw, self.hits)["rows"][2:4], self.hits)
        self.rows[1]["drag"] = self.rows[4]["drag"] = "item"
        self.assertEqual(restore(self.raw, self.hits), self.raw)
        self.hits[0]["panel_scores"]["sale"] = .90
        with self.assertRaises(ValueError):
            restore(self.raw, self.hits)
