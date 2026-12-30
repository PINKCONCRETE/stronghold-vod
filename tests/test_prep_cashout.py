from copy import deepcopy
import unittest

from vodpipe import prep_cashout as cash
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_timeline import proposal


def evidence(rapid=False):
    slot = "h1"
    if rapid:
        e = event("refresh", 4.1, 4.4, 4.4, payment="unknown", after={"gold": 0}, proof={})
    else:
        e = event("sale_window", 3.5, 4.1, 4.5, flags=["popup_unseen"], name="A", origin=slot,
                  proof=dict(panels=[], gold=1, left=[slot], right=[]))
    frames = []
    for i in range(-11, 9):
        t = round(4+i*.04, 3)
        hand = {"h0": [4, 220, .83, False]}
        if i < 0:
            hand[slot] = [3, 295, .88, False]
        v = dict(t=t, visible=True, hand=hand, gold=int(i >= 0 and (not rapid or i < 5)),
                 box=[318, 343] if rapid and i == -3 else None)
        if i in (-10, -7, -5):
            v["pose"] = dict(t=t, passed=True, top="A", gap=.2, score=.9)
        if i in (-6, -5, -4):
            v["pointer"] = dict(t=t, score=.85, gray=.8, x=320, y=470, margin=.16)
        frames.append(v)
    row = dict(start=3., t=6., actions=[e], automatic=[])
    changes = {e["id"]: dict(status="uncertain", changed=[0, 1, 2], buy=None)} if rapid else {}
    return e, row, frames, changes


