import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from vodpipe import prep_forge
from vodpipe.prep_inventory import Inventory


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="reward", t_s=3., before_s=1., after_s=3.3, name="K", kind_of_card="item",
                      id="gift", slot=1, options=["B", "K", "T"], flags=[], proof=dict(covers=[2.8, 2.9, 3.]))
        self.rule = dict(base="K_1", upgraded="K_2", tier=3, copies=2)
        self.book = Inventory(1, {"A": 4}, {"K": 3})
        card = self.book.locate("1,9", "A", 4, .85)
        card["gear"] = [dict(name="K", ref="worn"), dict(name="J", ref="other")]
        self.view = {}
        self.samples = dict(pairs=[])
        for side, times, costs, count in (("before", [2.43, 2.55, 2.7], [2, 4, None, 1, 1], 2),
                                          ("after", [3.1, 3.2, 3.3], [2, 4, 3, 1, 1], 1)):
            self.samples[side] = [dict(t=t, shelf=list(costs), layout=506, units={
                "1,9": dict(tier=4, high=False, x=394, count=count, score=.85)}) for t in times]
            self.view[side] = dict(times=times, slots={"1,9": 4}, names={}, shelf=costs, layout=506)
        for a, b in ((2.43, 3.1), (2.7, 3.3)):
            self.samples["pairs"].append(dict(before=a, after=b, units={"1,9": [.95, 7.]}))

    def check(self, lower=1., upper=4.):
        return prep_forge.confirm(self.q, self.book.slots, self.view, self.samples, self.rule, lower, upper)

    def test_automatic_upgrade_retains_the_other_item_and_creates_a_new_identity(self):
        before = self.book.freeze()
        with patch.object(prep_forge, "observe", return_value=self.samples):
            reader = SimpleNamespace(merge_rules={"K": self.rule})
            result = prep_forge.apply(reader, self.q, self.view, self.book, 1., 4., 6)
        self.assertEqual(result["basis"], "gear_merge")
        self.assertEqual(self.book.slots["1,9"]["gear"], [dict(name="J", ref="other")])
        self.assertEqual(self.book.gains["gift"], self.book.slots["t2"]["ref"])
        step = dict(result, before=before, after=self.book.freeze(), evidence=self.view)
        self.assertTrue(prep_forge.validate(self.q, step, 1., 4.))
        step["after"]["t2"]["golden"] = False
        with self.assertRaises(ValueError):
            prep_forge.validate(self.q, step, 1., 4.)

    def test_never_merge_two_candidates_or_a_golden_copy(self):
        self.assertEqual(self.check()["prior"], "worn")
        self.book.slots["2,9"] = dict(ref="also", name="B", gear=[dict(name="K", ref="W2")])
        self.assertIsNone(self.check())
        self.book.slots.pop("2,9")
        self.book.slots["1,9"]["gear"][0]["golden"] = True
        self.assertIsNone(self.check())

    def test_wrong_slot_weak_owner_other_changes_and_crossed_boundaries_block(self):
        self.assertIsNone(self.check(lower=2.5))
        self.assertIsNone(self.check(upper=3.2))
        self.q["slot"] = 0
        self.assertIsNone(self.check())
        self.q["slot"] = 1
        original = self.samples
        for issue in ("owner", "tiers", "bar", "score", "missing", "frame"):
            with self.subTest(issue=issue):
                self.samples = deepcopy(original)
                f = self.samples["after"][1]
                if issue == "owner":
                    self.samples["pairs"][0]["units"]["1,9"] = [.4, 52.]
                if issue == "tiers":
                    f["shelf"][4] = None
                if issue == "bar":
                    f["units"]["1,9"]["count"] = 2
                if issue == "score":
                    f["units"]["1,9"]["score"] = .3
                if issue == "missing":
                    self.samples["after"].pop()
                if issue == "frame":
                    self.samples["pairs"][0]["after"] += .015
                self.assertIsNone(self.check())
