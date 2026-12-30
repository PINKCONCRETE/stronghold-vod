from copy import deepcopy
import unittest

from vodpipe import prep_cashout
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory


def example(panels):
    pooled = dict(grouped=panels, gold=7, old_gold=5, income=None, gain_at=4.47, right=[])
    q = event("sell", 3.75, 3.84, 4.7, name="A", flags=["shared_income"],
              proof=dict(pooled, from_pose=True, left=["h1", "h2"] if panels == 1 else [], panels=[3.84]))
    row = dict(start=1., t=6., actions=[q], automatic=[])
    if panels == 2:
        row["actions"].append(event("sell", 3.83, 4.16, 4.5, flags=["unknown_name"],
                                    proof=dict(pooled, from_pose=False, left=[], panels=[4.16])))
    data = []
    for i in range(-12, 17):
        t = round(4+i*.04, 3)
        hand = {"h0": [4, 220, .83, False]}
        if i < 8:
            hand["h1"] = [2, 295, .85, False]
        if i < 0:
            hand["h2"] = [2, 370, .85, False]
        if -4 <= i < 0 or 4 <= i < 8:
            hand.clear()
        box = [393, 343] if i == -4 else [318, 343] if panels == 2 and i == 4 else None
        v = dict(t=t, visible=True, hand=hand, gold=5+int(i >= 0)+int(i >= 8), box=box)
        if -9 <= i <= -5 or 0 <= i <= 3:
            v["pose"] = dict(t=t, passed=True, top="A", gap=.24, score=.80)
            v["pose_slot"] = "h2" if i < 0 else "h1"
        if -7 <= i <= -4 or 1 <= i <= 4:
            v["pointer"] = dict(t=t, score=.85, gray=.8, x=392 if i < 0 else 320, y=470, margin=.16)
        data.append(v)
    return row, q, data


class ConsecutiveSales(unittest.TestCase):
    def test_one_or_two_popups_but_always_two_separate_instances(self):
        for panels in (1, 2):
            row, q, data = example(panels)
            proofs, added = prep_cashout.resolve(row, {}, {q["id"]: data})
            self.assertEqual(len(added), 2-panels)
            second = added[0][0] if added else row["actions"][-1]
            a, b = proofs[q["id"]], proofs[second["id"]]
            self.assertEqual((a["twin"], b["twin"]), (1, 2))
            book = Inventory(1, {"A": 2}, {})
            first, other = book.create("A", 2), book.create("A", 2)
            book.slots.update(h2=first, h1=other)
            refs = {}
            self.assertIsNone(prep_cashout.apply(second, b, book, refs))
            self.assertEqual(prep_cashout.apply(q, a, book, refs)["ref"], first["ref"])
            book.slots["h1"] = book.create("A", 2)
            self.assertIsNone(prep_cashout.apply(second, b, book, refs))
            book.slots["h1"] = other
            self.assertEqual(prep_cashout.apply(second, b, book, refs)["ref"], other["ref"])
            self.assertFalse(book.slots)

    def test_reject_wrong_slot_unread_middle_state_conflicting_pose_or_intervening_purchase(self):
        row, q, data = example(2)
        for k, x in (("pose_slot", "h2"), ("gold", 5), ("visible", False), ("pointer", None), ("hand", {})):
            invalid = deepcopy(data)
            for f in invalid:
                if 4. <= f["t"] <= 4.28:
                    f[k] = x
            with self.subTest(field=k), self.assertRaises(ValueError):
                prep_cashout.resolve(row, {}, {q["id"]: invalid})
        invalid = deepcopy(data)
        next(v["pose"] for v in invalid if v.get("pose"))["top"] = "B"
        with self.assertRaises(ValueError):
            prep_cashout.resolve(row, {}, {q["id"]: invalid})
        row["actions"].append(event("buy", 3.99, 4.02, 4.1, name="B", proof={}))
        with self.assertRaises(ValueError):
            prep_cashout.resolve(row, {}, {q["id"]: data})
