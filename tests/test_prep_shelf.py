import unittest

from vodpipe.prep_actions import event
from vodpipe.prep_gym import journal
from vodpipe.prep_shelf import change, decode, reorder


class ItemRowTests(unittest.TestCase):
    def setUp(self):
        self.left = decode([[506, 1], [654, 4]])
        self.right = decode([[655, 4], [801, 1]])
        self.frames = {1.: self.left, 1.2: self.left, 2.: self.right, 2.2: self.right}
        self.q = event("item_drag", 1.3, 1.8, 1.8, name="item", flags=["item_result_unseen"],
                       proof=dict(name_frames=3, slot_times=dict(before=[1., 1.2], after=[2., 2.2])))
        self.gear = dict(id=self.q["id"], name="item")
        self.rules = {"item": (1, -1)}

    def test_reorder_travels_to_temp_not_operator_or_equipment(self):
        proof = reorder(self.q, self.gear, self.frames, self.rules)
        self.assertFalse(proof["swapped"])
        self.assertEqual((proof["origin"], proof["dest"]), ("t0", "t4"))
        item = dict(self.gear, reorder=proof, flags=["item_reorder"])
        row = dict(source="x", game=1, round=5, key="k", actions=[self.q])
        v, = journal([row], [dict(trace_key="k", items=[item])])
        self.assertEqual(v["intent"], dict(t="g.move", to=dict(area="temp", idx=4)))
        self.assertEqual(v["missing"], ["uid"])
        self.assertEqual(v["policy_checks"], ["equipment_row_reorder"])
        self.assertEqual(self.q["action"], "item_drag")

    def test_same_cost_reorder_unobservable_and_different_cost_swap_is_reciprocal(self):
        self.assertIsNone(change(self.left, self.left, 1))
        exchange = decode([[506, 4], [654, 1]])
        self.assertTrue(change(self.left, exchange, 4)["swapped"])
        self.assertEqual(change(self.left, exchange, 4)["dest"], "t0")
        self.assertIsNone(change(self.left, decode([[506, 4], [654, 3]]), 4))
        self.assertIsNone(change(self.left, decode([[506, 1]]), 4))
        self.assertIsNone(change(self.left, self.right, 4))

    def test_camera_change_missing_frame_or_hover_abstains(self):
        self.assertIsNone(change(decode([[292, 1]], True), decode([[839, 1]], True), 1))
        self.assertIsNone(decode([[542, 3], [292, 2]], True))
        self.assertIsNone(decode([[505, 4], [506, 4]]))
        self.assertIsNone(reorder(self.q, dict(self.gear, hover={"slot": "h0"}), self.frames, self.rules))
        self.assertIsNone(reorder(self.q, self.gear, {**self.frames, 1.2: self.right}, self.rules))
        self.assertIsNone(reorder(self.q, self.gear, {**self.frames, 2.: None}, self.rules))
