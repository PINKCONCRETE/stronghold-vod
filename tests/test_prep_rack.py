"""A hand cursor alone must never turn an item hover into a spend."""
import unittest
from copy import deepcopy

from vodpipe import prep_rack as rack
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_rack_probe import _aligned, schedule
from vodpipe.prep_timeline import proposal


class RackRegistrationTests(unittest.TestCase):
    def test_mirror_origin_must_not_be_vetoed_by_the_other_layout(self):
        self.assertEqual(_aligned([(543, 6, .9), (617, 3, .92)], True),
                         (543, [6, 3, None, None, None]))
        self.assertEqual(_aligned([(292, 5, .85), (543, 6, .9)], True), (None, None))
        self.assertEqual(_aligned([(543, 6, .9), (717, 5, .91)], True), (None, None))
        self.assertEqual(_aligned([(543, 6, .9), (544, 1, .91)], True), (None, None))

    def test_weak_leftmost_plaque_needs_two_aligned_strong_neighbors(self):
        neighbors = [(366, 3, .88), (514, 1, .92)]
        edge = [(292, 6, .69)]
        self.assertEqual(_aligned(edge+neighbors, True), (292, [6, 3, None, 1, None]))
        self.assertEqual(_aligned(edge+neighbors[:1], True), (None, None))
        self.assertEqual(_aligned([(294, 6, .69)]+neighbors, True), (None, None))
        self.assertEqual(_aligned([(506, 6, .69), (580, 1, .98), (654, 3, .99)], False), (None, None))
        self.assertEqual(_aligned([], True), (None, [None]*5))


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(t_s=2., before_s=1., after_s=2.2, action="item_drag", name="A", id="test",
                      flags=["item_result_unseen"], proof=dict(name_frames=3, drag_start=1.5))
        self.info = dict(id="test", name="A", flags=[], hover=None)
        self.book = Inventory(1, {"target": 4}, {"A": 1, "B": 1})
        self.book.locate("t0", "A", 1, .9)
        self.book.locate("t1", "B", 1, .9)
        self.book.locate("2,9", "target", 4, .9)
        self.view = dict(item_rule=[1, -1])
        self.samples = dict(press=[dict(t=t, x=541, y=390, score=.78, margin=.2, gray=.6)
                                   for t in (1.28, 1.35, 1.41)], pairs=[])
        for side, stamps in (("before", [1., 1.1, 1.3]), ("after", [2.2, 2.3, 2.4])):
            shelf = [1, 1, None, None, None]
            self.samples[side] = [dict(t=t, shelf=shelf, layout=506,
                                       units={"2,9": dict(count=0, tier=4, high=False, x=368, score=.2)})
                                  for t in stamps]
            self.view[side] = dict(slots={"2,9": 4}, times=stamps, names={}, layout=506, shelf=shelf)
        for a, b in ((1., 2.2), (1.3, 2.4)):
            mat = [[[.98, 5] if i == j else [.36, 42] for j in range(5)] for i in range(5)]
            self.samples["pairs"].append(dict(before=a, after=b, icons=mat, units={"2,9": [.95, 8]}))

    def decision(self):
        return rack.decide(self.q, self.info, self.view, self.book.slots, self.samples)

    def play(self):
        result = self.decision()
        self.assertTrue(result)
        before = self.book.freeze()
        action = rack.apply(self.book, self.q, self.view, result)
        step = dict(action, action="item_drag", before=before, after=self.book.freeze(), evidence=self.view,
                    rack=dict(result=result, samples=self.samples))
        self.assertTrue(rack.validate(self.q, self.info, step, .5, 3.))
        return step

    def cross(self):
        for p in self.samples["pairs"]:
            for i in (0, 1):
                p["icons"][i][i] = [.4, 43]
                p["icons"][i][1-i] = [.96, 7]

    def equip(self):
        self.info["hover"] = dict(slot="2,9", full=False, pocket=0)
        self.view["after"]["shelf"][0] = None
        for v in self.samples["after"]:
            v["units"]["2,9"].update(count=1, score=.95)

    def _glow(self):
        self.equip()
        self.samples["press"][-1].update(t=1.39, gray=.13, margin=.27)
        for side in ("before", "after"):
            self.view[side]["shelf"][:] = [1, 2, 3, 4, 5]

    def test_pickup_glow_requires_an_independent_gain_and_unique_tier(self):
        self._glow()
        step = self.play()
        self.assertTrue(step["rack"]["result"]["pickup_glow"])
        self.assertIn("same_tier_refill", step["flags"])
        self.assertEqual(step["before"]["t0"]["ref"], step["after"]["2,9"]["gear"][0]["ref"])

    def test_pickup_glow_does_not_bypass_dwell_or_hover(self):
        self._glow()
        self.samples["press"][0]["gray"] = .13
        self.assertIsNone(self.decision())
        self.samples["press"][0]["gray"] = .6
        self.view["before"]["shelf"][2] = 1
        self.assertIsNone(self.decision())
        self.view["before"]["shelf"][2] = 3
        self.info["hover"] = None
        self.assertIsNone(self.decision())
        self.info["hover"] = dict(slot="2,9", full=False, pocket=0)
        for f in self.samples["after"]:
            f["units"]["2,9"]["count"] = 0
        self.assertIsNone(self.decision())

    def test_normal_projection_fills_a_pocket_for_only_one_round(self):
        self.equip()
        name = "博士投影"
        self.book.items[name] = 5
        self.book.slots["t0"].update(name=name, tier=5)
        self.q["name"] = self.info["name"] = name
        self.view["item_rule"] = [5, 0]
        self.view["before"]["shelf"][0] = 5
        self.book.slots["t0"]["golden"] = True
        self.assertIsNone(self.decision())
        self.book.slots["t0"].pop("golden")
        step = self.play()
        self.assertIn("delayed_equipment", step["flags"])
        self.assertTrue(self.book.slots["2,9"]["gear"][0]["until_next_round"])
        self.book.expire_equipment()
        self.assertEqual(self.book.slots["2,9"]["gear"], [])
        self.assertFalse(self.book.slots["2,9"].get("elite"))

    def test_golden_projection_needs_a_real_merge_and_an_unchanged_target_bar(self):
        from vodpipe import prep_projection
        name, slot = "博士投影", "2,9"
        self.book.items[name] = 5
        card = self.book.slots["t0"]
        card.update(name=name, tier=5, received="grant", merged_from="prior", golden=True)
        self.book.slots[slot]["gear"] = [dict(ref="permanent", name="B")]
        self.q["name"] = self.info["name"] = name
        self.info["hover"] = dict(slot=slot, full=False, pocket=1, start=1.83, t=1.95,
                                  prior_name="target", prior_t=1.13)
        self.view["item_rule"] = [5, 0]
        self.view["before"]["shelf"][0] = 5
        self.view["after"]["shelf"][0] = None
        self.samples["after"].insert(1, dict(self.samples["after"][0], t=2.24))
        self.view["pockets"] = {}
        for key in ("before", "after"):
            for f in self.samples[key]:
                f["units"][slot].update(count=1, score=.9)
            self.view["pockets"][key] = [
                dict(t=f["t"], slot=slot, count=1, tier=4, pose=dict(passed=True, top="target", score=.9, gap=.3))
                for f in self.samples[key]]
        card["golden"] = False
        self.assertIsNone(self.decision())
        card["golden"] = True
        self.info["hover"]["prior_name"] = "another"
        self.assertIsNone(self.decision())
        self.info["hover"]["prior_name"] = "target"
        step = self.play()
        self.assertEqual(step["basis"], "consumed")
        self.assertEqual(step["before"][slot]["gear"], step["after"][slot]["gear"])
        grant = dict(basis="gear_merge", applied=True, name=name, ref=step["ref"], effective_s=1.14)
        self.assertTrue(prep_projection.verify(step, {"grant": grant}))
        with self.assertRaises(ValueError):
            prep_projection.verify(step, {"grant": dict(grant, ref="other")})

    def consumable(self):
        self.info["hover"] = dict(slot="2,9", full=False, pocket=0, start=1.9, t=1.97)
        self.view["after"]["shelf"][0] = None
        self.view["item_rule"] = [1, 0]
        self.view["activation"] = dict(result=dict(kind="staff", name="target"))
        self.view["pockets"] = {side: [dict(t=t, slot="2,9", count=0, tier=4, high=False,
                               pose=dict(top="target", passed=True, score=.8, gap=.2))
                               for t in self.view[side]["times"]] for side in ("before", "after")}

    def test_consumed_item_is_not_permanently_equipped(self):
        self.consumable()
        self.book.slots.pop("2,9")
        step = self.play()
        self.assertEqual(step["basis"], "consumed")
        self.assertEqual(step["after"]["2,9"]["name"], "target")
        self.assertNotIn("gear", step["after"]["2,9"])
        self.assertNotIn("t0", step["after"])
        self.assertIn("target_reseen", step["flags"])
        self.assertEqual(proposal(self.q, step)["intent"]["t"], "g.equip")
        step["after"]["2,9"]["gear"] = [dict(ref=step["ref"])]
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.info, step, .5, 3.)

    def test_consumable_needs_target_and_independent_result(self):
        self.consumable()
        self.view["activation"]["result"]["name"] = "other"
        self.assertIsNone(self.decision())
        self.view["activation"].clear()
        self.assertIsNone(self.decision())
        self.consumable()
        self.view["pockets"]["after"][1]["count"] = 1
        self.assertIsNone(self.decision())
        self.consumable()
        self.view["after"]["shelf"][0] = 1
        self.assertIsNone(self.decision())

    def test_tier_unchanged_but_both_icons_cross(self):
        self.cross()
        step = self.play()
        self.assertEqual(step["basis"], "shelf_swap")
        self.assertEqual(step["before"]["t0"]["ref"], step["after"]["t1"]["ref"])
        self.assertEqual(step["before"]["t1"]["ref"], step["after"]["t0"]["ref"])
        self.assertEqual(proposal(self.q, step)["intent"], {"t": "g.move", "to": dict(area="temp", idx=1)})
        self.assertIn("same_tier_exchange", step["flags"])

    def test_no_direction_from_the_two_icons_without_an_origin(self):
        self.cross()
        self.samples["press"].pop()
        self.assertIsNone(self.decision())

    def test_a_single_good_frame_or_one_way_displacement_is_not_a_swap(self):
        self.cross()
        self.samples["pairs"][0]["icons"][1][0] = [.6, 28]
        self.assertIsNone(self.decision())

    def test_one_partially_covered_exchange_needs_three_clear_crosses(self):
        self.cross()
        last = self.samples["pairs"][1]["icons"]
        last[1][0], last[1][1] = [.815, 16], [.65, 22.3]
        self.assertEqual(self.decision()["kind"], "cross")
        last[0][1] = [.88, 11]
        self.assertIsNone(self.decision())
        last[0][1] = [.97, 6]
        self.info["hover"] = dict(slot="2,9", full=False, pocket=0)
        self.assertIsNone(self.decision())

    def test_covered_neighbour_needs_a_stable_icon_and_no_competing_destination(self):
        self.cross()
        for side in ("before", "after"):
            self.view[side]["shelf"][2] = 1
        last = self.samples["pairs"][1]["icons"]
        last[2][2] = [.86, 12]
        self.assertEqual(self.decision()["kind"], "cross")
        last[0][2] = [.95, 8]
        self.assertIsNone(self.decision())
        last[0][2] = [.36, 42]
        self.samples["pairs"][0]["icons"][2][2] = [.86, 12]
        self.assertIsNone(self.decision())

    def test_blank_during_pan_does_not_replace_a_clear_pair(self):
        from vodpipe.prep_rack_probe import endpoints
        self.cross()
        for side, t in (("before", .95), ("after", 2.53)):
            v = dict(t=t, layout=None, shelf=[None]*5, units={})
            self.samples[side].append(v)
            self.samples[side].sort(key=lambda q: q["t"])
            self.assertNotIn(v, endpoints(self.samples[side]))
        self.assertEqual(self.play()["basis"], "shelf_swap")

    def test_no_fabricated_pair_from_incomplete_views(self):
        from vodpipe.prep_rack_probe import endpoints
        a, b, c = self.samples["after"]
        a["shelf"] = [None, 1, None, None, None]
        c["shelf"] = [1, None, None, None, None]
        self.assertEqual(endpoints([a, b, c]), [])
        self.assertIsNone(self.decision())
        for v in (a, b, c):
            v["shelf"] = [None]*5
        self.assertEqual(endpoints([a, b, c]), [a, c])

    def test_isolated_late_badge_does_not_extend_an_icon_pair(self):
        from vodpipe.prep_rack_probe import endpoints
        a, b, c = self.samples["after"]
        late = dict(c, t=2.73)
        self.assertEqual(endpoints([a, b, c, late]), [a, c])

    def test_lower_peak_requires_two_distinct_icons_and_an_independent_strong_pair(self):
        self.cross()
        p = self.samples["pairs"][0]["icons"]
        p[0][1], p[1][0] = [.79, 18], [.80, 16]
        self.assertEqual(self.decision()["kind"], "cross")
        p[0][0] = [.66, 26]
        self.assertIsNone(self.decision())
        p[0][0] = [.40, 41]
        self.samples["pairs"][1]["icons"] = deepcopy(p)
        self.assertIsNone(self.decision())

    def test_hover_with_no_change_does_not_consume_an_item(self):
        self.info["hover"] = dict(slot="2,9", full=False, pocket=0)
        step = self.play()
        self.assertEqual(step["basis"], "rack_steady")
        self.assertFalse(step["applied"])
        self.assertEqual(step["before"], step["after"])
        self.assertIsNone(proposal(self.q, step))

    def landing(self):
        self.equip()
        self.info["hover"].update(start=1.85, t=1.98)
        self.samples["after"].insert(1, dict(self.samples["after"][0], t=2.25))
        for f in self.samples["after"]:
            f["units"]["2,9"]["offset"] = [13, -6]
        for pair in self.samples["pairs"]:
            pair["units"]["2,9"] = [.23, 58]
        card = self.book.slots["2,9"]
        return dict(action="move", verb="deploy", name="target", id="prev", t_s=.9, dest="2,9",
                    applied=True, ref=card["ref"], after=self.book.freeze(), flags=[])

    def test_animation_after_a_merge_requires_the_new_ref_and_changed_icon(self):
        unit = self.book.slots["2,9"]
        unit.update(elite=True, promotion="assembly")
        prev = dict(id="assembly", action="promote", applied=True, name="target", basis="merge",
                    ref=unit["ref"], t_s=.85, sources=[dict(slot="2,9")])
        self.info["hover"] = dict(t=1.97, start=1.8, slot="2,9", pocket=0, full=False)
        for side in ("before", "after"):
            self.view[side]["shelf"] = [1, 2, 3, 4, 5]
            for f in self.samples[side]:
                f["shelf"] = self.view[side]["shelf"]
                f["units"]["2,9"]["count"] = int(side == "after")
        for p in self.samples["pairs"]:
            p["icons"][0][0] = [.68, 24]
            p["units"]["2,9"] = [.42, 32]
        self.view["pockets"] = dict(before=[
            dict(slot="2,9", t=t, tier=4, count=0,
                 pose=dict(top="target", score=.63 if i == 1 else .51, gap=.14, passed=i == 1))
            for i, t in enumerate(self.view["before"]["times"])])

        def check(previous):
            return rack.decide(self.q, self.info, self.view, self.book.slots, self.samples, recent=previous)

        self.assertEqual(check(prev)["contact"]["promotion_pose"], [1.1])
        self.assertFalse(check(dict(prev, ref="old")))
        self.assertFalse(check(dict(prev, t_s=.2)))
        self.assertFalse(check(dict(prev, sources=[dict(slot="h5")])))
        self.samples["pairs"][0]["icons"][0][0] = [.95, 5]
        self.assertFalse(check(prev))

    def test_recent_landing_anchors_an_animated_sprite(self):
        last = self.landing()
        self.assertIsNone(self.decision())
        before = self.book.freeze()
        hit = rack.decide(self.q, self.info, self.view, before, self.samples, recent=last)
        self.assertEqual(hit["contact"]["prior"]["id"], last["id"])
        action = rack.apply(self.book, self.q, self.view, hit)
        step = dict(action, action="item_drag", before=before, after=self.book.freeze(), evidence=self.view,
                    rack=dict(result=hit, samples=self.samples))
        self.assertTrue(rack.validate(self.q, self.info, step, .9, 3., recent=last))
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.info, step, .9, 3., recent=dict(last, ref="different"))

    def test_recent_landing_does_not_override_mismatched_bars_or_a_stale_copy(self):
        last = self.landing()
        def check(recent):
            return rack.decide(self.q, self.info, self.view, self.book.slots, self.samples, recent=recent)
        for recent in (dict(last, dest="3,9"), dict(last, applied=False), dict(last, t_s=.1),
                       dict(last, name="another"), dict(last, flags=["pointer_conflict"])):
            self.assertIsNone(check(recent))
        self.assertTrue(check(last))
        self.samples["before"][0]["units"]["2,9"]["count"] = 1
        self.assertIsNone(check(last))
        self.samples["before"][0]["units"]["2,9"]["count"] = 0
        self.samples["after"][-1]["units"]["2,9"]["offset"] = [16, -6]
        self.assertIsNone(check(last))

    def test_reobserved_empty_pocket_requires_a_second_pose_window(self):
        last = self.landing()
        self.book.slots["2,9"]["gear"] = [dict(name="B", ref="older")]
        last["after"] = self.book.freeze()
        def decision():
            return rack.decide(self.q, self.info, self.view, self.book.slots, self.samples, recent=last)
        self.assertIsNone(decision())
        self.view["pockets"] = dict(after=[
            dict(t=2.2, slot="2,9", count=1, pose=dict(top="target", score=.65, gap=.11, passed=True)),
            dict(t=2.3, slot="2,9", count=1, pose=dict(top="target", score=.60, gap=.07, passed=False))])
        result = decision()
        self.assertEqual(result["contact"]["new_baseline"], [2.2, 2.3])
        self.view["pockets"]["after"][-1]["t"] = 2.41
        self.assertIsNone(decision())
        action = rack.apply(self.book, self.q, self.view, result)
        self.assertIn("gear_history_gap", action["flags"])
        self.assertEqual([x["name"] for x in self.book.slots["2,9"]["gear"]], ["A"])

    def test_partial_pocket_must_be_stable_and_end_at_release(self):
        from vodpipe.prep_equip_chain import tail
        samples = [dict(t=t, x=711, y=506, score=s) for t, s in [(1.90, .81), (1.933, .867), (1.967, .86)]]
        self.assertEqual(tail(samples, self.q)["slot"], "h6")
        self.assertIsNone(tail(samples[:2], self.q))
        self.assertIsNone(tail(samples, dict(self.q, t_s=2.2)))
        self.assertIsNone(tail(samples+[dict(samples[-1], t=2., full=True)], self.q))

    def test_verified_gain_has_source_and_target_but_not_server_ids(self):
        self.equip()
        step = self.play()
        self.assertEqual(step["target"], "target")
        self.assertEqual(step["target_ref"], step["before"]["2,9"]["ref"])
        self.assertNotIn("t0", step["after"])
        self.assertEqual(step["after"]["2,9"]["gear"][-1]["ref"], step["ref"])
        p = proposal(self.q, step)
        self.assertEqual(p["intent"], {"t": "g.equip"})
        self.assertEqual(set(p["missing"]), {"targetUid", "itemUid"})

    def test_no_hover_needs_unique_gain_target_and_moving_item(self):
        self.equip()
        self.info["hover"] = None
        self.assertFalse(self.decision()["hover"])
        self.view["after"]["shelf"][0] = 1
        self.assertIsNone(self.decision())
        self.view["after"]["shelf"][0] = None
        for side in ("before", "after"):
            for v in self.samples[side]:
                v["units"]["3,9"] = deepcopy(v["units"]["2,9"])
        self.assertIsNone(self.decision())

    def test_inconsistent_neighbor_or_wrong_hover_blocks_use(self):
        self.equip()
        self.samples["after"][-1]["shelf"] = [None, 3, None, None, None]
        self.assertIsNone(self.decision())
        self.samples["after"][-1]["shelf"] = self.view["after"]["shelf"]
        self.info["hover"]["slot"] = "4,10"
        self.assertIsNone(self.decision())

    def test_dialog_weak_name_and_consumables_do_not_use_bar_fallback(self):
        self.equip()
        self.info["dialog"] = {"options": ["A", "B"]}
        self.assertIsNone(self.decision())
        self.info["dialog"] = None
        self.q["proof"]["name_frames"] = 1
        self.assertIsNone(self.decision())
        self.q["proof"]["name_frames"] = 3
        self.view["item_rule"][1] = 0
        self.assertIsNone(self.decision())

    def test_recheck_is_strictly_between_actions(self):
        self.equip()
        step = self.play()
        for lo, hi in ((1., 3.), (.5, 2.4)):
            with self.assertRaises(ValueError):
                rack.validate(self.q, self.info, step, lo, hi)
        altered = deepcopy(step)
        altered["rack"]["result"]["target"] = "B"
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.info, altered, .5, 3.)
        for fps in (24, 30, 60):
            plan = schedule(self.q, 1.04, 2.5, fps)
            self.assertTrue(all(1040 < t < 1500 or 2000 < t < 2500 for t in plan))

    def test_same_tier_refill_requires_a_full_shelf(self):
        self.equip()
        self.view["after"]["shelf"][0] = 1
        self.assertIsNone(self.decision())
        for side in ("before", "after"):
            self.view[side]["shelf"][:] = [1, 1, 2, 3, 4]
        self.assertIn("same_tier_refill", self.play()["flags"])
