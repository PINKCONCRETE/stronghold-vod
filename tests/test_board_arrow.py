"""Synthetic folded-board arrows. No personal images or labels."""
import unittest
import json

import cv2
import numpy as np

from vodpipe.board_arrow import prep_pointer
from vodpipe.board_prep import locate


def tile(direction, *, high=False, textured=True, half=False, badge=False, dx=0):
    x, y, z = locate("folded", "6,10", high)
    s = .93*z
    image = np.full((720, 1280, 3), 135, np.uint8)
    if textured:
        core = image[y-74:y-28, x-20:x+20]
        core[:, ::4] = 225
        core[:, 2::4] = 45
    if direction:
        points = []
        for a, b in ((22, -17), (25, -17), (40, 0), (25, 17), (22, 17), (28, 0)):
            u, v = {"右": (a, b), "左": (-a, b), "上": (b/.78, -.79*a),
                    "下": (b/.78, .79*a)}[direction]
            points.append((round(x+dx+u*s), round(y+(v-15)*s)))
        cv2.fillPoly(image, [np.array(points, np.int32)], (10, 104, 161))
        if half:
            image[y-49:y+25, x:] = 135
    if badge:
        cx, cy = round(x-30*s), round(y-15*s)
        cv2.rectangle(image, (cx-9, cy-9), (cx+9, cy+9), (17, 17, 28), -1)
        cv2.putText(image, "VI", (cx-8, cy+5), 0, .46, (8, 125, 196), 2)
    return image


def match(*frames, high=False):
    return prep_pointer([(5+i*.2, im, "folded") for i, im in enumerate(frames)], "6,10", high)


class PreparationArrows(unittest.TestCase):
    def test_both_arms_high_ground_and_absolute_times(self):
        for side in ("右", "左", "上", "下"):
            with self.subTest(side=side):
                image = tile(side, high=True)
                before = image.copy()
                result = match(image, image, high=True)
                self.assertEqual(result["facing"], side)
                self.assertEqual(result["pair"], [5., 5.2])
                self.assertEqual(result["votes"][0]["xy"], [721, 362])
                self.assertTrue(all(v["direction"] == side for v in result["votes"]))
                json.dumps(result, allow_nan=False)
                np.testing.assert_array_equal(before, image)

    def test_one_arm_or_no_arrow_does_not_determine_a_direction(self):
        for side in ("上", "下", None):
            image = tile(side, half=True)
            result = match(image, image)
            self.assertIsNone(result["facing"])
            self.assertEqual(result["pair"], [])

    def test_empty_floor_and_level_badges_do_not_vote(self):
        for im in (tile("上", textured=False), tile(None, badge=True), tile("左", badge=True)):
            result = match(im, im)
            self.assertIsNone(result["facing"])
            self.assertTrue(all(not v["passed"] for v in result["votes"]))
        # An arrow-like floor pattern can persist after the troop disappears.
        actor, gone = tile("下"), tile("上", textured=False)
        self.assertIsNone(match(actor, gone, gone)["facing"])
        self.assertEqual(match(actor, actor, gone, gone)["facing"], "下")

    def test_conflicting_votes_and_moving_arrows(self):
        left, right = tile("左"), tile("右")
        result = match(left, left, right)
        self.assertEqual(result["reason"], "direction_conflict")
        self.assertIsNone(result["facing"])
        result = match(tile("右", dx=-5), tile("右", dx=5))
        self.assertTrue(all(v["passed"] for v in result["votes"]))
        self.assertIsNone(result["facing"])

    def test_dark_level_badge_vetoes_an_otherwise_strong_side_fit(self):
        image = tile("左")
        x, y, z = locate("folded", "6,10")
        cx, cy = round(x-30*.93*z)+8, round(y-15*.93*z)
        cv2.rectangle(image, (cx-8, cy-8), (cx+8, cy+8), (17, 17, 28), -1)
        cv2.putText(image, "VI", (cx-7, cy+4), 0, .40, (8, 125, 196), 1)
        result = match(image, image)
        self.assertTrue(all(v["score"] > .5 and v["top"] == "左" for v in result["votes"]))
        self.assertIsNone(result["facing"])

    def test_breaks_and_duplicates_cannot_make_a_pair(self):
        im = tile("右")
        start = (5., im, "folded")
        for frames in ([], [start], [start, start], [start, (5.04, im, "folded")],
                       [start, (5.5, im, "folded")], [start, (5.2, im, "shop")],
                       [start, (5.1, None, "skip"), (5.2, im, "folded")]):
            self.assertIsNone(prep_pointer(frames, "6,10")["facing"])
        dense = [(5+i/30, im, "folded") for i in range(6)]
        self.assertEqual(prep_pointer(dense, "6,10")["pair"], [5., 5.1])

    def test_invalid_input_is_not_silently_reinterpreted(self):
        im = tile("下")
        for frames in ([(5., im, "battle")], [(5., im[:200], "folded")],
                       [(5., im, "folded"), (4.8, im, "folded")]):
            with self.assertRaises(ValueError):
                prep_pointer(frames, "6,10")
