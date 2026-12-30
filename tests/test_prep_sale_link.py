import unittest
from copy import deepcopy
from types import SimpleNamespace

import numpy as np

from vodpipe import prep_cashout, prep_receipt_slots, prep_refund, prep_sale_cycle, prep_sale_exam, prep_sale_link
from vodpipe.prep_actions import event


def hand(times, slots, **names):
    return dict(times=times, slots=slots, shelf=None, layout=None,
                names={s: dict(times=times, name=n) for s, n in names.items()})


def samples():
    rows = []
    for i in range(-12, 10):
        t = round(4.+i*.04, 3)
        slots = {"h0": [1, 220, .9], "h2": [3, 375, .9], "h3": [2, 455, .92]}
        if i < 0:
            slots["h1"] = [4, 295, .91]
        row = dict(t=t, gold=int(i >= 0), hand=slots, visible=True, box=[318, 343] if i == -3 else None)
        if i in (-8, -7, -6, -5, -4, -3, -2):
            row["pointer"] = dict(t=t, score=.85, gray=.8, x=320, y=472, margin=.17)
        if i in (-10, -7, -5):
            row["pose"] = dict(t=t, passed=True, top="A", gap=.2, score=.9)
        rows.append(row)
    return rows


class RapidReceiptTests(unittest.TestCase):
    def setUp(self):
        self.buy = event("buy", 3.18, 3.55, 3.7, kind_of_card="chess", name="A", proof=dict(confirm_frames=2))
        self.sale = event("sell", 3.6, 3.88, 4.4, flags=["unknown_name"],
                          proof=dict(panels=[3.88], grouped=1, gold=1, old_gold=0, income=1,
                                     gain_at=4.2, left=[], right=[]))
        self.a = {"h0": 1, "h2": 3, "h3": 2}
        self.b = dict(self.a, h1=4)
        self.pre = hand([3.15, 3.28], self.a)
        self.v = dict(rapid_hand=samples(), exit=dict(before=hand([3.72, 3.8], self.b),
                                                    after=hand([4.2, 4.3], self.a)))
        self.card = dict(name="A", tier=4, ref="C", received=self.buy["id"])

    def contact(self):
        return prep_sale_link._contact(self.buy, self.sale, self.pre, self.v)

    def test_quick_exit_needs_three_intervening_frames_and_the_same_receipt(self):
        middle, link = self.contact()
        self.assertEqual(middle["times"], [3.76, 3.8, 3.84])
        self.v["rapid_receipt"] = link
        book = SimpleNamespace(slots={"h1": self.card}, gains={self.buy["id"]: "C"})
        def test():
            return prep_sale_link.identify(self.sale, self.v, book, {self.buy["id"]: self.buy})
        self.assertEqual(test()["ref"], "C")
        self.card["ref"] = "copy"
        self.assertIsNone(test())
        self.v["rapid_hand"] = [r for r in self.v["rapid_hand"] if r["t"] != 3.8]
        self.assertIsNone(self.contact())

    def test_extra_hand_change_disagreement_or_missing_popup_blocks(self):
        for mutate in ("neighbor", "name", "pointer", "box", "amount"):
            with self.subTest(mutate=mutate):
                self.setUp()
                if mutate == "neighbor":
                    self.v["exit"]["after"]["slots"] = dict(self.a, h3=3)
                elif mutate == "name":
                    self.sale["name"] = "B"
                elif mutate == "amount":
                    self.sale["proof"]["gold"] = 2
                else:
                    for r in self.v["rapid_hand"]:
                        r.pop(mutate, None)
                self.assertIsNone(self.contact())

    def test_recheck_uses_local_income_and_compares_only_reserve_slots(self):
        self.sale.update(name="A")
        self.sale["proof"].update(from_pose=True)
        a, b = self.v["exit"]["before"], self.v["exit"]["after"]
        a.update(times=[3.55, 3.61, 3.68, 3.74, 3.81], slots={**self.b, "2,9": 4})
        a["names"]["h1"] = dict(name="A", times=a["times"])
        b["slots"] = {**self.a, "2,9": 4}
        self.v["exit"]["dialog"] = [dict(t=3.88, pose="A", tier=4, x=318, score=.86)]
        self.v["sale_recheck"] = dict(rows=samples())
        def test():
            return prep_sale_exam.assess(self.sale, self.v, {"h1": self.card})
        self.assertEqual(test()["basis"], "sale_popup_loss")
        b["slots"]["2,9"] = 5
        self.assertIsNone(test())
        b["slots"]["2,9"] = 4
        self.v["exit"]["dialog"][0]["x"] += 80
        self.assertIsNone(test())

    def test_visible_income_before_popup_and_same_unit_do_not_sell(self):
        self.sale.update(name="A")
        self.sale["proof"].update(from_pose=True, old_gold=0, gold=2, income=2)
        self.v["exit"] = dict(before=hand([3.63, 3.71, 3.79], self.b, h1="A"),
                              after=hand([4.12, 4.2, 4.28, 4.36], self.b, h1="A"),
                              dialog=[dict(t=3.88, pose="A", tier=4, x=318, score=.91)])
        self.v["sale_recheck"] = dict(rows=[dict(r, gold=2, hand=samples()[0]["hand"]) for r in samples()])
        def test():
            return prep_sale_exam.assess(self.sale, self.v, {"h1": self.card})
        self.assertFalse(test()["applied"])
        self.assertEqual(test()["basis"], "sale_retained")
        self.v["sale_recheck"]["rows"][7]["gold"] = 0
        self.assertIsNone(test())


