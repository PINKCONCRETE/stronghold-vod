"""The preparation-only route must not borrow positions from combat."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from vodpipe.board_lock import covered_arrow, final_lock, find_start, grid, observe
from vodpipe.board_rewind import LockMatcher


class Marker:
    def prep(self, im, covered=True):
        return "gone" if im == "red" else im

    def start_score(self, im, boss):
        return .92 if im == "red" and boss else 0.

    def spectator(self, im):
        return im == "skip"


class LockTests(unittest.TestCase):
    def setUp(self):
        self.marker = Marker()
        self.ready = [(i, i/10, "ready_wait") for i in (1, 2, 3, 4)]
        self.locked = [(i, i/10, "folded") for i in (5, 6, 7)]
        self.red = [(i, i/10, "red") for i in (14, 15)]

    def test_transition_is_required_and_ends_the_search(self):
        self.assertEqual(final_lock(self.locked+self.red[:1], self.marker), (None, []))
        frames = self.ready+self.locked+self.red+[(22, 2.2, "folded")]
        cue, images = final_lock(frames, self.marker)
        self.assertEqual((cue["t"], cue["confirmed"]), (1.4, 1.5))
        self.assertEqual([t for t, _, _ in images], [.5, .6, .7])
        for gap in ("skip", "ready_wait", "waiting"):
            _, after = final_lock(self.locked+[(8, .8, gap)]+self.red, self.marker)
            self.assertFalse(after)

    def test_spectator_break_removes_all_waiting_hints(self):
        notes = {}
        _, active = final_lock(self.ready+[(9, .9, "skip")]+self.red, self.marker, notes)
        self.assertEqual(active, [])
        self.assertNotIn("waiting", notes)
        self.assertEqual(notes["blockers"], ["spectator"])

    def test_info_toast_can_preserve_a_prior_lock_but_cannot_vote(self):
        ui = Mock()
        ui.spectator.return_value = ui.blocked.return_value = False
        ui.bank.score.side_effect = lambda g, key: int(key in ("folded", "rest", "round_label"))
        frame = np.full((720, 1280, 3), 135, np.uint8)
        frame[29:49, 1106:1155] = (239, 237, 205)
        frame[55:75, 1106:1155] = 36
        frame[65:120, 940:1008] = (225, 210, 65)
        self.assertTrue(covered_arrow(frame, ui))
        ui.blocked.return_value = True
        self.assertFalse(covered_arrow(frame, ui))
        ui.blocked.return_value = False
        ui.prep.side_effect = lambda im, **kwargs: "skip" if im is frame else self.marker.prep(im)
        ui.start_score.side_effect = self.marker.start_score
        toast = [(8, .8, frame), (9, .9, frame)]
        _, kept = final_lock(self.locked+toast+[(10, 1., "folded")]+self.red, ui)
        self.assertEqual([t for t, _, _ in kept], [.5, .6, .7])
        self.assertFalse(final_lock(toast+self.red, ui)[1])
        ui.bank.score.side_effect = lambda g, key: int(key in ("folded", "rest", "round_label", "ready"))
        self.assertFalse(final_lock(self.locked+toast+self.red, ui)[1])

    def test_waiting_hints_cannot_enter_opening_grid(self):
        cap = Mock()
        cap.get.side_effect = [300, 30]
        job = dict(start=0., end=3., until=7.)
        evidence = [dict(cell="2,9", kind="operator", name="A", facing="right", votes=[])]
        with tempfile.TemporaryDirectory() as root, \
                patch("vodpipe.board_lock.find_start", return_value=1.4), \
                patch("vodpipe.board_lock.sparse", return_value=self.ready+self.red), \
                patch("vodpipe.board_lock.grid", return_value=(evidence, [])), \
                patch("vodpipe.board_lock.write_frame"):
            row = observe(cap, self.marker, None, job, Path(root))
        self.assertEqual((row["status"], row["cells"]), ("no_lock", []))
        self.assertEqual(row["waiting_hints"][0]["name"], "A")
        self.assertNotIn("facing", row["waiting_hints"][0])
        self.assertTrue(all(i["mode"] == "ready_wait" for i in row["images"]))

    def test_search_ignores_battle_timestamp_and_respects_round_boundary(self):
        cap = Mock()
        cap.get.side_effect = [30., 3000.]
        job = dict(start=10., end=20., prep_end=19., battle=91., until=44.)
        frames = [(0, 22., "red"), (200, 22.2, "red")]
        with patch("vodpipe.board_lock.sparse", return_value=frames) as read:
            self.assertEqual(find_start(cap, self.marker, job), 22.)
            self.assertEqual(read.call_args.args[-2:], (14., 44.))

    def test_front_rows_mask_only_verified_positions_and_ambiguous_height_abstains(self):
        seen = {}
        def inspect(prep, cell, positions, boss):
            seen[cell, positions[cell]] = positions.copy()
            accepted = cell == "4,10" or cell == "4,9" and not positions[cell]
            return dict(candidate="A" if accepted else None, reason="weak_pose",
                        hits=[dict(passed=accepted)])
        model = Mock()
        model.inspect.side_effect = inspect
        with patch("vodpipe.board_lock._texture", return_value=15.), \
                patch("vodpipe.board_lock.locked_plate", return_value=False), \
                patch("vodpipe.board_lock.shield_at_lock", return_value=[]), \
                patch("vodpipe.board_lock.prep_pointer", return_value=dict(facing=None)):
            cells, unknown = grid(None, model, self.locked, None)
        self.assertEqual([c["cell"] for c in cells], ["4,9"])
        self.assertEqual(unknown, [dict(cell="4,10", reason="conflict")])
        self.assertEqual(seen["4,10", False], {"4,9": False, "4,10": False})
        self.assertNotIn("4,10", seen["4,11", True])

    def test_raised_projection_keeps_conflicting_votes_out(self):
        model = LockMatcher.__new__(LockMatcher)
        first = dict(candidate=None, reason="insufficient_evidence", hits=[dict(top="B", passed=True)])
        second = dict(candidate="A", reason="lock_texture", hits=[])
        model._inspect = Mock(side_effect=[first, second])
        decision = model.inspect(self.locked, "8,11", {"8,11": True}, True)
        self.assertEqual((decision["candidate"], decision["reason"]), (None, "identity_conflict"))
        model._inspect = Mock(side_effect=[dict(first, hits=[]), second])
        decision = model.inspect(self.locked, "8,11", {"8,11": True}, True)
        self.assertEqual((decision["candidate"], decision["projection"]), ("A", "raised"))
