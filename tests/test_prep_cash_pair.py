from copy import deepcopy
import unittest

from vodpipe import prep_cashout
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory


def bundle():
    old = event("move", 2., 2.4, 2.6, name="B", dest="h1", proof={})
    recent = event("drag", 2.8, 3.3, 3.5, name="A", proof={})
    sale = event("sell", 3.8, 4.16, 4.9, flags=["brief_popup", "unknown_name"], proof=dict(
                 grouped=1, old_gold=0, gold=2, income=2, panels=[4.16], left=[], right=[]))
    row = dict(start=1., t=6., actions=[old, recent, sale], automatic=[])
    frames = []
    for i in range(-12, 17):
        t = round(4+i*.04, 3)
        hand = {"h0": [4, 220, .83, False]}
        if i < 8:
            hand["h1"] = [3, 295, .85, False]
        if i < 0:
            hand["h2"] = [2, 370, .85, False]
        v = dict(t=t, visible=True, hand=hand, gold=int(i >= 0)+int(i >= 8),
                 box=[318, 343] if i == 4 else None)
        if i in (-9, -6, -4, 0, 1, 2, 3):
            v["pose"] = dict(t=t, passed=False, top="A" if i < 0 else "B", gap=.15, score=.59)
        if i in (-6, -5, -4, 1, 2, 3, 4):
            v["pointer"] = dict(t=t, score=.85, gray=.8, x=392 if i < 0 else 320, y=470, margin=.16)
        frames.append(v)
    return row, sale, frames


class DoubleSaleTests(unittest.TestCase):
    def test_both_moves_and_both_credits_are_needed(self):
        row, sale, frames = bundle()
        proofs, [(q, _)] = prep_cashout.resolve(row, {}, {sale["id"]: frames})
        self.assertEqual((q["origin"], q["name"]), ("h2", "A"))
        a, b = proofs[q["id"]], proofs[sale["id"]]
        self.assertEqual((a["gain"]["after"], b["gain"]["after"]), (1, 2))
        book = Inventory(1, {"A": 2, "B": 3}, {})
        book.slots["h2"] = book.create("A", 2)
        book.slots["h1"] = book.create("B", 3)
        previous = {a["move"]: book.slots["h2"]["ref"]}
        self.assertIsNone(prep_cashout.apply(q, a, book, previous))
        previous[b["move"]] = book.slots["h1"]["ref"]
        first = prep_cashout.apply(q, a, book, previous)
        self.assertEqual(first["name"], "A")
        self.assertIsNone(prep_cashout.apply(sale, b, book, previous))
        previous[q["id"]] = first["ref"]
        self.assertEqual(prep_cashout.apply(sale, b, book, previous)["name"], "B")
        self.assertEqual(book.slots, {})

    def test_cannot_split_a_single_credit_or_cross_an_action(self):
        row, sale, frames = bundle()
        for field in ("gold", "pose", "pointer", "box"):
            modified = deepcopy(frames)
            for v in modified:
                if 4 <= v["t"] < 4.32:
                    if field == "gold":
                        v["gold"] = 0
                    else:
                        v.pop(field, None)
            with self.subTest(field=field), self.assertRaises(ValueError):
                prep_cashout.resolve(row, {}, {sale["id"]: modified})
        row["actions"].append(event("buy", 3.9, 4.1, 4.25, name="C", proof={}))
        with self.assertRaises(ValueError):
            prep_cashout.resolve(row, {}, {sale["id"]: frames})