class CashoutTests(unittest.TestCase):
    def test_bought_unit_and_immediate_offer_need_the_same_instance(self):
        _, _, frames, _ = evidence()
        for f in frames:
            f.pop("pose", None)
        purchase = event("buy", 3., 3.3, 3.5, name="吉星", kind_of_card="chess",
                         after={"gold": 0}, proof=dict(confirm_frames=1))
        offer = event("reward", 4.15, 5., 5.2, name="A", options=["A", "B", "C"],
                      kind_of_card="chess", proof={})
        row = dict(start=2., t=6., actions=[purchase, offer], automatic=[])
        data = {purchase["id"]: frames}
        proofs, [(q, _)] = cash.resolve(row, {}, data)
        proof = proofs[q["id"]]
        self.assertEqual(proof["offer"], offer["id"])
        book = Inventory(1, {"吉星": 3}, {})
        card = book.create("吉星", 3, received=purchase["id"])
        book.slots["h1"] = card
        self.assertIsNone(cash.apply(q, proof, book, {}))
        book.gains[purchase["id"]] = card["ref"]
        self.assertEqual(cash.apply(q, proof, book, {})["name"], "吉星")
        offer["parent"] = "known"
        with self.assertRaises(ValueError):
            cash.resolve(row, {}, data)

    def test_cursor_is_not_enough(self):
        q, row, frames, changes = evidence()
        def result():
            return cash.candidate(row, q, frames, 3.74, 4.22)
        value = result()
        self.assertTrue(value)
        self.assertEqual(value["gain"]["after"], 1)
        for field in ("pointer", "pose"):
            changed = deepcopy(frames)
            for v in changed:
                v.pop(field, None)
            with self.assertRaises(ValueError):
                cash.resolve(row, changes, {q["id"]: changed})
        frames[10]["visible"] = False
        self.assertIsNone(result())
        frames[10]["visible"] = True
        for v in frames:
            v["gold"] = 0
        self.assertIsNone(result())

    def test_verified_gain_may_project_a_review_only_sell(self):
        q, row, frames, changes = evidence()
        linked, extra = cash.resolve(row, changes, {q["id"]: frames})
        self.assertEqual(extra, [])
        book = Inventory(1, {"A": 3}, {})
        book.slots["h1"] = book.create("A", 3)
        proof = linked[q["id"]]
        self.assertIsNone(cash.apply(q, dict(proof, move="other"), book, {"other": "wrong"}))
        outcome = cash.apply(q, proof, book, {})
        self.assertNotIn("h1", book.slots)
        self.assertFalse(q["intent"])
        result = proposal(q, dict(outcome, action=q["action"]))
        self.assertEqual(result["intent"], {"t": "g.sell"})
        self.assertEqual(result["missing"], ["uid"])
        self.assertIsNone(cash.apply(q, proof, book, {}))

    def test_only_one_hand_slot_can_change(self):
        q, row, frames, changes = evidence()
        for v in frames:
            if v["t"] >= 4.:
                v["hand"]["h0"][0] = 5
        with self.assertRaises(ValueError):
            cash.resolve(row, changes, {q["id"]: frames})

    def test_covered_balance_needs_a_stable_hand_loss_inside_the_gap(self):
        _, _, frames, _ = evidence()
        for v in frames:
            if 4 <= v["t"] < 4.08:
                v["gold"] = None
        def check():
            return list(cash.rises(frames, 4., 4.2, False))
        self.assertEqual([g["t"] for g in check()], [4.08])
        first = next(v for v in frames if v["t"] == 4)
        first["visible"] = False
        self.assertFalse(check())
        first["visible"] = True
        first["hand"]["h0"][0] += 1
        self.assertFalse(check())

    def test_direct_sale_needs_the_exact_moved_instance_and_roll_charge(self):
        q, row, frames, changes = evidence(rapid=True)
        move = event("move", 3., 3.39, 3.8, name="A", origin="h3", dest="h1",
                     proof=dict(left=["h3"], right=["h1"]))
        row["actions"].insert(0, move)
        for f in frames:
            f.pop("pose", None)
            f["box"] = None
            if 3.88 <= f["t"] < 4.:
                f["pointer"] = dict(t=f["t"], score=.85, gray=.8, x=320, y=470, margin=.16)
        changes[q["id"]].update(payment="paid", status="active",
                                debit=dict(before=1, after=0, times=[4.12, 4.16, 4.2, 4.24]))
        data = {q["id"]: frames}
        proofs, [(sale, _)] = cash.resolve(row, changes, data)
        proof = proofs[sale["id"]]
        self.assertEqual(sale["proof"]["panels"], [])
        self.assertEqual(proof["move"], move["id"])
        self.assertIn("no_dialog", sale["flags"])
        book = Inventory(1, {"A": 3}, {})
        card = book.slots["h1"] = book.create("A", 3)
        self.assertIsNone(cash.apply(sale, proof, book, {move["id"]: "another"}))
        self.assertTrue(cash.apply(sale, proof, book, {move["id"]: card["ref"]})["applied"])
        for patch in (dict(dest="h2"), dict(name=None), dict(proof=dict(left=["h3"], right=["h0"]))):
            with self.assertRaises(ValueError):
                cash.resolve(dict(row, actions=[dict(move, **patch), q]), changes, data)
        with self.assertRaises(ValueError):
            cash.resolve(dict(row, actions=row["actions"]+[sale]), changes, data)
        conflict = deepcopy(frames)
        conflict[3]["pose"] = dict(t=conflict[3]["t"], passed=True, top="B", gap=.2, score=.9)
        with self.assertRaises(ValueError):
            cash.resolve(row, changes, {q["id"]: conflict})
        changes[q["id"]]["debit"]["times"][2] = 4.33
        with self.assertRaises(ValueError):
            cash.resolve(row, changes, data)

    def test_roll_may_follow_a_stable_gain_by_four_tenths(self):
        _, _, frames, _ = evidence(rapid=True)
        for v in frames:
            if v["t"] >= 4.:
                v["gold"] = 1
        for t in (4.36, 4.4, 4.44):
            frames.append(dict(frames[-1], t=t, gold=int(t < 4.4)))
        self.assertEqual(next(cash.rises(frames, 4., 4.1, True))["spent"], 4.4)
        frames[-1]["gold"] = 1
        self.assertEqual(list(cash.rises(frames, 4., 4.1, True)), [])

    def test_flash_purchase_requires_the_sell_panel_and_spending_the_proceeds(self):
        q, row, frames, changes = evidence(rapid=True)
        links, extra = cash.resolve(row, changes, {q["id"]: frames})
        (sale, _), = extra
        self.assertEqual(sale["action"], "sell")
        self.assertTrue(sale["proof"]["panels"])
        self.assertLess(links[sale["id"]]["before"]["times"][-1], sale["t_s"])
        state = cash.link_roll(changes[q["id"]], sale["id"], links[sale["id"]])
        self.assertEqual(state["debit"]["before"], 1)
        self.assertEqual(state["payment"], "paid")
        for v in frames:
            v["box"] = None
        with self.assertRaises(ValueError):
            cash.resolve(row, changes, {q["id"]: frames})
