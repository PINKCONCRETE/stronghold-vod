"""Synthetic, sequential direction selections with no video or game assets."""
from types import SimpleNamespace
import unittest

from vodpipe import prep_reorient as rule
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import _play
from vodpipe.prep_press import dwell
from vodpipe.prep_timeline import proposal


class StationarySelectionTests(unittest.TestCase):
    def setUp(self):
        self.d = d = "7,12"
        self.q = dict(action="drag", t_s=2., id="drag", dest=d, name=None, origin=None, flags=["unknown_name"],
                      proof=dict(drag_start=1.5, name_frames=0, aim_frames=2, left=[], right=[]))
        hits = [dict(t=t, x=740, y=199, score=.72, margin=.35, gray=.57)
                for t in (1.24, 1.28, 1.32, 1.36, 1.4)]
        self.cue = dict(prompts=[], arrows=[], prior=[], previous=None, selected=None, landed=None, facing=None,
                        dest=d, conflict=False)
        self.view = dict(before=dict(times=[1.08, 1.2, 1.35], slots={d: 3}, names={}),
                         after=dict(times=[2.15, 2.24, 2.34], slots={d: 3}, names={}),
                         compass=self.cue, changes={d: dict(same=[.46, 37])},
                         press=dwell(hits, {d: [736, 204]}, 1.5))
        self.book = Inventory(1, {"A": 3}, {})
        self.book.slots[d] = self.book.create("A", 3, facing="右")
        self.book.slots["h0"] = self.book.create("A", 3)
        self.row = dict(round=8)
        self.set_side(1)

    def set_side(self, side):
        scores = [[.90, .88, .93] if i == side else [.04, .05, .1] for i in range(4)]
        self.frames = [dict(t=t, s=scores, corners=[[.68]]*4) for t in (1.85, 1.9, 1.94)]
        self.reader = SimpleNamespace(read=lambda *_: self.frames)

    def assess(self):
        return rule.assess(self.q, self.view, self.book.slots, False, self.frames, 2.7)

    def play(self):
        before = self.book.freeze()

        def check(path):
            return rule.recover(self.reader, self.row, self.q, self.view, before, path, 2.7)

        motion = _play(self.book, self.q, self.view, None, {}, motion_check=check)
        step = dict(motion, action="drag", evidence=self.view, before=before, after=self.book.freeze())
        self.assertTrue(rule.validate(self.q, self.row, step, 2.7))
        return step

    def test_same_copy_turns_three_times_and_a_repeat_is_not_another_move(self):
        ref = self.book.slots[self.d]["ref"]
        for direction, old, new in ((1, "右", "上"), (2, "上", "右"), (1, "右", "上")):
            self.set_side(direction)
            s = self.play()
            self.assertEqual((s["verb"], s["ref"], s["facing"]), ("turn", ref, new))
            self.assertEqual(s["reorient"]["result"]["prior"], old)
            self.assertEqual(s["before"]["h0"], s["after"]["h0"])
        s = self.play()
        self.assertEqual(s["basis"], "reselected")
        self.assertFalse(s["applied"])
        self.assertIsNone(proposal(self.q, s))

    def test_without_old_heading_only_record_an_observation(self):
        del self.book.slots[self.d]["facing"]
        self.assertIsNone(self.assess())
        self.view["before"]["names"][self.d] = dict(name="A")
        observed = self.play()
        self.assertEqual(observed["basis"], "same_position")
        self.assertFalse(observed["applied"])
        self.assertIsNone(proposal(self.q, observed))
        self.assertEqual(self.book.slots[self.d]["facing"], "上")
        self.assertEqual(self.play()["basis"], "reselected")

    def test_conflicts_wrong_slot_and_an_unrelated_displacement_block_turns(self):
        self.view["after"]["slots"].update({"h0": 3, "h1": 1})
        self.assertIsNone(self.assess())
        self.view["after"]["slots"] = {self.d: 3}
        self.view["after"]["names"][self.d] = dict(name="B")
        self.assertIsNone(self.assess())
        self.view["after"]["names"].clear()
        self.cue["arrows"] = [[2.2, "右"]]
        self.assertIsNone(self.assess())
        self.cue["arrows"] = []
        self.cue["prior"] = [[1.2, "左"]]
        self.assertIsNone(self.assess())
        self.cue["prior"] = []
        self.view["press"]["slot"] = "h0"
        self.assertIsNone(self.assess())

    def test_needs_a_visible_change_or_confirmation_and_aligned_samples(self):
        self.view["changes"] = {}
        self.assertIsNone(self.assess())
        self.cue.update(landed="上", arrows=[[t, "上"] for t in (2.1, 2.15, 2.2)])
        self.assertIsNotNone(self.assess())
        self.frames[-1]["t"] = 2.35
        self.assertIsNone(self.assess())

    def test_review_rejects_copy_or_direction_substitution(self):
        step = self.play()
        step["after"][self.d]["ref"] = step["after"]["h0"]["ref"]
        with self.assertRaises(ValueError):
            rule.validate(self.q, self.row, step, 2.7)
        step["after"] = self.book.freeze()
        step["reorient"]["result"]["side"] = "下"
        with self.assertRaises(ValueError):
            rule.validate(self.q, self.row, step, 2.7)
