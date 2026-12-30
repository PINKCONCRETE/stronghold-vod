"""Synthetic board frames only. No local template archive or video is required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from vodpipe.poses import PoseMatcher, dim_patch, load_poses, visible_patch


XY = (640, 322)
CELL = "5,11"


def sprite():
    image = np.zeros((140, 160, 4), np.uint8)
    cv2.circle(image, (80, 59), 23, (38, 61, 215, 255), -1)
    cv2.rectangle(image, (61, 75), (94, 112), (192, 42, 144, 255), -1)
    cv2.circle(image, (67, 62), 8, (232, 227, 226, 255), -1)
    cv2.rectangle(image, (85, 69), (91, 108), (18, 22, 49, 255), -1)
    return image


def board(flip=False, dim=False):
    frame = np.full((720, 1280, 3), 138, np.uint8)
    pose = sprite()
    canvas = frame[203:343, 560:720]
    on = pose[..., 3] != 0
    canvas[on] = pose[on, :3]
    if flip:
        canvas[:] = canvas[:, ::-1].copy()
    if dim:
        canvas[:] = 34 + .27 * canvas
    return frame


class PoseTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.npz"
        self.names = [("A", "coat", "back"), ("A", "default", "front"), ("B", "hat", "front")]
        pose = sprite()
        self.images = np.stack([pose, pose, pose[..., [1, 2, 0, 3]]])
        np.savez(self.path, names=self.names, bgra=self.images)

    def test_match_and_mirror_with_distinct_runner_up(self):
        matcher = PoseMatcher(self.path)
        for flip in (True, False):
            with self.subTest(flip=flip):
                frame = board(flip)
                copy = frame.copy()
                hit = matcher.match(frame, XY, CELL, {CELL: XY}, refine=flip)
                self.assertTrue(hit["passed"], hit)
                self.assertEqual((hit["top"], hit["second"], hit["flip"]), ("A", "B", flip))
                self.assertGreater(hit["score"], .93)
                json.dumps(hit, allow_nan=False)
                np.testing.assert_array_equal(frame, copy)

    def test_a_single_identity_or_tied_names_cannot_win(self):
        for ids, templates in (([0], [0]), ([0, 1], [0, 1]), ([0, 2], [0, 0])):
            np.savez(self.path, names=np.array(self.names)[ids], bgra=self.images[templates])
            hit = PoseMatcher(self.path).match(board(), XY, CELL, {})
            self.assertFalse(hit["passed"])
            self.assertEqual(hit["gap"], 0)
            self.assertEqual(bool(hit["second"]), 2 in ids)

    def test_blank_and_transparent_templates_abstain(self):
        for color in (110, (20, 45, 182)):
            frame = np.full_like(board(), color)
            self.assertEqual(PoseMatcher(self.path).match(frame, XY, CELL, {})["top"], "")
        np.savez(self.path, names=self.names, bgra=np.zeros_like(self.images))
        hit = PoseMatcher(self.path).match(board(), XY, CELL, {}, refine=True)
        self.assertFalse(hit["passed"])
        self.assertEqual(hit["top"], "")
        self.assertEqual(hit["coverage"], 0)
        json.dumps(hit, allow_nan=False)

    def test_dimming_requires_visible_dark_body(self):
        matcher = PoseMatcher(self.path)
        dim = board(dim=True)
        patch = matcher.visible_patch(dim, XY, CELL, {})
        original = patch[1].copy()
        boosted, mask, scale = dim_patch(*patch)
        self.assertGreater(boosted.max(), 190)
        self.assertEqual(scale, 1.025)
        np.testing.assert_array_equal(original, patch[1])
        self.assertIsNone(dim_patch(patch[0], np.zeros_like(mask), scale))
        self.assertTrue(matcher.match(dim, XY, CELL, {}, dim=True)["passed"])
        for value in (0, 220):
            self.assertFalse(matcher.match(np.full_like(dim, value), XY, CELL, {}, dim=True)["passed"])

    def test_bad_archive_rejected(self):
        for fields in [
            dict(names=self.names),
            dict(names=np.array(self.names, dtype=object), bgra=self.images),
            dict(names=self.names, bgra=self.images[:2]),
            dict(names=self.names, bgra=self.images[:, :, :-1]),
            dict(names=self.names, bgra=self.images.astype(np.float32)),
            dict(names=[("C", "", "front")], bgra=self.images[:1]),
            dict(names=[("C", "coat", "other")], bgra=self.images[:1]),
            dict(names=np.empty((0, 3), dtype=str), bgra=self.images[:0]),
        ]:
            np.savez(self.path, **fields)
            with self.assertRaises(ValueError):
                load_poses(self.path)
        self.path.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            load_poses(self.path)

    def test_hp_beam_foreground_and_upper_device(self):
        frame = np.full_like(board(), 115)
        roi, clear, _ = visible_patch(frame, XY, CELL, {})
        self.assertEqual(roi.shape, (148, 136, 3))
        self.assertEqual(clear.dtype, np.float32)
        self.assertEqual(float(clear.min()), 1.)
        _, front, _ = visible_patch(frame, XY, CELL, {"5,10": (640, 399)})
        self.assertLess(front[123, 68], .02)
        self.assertEqual(front[55, 68], 1.)
        frame[XY[1] - 71:XY[1] - 67, 610:670] = (50, 90, 200)
        frame[XY[1] - 49:XY[1] - 46, 570:700] = (53, 55, 221)
        frame[XY[1] - 21:XY[1] - 18, 610:670] = (200, 187, 40)
        _, masked, _ = visible_patch(frame, XY, CELL, {})
        self.assertEqual(masked[40, 68], 0.)
        self.assertAlmostEqual(float(masked[78, 68]), .1)
        self.assertEqual(masked[106, 68], 0.)
        self.assertEqual(masked[90, 68], 1.)

    def test_invalid_geometry_rejected(self):
        frame = board()
        left, _, _ = visible_patch(frame, (215, 479), "0,9", {})
        self.assertGreater(left.size, 0)
        for image, xy, cell in ((frame[:360], XY, CELL), (frame, XY, "-1,11"),
                                (frame, XY, "5,13"), (frame, XY, "bench"),
                                (frame, (10, 10), CELL)):
            with self.assertRaises(ValueError):
                visible_patch(image, xy, cell, {})


if __name__ == "__main__":
    unittest.main()
