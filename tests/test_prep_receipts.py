from copy import deepcopy
import unittest

import cv2
import numpy as np

from vodpipe.faces import card_key, encode_card
from vodpipe.prep_actions import event
from vodpipe.prep_counter import compare
from vodpipe.prep_icons import CardBank, valid_label
from vodpipe.prep_payment import settle
from vodpipe.prep_receipts import _agree, describe, interpret, plan, validate
from vodpipe.prep_timeline import proposal


def transaction():
    def view(t, value, target, state, capacity):
        others = [dict(name=name, kind="chess", status="offer") for name in ("B", "C", "D")]
        return dict(t=t, anchor=.97, viewport="canvas_16x9", segment=0, view=state, gold=value, level=1,
                    capacity=capacity, free=0, cards=[dict(status=target, face="card" if target == "offer"
                                                       else None), *others])
    rows = [view(1., 7, "offer", "full", "roster_full"), view(1.1, 7, "offer", "full", "roster_full"),
            view(1.2, 7, "cover", "confirm", None), view(1.3, 5, "sold", "shop", None),
            view(1.4, 5, "sold", "shop", None)]
    q = event("uncertain", 1.1, 1.3, 1.3, slot=0, flags=["capacity_warning"],
              before=dict(gold=7, level=1, free=0), after=dict(gold=5, level=1, free=0), proof={})
    record = dict(actions=[q], t=3., start=.8, shop_key="one")
    cards = [dict(price=2, kind="item", name="Lamp", via="template") for _ in range(2)]
    return record, q, rows, cards