class SaleBetweenPurchasesTests(unittest.TestCase):
    def setUp(self):
        self.a = event("buy", 3.1, 3.4, 3.5, kind_of_card="chess", name="A", proof=dict(confirm_frames=2))
        self.b = event("refresh", 4.35, 4.6, 4.6, proof={})
        self.action = dict(actions=[self.a, self.b], automatic=[])
        old = {"h0": 1, "h2": 3, "h3": 2}
        self.v = dict(before=hand([3.1, 3.2], old), after=hand([3.6, 3.72], dict(old, h1=4)))
        self.data = [dict(f, refund=3 if f["box"] else None, gold=f["gold"]*3) for f in samples()]

    def resolve(self):
        key = self.a["id"]
        return prep_sale_cycle.resolve(self.action, {key: self.v}, {key: self.data})

    def test_signed_single_digit_requires_plus_and_uncropped_glyph(self):
        image = np.zeros((60, 95, 3), dtype=np.uint8)
        area = image[11:27, 42:69]
        area[3:14, 16:18] = 220
        area[3:5, 14:17] = 220
        area[12:14, 13:21] = 220
        self.assertIsNone(prep_refund.amount(image, (13, 54)))
        area[7:9, 4:12] = 220
        area[4:12, 7:9] = 220
        self.assertEqual(prep_refund.amount(image, (13, 54)), 1)
        self.assertIsNone(prep_refund.amount(image, (84, 54)))
        area[:, :, 0] = 32
        self.assertIsNone(prep_refund.amount(image, (13, 54)))

    def test_signed_income_and_instance_required_even_for_a_matching_name(self):
        proofs, [(q, details)] = self.resolve()
        p = proofs[q["id"]]
        self.assertEqual((p["slot"], p["refund"], p["gain"]["after"]), ("h1", 3, 3))
        self.assertEqual((p["purchased"], p["source"]), (self.a["id"], self.b["id"]))
        self.assertEqual(details["cashout"], p)
        card = dict(name="A", tier=4, ref="old", received=self.a["id"])
        book = SimpleNamespace(slots={"h1": card}, gains={self.a["id"]: "new"}, seen={})
        self.assertIsNone(prep_cashout.apply(q, p, book, {}))
        card["ref"] = "new"
        self.assertEqual(prep_cashout.apply(q, p, book, {})["ref"], "new")
        self.assertNotIn("h1", book.slots)

    def test_no_sale_on_mismatched_popup_incomplete_hand_or_other_action(self):
        for key in ("unread", "wrong", "touch", "neighbor", "late", "early", "overlap", "intervening"):
            with self.subTest(key=key):
                self.setUp()
                if key in ("unread", "wrong"):
                    next(v for v in self.data if v["box"])["refund"] = 1 if key == "wrong" else None
                if key == "touch":
                    for f in self.data:
                        f.pop("pointer", None)
                if key == "neighbor":
                    for f in self.data:
                        if f["t"] >= 4.:
                            f["hand"]["h0"][0] = 3
                if key == "late":
                    self.data[-1]["t"] = self.b["t_s"]+.12
                if key == "early":
                    self.v["before"]["times"] = [3.0, 3.42]
                if key == "overlap":
                    self.v["after"]["times"].append(3.88)
                if key == "intervening":
                    self.action["automatic"].append(event("promotion", 3.61, 3.7, 3.76))
                with self.assertRaises(ValueError):
                    self.resolve()

    def test_only_one_proven_debit_can_fund_next_roll(self):
        self.data.extend(dict(self.data[-1], gold=2, t=t) for t in (4.4, 4.44))
        _, [(q, v)] = self.resolve()
        link = prep_sale_cycle.link_roll
        p = v["cashout"]
        state = dict(status="uncertain", before_s=4.35, after_s=4.6, changed=[0, 2], sold=[])
        result = link(state, q["id"], p)
        self.assertEqual((result["payment"], result["debit"]["times"][2]), ("paid", 4.4))
        for other in (dict(payment="free"), dict(changed=[]), dict(before_s=4.59),
                      dict(sold=[0]), dict(buy="other"), dict(status="credit_visible")):
            candidate = dict(state, **other)
            self.assertEqual(link(candidate, q["id"], p), candidate)


