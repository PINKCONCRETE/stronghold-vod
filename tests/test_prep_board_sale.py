import unittest
from copy import deepcopy
from unittest.mock import patch

import numpy as np

from vodpipe import prep_board_sale as field, prep_sale_grant as gift
from vodpipe.prep_actions import event


class BoardSaleTests(unittest.TestCase):
    def setUp(self):
        self.first = {"6,10": dict(name="S", ref="known")}
        self.row = dict(start=0., t=5., actions=[], automatic=[])
        slots = {s: [1, 400, .91] for s in ("6,10", "5,10", "h0", "h1", "h2")}
        self.frames = [dict(t=t, mode="open", slots=slots.copy(), gold=1, shop=True) for t in (.3, .5, .7)]
        del slots["6,10"]
        self.frames += [dict(t=t, mode="open", slots=slots.copy(), gold=2, shop=True) for t in (1.2, 1.4)]

    def test_board_disappearance_requires_all_other_slots_and_no_overlapping_operation(self):
        def find():
            return list(field.plans(self.row, self.frames, self.first))
        self.assertEqual(find()[0][2:], ("6,10", "S"))
        self.frames[-1]["gold"] = 1
        self.assertFalse(find())
        self.frames[-1]["gold"] = 2
        self.row["actions"].append(event("sell", .4, .8, 1.))
        self.assertFalse(find())
        self.row["actions"].clear()
        self.frames[-1]["slots"]["h3"] = [2, 370, .9]
        self.assertFalse(find())

    def test_single_frame_needs_two_strong_button_matches_and_a_clear_gain(self):
        box = dict(t=.9, label=.92, icon=.94, gold=112, x=460, y=260)
        self.assertTrue(field._button([box], [418, 300]))
        for change in (dict(icon=.82), dict(label=.8), dict(gold=37), dict(y=65)):
            self.assertFalse(field._button([dict(box, **change)], [418, 300]))
        values = [dict(t=t, gold=2 if t>1. else 1) for t in (.78, .82, .86, .9, 1.16, 1.2, 1.27, 1.34)]
        self.assertEqual(field._gain(values, [.9])["after"], 2)
        values[-2]["gold"] = 1
        self.assertIsNone(field._gain(values, [.9]))

    def test_native_check_replays_the_same_sale_and_rejects_a_different_seller(self):
        plan, = field.plans(self.row, self.frames, self.first)
        def frames(cap, start, ticks, lower, upper):
            for t in (.3, .5, .7, .75, .8, .85, .9, 1.2, 1.24, 1.28, 1.32, 1.4):
                yield 0, t, np.full((12, 12, 3), int(t*100), np.uint8)
        def hit(model, im, t, slot, slots, centers):
            return dict(top="S", t=t, passed=True, gap=.21, score=.8)
        def panel(im, template, center, t):
            if t == .9:
                return dict(t=t, label=.92, icon=.94, gold=112, x=center[0]+63, y=center[1]-60)
        with (patch.object(field, "sparse", frames), patch.object(field, "_match", hit),
              patch.object(field, "visible", return_value=True), patch.object(field, "menu", panel),
              patch.object(field, "gray", lambda im: im), patch.object(field, "canonical", lambda im: im),
              patch.object(field, "crop", lambda im, roi: im),
              patch.object(field, "balance", lambda im: 2 if im[0,0,0]>100 else 1)):
            ui = unittest.mock.MagicMock()
            q, view = field.recover(self.row, plan, lambda: None, ui, None, lambda: None)
        field.validate(q, self.row, view, self.first)
        with self.assertRaises(ValueError):
            field.validate(q, self.row, view, {"6,10": dict(name="R")})
        view["after"]["slots"]["h0"] = 4
        with self.assertRaises(ValueError):
            field.validate(q, self.row, view, self.first)


def sale():
    p = dict(panels=[1.94, 2.], right=["h9"], left=["h0", "h1", "h9"], grouped=1,
             from_pose=True, gold=4, old_gold=3)
    q = event("sell", 1.5, 2., 2.75, name="S", origin="h9", proof=p)
    offer = event("reward", 2.3, 4., 4.2, name="B", kind_of_card="chess", options=list("ABC"), slot=1,
                  reason="unbound_chess_offer", proof=dict(covers=[4.], cleared=4.2))
    a = {f"h{i}": 1 for i in range(10)}
    a.update({"7,11": 4, "h9": 3})
    b = dict(a, h9=1)
    del b["h0"], b["h1"]
    view = dict(exit=dict(before=dict(slots=a), after=dict(slots=b)))
    observations = [dict(start=t-.1, t=t, name=name, slot=slot, tier=tier, hits=2, best=.91)
                    for slot, name, tier, t0 in [("h0","A",1,1.6), ("h1","A",1,1.6),
                                                 ("7,11","Z",4,2.5), ("h9","A",1,2.6)]
                    for t in (t0, t0+.2)]
    row = dict(actions=[q, offer], automatic=[], sightings=observations)
    rules = ({"S": gift.EFFECT}, {"A": dict(tier=1, bonds=["b"]), "Z": dict(tier=4, bonds=["b"])})
    readings = [dict(t=t, level=3) for t in (1.77, 1.92, 2.3, 2.4)]
    view["sale_grant"] = gift.context(row, q, view, readings, rules)
    return row, q, view


class SaleGrantTests(unittest.TestCase):
    def test_new_copy_matches_bond_and_level_and_appears_in_freed_slot(self):
        row, q, view = sale()
        proposal = gift.proposal(row, q, view, {"A": 3})
        self.assertEqual(proposal["name"], "A")
        self.assertEqual(proposal["proof"]["cause"], q["id"])
        self.assertEqual(proposal["proof"]["grant"], row["actions"][1]["id"])
        self.assertEqual(proposal["proof"]["after"]["slots"], ["h9"])
        self.assertEqual(proposal["flags"], ["sale_draw_inferred"])
        for field_name, value in (("bonds", ["other"]), ("tier", 5)):
            other = deepcopy(view)
            other["sale_grant"]["units"]["A"][field_name] = value
            self.assertIsNone(gift.proposal(row, q, other, {"A": 3}))
        view["sale_grant"]["levels"][-1][1] = 4
        self.assertIsNone(gift.proposal(row, q, view, {"A": 3}))

    def test_draw_cannot_cross_another_action_or_use_an_unrelated_survivor(self):
        row, q, view = sale()
        row["actions"].append(event("refresh", 2., 2.2, 2.5, proof={}))
        self.assertIsNone(gift.proposal(row, q, view, {"A": 3}))
        row["actions"].pop()
        row["sightings"][-1]["name"] = "X"
        self.assertIsNone(gift.proposal(row, q, view, {"A": 3}))
        row, q, view = sale()
        view["exit"]["after"]["slots"]["h1"] = 1
        self.assertIsNone(gift.proposal(row, q, view, {"A": 3}))