class ReceiptTests(unittest.TestCase):
    @staticmethod
    def existing():
        row, q, rows, cards = transaction()
        q.update(action="buy", t_s=1.2, flags=["unreadable_card"], name=None, intent="g.buy",
                 proof=dict(confirm_frames=1, before_frames=2, after_frames=2))
        return row, q, rows, cards

    def test_name_only_when_gaining_free_credits_does_not_introduce_a_purchase(self):
        row, q, rows, cards = self.existing()
        q["after"]["free"] = 3
        pay = [dict(t=t, gold=v) for t, v in ((1., 7), (1.1, 7), (1.3, 5), (1.4, 5))]
        rc = describe(q, row, plan(q, rows), cards, [], payment=pay)
        self.assertTrue(rc["identity_only"])
        self.assertFalse(rc["accepted"] or rc["recovered"])
        self.assertEqual(rc["reasons"], ["level_or_refresh"])
        guess = proposal(dict(q, receipt=rc), None)
        self.assertIn("shop_balance_review", guess["policy_checks"])
        self.assertEqual(guess["observed"]["name"], "Lamp")
        self.assertIsNone(q["name"])
        self.assertNotIn("identity_only", describe(q, row, plan(q, rows), cards, []))
        q["after"]["level"] = 2
        self.assertNotIn("identity_only", interpret(q, rc["proof"]))
        q.update(action="uncertain", intent=None)
        self.assertIsNone(proposal(dict(q, receipt=rc), None))

    def test_price_and_net_cost_stay_separate_and_require_two_strong_readings(self):
        row, q, rows, cards = self.existing()
        hit = dict(template="key", art=.95, text=.81, margin=.48)
        cards = [dict(v, price=5, via="icon", icon=hit.copy()) for v in cards]
        rc = describe(q, row, plan(q, rows), cards, [])
        self.assertEqual((rc["price"], rc["paid"]), (5, 2))
        self.assertTrue(rc["identity_only"])
        self.assertFalse(rc["accepted"])
        self.assertEqual(rc["reasons"], ["cost_unverified"])
        self.assertNotIn("immediate", proposal(dict(q, receipt=rc), None)["observed"])
        cards[0]["icon"]["text"] = .57
        self.assertNotIn("identity_only", describe(q, row, plan(q, rows), cards, []))
        cards[0]["icon"]["text"] = .81
        q["proof"]["before_frames"] = 1
        self.assertNotIn("identity_only", describe(q, row, plan(q, rows), cards, []))

    def test_roster_limit_permits_only_equipment_with_independent_payment(self):
        row, q, rows, cards = transaction()
        original = deepcopy(row)
        rec = describe(q, row, plan(q, rows), cards, [])
        self.assertTrue(rec["recovered"])
        self.assertEqual(rec["proof"]["covers"], [1.2])
        projected = proposal(dict(q, receipt=rec), None)
        self.assertEqual(projected["intent"], {"t": "g.buy", "slot": 0})
        self.assertEqual(projected["observed"]["name"], "Lamp")
        self.assertEqual(original, row)
        self.assertIsNone(proposal(q, None))
        for key, value in (("kind", "chess"), ("price", 3), ("name", None)):
            changed = [dict(c, **{key: value}) for c in cards]
            self.assertFalse(describe(q, row, plan(q, rows), changed, [])["accepted"])

    def test_mixed_limits_and_multiple_slots_are_ambiguous(self):
        row, q, rows, cards = transaction()
        rows[1]["capacity"] = None
        self.assertFalse(describe(q, row, plan(q, rows), cards, [])["accepted"])
        rows[1]["capacity"] = "equipment_full"
        self.assertFalse(describe(q, row, plan(q, rows), cards, [])["accepted"])
        for v in rows[-2:]:
            v["cards"][1] = {"status": "sold"}
        self.assertIsNone(plan(q, rows))

    def test_no_new_action_after_cuts_different_names_or_other_payments(self):
        for hazard in ("missing", "multiple", "peer", "unread", "income", "level", "free"):
            row, q, rows, cards = transaction()
            if hazard == "missing":
                del rows[2]
            elif hazard == "multiple":
                rows[2]["cards"][2]["status"] = "cover"
            elif hazard == "peer":
                for s in rows[-2:]:
                    s["cards"][2]["name"] = "X"
            elif hazard == "unread":
                cards[1]["name"] = None
            elif hazard == "income":
                rows[-1]["gold"] = 8
            else:
                q["after"][hazard] += 1
            self.assertFalse(describe(q, row, plan(q, rows), cards, [])["accepted"], hazard)

    def test_previously_linked_action_is_not_a_second_sale(self):
        row, q, rows, cards = transaction()
        other = event("buy", 1.1, 1.2, 1.3, slot=0, proof={}, flags=["reward_bridge"])
        row["actions"].append(other)
        rc = describe(q, row, plan(q, rows), cards, [])
        self.assertFalse(rc["accepted"])
        self.assertEqual(rc["proof"]["linked"], [other["id"]])
        self.assertIsNone(proposal(dict(q, receipt=rc), None))

    def test_receipt_cache_cannot_cross_a_boundary(self):
        row, q, rows, cards = transaction()
        r = describe(q, row, plan(q, rows), cards, [])
        for key, value in (("id", "x"), ("slot", 2), ("shop_key", "other"), ("covers", [1.1, 1.2]),
                           ("linked", ["fake"]), ("payment", [dict(t=100., gold=5)])):
            with self.assertRaises(ValueError):
                validate(q, dict(r, proof=dict(r["proof"], **{key: value})), row)
        with self.assertRaises(ValueError):
            validate(q, dict(r, name="Other"), row)
        rows[2]["segment"] += 1
        self.assertIsNone(plan(q, rows))

    def test_raw_buy_can_get_a_name_without_a_new_action(self):
        row, q, rows, cards = transaction()
        q.update(action="buy", intent="g.buy", name=None, kind_of_card=None)
        del rows[2]
        rc = describe(q, row, plan(q, rows), cards, [])
        self.assertTrue(rc["accepted"])
        self.assertFalse(rc["recovered"])
        self.assertIn("no_confirmation", rc["reasons"])

    def test_change_of_balance_needs_two_independent_observations_each_side(self):
        dense = [dict(t=t, gold=v) for t, v in ((1., 3), (1.066, 3), (1.10, 3),
                                               (1.25, 0), (1.283, 0), (1.316, 0))]
        self.assertEqual(settle(dense, [1.15])["times"], [1., 1.1, 1.25, 1.316])
        for i in (1, 4):
            conflict = list(dense)
            conflict[i] = dict(dense[i], gold=2)
            self.assertIsNone(settle(conflict, [1.15]))
        self.assertIsNone(settle(dense[1:], [1.15]))
        self.assertIsNone(settle(dense[:-1], [1.15]))
        money = [dict(t=t, gold=v) for t, v in ((1., 7), (1.1, 7), (1.3, 5), (1.4, 5))]
        self.assertEqual(settle(money, [1.2])["paid"], 2)
        for bad in (money[1:], money[:-1], money+[dict(t=1.5, gold=6)],
                    [*money[:2], dict(t=1.25, gold=9), *money[2:]]):
            self.assertIsNone(settle(bad, [1.2]))
        row, q, samples, cards = transaction()
        rc = describe(q, row, plan(q, samples), cards, [], payment=money)
        self.assertTrue(rc["accepted"])
        money[0]["gold"] = money[1]["gold"] = 8
        self.assertFalse(interpret(q, rc["proof"])["accepted"])


