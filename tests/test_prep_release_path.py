"""Synthetic cursor paths and adversarial colours. No recorded frames."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import numpy as np

from vodpipe import prep_chevron, prep_release_path as path


def frame(t, visible=True):
    return dict(t=t, s=[[0., 0., 0.] for _ in range(4)], corners=[[.71 if visible else 0.] for _ in range(4)])


def anchor(t, side="右"):
    return dict(t=t, p=[3, 620, .93, False], mode="shop",
                a=dict(top=side, passed=False, score=.23, gap=.20, pixels=19, offset=[1, 2], arms=[3, 6]))


class ReleasePathTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(id="q", action="move", t_s=2., dest="5,10", proof=dict(drag_start=1.4))
        self.cue = dict(dest=self.q["dest"], prompts=[], arrows=[], facing=None, conflict=False)
        self.frames = [frame(1.90), frame(1.93), frame(1.97), frame(2., False)]
        self.anchors = [anchor(t) for t in (2.17, 2.20, 2.23, 2.28, 2.37)]
        self.samples = [dict(t=f["t"], point=dict(x=640+x, y=380, score=.78, margin=.38, gray=.53))
                        for f, x in zip(self.frames, [-9, 14, 63, 98])]

    def read(self):
        args = (self.q, "5,10", 3, False, self.cue, self.frames, self.anchors, 2.5)
        orig = prep_chevron.infer(*args)
        plan = path.plan(*args, orig, self.cue["facing"])
        return path.resolve(self.samples, "5,10", False, self.cue, self.anchors, orig, *plan)

    def test_pointer_needs_moving_outline_boundary_and_matching_wedge(self):
        self.assertEqual(self.read()["side"], "右")
        self.samples[-1]["point"]["x"] -= 34
        self.assertIsNone(self.read())
        self.samples[-1]["point"]["x"] += 34
        self.anchors[2]["a"]["top"] = "左"
        self.assertIsNone(self.read())
        self.anchors[2]["a"]["top"] = "右"
        self.frames[-1] = frame(2.)
        self.assertIsNone(self.read())

    def test_reflection_uses_screen_direction(self):
        for sample in self.samples:
            sample["point"]["x"] = 1280-sample["point"]["x"]
        self.assertIsNone(self.read())
        for a in self.anchors:
            a["a"]["top"] = "左"
        self.assertEqual(self.read()["side"], "左")
        self.samples[-1]["point"]["y"] += 150
        self.assertIsNone(self.read())

    def test_reject_shift_tier_change_gap_or_other_motion(self):
        for key, value in (("dest", "4,10"), ("flags", ["aim_conflict"]), ("t_s", 1.91)):
            self.q[key] = value
            self.assertIsNone(self.read())
            self.setUp()
        for field, val in [(0, 6), (1, 640), (2, .7), (3, True)]:
            self.anchors[0]["p"][field] = val
            self.assertIsNone(self.read())
            self.setUp()
        self.cue["arrows"] = [[2.23, "左"]]
        self.assertIsNone(self.read())
        self.cue["arrows"] = []
        self.samples[1]["t"] += .03
        self.assertIsNone(self.read())

    def conflict(self):
        for f in self.frames[:3]:
            f["s"][2] = [.9, .93, .95]
            f["pointer"] = dict(x=782, y=357, score=.75, margin=.28, gray=.64)
        self.cue.update(arrows=[[2.17, "上"]], conflict=True)
        self.anchors[0]["a"].update(top="上", passed=True, pixels=91, arms=[18, 16], score=.59, gap=.32)
        self.samples = [dict(t=2.17, ink=dict(total=100, count=91, saturated=0, bright=0, median=171))]

    def test_glow_veto_requires_colour_geometry_cursor_and_repeated_chevron(self):
        self.conflict()
        self.assertEqual(self.read()["faded"], [2.17])
        for key, value in (("bright", 6), ("median", 219), ("saturated", 57), ("count", 93), ("total", 130)):
            ink = self.samples[0]["ink"].copy()
            self.samples[0]["ink"][key] = value
            self.assertIsNone(self.read())
            self.samples[0]["ink"] = ink
        self.frames[1]["pointer"]["x"] = 481
        self.assertIsNone(self.read())
        self.conflict()
        self.frames[1]["s"][2] = [0., 0., 0.]
        self.assertIsNone(self.read())

    def test_zoom_must_repeat_on_the_same_plate(self):
        self.conflict()
        zoom = dict(deepcopy(self.anchors[0]), p=None, mode="zoom", t=2.14)
        self.anchors.insert(0, zoom)
        self.cue["arrows"].insert(0, [2.14, "上"])
        self.assertEqual(self.read()["side"], "右")
        zoom["a"]["offset"] = [-7, -2]
        self.assertIsNone(self.read())
        self.conflict()
        self.anchors[0]["a"]["score"] = .83
        self.assertIsNone(self.read())

    def test_colour_reader_uses_the_original_wedge(self):
        image = np.full((720, 1280, 3), (0, 145, 239), np.uint8)
        ink = path._ink(image, "5,10", self.anchors[0])
        self.assertGreater(ink["bright"], 60)
        self.assertEqual(ink["count"], ink["total"])
        self.assertFalse(path._faded(self.anchors[0]["a"], ink))

    def test_follow_and_review_agree_on_prior_and_reject_changed_evidence(self):
        self.conflict()
        self.cue.update(facing="上", conflict=False)
        book = SimpleNamespace(slots={"5,10": dict(ref="C", tier=3, facing="上")})
        step = dict(action="move", applied=True, dest="5,10", verb="move", ref="C", flags=[],
                    facing="上", evidence=dict(compass=self.cue))
        contacts = [dict(t=v["t"], mode="shop", slots={"5,10": v["p"]}, arrows={"5,10": v["a"]},
                         uses=[["q", "after"]]) for v in self.anchors]
        reader = SimpleNamespace(read=lambda *a: self.frames, contacts=contacts)
        row = dict(round=2)
        with patch.object(path, "read", return_value=self.samples):
            prep_chevron.apply(reader, row, self.q, step["evidence"], step, book, 2.5)
        step["after"] = book.slots
        self.assertEqual(step["facing"], "右")
        prior, evidence = prep_chevron.validate(self.q, row, step, 2.5)
        self.assertEqual(prior["facing"], "上")
        self.assertIn(2.17, [v[1] for v in evidence])
        step["aim_check"]["samples"][0]["ink"]["median"] = 230
        with self.assertRaises(ValueError):
            prep_chevron.validate(self.q, row, step, 2.5)
