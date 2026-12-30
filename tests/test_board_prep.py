"""Synthetic pose bank and board crops only. No videos or studio required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import cv2
import numpy as np

from vodpipe.board_prep import PrepMatcher, locate, visible_count


def pose(seed):
    rng = np.random.default_rng(seed)
    colors = rng.integers(15, 245, size=(28, 32, 3), dtype=np.uint8)
    out = np.zeros((140, 160, 4), np.uint8)
    out[:, :, :3] = cv2.resize(colors, (160, 140), interpolation=cv2.INTER_NEAREST)
    out[32:119, 56:105, 3] = 255
    return out


def display(sprite, mode="folded", cell="6,10", high=False, mirror=False, offset=(0, 0)):
    x, y, scale = locate(mode, cell, high)
    sx = -scale if mirror else scale
    transform = np.float32([[sx, 0, x+offset[0]-80*sx], [0, scale, y+offset[1]-119*scale]])
    out = cv2.warpAffine(sprite, transform, (1280, 720))
    im = out[:, :, :3].copy()
    im[out[:, :, 3] < 128] = (90, 100, 115)
    return im


class PrepEvidence(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"poses.npz"
        self.a, self.b = pose(4), pose(7)
        self.matcher = self.bank(("one", "one", "two"), (self.a, self.a, self.b))

    def bank(self, names, images):
        names = np.array([(n, str(j), "front") for j, n in enumerate(names)])
        np.savez(self.path, names=names, bgra=np.stack(images))
        return PrepMatcher(self.path)

    def test_registration_and_actor_level_margin(self):
        self.assertEqual(locate("shop", "6,10")[:2], (676, 309))
        self.assertEqual(locate("folded", "4,10", True)[:2], (557, 362))
        for mode, cell, high in (("shop", "6,10", False), ("folded", "4,10", True)):
            im = display(self.a, mode, cell, high, mirror=True, offset=(4, -3))
            before = im.copy()
            row = self.matcher.match([(1., im, mode), (1.2, im, mode)], cell, high)
            self.assertEqual(row["candidate"], "one")
            for hit in row["hits"]:
                self.assertEqual(hit["runner_up"], "two")
                self.assertEqual(hit["xy"], list(locate(mode, cell, high)[:2]))
                self.assertTrue(hit["flip"] and hit["passed"] and hit["stable"])
            json.dumps(row, allow_nan=False)
            np.testing.assert_array_equal(before, im)

    def test_head_rescues_hidden_torso(self):
        hidden = self.a.copy()
        hidden[68:119] = 0
        im = display(hidden)
        row = self.matcher.match([(0., im, "folded"), (.2, im, "folded")], "6,10")
        self.assertEqual(row["candidate"], "one")
        self.assertEqual(row["hits"][0]["method"], "head")

    def test_only_the_terminal_occupant_can_vote(self):
        a, b = display(self.a), display(self.b)
        old = [(t, a, "folded") for t in (1., 1.1, 1.2, 1.3)]
        later = [(1.4, b, "folded"), (1.5, b, "folded")]
        self.assertIsNone(self.matcher.match(old+later[:1], "6,10")["candidate"])
        row = self.matcher.match(old+later, "6,10")
        self.assertEqual(row["candidate"], "two")
        self.assertFalse(any(h["passed"] for h in row["hits"][:4]))
        self.assertIsNone(self.matcher.match(old+[(1.45, np.zeros_like(a), "folded")],
                                             "6,10")["candidate"])

    def test_conflicting_votes_inside_a_visually_quiet_segment(self):
        # Low-contrast sprites clear the motion gate despite different identities.
        for seed, sprite in enumerate((self.a, self.b)):
            bits = np.random.default_rng(seed).choice([99, 151], size=(70, 80)).astype(np.uint8)
            gray = cv2.resize(bits, (160, 140), interpolation=cv2.INTER_NEAREST)
            sprite[:, :, :3] = gray[:, :, None]
        bank = self.bank(("one", "two"), (self.a, self.b))
        frames = [(i*.2, display(p), "folded") for i, p in enumerate((self.a, self.a, self.b))]
        row = bank.match(frames, "6,10")
        self.assertTrue(all(h["stable"] and h["passed"] for h in row["hits"]))
        self.assertEqual(row["reason"], "identity_conflict")
        self.assertIsNone(row["candidate"])

    def test_dense_sampling_limits_template_work_and_checks_endpoints(self):
        im = display(self.a)
        row = self.matcher.match([(i/30, im, "folded") for i in range(15)], "6,10")
        hits = row["hits"]
        self.assertEqual(row["candidate"], "one")
        self.assertTrue(hits[0]["passed"] and hits[-1]["passed"])
        self.assertEqual(sum(h["method"] is not None for h in hits), 4)

    def test_never_join_across_a_cut_or_count_one_frame_twice(self):
        a = display(self.a)
        first = (1., a, "folded")
        for frames in ([], [first], [first, first], [first, (1.02, a, "folded")],
                       [first, (1.45, a, "folded")],
                       [first, (1.15, display(self.a, "shop"), "shop")],
                       [first, (1.1, None, "skip"), (1.2, a, "folded")]):
            row = self.matcher.match(frames, "6,10")
            self.assertIsNone(row["candidate"])
            self.assertEqual(row["reason"], "no_stable_pair")

    def test_blank_ambiguous_and_missing_alpha_are_not_identities(self):
        a = display(self.a)
        missing = self.a.copy()
        missing[:, :, 3] = 0
        for bank, im in ((self.matcher, np.full_like(a, (90, 130, 170))),
                         (self.bank(("one", "two"), (self.a, self.a)), a),
                         (self.bank(("one",), (missing,)), a)):
            row = bank.match([(0, im, "folded"), (.2, im, "folded")], "6,10")
            self.assertIsNone(row["candidate"])
            self.assertFalse(any(h["passed"] for h in row["hits"]))

    def test_empty_floor_with_horizontal_seams_has_no_actor_texture(self):
        floor = np.full((720, 1280, 3), (70, 145, 195), np.uint8)
        floor[::5] = (35, 60, 100)
        expected = {"6,10": False, "2,11": True}
        self.assertEqual(visible_count(display(self.a), "folded", expected), 1)
        self.assertEqual(visible_count(floor, "folded", expected), 0)
        row = self.matcher.match([(0., floor, "folded"), (.2, floor, "folded")], "6,10")
        self.assertIsNone(row["candidate"])
        self.assertTrue(all(h["method"] is None for h in row["hits"]))

    def test_invalid_frames_cells_and_pickle_are_rejected(self):
        a = display(self.a)
        for frames in ([(0., a[:400], "folded")], [(0., a, "battle")],
                       [(float("nan"), a, "shop")], [(1., a, "shop"), (.5, a, "shop")]):
            with self.assertRaises(ValueError):
                self.matcher.match(frames, "6,10")
        self.assertEqual(locate("folded", "0,9")[:2], (208, 451))
        for cell in ("-1,11", "10,12", "6,8", "6,13", "bad"):
            with self.assertRaises(ValueError):
                self.matcher.match([], cell)
        np.savez(self.path, names=np.array([("one", "skin", "front")], dtype=object),
                 bgra=np.stack([self.a]))
        with self.assertRaises(ValueError):
            PrepMatcher(self.path)
