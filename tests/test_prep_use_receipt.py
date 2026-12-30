"""Do not turn an unrelated promotion, purchase or shop animation into an item use."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from vodpipe import prep_use_receipt as receipt
from vodpipe.prep_inventory import Inventory


class UseReceiptTests(unittest.TestCase):
    def setUp(self):
        self.book = Inventory(1, {"A": 4}, {receipt.COPY: 5, receipt.STAFF: 5})
        for slot in ("h1", "h5"):
            self.book.locate(slot, "A", 4, .8)
        self.book.locate("t1", receipt.COPY, 5, .8)
        self.q = dict(id="item", action="equip", name=receipt.COPY, target_name="A",
                      flags=["copy_target_inferred"], t_s=2., proof=dict(result="gift", name_frames=6,
                                                                        drag_start=1.5))
        self.gear = dict(id="item", name=receipt.COPY, flags=[], hover=dict(slot="h1", pocket=0, full=False,
                         prior_name="A", start=1.9, t=1.97))
        self.merge = dict(id="merge", action="promote", t_s=2.4, name="A",
                          proof=dict(cause="item", source="item_drag", item=receipt.COPY, required=3,
                                     grant="gift", before=dict(slots=["h1", "h5"]), after=dict(slots=["h4"])))
        self.gift = dict(id="gift", action="reward", parent="merge", before_s=2.4, t_s=4.)
        self.row = dict(actions=[self.q, self.gift], t=10., automatic=[self.merge],
                        sightings=[dict(start=t-.15, t=t, name="A", tier=4, slot=slot, hits=2)
                                   for slot, t in (("h1", 1.1), ("h5", 1.1), ("h4", 2.7))])
        self.view = dict(item_rule=[5, 0], before=dict(layout=506, shelf=[3, 5, 1, 2, 4], names={}))
        self.data = dict(press=[dict(x=607, y=393, score=.83, margin=.16, gray=.6, t=t)
                                for t in (1.24, 1.31, 1.37, 1.44)])
        for side, times, tier in (("before", (1.1, 1.2, 1.3), 5),
                                  ("after", (2.25, 2.32, 2.4, 2.55, 2.65), 2)):
            self.data[side] = [dict(t=t, shelf=[3, tier, 1, 2, 4], mode="shop", layout=506,
                               units={"h1": dict(high=False, tier=4, count=0)} if side == "before" else {})
                               for t in times]
        icons = [[[.95, 6] for _ in range(5)] for _ in range(5)]
        icons[1][1] = [.40, 34]
        self.data["pairs"] = [dict(before=a, after=b, icons=deepcopy(icons)) for a, b in
                              ((1.1, 2.25), (1.3, 2.65))]

    def check(self):
        return receipt.assess(self.row, self.q, self.gear, self.view, self.book.slots, self.data, .85, 2.4)

    def test_consumes_the_same_card_and_validates_the_same_landing(self):
        hit = self.check()
        self.assertEqual(hit["origin"], "t1")
        self.assertEqual(hit["merge"], "merge")
        before = self.book.freeze()
        reader = SimpleNamespace(read=lambda row, probe, lo, hi: self.data)
        result, view = receipt.apply(reader, self.book, self.row, self.q, self.gear, self.view, .85, 2.4, {})
        step = dict(result, evidence=view, before=before, after=self.book.freeze())
        self.assertEqual(step["ref"], before["t1"]["ref"])
        self.assertNotIn("t1", step["after"])
        self.assertEqual(step["after"]["h1"], before["h1"])
        merge = dict(basis="merge", applied=True, ref="elite",
                     sources=[dict(ref=before[s]["ref"], slot=s) for s in ("h1", "h5")]
                             + [dict(cause="item", ref="new")])
        landing = dict(promotion="merge", ref="elite", slot="h4")

        def verify():
            return receipt.validate(self.row, self.q, self.gear, step, .85, 2.4, {"merge": merge}, [landing], {})
        self.assertIn(["合成后同名小人", 2.7], verify())
        landing["slot"] = "h5"
        with self.assertRaises(ValueError):
            verify()
        landing["slot"] = "h4"
        step["ref"] = "other"
        with self.assertRaises(ValueError):
            verify()

    def test_linked_choice_and_two_actual_prior_copies_are_required(self):
        self.gift["parent"] = "unrelated"
        self.assertIsNone(self.check())
        self.gift["parent"] = "merge"
        self.merge["proof"]["cause"] = "other"
        self.assertIsNone(self.check())
        self.merge["proof"]["cause"] = "item"
        self.book.slots["h5"]["elite"] = True
        self.assertIsNone(self.check())
        del self.book.slots["h5"]["elite"]
        self.row["sightings"].pop()
        self.assertIsNone(self.check())

    def test_no_shelf_inference_through_another_gesture_or_competing_change(self):
        self.row["actions"].append(dict(action="move", id="other", t_s=2.8, proof=dict(drag_start=2.6)))
        self.assertIsNone(self.check())
        self.row["actions"].pop()
        self.data["pairs"][1]["icons"][2][2] = [.45, 26]
        self.assertIsNone(self.check())
        self.data["pairs"][1]["icons"][2][2] = [.95, 6]
        self.data["pairs"][0]["after"] = 2.35
        self.assertIsNone(self.check())
        self.data["pairs"][0]["after"] = 2.25
        self.gear["hover"]["prior_name"] = "B"
        self.assertIsNone(self.check())

    def test_special_refresh_needs_six_changes_no_debit_and_matching_purchase(self):
        old = dict(gold=8, free=0, level=6)
        roll = dict(id="roll", action="refresh", payment="unknown", before_s=1.3, after_s=3.6, t_s=3.6,
                    before=old, after=dict(old), proof=dict(trigger=dict(changed_slots=list(range(6)),
                    matched=False, gold_delta=0, free_delta=0)))
        buy = dict(id="buy", action="buy", before=old, before_s=4.1, t_s=4.4, name="A")
        self.q.update(action="item_drag", name=receipt.STAFF, flags=["item_result_unseen"])
        self.q["proof"].pop("result")
        self.row.update(actions=[self.q, roll, buy], automatic=[])
        self.gear.update(name=receipt.STAFF, dialog=dict(start=2.3, t=2.8, target="A", pointer=0, options=["X", "Y"]))
        self.gear["hover"].update(full=True, pocket=None)
        self.book.slots["h1"]["gear"] = [dict(name=x, ref=x) for x in ("X", "Y")]
        self.book.slots["t1"]["name"] = receipt.STAFF
        normal = dict(normal=.94, left=0., right=.01, red=.75)
        active = dict(normal=.51, left=.23, right=.22, red=.80)
        controls = [dict(t=t, buttons=[normal, normal]) for t in (2.7, 2.75, 2.8)]
        controls.extend(dict(t=t, buttons=[active, normal]) for t in (2.85, 2.9, 2.95, 3.))
        self.view["replacement"] = dict(check=dict(controls=controls), samples=[
            dict(t=t, x=872, y=552, score=.89, panel=[.88, .85]) for t in (2.7, 2.75, 2.8)])
        for f in self.data["before"]:
            f["units"]["h1"]["count"] = 2
        for f in self.data["after"]:
            f["shelf"][1] = None
            f["t"] += 1.
            f["units"]["h1"] = dict(high=False, tier=4, count=1)
        for pair in self.data["pairs"]:
            pair["after"] += 1.

        def verify():
            return receipt.assess(self.row, self.q, self.gear, self.view, self.book.slots, self.data, .85, 4.4)
        self.assertEqual(verify()["roll"], "roll")
        buy["name"] = "B"
        self.assertIsNone(verify())
        buy["name"] = "A"
        roll["after"]["gold"] = 7
        self.assertIsNone(verify())
        roll["after"]["gold"] = 8
        self.gear["dialog"]["pointer"] = 1
        self.assertIsNone(verify())
        self.gear["dialog"]["pointer"] = 0
        roll["proof"]["trigger"]["changed_slots"].pop()
        self.assertIsNone(verify())
