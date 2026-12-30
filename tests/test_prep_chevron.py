"""A one-frame direction mark needs a distinct source of corroboration."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

import cv2
import numpy as np

from vodpipe import prep_chevron as rule
from vodpipe import prep_chevron_probe as probe
from vodpipe.prep_compass import corners


def diamond(cell, index, boss=False, stroke=8, one=False):
    img = np.zeros((720, 1280, 3), np.uint8)
    coords = np.array(corners(cell, boss))
    cv2.polylines(img, [np.rint(coords).astype("i")], True, (255, 255, 255), 2)
    point = coords[index]
    shift = np.array([(-17, 0), (0, -17), (17, 0), (0, 17)])[index]
    a = tuple(np.rint(point+shift).astype("i"))
    for d in ([1] if one else [1, -1]):
        delta = coords[(index+d) % 4]-point
        b = tuple(np.rint(point+shift+delta*40/max(abs(delta))).astype("i"))
        cv2.line(img, a, b, (240, 250, 255), stroke)
    return img


class ChevronTests(unittest.TestCase):
    def setUp(self):
        self.cell = "6,10"
        self.cue = dict(prompts=[], arrows=[], facing=None, dest=self.cell, conflict=False)
        self.q = dict(id="drag", action="move", dest=self.cell, t_s=2., proof=dict(drag_start=1.4))
        self.hit = probe.read_frame(diamond(self.cell, 2), self.cell)
        self.idle = probe.read_frame(diamond(self.cell, 2, stroke=1), self.cell)
        self.frames = [dict(self.idle, t=1.80), dict(self.hit, t=1.90), dict(self.hit, t=1.94)]
        self.pointer = dict(x=820, y=355, score=.76, margin=.32, gray=.48)

    def infer(self, frames=None, anchors=()):
        return rule.infer(self.q, self.cell, 3, False, self.cue, self.frames if frames is None else frames,
                          list(anchors), 2.5)

    def test_synthetic_arms_at_edges_and_on_both_projections(self):
        for i, side in enumerate(("左", "上", "右", "下")):
            for cell, boss in (("7,12", False), ("2,9", True)):
                result = probe.read_frame(diamond(cell, i, boss), cell, boss)
                self.assertEqual(rule._read(result)[0], side)
        self.assertIsNone(rule._read(self.idle))
        self.assertIsNone(rule._read(probe.read_frame(diamond(self.cell, 2, one=True), self.cell)))
        self.assertIsNone(rule._read(probe.read_frame(np.full((720, 1280, 3), 255, np.uint8), self.cell)))

    def test_double_mark_needs_timing_and_direction_agreement(self):
        self.assertEqual(self.infer()["method"], "chevron")
        self.assertIsNone(self.infer(self.frames[::-1]))
        self.frames[-1]["t"] = 2.2
        self.assertIsNone(self.infer())
        self.frames[-1] = dict(probe.read_frame(diamond(self.cell, 1), self.cell), t=1.94)
        self.assertIsNone(self.infer())

    def test_single_mark_requires_independent_pointing_or_landing(self):
        self.frames.pop(1)
        self.assertIsNone(self.infer())
        last = self.frames[-1]
        last["pointer"] = self.pointer
        self.assertEqual(self.infer()["method"], "pointer")
        for bad in (dict(y=522), dict(x=425), dict(score=.43), dict(margin=.01)):
            last["pointer"] = dict(self.pointer, **bad)
            self.assertIsNone(self.infer())
        self.frames[0]["corners"] = [[0., 0., 0, 0]]*4
        last["pointer"] = self.pointer
        self.assertIsNone(self.infer())

    def test_orange_fallback_needs_consistent_tier_and_strong_repeated_arms(self):
        self.frames = [dict(self.idle, t=t) for t in (1.8, 1.9, 2.)]
        vote = dict(top="右", score=.80, gap=.60, arms=[18, 21], pixels=65, offset=[1, 2], passed=True)
        anchors = [dict(t=t, a=vote, p=[3, 550, .91, False]) for t in (2.1, 2.14, 2.2)]
        self.assertEqual(self.infer(anchors=anchors)["method"], "orange")
        anchors[1]["p"][0] = 4
        self.assertIsNone(self.infer(anchors=anchors))
        anchors[1]["p"][0] = 3
        anchors[-1]["a"] = dict(vote, top="下")
        self.assertIsNone(self.infer(anchors=anchors))

    def test_conflicting_wedge_marks_the_instance_for_review(self):
        self.cue.update(facing="上", arrows=[[2.1, "上"], [2.14, "上"]])
        self.assertTrue(self.infer()["conflict"])
        step, unit = self.play(prior="上")
        self.assertIsNone(step["facing"])
        self.assertNotIn("facing", unit)
        self.assertIn("direction_conflict", step["flags"])

    def play(self, prior=None):
        unit = dict(ref="C1-07", tier=3)
        book = SimpleNamespace(slots={self.cell: unit})
        step = dict(action="move", applied=True, dest=self.cell, verb="move", ref=unit["ref"], flags=[],
                    facing=prior, evidence=dict(compass=self.cue))
        reader = SimpleNamespace(contacts=[], read=lambda *args: deepcopy(self.frames))
        row = dict(round=2)
        rule.apply(reader, row, self.q, step["evidence"], step, book, 2.5)
        step["after"] = deepcopy(book.slots)
        original, evidence = rule.validate(self.q, row, step, 2.5)
        self.assertEqual(original["facing"], prior)
        self.assertTrue(evidence)
        return step, unit

    def test_only_early_zoom_votes_yield_to_both_cursor_and_diamond(self):
        self.cue.update(conflict=True, arrows=[[2.12, "上"]])
        early = dict(t=2.12, a=dict(top="上", passed=True, score=.55), p=None, mode="zoom")
        self.assertTrue(self.infer(anchors=[early])["conflict"])
        self.frames[-1]["pointer"] = self.pointer
        hit = self.infer(anchors=[early])
        self.assertFalse(hit["conflict"])
        self.assertEqual(hit["transient"]["zoom"], [2.12])
        for bad in (dict(mode="shop"), dict(t=2.15), dict(p=[3, 414, .9, False]),
                    dict(a=dict(early["a"], score=.76)), dict(a=dict(early["a"], top="下"))):
            self.assertTrue(self.infer(anchors=[dict(early, **bad)])["conflict"])
        late = dict(early, t=2.37, mode="shop", p=[3, 530, .9, False])
        self.assertTrue(self.infer(anchors=[early, late])["conflict"])
        self.frames.pop(1)
        self.assertTrue(self.infer(anchors=[early])["conflict"])

    def test_first_stationary_vote_needs_an_independent_late_arrow(self):
        self.cue.update(conflict=True, arrows=[[2.12, "上"], [2.16, "上"], [2.38, "右"]])
        self.frames[-1]["pointer"] = self.pointer
        early = dict(t=2.12, a=dict(top="上", passed=True, score=.49), p=None, mode="zoom")
        arrival = dict(early, t=2.16, p=[3, 538, .9, False], mode="shop")
        late = dict(arrival, t=2.38, a=dict(arrival["a"], top="右"))
        self.assertTrue(self.infer(anchors=[early, arrival])["conflict"])
        self.assertEqual(self.infer(anchors=[early, arrival, late])["transient"]["later"], [2.38])
        late["p"] = [2, 538, .9, False]
        self.assertTrue(self.infer(anchors=[early, arrival, late])["conflict"])

    def test_only_verified_shield_return_can_reopen_an_ambiguous_drop(self):
        aim = dict(dest=self.cell, selected="右", facing="右", prompts=[[1.9, "右"], [1.94, "右"]])
        step = dict(basis="returned_shield", dest=self.cell, settled={"plan": {}})
        hit = self.infer()
        self.assertTrue(rule._confirmed_shield(step, aim, hit))
        self.assertFalse(rule._confirmed_shield(dict(step, basis="transfer"), aim, hit))
        self.assertFalse(rule._confirmed_shield(step, dict(aim, selected="左"), hit))
        self.assertFalse(rule._confirmed_shield(step, aim, dict(hit, conflict=True)))

    def test_new_facing_follows_instance_and_review_rechecks_evidence(self):
        step, unit = self.play()
        self.assertEqual(unit["facing"], "右")
        self.assertEqual(unit["facing_basis"], "verified_release")
        step["aim_check"]["frames"].pop()
        with self.assertRaises(ValueError):
            rule.validate(self.q, dict(round=2), step, 2.5)