class ShopRecoveryTests(unittest.TestCase):
    def test_name_and_panel_required_for_sale_before_uncertain_shop(self):
        q = event("uncertain", 4.6, 5., 5., before={"gold": None}, after={"gold": 0},
                  proof=dict(confirm_frames=0), flags=["conflicting_changes"])
        row = dict(start=3., t=6., actions=[q], automatic=[])
        rows = samples()
        proofs, [(extra, _)] = prep_cashout.resolve(row, {}, {q["id"]: rows})
        self.assertEqual(extra["name"], "A")
        self.assertEqual(proofs[extra["id"]]["source"], q["id"])
        for key in ("pose", "box", "pointer"):
            d = deepcopy(rows)
            for r in d:
                r.pop(key, None)
            with self.assertRaises(ValueError):
                prep_cashout.resolve(row, {}, {q["id"]: d})

    def test_receipt_only_rejoins_unique_new_slot_with_matching_payment(self):
        q = event("uncertain", 4.6, 5., 5., proof=dict(confirm_frames=1))
        row = dict(start=3., t=6., actions=[q], automatic=[])
        rc = dict(name="A", price=3, slot=1, kind="chess", accepted=True, recovered=True, reward_bridge=False,
                  immediate=dict(paid=3), proof=dict(covers=[4.8], other=[], linked=[], interrupted=False, different=False))
        v = dict(before=hand([4.4, 4.5, 4.6], {"h0": 1}), after=hand([5.1, 5.2, 5.3], {"h0": 1, "h1": 4}))
        def apply():
            return prep_receipt_slots.apply(row, {q["id"]: rc}, {q["id"]: v}, {q["id"]: "h1"})
        self.assertEqual(apply()["actions"][0]["action"], "buy")
        self.assertEqual(q["action"], "uncertain")
        rc["immediate"]["paid"] = 2
        with self.assertRaises(ValueError):
            apply()
        rc["immediate"]["paid"] = 3
        v["after"]["slots"]["h2"] = 2
        with self.assertRaises(ValueError):
            apply()
