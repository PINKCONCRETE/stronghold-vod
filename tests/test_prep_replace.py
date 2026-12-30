from copy import deepcopy
import unittest

from vodpipe.prep_actions import event
from vodpipe import prep_replace_check as corroborate
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_replace import apply, assess, selection
from vodpipe.prep_timeline import proposal


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        self.q = event("item_drag", 1.4, 2., 2., name="X", proof=dict(name_frames=2),
                       flags=["item_result_unseen"])
        self.inv = Inventory(1, {"A": 4}, {"X": 1, "Y": 2, "Z": 3})
        holder = self.inv.locate("5,9", "A", 4, 1.)
        self.inv.locate("t1", "X", 1, 1.)
        self.inv.locate("t2", "Z", 3, 1.)
        holder["gear"] = [self.inv.create(name, i+2, item=True) for i, name in enumerate(("Y", "Z"))]
        self.info = dict(id=self.q["id"], name="X", flags=["replacement_unconfirmed"],
                         hover=dict(full=True, slot="5,9", start=1.8, t=1.95),
                         dialog=dict(options=["Y", "Z"], target="A", start=2.4, t=2.8, pointer=0))
        self.pointers = [dict(t=t, x=872, y=553, score=.90, panel=[.85, .82]) for t in (2.7, 2.75, 2.8)]
        self.post = [dict(mode="shop", t=t, slot="5,9", tier=4, count=2,
                          layout=506, shelf=[None, None, 3, None, None]) for t in (3.1, 3.2, 3.3)]
        self.view = dict(item_rule=[1, -1],
                         before=dict(slots={"5,9": 4}, times=[1.1, 1.2], layout=506, shelf=[None, 1, 3, None, None]),
                         replacement=dict(samples=self.pointers+self.post, until=4.))

    def check(self):
        return assess(self.q, self.view, self.info, self.inv)

    def extras(self):
        self.q["proof"]["drag_start"] = 1.5
        normal = dict(normal=.94, left=0., right=.01, red=.75)
        active = dict(normal=.52, left=.22, right=.28, red=.77)
        frames = [dict(t=t, buttons=[normal, normal]) for t in (2.7, 2.75, 2.8)]
        frames.extend(dict(t=t, buttons=[active, normal]) for t in (2.85, 2.9, 2.95, 3.))
        def group(stamps, notice):
            return [dict(t=t, shelf=[3, 1, 3, 3, 3], layout=506, capacity=notice,
                         units={"5,9": dict(high=False, tier=4, count=2)}) for t in stamps]
        self.view["before"]["shelf"] = [3, 1, 3, 3, 3]
        data = dict(controls=frames, before=group([1.1, 1.2, 1.3], "overflow"),
                    after=group([3.2, 3.3, 3.4], "equipment_full"),
                    press=[dict(x=611, y=410, score=.76, margin=.17, gray=.5, t=t)
                           for t in (1.24, 1.31, 1.37, 1.44)])
        self.view["replacement"]["check"] = data
        return data

    def verified(self):
        return corroborate.assess(self.q, self.view, self.info, self.inv.slots)

    def test_identical_tiers_need_both_the_selection_and_overflow_transition(self):
        data = self.extras()
        result = self.verified()
        self.assertEqual(result["check"]["banner"], [1.3, 3.2, 3.4])
        self.assertEqual(result["origin"], "t1")
        data["after"][1]["capacity"] = "overflow"
        self.assertIsNone(self.verified())
        data = self.extras()
        data["press"] = []
        self.assertIsNone(self.verified())
        data = self.extras()
        data["after"][-1]["units"]["5,9"]["count"] = 1
        self.assertIsNone(self.verified())

    def test_red_or_changed_text_alone_is_inconclusive(self):
        data = self.extras()
        for v in data["controls"][3:]:
            v["buttons"][0]["normal"] = .91
        self.assertIsNone(self.verified())
        for v in data["controls"][3:]:
            v["buttons"][0].update(normal=.40, left=0)
        self.assertIsNone(self.verified())

    def test_confirmation_rejects_the_opposite_cursor(self):
        data = self.extras()
        for v in data["controls"][3:]:
            v["buttons"].reverse()
        self.assertIsNone(self.verified())
        self.assertIsNone(self.check())

    def refill(self, *, covered=False):
        check = self.extras()
        before = [None if covered else 3, 1, 3, 3, 3]
        self.view["before"].update(layout=292, shelf=before)
        for f in check["before"]:
            f.update(layout=292, shelf=before.copy())
        for v in check["press"]:
            v["x"] = 396
        after = before.copy()
        after[1] = 5
        old = check["after"][0]
        check["after"] = [dict(old, t=t, layout=292, shelf=(after if covered or t >= 3.3 else before).copy(),
                               capacity="overflow" if covered or t < 3.35 else "equipment_full")
                          for t in (3.2, 3.25, 3.3, 3.35, 3.4, 3.45)]
        icons = [[[.97, 6] for _ in range(5)] for _ in range(5)]
        check["pairs"] = [dict(before=t, after=z, icons=deepcopy(icons))
                          for t, z in ((1.1, 3.2), (1.3, 3.45))]
        check["pairs"][-1]["icons"][1][1] = [.44, 38]
        if covered:
            check["pairs"][0]["icons"][1][1] = [.41, 40]
        return check

    def test_old_icon_may_persist_until_a_single_confirmed_refill(self):
        check = self.refill()
        hit = self.verified()
        self.assertEqual(hit["check"]["refill"]["kind"], "delayed")
        self.assertEqual(hit["after"][0], 3.35)
        self.assertTrue(hit["refilled"])
        check["after"][3]["shelf"][1] = 1
        self.assertIsNone(self.verified())
        check = self.refill()
        check["after"][0]["capacity"] = "equipment_full"
        self.assertIsNone(self.verified())
        check = self.refill()
        check["pairs"][0]["icons"][1][1] = [.4, 34]
        self.assertIsNone(self.verified())
        check = self.refill()
        check["pairs"][1]["icons"][1][1] = [.99, 3]
        self.assertIsNone(self.verified())

    def test_covered_first_plaque_needs_overflow_and_agreeing_other_cells(self):
        check = self.refill(covered=True)
        hit = self.verified()
        self.assertEqual(hit["check"]["refill"]["kind"], "covered")
        self.assertEqual(hit["lost"], "Y")
        for f in check["before"]:
            f["capacity"] = None
        self.assertIsNone(self.verified())
        check = self.refill(covered=True)
        check["pairs"][-1]["icons"][0][0] = [.82, 24]
        self.assertIsNone(self.verified())
        check = self.refill(covered=True)
        check["pairs"][0]["after"] = 3.25
        self.assertIsNone(self.verified())
        check = self.refill(covered=True)
        for f in check["after"]:
            f["capacity"] = "equipment_full"
        self.assertIsNone(self.verified())
        check = self.refill(covered=True)
        self.inv.slots["5,9"]["gear"][0] = None
        self.assertIsNone(self.verified())

    def test_no_hover_needs_unique_target_both_options_and_item_removal(self):
        data = self.extras()
        self.info.pop("hover")
        self.assertIsNone(self.verified())
        for v in data["after"]:
            v["shelf"][1] = None
        self.assertTrue(self.verified()["check"]["from_options"])
        self.inv.locate("4,9", "A", 4, 1.)
        self.assertIsNone(self.verified())

    def test_replacement_copy_needs_the_exact_merge_and_paired_icon_frames(self):
        check = self.extras()
        name = "拟态物质"
        self.q.update(name=name)
        self.info.update(name=name)
        self.view["item_rule"] = [1, 0]
        self.inv.slots["t1"]["name"] = name
        self.inv.items[name] = 1
        self.inv.locate("h2", "A", 4, 1.)
        for row in check["before"]:
            row["capacity"] = "equipment_full"
        for row in check["after"]:
            row.update(capacity="overflow", units={})
        matrix = [[[.95, 5] for _ in range(5)] for _ in range(5)]
        matrix[1][1] = [.30, 35]
        check["pairs"] = [dict(before=t, after=z, icons=deepcopy(matrix))
                          for t, z in ((1.1, 3.2), (1.3, 3.4))]
        promo = dict(id="promotion", action="promote", name="A", t_s=3.5,
                     proof=dict(cause=self.q["id"], grant="prize", source="item_drag", required=3,
                                before=dict(slots=["5,9", "h2"]), after=dict(slots=["h2"])))
        def read():
            return corroborate.assess(self.q, self.view, self.info, self.inv.slots, promo)
        self.assertIsNone(self.verified())
        check["pairs"][0]["before"] = .5
        self.assertIsNone(read())
        check["pairs"][0]["before"] = 1.1
        check["pairs"][-1]["after"] = 3.2
        self.assertIsNone(read())
        check["pairs"][-1]["after"] = 3.4
        check["pairs"][-1]["icons"][1][1] = [.98, 3]
        self.assertIsNone(read())
        check["pairs"][-1]["icons"][1][1] = [.30, 35]
        before = self.inv.freeze()
        result = apply(read(), self.inv)
        self.assertEqual(result["basis"], "consumed")
        step = dict(result, evidence=self.view, before=before, after=self.inv.freeze())
        with self.assertRaises(ValueError):
            corroborate.validate(self.q, self.info, step, 1., 3.5, dict(evidence=[]), [promo], {})
        steps = {"promotion": dict(applied=True, sources=[before["5,9"], before["h2"]])}
        corroborate.validate(self.q, self.info, step, 1., 3.5, dict(evidence=[]), [promo], steps)

    def test_evidence_timestamps_and_identity_are_rechecked(self):
        self.extras()
        before = self.inv.freeze()
        applied = apply(self.verified(), self.inv)
        step = dict(applied, evidence=self.view, before=before, after=self.inv.freeze())
        entry = dict(evidence=[])
        corroborate.validate(self.q, self.info, step, 1., 4., entry, [], {})
        self.assertEqual(entry["replace_mark"]["idx"], 0)
        step["after"]["5,9"]["gear"].reverse()
        with self.assertRaises(ValueError):
            corroborate.validate(self.q, self.info, step, 1., 4., entry, [], {})
        with self.assertRaises(ValueError):
            corroborate.validate(self.q, self.info, step, 1., 3.3, entry, [], {})

    def test_exactly_one_item_and_selected_equipment_are_removed(self):
        before = self.inv.freeze()
        change = self.check()
        self.assertEqual(self.inv.slots, before)
        applied = apply(change, self.inv)
        self.assertEqual(applied["effective_s"], 3.2)
        self.assertEqual(applied["replaced_ref"], before["5,9"]["gear"][0]["ref"])
        self.assertNotIn("t1", self.inv.slots)
        self.assertIn("t2", self.inv.slots)
        self.assertEqual([v["ref"] for v in self.inv.slots["5,9"]["gear"]],
                         [before["5,9"]["gear"][1]["ref"], before["t1"]["ref"]])
        result = proposal(self.q, dict(applied, action="item_drag"))
        self.assertEqual(result["intent"], {"t": "g.equip"})
        self.assertEqual(result["missing"], ["itemUid", "targetUid", "replaceUid"])
        self.assertEqual(result["observed"]["replaced_name"], "Y")
        self.assertEqual(result["observed"]["replacement_screen_slot"], 0)
        self.assertNotIn("ref", result["observed"])
        self.assertIsNone(self.q["intent"])

    def test_consumable_requires_a_vacancy_not_two_filled_segments(self):
        self.view["item_rule"] = [1, 0]
        self.assertIsNone(self.check())
        for v in self.post:
            v["count"] = 1
        step = apply(self.check(), self.inv)
        self.assertEqual(step["basis"], "consumed")
        self.assertEqual([v["name"] for v in self.inv.slots["5,9"]["gear"]], ["Z"])

    def test_one_frame_cancel_pointer_or_unstable_hover_is_not_a_replacement(self):
        self.assertIsNone(selection(self.pointers[-1:]))
        for update in (dict(x=1000), dict(y=524), dict(score=.45), dict(panel=[.66, .91]), dict(t=2.96)):
            samples = deepcopy(self.pointers)
            samples[-1].update(update)
            self.assertIsNone(selection(samples))
        self.info["dialog"]["pointer"] = 1
        self.assertIsNone(self.check())

    def test_wrong_item_target_or_newer_input_blocks_approval(self):
        for field, val in (("target", "B"), ("options", ["Z", "Y"]), ("options", [None, "Z"])):
            info = deepcopy(self.info)
            info["dialog"][field] = val
            self.assertIsNone(assess(self.q, self.view, info, self.inv))
        self.view["replacement"]["until"] = 3.15
        self.assertIsNone(self.check())
        self.view["replacement"]["until"] = 4.
        self.inv.slots["t1"]["name"] = "Y"
        self.assertIsNone(self.check())

    def test_unchanged_or_unstable_shelf_and_missing_holder_do_not_spend_the_item(self):
        for update in (dict(shelf=[None, 1, 3, None, None]), dict(shelf=[None]*5),
                       dict(tier=2), dict(layout=543), dict(count=0), dict(slot="4,9")):
            view = deepcopy(self.view)
            for v in view["replacement"]["samples"]:
                if v.get("mode") == "shop":
                    v.update(update)
            self.assertIsNone(assess(self.q, view, self.info, self.inv))
        self.post[1]["shelf"][1] = 2
        self.assertIsNone(self.check())
        self.assertEqual(self.inv.slots["t1"]["name"], "X")

    def test_missing_holder_name_requires_previous_gear_agreement(self):
        self.info["dialog"]["target"] = None
        self.assertIsNotNone(self.check())
        self.inv.slots["5,9"]["gear"] = [None, None]
        self.assertIsNone(self.check())
