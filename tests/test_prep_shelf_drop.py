"""A drag must end at the matching empty item cell, not just pass through it."""
from copy import deepcopy
import unittest

from vodpipe import prep_rack as rack, prep_shelf_drop as drop
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_timeline import proposal


class ShelfDropTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(t_s=2., before_s=1., after_s=2.3, action="item_drag", name="A", id="d",
                      flags=["item_result_unseen"], proof=dict(name_frames=3, drag_start=1.5))
        self.gear = dict(id="d", name="A", flags=[])
        self.book = Inventory(1, {}, {"A": 2})
        self.book.locate("t0", "A", 2, 1.)
        self.view = dict(item_rule=[2, -1])
        self.data = dict(pairs=[], press=[dict(t=t, x=535, y=380, score=.85, margin=.19, gray=.7)
                                          for t in (1.30, 1.34, 1.38, 1.42)])
        for side, times, a in (("before", [1.2, 1.3, 1.4], [2, None, None, None, None]),
                               ("after", [2.2, 2.3, 2.4, 2.5], [None, None, 2, None, None])):
            self.view[side] = dict(shelf=a, layout=506)
            self.data[side] = [dict(t=t, shelf=a, units={}, layout=506) for t in times]
        for x, y in ((1.2, 2.2), (1.4, 2.5)):
            icons = [[[.18, 60] for _ in range(5)] for _ in range(5)]
            icons[0][2] = [.65, 28]
            self.data["pairs"].append(dict(before=x, after=y, icons=icons))
        self.data["drop"] = [dict(t=t, active=[75 if t < 2 else 3]*5, x=722, y=514,
                                  score=.81, margin=.25, gray=.63)
                             for t in (1.90, 1.933, 1.967, 2., 2.033, 2.067)]

    def check(self):
        return drop.confirm(self.q, self.gear, self.view, self.book.slots, self.data)

    def play(self):
        hit = self.check()
        before = self.book.freeze()
        step = dict(rack.apply(self.book, self.q, self.view, hit),
                    rack=dict(samples=self.data, result=hit), before=before, after=self.book.freeze(),
                    evidence=self.view, action=self.q["action"])
        proof = rack.validate(self.q, self.gear, step, .9, 2.8)
        self.assertIn(["物品栏高亮消失", 2.], proof)
        self.assertEqual(step["after"]["t2"]["ref"], step["before"]["t0"]["ref"])
        self.assertNotIn("t0", step["after"])
        return step

    def test_recover_order_with_pointer_and_consistent_endpoints(self):
        step = self.play()
        self.assertIn("shelf_release", step["flags"])
        self.assertEqual(step["basis"], "shelf_move")
        self.assertEqual(step["verb"], "item_reorder")
        self.data["drop"][0]["t"] = 1.2
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.gear, step, .9, 2.8)

    def test_unknown_title_requires_two_distinct_clear_pictures(self):
        self.gear["name"] = self.q["name"] = None
        self.q["proof"]["name_frames"] = 0
        self.q["flags"].append("unknown_name")
        self.view.pop("item_rule")
        self.book.slots["t0"]["name"] = None
        self.assertIsNone(self.check())
        for x in self.data["pairs"]:
            x["icons"][0][2] = [.93, 11]
        step = self.play()
        self.assertIsNone(step["name"])
        self.assertIn("unread_item", step["flags"])
        item = proposal(self.q, step)
        self.assertIn("verify_item_name", item["policy_checks"])
        self.assertEqual(item["intent"]["to"], dict(area="temp", idx=2))

    def test_optional_item_templates_preserve_release_and_source_controls(self):
        from vodpipe import prep_item_icons as icons
        self.gear["name"] = self.q["name"] = None
        self.q["proof"]["name_frames"] = 0
        self.q["flags"].append("unknown_name")
        self.view.pop("item_rule")
        self.book.slots["t0"]["name"] = None
        for pair in self.data["pairs"]:
            pair["icons"][0][2] = [.96, 8]
        row = dict(source="recording", game=1)
        refs = [dict(source=icons.recording(dict(source=str(i))), game=i, event=f"e{i}", score=.94)
                for i in (5, 6)]
        proof = dict(key="a"*64, source=icons.recording(row), game=1, name="A", rule=[2, -1],
                     layout=506, index=0, times=[1.2, 1.4],
                     votes=[dict(name="A", rival="B", gap=.32, score=.94, refs=refs) for _ in range(2)])
        self.data["item_icon"] = proof

        def decide():
            return rack.decide(self.q, self.gear, self.view, self.book.slots, self.data)
        hit = decide()
        self.assertEqual((hit["name"], hit["dest"]), ("A", "t2"))
        self.assertTrue(hit["drop"])
        self.assertFalse(hit["title"])
        self.assertIsNone(self.q["name"])
        self.assertEqual(self.q["proof"]["name_frames"], 0)
        proof["index"] = 3
        self.assertIsNone(decide())
        proof["index"] = 0
        self.view["title"] = dict(name="A", hits=[1.5, 1.6])
        self.assertIsNone(decide())
        self.view["title"] = dict(name="B", hits=[1.5])
        self.assertIsNone(decide())
        del self.view["title"]
        self.book.slots["t0"]["name"] = "B"
        self.assertIsNone(decide())
        self.book.slots["t0"]["name"] = None
        self.gear["name"] = "B"
        self.assertIsNone(decide())
        self.gear["name"] = None
        before = self.book.freeze()
        step = dict(rack.apply(self.book, self.q, self.view, hit), rack=dict(samples=self.data, result=hit),
                    before=before, after=self.book.freeze(), evidence=self.view, action=self.q["action"])
        self.assertIn("shelf_release", step["flags"])
        self.assertIn("item_from_icon", step["flags"])
        marks = rack.validate(self.q, self.gear, step, .9, 2.8, row=row)
        self.assertIn(["物品图标 · A", 1.4], marks)
        self.assertIn("verify_item_name", proposal(self.q, step)["policy_checks"])
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.gear, step, .9, 2.8, row=dict(row, source="other"))
        proof["votes"][0]["refs"][0]["source"] = proof["source"]
        with self.assertRaises(ValueError):
            rack.validate(self.q, self.gear, step, .9, 2.8, row=row)

    def test_both_boss_layouts_and_folded_geometry(self):
        for x, first in ((543, 555), (292, 280), (527, 545)):
            for side in ("before", "after"):
                self.view[side]["layout"] = x
                for v in self.data[side]:
                    v["layout"] = x
            for v in self.data["press"]:
                v.update(x=x+30, y=485 if x == 527 else 376)
            for v in self.data["drop"]:
                v["x"] = first+174
            self.assertTrue(self.check(), x)
            for v in self.data["drop"]:
                v["x"] = first+85
            self.assertIsNone(self.check(), x)

    def test_one_frame_clear_gap_requires_confirmed_single_item_and_stable_pointer(self):
        for v in self.data["drop"]:
            v["active"] = [0 if v["t"] == 2. else 80]*5
        self.assertIsNone(self.check())
        self.book.slots["t0"]["received"] = "purchase"
        self.assertTrue(self.check())
        self.data["drop"][2]["x"] = 915
        self.assertIsNone(self.check())

    def test_missing_grid_or_conflicting_identity_or_occupied_site_reject(self):
        saved = deepcopy(self.data)
        for f in self.data["drop"]:
            f["active"] = [0]*5
        self.assertIsNone(self.check())
        self.data = saved
        self.book.slots["t0"]["name"] = "B"
        self.assertIsNone(self.check())
        self.book.slots["t0"]["name"] = "A"
        self.book.locate("t2", None, 2, 1.)
        self.assertIsNone(self.check())

    def test_consumable_steady_needs_repeated_icon_match_and_no_effect(self):
        self.view["item_rule"][1] = 0
        self.data.pop("drop")
        shelf = self.view["before"]["shelf"]
        self.view["after"]["shelf"] = shelf
        for f in self.data["after"]:
            f["shelf"] = shelf
        for p in self.data["pairs"]:
            p["icons"][0][0] = [.99, 3]
        def result():
            return rack.decide(self.q, self.gear, self.view, self.book.slots, self.data)
        self.assertIsNone(result())
        self.data["icon_run"] = dict(before=[1.3, 1.4], after=[2.2, 2.3, 2.5],
                                      scores=[[[.98, 4]]*5 for _ in range(6)])
        self.assertEqual(result()["kind"], "steady")
        self.q["proof"]["right"] = ["h5"]
        self.assertIsNone(result())
        self.q["proof"]["right"] = []
        self.view["activation"] = dict(result="change")
        self.assertIsNone(result())
