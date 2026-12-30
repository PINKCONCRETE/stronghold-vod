from copy import deepcopy
import unittest

from vodpipe.prep_inventory import Inventory, new_slot, placement
from vodpipe.prep_ledger import promote
from vodpipe.prep_disposals import corroborate


def side(t, slots, labels=None, shelf=None):
    times = [t, t+.1]
    return dict(times=times, slots=slots, names={k: dict(name=n, times=times) for k, n in (labels or {}).items()},
                shelf=shelf, layout=506 if shelf and any(shelf) else None)


def receipt(key="r", name="A"):
    return dict(id=key, name=name, action="buy", t_s=2., flags=[], kind_of_card="chess")


def merge(need=3):
    return dict(id="auto", name="A", action="promote", t_s=2.3, flags=[],
                proof=dict(source="buy", cause="r", required=need,
                           before=dict(t=1.8, slots=["5,10", "h1"][:need-1])))


def sell(name="A", origin="h1", action="sell"):
    return dict(id="s", action=action, t_s=2., flags=[], origin=origin, name=name,
                proof=dict(left=[origin], right=[], old_gold=3, gold=4, grouped=1,
                           panels=[1.8, 1.9, 2.] if action == "sell" else []))


def sale_view():
    return dict(before=side(1.3, {"h0": 4, "h1": 2}, {"h1": "A"}),
                after=side(2.1, {"h0": 4}),
                dialog=[dict(t=t, pose="A", tier=2) for t in [1.8, 1.9, 2.]])


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.inv = Inventory(1, {"A": 2, "B": 3, "C": 4}, {"X": 1})
        self.a = self.inv.locate("5,10", "A", 2, 1.)
        self.other = self.inv.locate("h1", "A", 2, 1.)

    def test_new_slot_ignores_an_old_hidden_leftmost_card_but_not_a_second_gain(self):
        self.inv.locate("h0", "C", 4, .5)
        view = dict(before=side(1.2, {"h1": 2}), after=side(2.2, {"h0": 4, "h1": 2, "h2": 3}))
        self.assertIsNone(new_slot(view, False))
        q = receipt(name="B")
        candidate = self.inv.acquire(q, view, 2.)
        self.assertEqual(candidate["dest"], "h2")
        self.assertEqual(candidate["flags"], ["receipt_from_queue"])
        self.assertTrue(candidate["applied"])
        view["after"]["slots"].update(h4=3, h5=3)
        self.assertFalse(self.inv.acquire(q, view, 2.3)["applied"])

    def test_hidden_left_side_and_a_second_same_name_after_a_promotion(self):
        inv = Inventory(1, {}, {})
        inv.locate("h0", "D", 2, .5)
        inv.locate("h1", "B", 2, .5)
        inv.locate("h2", "C", 4, .5)
        inv.slots["h3"] = inv.create("A", 6, elite=True, promotion="m")
        q = dict(receipt(), action="reward", slot=0, options=["A", "E", "F"],
                 proof=dict(covers=[2.], cleared=2.2))
        pre = side(1.6, {"h1": 2, "h2": 4, "h3": 6})
        post = side(2.2, dict(pre["slots"], h0=2, h5=6), {"h0": "D"})
        for bad in (dict(post, names={}), dict(post, slots=dict(post["slots"], h5=3)),
                    dict(post, slots=dict(post["slots"], h6=6)),
                    dict(post, names=dict(post["names"], h3=dict(name="F")))):
            self.assertFalse(inv.acquire(q, dict(before=pre, after=bad), 2.)["applied"])
        got = inv.acquire(q, dict(before=pre, after=post), 2.)
        self.assertEqual((got["dest"], got["peer"]), ("h5", "h3"))
        self.assertIn("tier_from_elite", got["flags"])
        self.assertNotEqual(inv.slots["h3"]["ref"], inv.slots["h5"]["ref"])
        self.assertEqual(inv.slots["h5"]["received"], "r")
        self.assertNotIn("A", inv.tiers)

    def test_unreadable_item_can_be_tracked_without_an_invented_name(self):
        before = side(1.2, {}, shelf=[None]*5)
        after = side(2.2, {}, shelf=[None]*4+[1])
        q = dict(receipt(), kind_of_card=None, name=None)
        result = self.inv.acquire(q, dict(before=before, after=after), 2.)
        self.assertEqual(result["dest"], "t4")
        self.assertIsNone(self.inv.slots["t4"]["name"])
        self.assertIn("item_name_missing", result["flags"])
        self.assertTrue(result["ref"].startswith("I"))
        self.assertIsNone(new_slot(dict(before=before, after=dict(after, times=[2.2])), True))

    def test_multiple_copies_are_distinct_and_a_prior_elite_survives(self):
        elite = self.inv.create("A", 2, elite=True)
        self.inv.slots["6,10"] = elite
        before = self.inv.freeze()
        info = promote(self.inv, merge(), {"r": receipt()})
        self.assertTrue(info["applied"])
        self.assertEqual(len({s["ref"] for s in info["sources"]}), 3)
        self.assertEqual(set(self.inv.slots), {"6,10"})
        self.assertEqual(len(before), 3)
        self.inv.observe("6,10", "A", 2, 3., 2.6)
        self.assertEqual(self.inv.slots["6,10"], elite)
        self.assertIn("A", self.inv.pending)
        self.inv.observe("h9", "A", 2, 3.2, 2.1)
        self.assertNotIn("h9", self.inv.slots)
        self.inv.observe("h9", "A", 2, 3.4, 2.8)
        self.assertEqual(self.inv.slots["h9"]["ref"], info["ref"])
        self.assertTrue(self.inv.slots["h9"]["elite"])
        self.assertEqual(len(self.inv.landings), 1)
        self.assertFalse(promote(self.inv, merge(), {"r": receipt()})["applied"])

    def test_already_placed_incoming_copy_is_consumed_exactly_once(self):
        v = dict(before=side(1.5, {"h1": 2}), after=side(2.1, {"h1": 2, "h2": 2}))
        snapshot = self.inv.acquire(receipt(), v, 2.)
        info = promote(self.inv, merge(), {"r": receipt()})
        self.assertTrue(info["applied"])
        self.assertEqual(info["sources"][-1]["ref"], snapshot["ref"])
        self.assertNotIn("h2", self.inv.slots)

    def test_unseen_sale_conflict_and_insufficient_copies_prevent_promotion(self):
        before = self.inv.freeze()
        for q, seen in [(merge(), {}), (merge(), {"r": receipt(name="B")}),
                        (dict(merge(), flags=["possible_sale"]), {"r": receipt()})]:
            self.assertFalse(promote(self.inv, q, seen)["applied"])
            self.assertEqual(self.inv.slots, before)
        self.inv.slots.pop("h1")
        self.assertFalse(promote(self.inv, merge(), {"r": receipt()})["applied"])

    def test_survival_is_a_separate_two_window_inference(self):
        result = promote(self.inv, merge(), {"r": receipt()})
        view = side(2.8, {"5,10": 2, "h0": 4})
        self.inv.read_side(view)
        self.inv.read_side(view)
        self.assertEqual(len(self.inv.landings), 0)
        self.inv.read_side(side(3.2, {"5,10": 2, "h0": 4}))
        self.assertEqual(self.inv.landings[0]["basis"], "surviving_slot")
        self.assertEqual(self.inv.slots["5,10"]["ref"], result["ref"])

    def test_receipt_after_promotion_cannot_justify_an_earlier_action(self):
        self.assertEqual(promote(self.inv, merge(), {"r": dict(receipt(), t_s=3.)})["basis"], "late_receipt")
        self.assertEqual(len(self.inv.slots), 2)
        self.assertFalse(self.inv.pending)

    def test_sale_missing_dialog_is_only_a_loss(self):
        v = sale_view()
        info = self.inv.sell(sell(action="sale_window"), dict(v, exit=v), 2.)
        self.assertFalse(info["applied"])
        self.assertEqual(info["basis"], "observed_loss")
        self.assertEqual(info["ref"], self.other["ref"])
        self.assertIn("5,10", self.inv.slots)
        self.assertNotIn("h1", self.inv.slots)

    def test_same_badge_replacement_needs_later_independent_name(self):
        v = sale_view()
        v["after"]["slots"]["h1"] = 2
        q = sell(origin=None)
        q["proof"]["left"] = []
        v["later"] = dict(slot="h1", start=2.4, t=2.8, tier=2, name="D")
        self.assertEqual(corroborate(q, v, self.inv.slots)["basis"], "sale_refilled")
        self.assertIsNone(corroborate(q, dict(v, later=None), self.inv.slots))
        v["later"]["name"] = "A"
        self.assertIsNone(corroborate(q, v, self.inv.slots))

    def test_sale_conflict_requires_a_continuous_final_panel(self):
        v = sale_view()
        q = dict(sell(name=None), flags=["conflicting_name"])
        v["dialog"].insert(0, dict(t=1.75, pose="B", tier=3))
        self.assertEqual(corroborate(q, v, self.inv.slots)["basis"], "sale_final_panel")
        v["dialog"][-2]["pose"] = "B"
        self.assertIsNone(corroborate(q, v, self.inv.slots))
        self.assertFalse(self.inv.sell(q, v, 2.)["applied"])
        self.assertEqual(self.inv.slots["h1"], self.other)

    def test_equipment_stays_with_target_and_an_unconfirmed_item_is_not_removed(self):
        item = self.inv.locate("t2", "X", 1, 1.)
        view = dict(before=side(1.5, {"h1": 2}, shelf=[None, None, 1, None, None]),
                    after=side(2.2, {"h1": 2}, shelf=[None]*5))
        q = dict(name="X", target_name="A")
        check = dict(supported=True, slot="h1", target="A", item_tier=1, removed_x=654, consumable=False, before=0)
        self.assertFalse(self.inv.equip(q, {}, view, 2.)["applied"])
        self.assertFalse(self.inv.equip(q, {"loadout": dict(check, target="B")}, view, 2.)["applied"])
        self.assertIn("t2", self.inv.slots)
        result = self.inv.equip(q, {"loadout": check}, view, 2.)
        self.assertEqual(result["target_ref"], self.other["ref"])
        self.assertNotIn("t2", self.inv.slots)
        self.assertEqual(self.inv.slots["h1"]["gear"][0]["ref"], item["ref"])

    def test_late_view_heals_a_gap_without_making_a_move(self):
        before = side(1.55, {"h2": 2, "h3": 4})
        earlier = dict(times=[1., 1.1], slots={"h1": 2, "h3": 4})
        press = dict(slot="h2")
        self.assertIsNone(self.inv.reconcile_hand(earlier, before, press))
        later = side(2.2, {"h2": 2, "h3": 4}, {"h2": "A"})
        gap = self.inv.reconcile_hand(earlier, before, press, later=later, name="A")
        self.assertEqual(gap["reason"], "unseen_reorder")
        self.assertEqual(self.inv.slots["h2"]["ref"], self.other["ref"])
        self.assertNotIn("h1", self.inv.slots)
        self.assertAlmostEqual(gap["t"], 2.3)

    def test_mobile_shield_can_change_combat_facing_without_changing_deployment(self):
        shot = dict(t=3., opening_warning=None, cells=[
            dict(cell="8,10", name="涤火杰西卡", kind="operator", facing="下", review=False),
            dict(cell="8,9", name=None, kind="shield", review=False)])
        self.inv.slots = {"8,10": self.inv.create("涤火杰西卡", 4, facing="右", facing_basis="release")}
        before = deepcopy(self.inv.slots)
        check, = placement(shot, self.inv.slots)
        self.assertEqual((check["facing"], check["observed_facing"], check["shield"]), ("右", "下", "8,9"))
        self.assertEqual(self.inv.slots, before)
        self.inv.start_round(shot, [])
        self.assertEqual(self.inv.slots["8,10"]["facing_basis"], "before_shield")
        shot["cells"][1]["review"] = True
        self.assertIsNone(placement(shot, before)[0]["shield"])
