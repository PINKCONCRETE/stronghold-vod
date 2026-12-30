"""Regression coverage for names and slots across reward/sale interruptions."""
import unittest
from copy import deepcopy

from vodpipe import prep_confirmation, prep_proceeds, prep_receipts, prep_reserve
from vodpipe.prep_inventory import Inventory


class ReserveTests(unittest.TestCase):
    def setUp(self):
        self.card = dict(ref="c", name="A", tier=3)
        self.last = dict(t=4., reserve=[dict(t=1., name="A", slot="h2", tier=3)])
        self.step = dict(applied=True, action="drag", id="transfer", t_s=2.,
                         origin="h2", dest="h3", ref="c", verb="reorder", name="A",
                         before={"h2": self.card}, after={"h3": self.card},
                         evidence=dict(after=dict(slots={"h3": 3}, times=[2.2, 2.4])))
        self.row = dict(t=10., start=6., actions=[], automatic=[],
                        sightings=[dict(start=6.2, t=t, name="A", slot="h3", tier=3) for t in (6.4, 6.6)])

    def read(self):
        return prep_reserve.boundary(self.last, [self.step], self.step["after"], self.row)

    def test_preserve_new_slot_only_after_independent_reobservation(self):
        kept, links = self.read()
        self.assertFalse(kept)
        self.assertEqual([v["slot"] for v in links], ["h3"])
        book = Inventory(1, {"A": 3}, {})
        prep_reserve.attach(book, self.step["after"], links)
        self.assertEqual(book.slots["h3"]["ref"], "c")
        self.assertNotIn("h2", book.slots)
        self.row["sightings"].pop()
        self.assertEqual(self.read(), ([], []))

    def test_reject_identity_after_an_intervening_action(self):
        self.row["actions"].append(dict(action="buy", t_s=6.5))
        self.assertEqual(self.read(), ([], []))
        self.row["actions"].clear()
        self.row["sightings"][0].update(slot="h2")
        self.assertEqual(self.read(), ([], []))

    def test_unresolved_motion_or_newer_sighting_does_not_clear_the_hand(self):
        self.step["applied"] = False
        self.assertEqual(self.read(), (self.last["reserve"], []))
        self.step["applied"] = True
        self.last["reserve"][0]["t"] = 2.9
        self.assertEqual(self.read(), (self.last["reserve"], []))


class SaleTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="sell", flags=["unknown_name"], t_s=2.,
                      proof=dict(panels=[1.96, 2.], gain_at=2.2, left=[], right=[], grouped=1, old_gold=0, gold=1))
        other = {"h1": 1, "h3": 2, "h4": 3}
        pre = dict(times=[1.45, 1.6, 1.74], slots=dict(other, h8=4),
                   names={"h8": dict(name="A", times=[1.45, 1.6])})
        post = dict(times=[2.3, 2.4, 2.5], slots=other, names={})
        self.view = dict(exit=dict(before=pre, after=post, dialog=[dict(t=t) for t in (1.96, 2.)]))
        self.slots = {"h8": dict(ref="a", name="A", tier=4)}

    def read(self):
        return prep_proceeds.isolated(self.q, self.view, self.slots)

    def test_temporary_panel_occlusion_requires_prior_pose_and_exact_payment(self):
        self.assertEqual(self.read()["origin"], "h8")
        self.q["proof"]["gold"] = 2
        self.assertIsNone(self.read())
        self.q["proof"]["gold"] = 1
        self.view["exit"]["before"]["names"].clear()
        self.assertIsNone(self.read())

    def test_do_not_assign_a_sale_when_another_slot_changes(self):
        self.view["exit"]["after"]["slots"]["h1"] = 2
        self.assertIsNone(self.read())

    def test_earlier_purchase_can_link_a_single_frame_sale_with_visible_loss(self):
        self.view["exit"]["before"]["names"].clear()
        self.view["exit"]["dialog"].pop(0)
        self.q.update(name="A")
        self.q["proof"].update(left=["h8"], buy_id="buy", seller_seen=1.5)
        self.slots["h8"]["received"] = "buy"
        self.assertEqual(self.read()["ref"], "a")
        self.slots["h8"]["received"] = "another"
        self.assertIsNone(self.read())

    def test_block_a_conflicting_or_missing_dialog(self):
        self.view["exit"]["dialog"][0].update(pose="B")
        self.assertIsNone(self.read())
        self.view["exit"]["dialog"].clear()
        self.assertIsNone(self.read())


class LatePurchaseTests(unittest.TestCase):
    def test_unknown_transaction_needs_a_single_stable_sale_and_only_rewards_in_between(self):
        q = dict(action="uncertain", id="q", flags=["interrupted_view", "conflicting_changes"],
                 before_s=1., after_s=3.)
        row = dict(actions=[q, dict(id="r", action="reward_window", kind_of_card="chess",
                                    options=["A", "B", "C"], before_s=1.6)])
        receipt = dict(name="D", kind="chess", price=1, paid=1, reasons=["shop_interrupted", "no_confirmation"],
                       proof=dict(before=[dict(name="D") for _ in range(3)], other=["r"],
                                  covers=[], linked=[], different=False))
        self.assertEqual(prep_confirmation.eligible(q, row, receipt), 1.6)
        for update in (dict(paid=0), dict(reasons=["level_or_refresh"]),
                       dict(proof=dict(receipt["proof"], other=["other"]))):
            self.assertIsNone(prep_confirmation.eligible(q, row, dict(receipt, **update)))
        receipt["proof"]["before"][0]["name"] = None
        self.assertIsNone(prep_confirmation.eligible(q, row, receipt))

    def test_recover_hidden_confirmation_only_for_the_matching_cause(self):
        q = dict(action="buy", name="A", id="click", flags=[], before_s=1., after_s=3., t_s=3.)
        row = dict(automatic=[dict(action="promote", name="A", proof=dict(source="buy", cause="click"), t_s=1.5)],
                   actions=[dict(action="reward", kind_of_card="chess", options=[1, 2, 3], before_s=1.5)])
        receipt = dict(name="A", kind="chess", price=2, proof=dict(covers=[], linked=[], different=False))
        self.assertTrue(prep_receipts.wanted(q, row))
        self.assertEqual(prep_confirmation.eligible(q, row, receipt), 1.5)
        for edit in (dict(t_s=3.1), dict(name="B"), dict(proof=dict(source="buy", cause="other"))):
            alt = deepcopy(row)
            alt["automatic"][0].update(edit)
            self.assertFalse(prep_receipts.wanted(q, alt))
            self.assertIsNone(prep_confirmation.eligible(q, alt, receipt))
