import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from vodpipe.prep_actions import event
from vodpipe.prep_gym import journal
from vodpipe.prep_loadout import attach, debit, effective_action, item_rules, match
from vodpipe.prep_pockets import glyph, segments


class LoadoutTests(unittest.TestCase):
    def setUp(self):
        proof = dict(name_frames=3, slot_times=dict(before=[1., 1.2], after=[2., 2.2]))
        self.q = event("item_drag", 1.3, 1.8, 1.8, name="tool", proof=proof, flags=["item_result_unseen"])
        self.gear = dict(id=self.q["id"], name="tool", hover=dict(slot="5,9", start=1.6, t=1.7,
                         full=False, pocket=0), dialog=None, flags=["item_result_unseen"])
        self.rules = {"tool": (4, -1)}
        self.samples = [dict(slot="5,9", t=t, tier=5, high=False, count=int(t >= 2),
                             pose=dict(t=t, top="A", score=.84, gap=.18, passed=True),
                             shelf=[[506, 1], [728, 4]] if t < 2 else [[507, 1]])
                        for t in [1., 1.2, 2., 2.2]]

    def test_synthetic_equipment_strips(self):
        for n in (1, 2):
            image = np.full((720, 1280), 84, np.uint8)
            image[287:297, 674:709] = glyph(n)
            self.assertEqual(segments(image, "6,9", [5, 660, .9, False])["count"], n)
            self.assertEqual(segments(image, "6,9", [5, 660, .9, True])["count"], 0)

    def test_distinguish_consumption_and_equipping_from_target_hover(self):
        v = match(self.q, self.gear, self.samples, self.rules)
        self.assertEqual((v["supported"], v["target"], v["removed_x"]), (True, "A", 728))
        unchanged = [dict(r, count=0) for r in self.samples]
        self.assertFalse(match(self.q, self.gear, unchanged, self.rules)["supported"])
        self.assertTrue(match(self.q, self.gear, unchanged, {"tool": (4, 0)})["supported"])
        self.assertFalse(match(self.q, self.gear, self.samples, {"tool": (4, 0)})["supported"])
        self.assertFalse(match(self.q, self.gear, self.samples, {"tool": (3, -1)})["supported"])
        self.assertIsNone(match(self.q, self.gear, self.samples[1:], self.rules))

    def test_reject_multiple_debits_camera_shifts_and_conflicting_target(self):
        before, after = self.samples[:2], self.samples[2:]
        self.assertIsNone(debit(before, [dict(v, shelf=[]) for v in after], 4))
        self.assertIsNone(debit(before, [dict(v, shelf=[[542, 1]]) for v in after], 4))
        self.assertIsNone(debit(before, [dict(v, shelf=None) for v in after], 4))
        self.assertIsNone(debit(before, [dict(v, shelf=[[506, 1], [728, 2]]) for v in after], 4))
        changes = [dict(v, pose=dict(v["pose"], top="B")) for v in after]
        self.assertIsNone(match(self.q, self.gear, before+changes, self.rules))
        self.assertIsNone(match(self.q, dict(self.gear, dialog={"target": "B"}), self.samples, self.rules))

    def test_review_projection_does_not_replace_the_drag_or_claim_uid(self):
        row = dict(game=1, round=3, key="k", actions=[self.q], source="a")
        attach(row, [self.gear], self.samples, self.rules)
        readings = dict(trace_key=row["key"], items=[self.gear])
        v, = journal([row], [readings])
        self.assertEqual(v["intent"], {"t": "g.equip"})
        self.assertEqual(v["observed"]["target_name"], "A")
        self.assertEqual(v["missing"], ["itemUid", "targetUid"])
        self.assertEqual(v["flags"], ["equipment_recheck"])
        self.assertEqual(row["actions"][0]["action"], "item_drag")
        self.assertFalse(list(journal([row])))
        self.assertIs(effective_action(self.q, dict(self.gear, flags=["target_conflict"])), self.q)

    def test_ambiguous_metadata_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            a = dict(name="x", itemType="EQUIP", duration=-1, tier=3)
            p = Path(directory)/"items.json"
            p.write_text(json.dumps(dict(a=a, b=dict(a, duration=0), c=dict(a, name="y"))))
            self.assertEqual(item_rules(p), {"y": (3, -1)})