class CardTemplates(unittest.TestCase):
    def test_portrait_needs_bonds_symbol_and_name_even_if_the_face_matches(self):
        rng = np.random.default_rng(12)
        a, b = rng.integers(10, 235, (2, 74, 58, 3), dtype=np.uint8)
        labels = [dict(name=n, id=card_key(c), png=encode_card(c)) for n, c in (("X", a), ("Y", b))]
        bank = CardBank(labels, {"X": False, "Y": False})
        card = cv2.resize(a, (174, 222), interpolation=cv2.INTER_NEAREST)
        card[117:202, 100:155] = 241
        result = bank.match((card*.64).astype(np.uint8))
        self.assertTrue(valid_label(result))
        self.assertEqual((result["via"], result["name"], result["kind"]), ("portrait", "X", "chess"))
        self.assertFalse(valid_label(dict(result, kind="item")))
        self.assertFalse(valid_label(dict(result, portrait={})))
        self.assertFalse(valid_label(dict(result, portrait=dict(result["portrait"], margin=.05))))
        for y, x in ((40, 4), (56, 4), (56, 15), (13, 24)):
            mixed = a.copy()
            mixed[y:y+14, x:x+27] = b[y:y+14, x:x+27]
            self.assertIsNone(bank.match(cv2.resize(mixed, (174, 222), interpolation=cv2.INTER_NEAREST)))
        duplicate = a.copy()
        duplicate[0] = b[0]
        labels[1] = dict(name="Y", png=encode_card(duplicate), id=card_key(duplicate))
        self.assertIsNone(CardBank(labels, {"X": False, "Y": False}).match(card))

    def test_same_art_in_grey_and_occluded_card_with_identical_title(self):
        rng = np.random.default_rng(845)
        a, b = rng.integers(28, 248, (2, 222, 174, 3), dtype=np.uint8)
        dim = (a*.65).astype(np.uint8)
        self.assertTrue(_agree(compare(0, [a, a], [dim, dim])))
        self.assertFalse(_agree(compare(0, [a], [dim, dim])))
        self.assertFalse(_agree(compare(0, [a, a], [b, b])))
        b[163:194] = a[163:194]
        self.assertTrue(_agree(compare(0, [a, a], [b, b])))
        b[163:194, 10:37] = 0
        self.assertFalse(_agree(compare(0, [a, a], [b, b])))

    def test_templates_need_approval_and_a_distinct_runner_up(self):
        rng = np.random.default_rng(45)
        a, b, unknown = rng.integers(0, 255, (3, 74, 58, 3), dtype=np.uint8)
        cards = [dict(name=label, id=card_key(c), png=encode_card(c)) for label, c in (("A", a), ("B", b))]
        with self.assertRaises(ValueError):
            CardBank(cards, {"A": True, "B": False})
        with self.assertRaises(ValueError):
            CardBank(cards, {"B": True})
        reader = CardBank(cards, {"A": True, "B": True})
        self.assertEqual(reader.match(cv2.resize(a, (174, 222)))["name"], "A")
        self.assertIsNone(reader.match(cv2.resize(unknown, (174, 222))))
        a[55:65] = b[55:65]
        self.assertIsNone(reader.match(cv2.resize(a, (174, 222))))
