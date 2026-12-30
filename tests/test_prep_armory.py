import unittest

from vodpipe.prep_armory import assess
from vodpipe.prep_inventory import Inventory


class EquipmentRecheckTests(unittest.TestCase):
    def setUp(self):
        self.inv = Inventory(1, {"A": 3}, {"X": 2})
        self.inv.locate("h0", "A", 3, 1.)
        self.inv.locate("t1", "X", 2, 1.)
        self.q = dict(id="i", action="item_drag", name="X", proof=dict(name_frames=3),
                      flags=["item_result_unseen"])
        self.item = dict(id="i", name="X", flags=[],
                         hover=dict(start=1.5, t=1.7, full=False, pocket=0, slot="h0", prior_name="A"))

        def side(a, tier):
            return dict(times=[a, a+.1], slots={"h0": 3}, shelf=[1, tier, None, None, None], layout=506)

        def frame(t, count):
            return dict(t=t, slot="h0", count=count, tier=3, high=False,
                        pose=dict(passed=True, score=.9, gap=.2, top="A"))

        self.v = dict(before=side(1., 2), after=side(2., None), item_rule=[2, -1],
                      pockets=dict(slot="h0", before=[frame(1., 0), frame(1.1, 0)],
                                   after=[frame(2., 1), frame(2.1, 1)]))

    def check(self):
        return assess(self.q, self.v, self.item, self.inv)

    def test_permanent_needs_a_bar_and_one_removed_item(self):
        result = self.check()
        self.assertEqual(result["loadout"]["target"], "A")
        self.assertEqual(result["loadout"]["removed_x"], 580)
        self.assertEqual(result["flags"], ["equipment_from_queue"])
        self.v["after"]["shelf"][1] = 2
        self.assertIsNone(self.check())
        self.v["after"]["shelf"][1] = None
        self.v["pockets"]["after"][0]["count"] = 0
        self.assertIsNone(self.check())
        self.assertIn("t1", self.inv.slots)

    def test_consumable_without_a_bar_and_refill_with_independent_result(self):
        self.v["item_rule"] = [2, 0]
        self.assertIsNone(self.check())
        for sample in self.v["pockets"]["after"]:
            sample["count"] = 0
        self.assertTrue(self.check()["loadout"]["consumable"])
        self.v["after"]["shelf"][1] = 4
        self.assertIsNone(self.check())
        for label in ("before", "after"):
            self.v[label]["shelf"][2:] = [2, 1, 4]
        self.assertIsNone(self.check())
        self.q["proof"]["result"] = [2.2]
        self.assertIn("shelf_refilled", self.check()["flags"])

    def test_permanent_full_row_refill_excludes_delayed_unrelated_gains(self):
        self.v["before"]["shelf"] = [1, 2, 3, 4, 1]
        self.v["after"]["shelf"] = [1, 5, 3, 4, 1]
        self.assertIn("shelf_refilled", self.check()["flags"])
        self.v["after"]["shelf"][4] = 2
        self.assertIsNone(self.check())

    def test_pose_ambiguity_conflicting_or_wrong_target(self):
        for sample in self.v["pockets"]["before"]:
            sample["pose"]["passed"] = False
        self.assertIn("one_sided_pose", self.check()["flags"])
        self.v["pockets"]["after"][0]["pose"]["gap"] = .01
        self.assertIsNone(self.check())
        self.v["pockets"]["after"][0]["pose"].update(gap=.2, top="B")
        self.assertIsNone(self.check())
        self.v["pockets"]["after"][0]["pose"]["top"] = "A"
        self.item["hover"]["prior_name"] = "B"
        self.assertIsNone(self.check())

    def test_uncertain_name_shelf_and_hover_do_not_support_an_effect(self):
        for update in (dict(flags=["target_conflict"]), dict(dialog={"t": 1.9}), dict(id="other"),
                       dict(name="Y"), dict(hover=dict(self.item["hover"], full=True)),
                       dict(hover=dict(self.item["hover"], t=2.1))):
            self.assertIsNone(assess(self.q, self.v, dict(self.item, **update), self.inv))
        self.q["proof"]["name_frames"] = 1
        self.assertIsNone(self.check())
        self.q["proof"]["name_frames"] = 3
        self.v["after"]["layout"] = 292
        self.assertIsNone(self.check())

    def test_same_transaction_tray_swap_never_becomes_equipment(self):
        self.item["hover"] = None
        self.v["after"]["shelf"] = [2, 1, None, None, None]
        result = self.check()
        self.assertEqual(result["reorder"]["dest"], "t0")
        self.assertTrue(result["reorder"]["swapped"])
        self.assertNotIn("loadout", result)
        self.v["after"]["shelf"][3] = 3
        self.assertIsNone(self.check())

    def test_missing_shelf_is_recovered_from_two_consistent_samples_only(self):
        self.v["before"]["layout"] = self.v["before"]["shelf"] = None
        samples = self.v["pockets"]["before"]
        for f in samples:
            f["shelf"] = [[506, 1], [580, 2]]
        self.assertEqual(self.check()["shelf"], [1, 2, None, None, None])
        samples[1]["shelf"][1][1] = 3
        self.assertIsNone(self.check())

    def test_higher_hover_or_incomplete_title_cannot_justify_wrong_target(self):
        self.v["hover"] = dict(self.item.pop("hover"), high=True)
        self.assertIsNone(self.check())
        for f in self.v["pockets"]["before"]+self.v["pockets"]["after"]:
            f["high"] = True
        self.assertIn("high_ground_target", self.check()["flags"])
        self.q.update(name=None, flags=["unknown_name", "item_result_unseen"], proof=dict(name_frames=0))
        self.item["name"] = None
        self.v["title"] = dict(name="X", hits=[{}, {}])
        self.assertIn("high_ground_target", self.check()["flags"])
        self.v["title"]["hits"].pop()
        self.assertIsNone(self.check())

    def test_handoff_without_a_new_bar_means_reorder_despite_hover(self):
        self.v["after"]["shelf"] = [2, 1, None, None, None]
        self.assertIsNone(self.check())
        for s in self.v["pockets"]["after"]:
            s["count"] = 0
        result = self.check()
        self.assertEqual(result["reorder"]["origin"], "t1")
        self.assertIn("hover_only", result["flags"])
        self.v["tray"] = dict(press={"slot": "t0"})
        self.assertIsNone(self.check())

    def test_empty_bar_fallback_needs_confirmed_new_segment_and_no_contrary_count(self):
        for s in self.v["pockets"]["before"]:
            s.update(count=None, score=.52)
        self.assertIsNone(self.check())
        for s in self.v["pockets"]["after"]:
            s["score"] = .86
        self.assertIn("vacancy_from_hover", self.check()["flags"])
        self.v["pockets"]["before"][0]["count"] = 1
        self.assertIsNone(self.check())
        self.v["pockets"]["before"][0].update(count=None, score=.65)
        self.assertIsNone(self.check())

    def test_same_tier_full_shelf_requires_pointer_match_and_real_equipment_gain(self):
        for side in ["before", "after"]:
            self.v[side]["shelf"] = [1, 2, 3, 2, 4]
        self.assertIsNone(self.check())
        self.v["tray"] = dict(press={"slot": "t1"})
        self.assertIn("same_tier_refill", self.check()["flags"])
        self.v["tray"]["press"]["slot"] = "t4"
        self.assertIsNone(self.check())
        self.v["tray"]["press"]["slot"] = "t1"
        self.v["item_rule"][1] = 0
        for f in self.v["pockets"]["after"]:
            f["count"] = 0
        self.assertIsNone(self.check())

    def test_stable_sprite_only_preserves_a_known_name_and_yields_to_conflicting_pose(self):
        self.v["tray"] = dict(pairs=[dict(unit=[.97, 8]), dict(unit=[.91, 16])])
        for s in self.v["pockets"]["before"]+self.v["pockets"]["after"]:
            s["pose"]["passed"] = False
        self.assertIn("same_target_sprite", self.check()["flags"])
        self.inv.slots["h0"]["name"] = None
        self.assertIsNone(self.check())
        self.inv.slots["h0"]["name"] = "A"
        self.v["pockets"]["before"][0]["pose"].update(passed=True, top="B")
        self.assertIsNone(self.check())
        self.v["pockets"]["before"][0]["pose"]["passed"] = False
        self.v["tray"]["pairs"][1]["unit"] = [.36, 63]
        self.assertIsNone(self.check())

    def test_adjacent_badge_blink_needs_two_independent_complete_matches(self):
        self.v["after"]["shelf"] = None
        self.v["tray"] = dict(press={"slot": "t1"})
        post = self.v["pockets"]["after"]
        for f in post:
            f["shelf"] = [[506, 1]]
        self.v["before"]["shelf"][2] = 4
        for f in post:
            f["shelf"].append([654, 4])
        post.append(dict(post[1], t=2.2, shelf=[[506, 1]]))
        self.assertIn("neighbor_recheck", self.check()["flags"])
        post[-1]["shelf"] = [[506, 1], [654, 2]]
        self.assertIsNone(self.check())
