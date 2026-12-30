"""Rule-level boundary tests and a small synthetic registered motion library."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from vodpipe.board import BoardScanner, recover_shields
from vodpipe.board_frames import BoardUI, Snapshot, dense_preparation, preparation, standings
from vodpipe.board_geometry import anchors, shield_bars
from vodpipe.board_prep import locked_position
from vodpipe.board_rewind import (LockMatcher, _texture_bank, combat_only, decision, dictionary,
                                  outline_support)


def pose(seed):
    rng = np.random.default_rng(seed)
    pixels = rng.integers(0, 256, size=(35, 40, 3), dtype=np.uint8)
    bgra = np.zeros((140, 160, 4), np.uint8)
    bgra[:, :, :3] = cv2.resize(pixels, (160, 140), interpolation=cv2.INTER_NEAREST)
    bgra[31:119, 55:105, 3] = 255
    return bgra


def shown(sprite, cell, high):
    x, y, s = locked_position(cell, high, True)
    transform = np.float32([[-s, 0, x+80*s], [0, s, y-119*s]])
    pixels = cv2.warpAffine(sprite, transform, (1280, 720))
    return np.where(pixels[:, :, 3:] >= 128, pixels[:, :, :3], np.uint8(125))


class MotionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.names = np.array([["A", "skin", "back"], ["B", "other", "front"]])
        self.bank = np.stack((pose(12), pose(42)))
        self.alt = pose(4)
        np.savez(self.root/"poses.npz", names=self.names, bgra=self.bank)
        self.extra = self.root/"boss_poses.npz"

    def test_optional_bank_preserves_pose_indices_and_rejects_bad_motions(self):
        names, pixels, labels = dictionary(self.root)
        self.assertEqual(labels, ["", ""])
        valid = dict(names=self.names[:1], bgra=self.alt[None], motion=np.array(["idle+"]))
        np.savez(self.extra, **valid)
        n, p, lab = dictionary(self.root)
        self.assertEqual(n, names+names[:1])
        self.assertEqual(lab, ["", "", "idle+"])
        np.testing.assert_array_equal(p[:2], pixels)
        for bad in (dict(names=[["A", "unseen", "back"]]), dict(motion=[" "]),
                    dict(motion=[3]), dict(motion=[["idle+"]]), dict(bgra=self.alt),
                    dict(motion=["x"*101]), dict(motion=None)):
            meta = dict(valid, **bad)
            if meta["motion"] is None:
                del meta["motion"]
            np.savez(self.extra, **meta)
            with self.assertRaises(ValueError):
                dictionary(self.root)

    def test_ignored_rgb_must_not_leak_from_transparent_regions(self):
        alt = self.bank.copy()
        alt[:, :, :, :3][alt[:, :, :, 3] == 0] = 245
        for left, right in zip(_texture_bank(alt), _texture_bank(self.bank)):
            np.testing.assert_array_equal(left, right)

    def test_match_motion_at_distinct_times_with_registered_mirror(self):
        np.savez(self.extra, names=self.names[:1], bgra=self.alt[None], motion=["idle+"])
        model = LockMatcher(self.root)
        cell = "6,9"
        high = {cell: True, "5,9": False}
        im = shown(self.alt, cell, True)
        frames = [(t, im, "folded") for t in (1., 1.1, 1.2)]
        result = model.inspect(frames, cell, high, True)
        self.assertEqual(result["candidate"], "A")
        self.assertTrue(all(x.get("motion") == "idle+" and x["flip"] for x in result["hits"]))
        for bad in ([], frames[:2]+frames[1:2], frames+[(1.3, im, "ready_wait")],
                    frames[:2]+[(1.55, im, "folded")], frames[::-1],
                    [(t, np.zeros_like(im), mode) for t, _, mode in frames]):
            self.assertIsNone(model.inspect(bad, cell, high, True)["candidate"])


class RewindTests(unittest.TestCase):
    def test_complete_outer_rail_is_inside_the_search_window(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        im[488:492, 184:246] = (223, 186, 115)
        self.assertIn("0,9", anchors(im))
        im[488:492, 184:246] = 0
        im[488:492, 80:142] = (223, 186, 115)
        self.assertEqual(anchors(im), {})

    def test_lock_only_requires_aligned_ranks_and_keeps_battle_coordinates_empty(self):
        scanner = BoardScanner.__new__(BoardScanner)
        hits = [dict(t=t, passed=True, skin="s") for t in (1., 1.1, 1.2, 1.3)]
        scanner.locked = Mock(return_value=dict(candidate="A", hits=hits))
        cells = [dict(reason="lock_texture") for _ in range(3)]
        high = {"0,9": False, "1,10": False, "5,12": True}
        prep = [(t, t, "folded") for t in (1., 1.1, 1.2, 1.3)]
        def run(plate, others=cells):
            with patch("vodpipe.board.locked_plate", side_effect=plate), \
                    patch("vodpipe.board.prep_pointer", return_value=dict(facing=None)):
                return scanner.locked_additions(prep, others, high)
        def clear(t, c, h):
            return c == "6,11" and not h
        found, = run(clear)
        self.assertEqual((found["reason"], found["cell"], found["name"]), ("lock_only", "6,11", "A"))
        self.assertEqual((found["xy"], found["battle_pair"], found["evidence"]), (None, [], []))
        self.assertFalse(run(clear, cells[:2]))
        self.assertFalse(run(lambda t, c, h: c == "6,11"))
        self.assertFalse(run(lambda t, c, h: clear(t, c, h) and t <= 1.1))
        hits[-1]["skin"] = "different"
        self.assertFalse(run(clear))

    def test_bare_floor_followed_by_stable_bars_is_only_a_review_hint(self):
        floor = np.full((720, 1280, 3), 110, np.uint8)
        prep = [(t, floor, "folded") for t in (1., 1.1, 1.2, 1.3)]
        hits = [dict(t=t, texture=1.) for t, _, _ in prep]
        unit = dict(cell="4,9", high=False, review=True, lock=dict(hits=hits))
        cue = dict(t=2.2, color="red")
        shots = [Snapshot(t, 10+t/1000, t, floor, "boss", {"4,9": [580, 480]}, True)
                 for t in (0, 200, 367, 600, 833)]
        note = combat_only(unit, prep, cue, shots)
        self.assertEqual(note["bars"], [0, 200, 367, 600, 833])
        self.assertNotIn("name", note)
        for bad in (dict(unit, review=False), dict(unit, facing="left"),
                    dict(unit, shield_times=[200]), dict(unit, prep_shield=[1]),
                    dict(unit, lock=dict(hits=hits[:-1]+[dict(hits[-1], texture=7.)]))):
            self.assertIsNone(combat_only(bad, prep, cue, shots))
        for early in (shots[:3], shots[1:], shots[:1]*4):
            self.assertIsNone(combat_only(unit, prep, cue, early))
        self.assertIsNone(combat_only(unit, prep, {}, shots))
        with patch("vodpipe.board_rewind.locked_plate", return_value=True):
            self.assertIsNone(combat_only(unit, prep, cue, shots))

    def test_blurred_short_bar_also_requires_a_locked_shield(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        im[489:491, 1025:1051] = (222, 185, 99)
        im[493:496, 1025:1072] = (41, 130, 241)
        im[493, 1060:1072] = (70, 171, 180)
        self.assertNotIn("9,9", anchors(im))
        self.assertEqual([c for c, _ in shield_bars(im)], ["9,9"])
        view = [Snapshot(t, 10+t/1000, t, im, "boss", {}, True) for t in (0, 200)]
        prep = [(1., im, "folded"), (1.1, im, "folded")]
        ui = Mock()
        ui.shield.return_value = .70
        self.assertFalse(recover_shields(ui, view, prep, {}))
        self.assertTrue(all(not s.bars for s in view))
        ui.shield.return_value = .85
        self.assertFalse(recover_shields(ui, view[:1], prep, {}))
        self.assertFalse(recover_shields(ui, view, prep[:1], {}))
        self.assertTrue(recover_shields(ui, view, prep, {}))
        self.assertTrue(all("9,9" in s.bars for s in view))

    def test_standings_require_multiple_separators_across_the_board(self):
        im = np.full((720, 1280, 3), 93, np.uint8)
        im[[174, 240, 311]] = 18
        self.assertFalse(standings(im))
        im[379, :200] = 18
        self.assertFalse(standings(im))
        im[380] = 18
        self.assertTrue(standings(im))

    def test_dense_retry_requires_the_same_uninterrupted_lock(self):
        cap, ui = Mock(), Mock()
        cap.get.return_value = 30.
        ui.prep.side_effect = lambda im, **_: im
        coarse = [(t, "folded", "folded") for t in (1., 1.1, 1.2)]
        dense = [(n, n/30, "folded") for n in range(30, 39)]
        def run(frames, color="red"):
            with patch("vodpipe.board_frames.sparse", return_value=frames), \
                    patch("vodpipe.board_frames.visible_count", return_value=1):
                return dense_preparation(cap, ui, .99, coarse, {"4,9": False},
                                         dict(t=2.2, color=color))
        self.assertEqual(len(run(dense)), len(dense))
        self.assertFalse(run(dense, "yellow"))
        self.assertFalse(run(dense[1:]))
        self.assertFalse(run(dense[:2]+[(32, 32/30, "skip")]+dense[3:]))
        self.assertEqual(len(run(dense[:7]+[(37, 37/30, "skip")])), 7)
        cap.get.return_value = 10.
        self.assertFalse(run(dense))

    def test_repeated_scores_need_a_time_span_and_identity_margin(self):
        def vote(t, top="A", score=.63, gap=.10):
            return dict(t=t, top=top, passed=True, score=score, gap=gap)
        yes = [vote(t) for t in (0., .08, .16)]
        self.assertEqual(decision(yes), ("A", "lock_texture"))
        self.assertEqual(decision(yes+[vote(.3, "B")]), (None, "identity_conflict"))
        for votes in ([vote(t) for t in (0., 0., .2)], [vote(t) for t in (0., .06, .15)],
                      [vote(t) for t in (0., .4, .8)],
                      [vote(t, score=.62) for t in (0., .1, .2)],
                      [vote(0.), vote(.1, gap=.08), vote(.2, gap=.09)]):
            self.assertEqual(decision(votes), (None, "insufficient_evidence"))

    def test_outline_requires_registered_consistency_and_vetoes_rivals(self):
        votes = [dict(dt=t, outline=.72, flip=True) for t in (0, 200, 400, 500)]
        detail = dict(stable=True, kind="operator", label="A", votes=votes)
        rival = dict(dt=0, passed=True, top="B", face="back", score=.83)
        self.assertEqual(outline_support([detail], [rival], {}, {}), "A")
        for d in (dict(detail, kind="review"), dict(detail, votes=votes[:3]),
                  dict(detail, votes=votes[:3]+[dict(votes[-1], dt=499)]),
                  dict(detail, votes=votes[:3]+[dict(votes[-1], flip=False)])):
            self.assertIsNone(outline_support([d], [rival], {}, {}))
        for r in ([dict(rival, face="front")], [dict(rival, score=.86)],
                  [dict(rival, dt=t) for t in (0, 200, 400)]):
            self.assertIsNone(outline_support([detail], r, {}, {}))
        self.assertIsNone(outline_support([detail, detail], [], {}, {}))
        self.assertIsNone(outline_support([detail], [], {}, {}, {"candidate": "B"}))

    def test_covered_lock_requires_top_arrow_and_matching_toast(self):
        ui = BoardUI.__new__(BoardUI)
        ui.bank = Mock()
        ui.bank.score.side_effect = lambda _, key: int(key in ("rest", "folded", "round_label"))
        ui.spectator = Mock(return_value=False)
        ui.blocked = Mock(return_value=False)
        im = np.full((720, 1280, 3), 125, np.uint8)
        im[29:49, 1106:1155] = (255, 218, 170)
        im[55:75, 1106:1155] = 50
        self.assertEqual(ui.prep(im, covered=True), "skip")
        im[65:120, 940:1008] = (230, 200, 80)
        self.assertEqual(ui.prep(im), "skip")
        self.assertEqual(ui.prep(im, covered=True), "folded")
        ui.spectator.return_value = True
        self.assertEqual(ui.prep(im, covered=True), "skip")

    def test_only_the_last_adjacent_lock_before_a_confirmed_transition_counts(self):
        cap, ui = Mock(), Mock()
        cap.get.return_value = 30.
        ui.prep.side_effect = lambda value, **_: value
        ui.start_score.return_value = .95
        lock = [(25.8, "folded"), (25.9, "folded"), (26., "folded")]
        marker = [(27., "gone"), (27.1, "gone")]
        def run(frames):
            cue = {}
            with patch("vodpipe.board_frames.sample", return_value=frames) as source, \
                    patch("vodpipe.board_frames.register", side_effect=lambda x: x), \
                    patch("vodpipe.board_frames.visible_count", return_value=1):
                out = preparation(cap, ui, 7., 30., {"5,9": False}, boss=True, transition=cue)
                source.assert_called_once_with(cap, 7., 30., 10.)
            return out, cue
        actual, cue = run([(24., "folded"), (24.1, "folded"), (24.2, "skip")]
                          +lock+marker+[(29., "folded"), (29.1, "folded")])
        self.assertEqual([p[0] for p in actual], [25.8, 25.9, 26.])
        self.assertEqual((cue["color"], cue["t"]), ("red", 27.))
        self.assertEqual(run(lock+marker[:1])[1], {})
        self.assertEqual(run(lock+[(29., "gone"), (29.1, "gone")])[0], [])
        self.assertEqual(run(lock+[(27., "gone"), (27., "gone")])[1], {})
