import unittest
from copy import deepcopy

from vodpipe import prep_bonds, prep_effects


class ConsumableTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(id="drag", name="驮兽储蓄罐", action="item_drag", t_s=4.,
                      proof=dict(drag_start=3.9, name_frames=3))
        self.row = dict(start=1., t=8., actions=[self.q], automatic=[])
        self.money = [[round(3.4+i*.1, 3), 0 if i < 5 else None if i < 11 else 5] for i in range(14)]
        self.targets = [dict(x=897, y=505, t=t, full=False, score=score) for t, score in
                        [(3.9, .71), (3.933, .84), (3.967, .87), (4., .43)]]
        self.changes = dict(roll=dict(after_s=4.3, cause="drag", status="item", changed=[0, 1, 2, 3], buy=None))
        self.rolls = dict(roll=dict(count=4, frames=[dict(gold=2, free=0, t=t)
                                                   for t in (3.7, 3.74, 3.77, 4.3, 4.33, 4.37)]))
        self.offers = [dict(t=t, gold=2, free=0, cards=["unit", "unit", None, "unit"])
                       for t in (4.3, 4.4, 4.5, 4.6)]
        self.cells = [dict(t=t, cells=[90, 64, 20, 45 if t < 4 else 48, 39 if t < 4 else 42, 8, None])
                      for t in (3.46, 3.57, 3.7, 3.8, 4.43, 4.54, 4.66, 4.8)]

    def read(self, samples):
        return prep_effects.assess(self.row, self.q, samples, self.changes, self.rolls)

    def test_cash_receipt_includes_zero(self):
        result = self.read(self.money)
        self.assertEqual((result["before"], result["after"]), (0, 5))
        self.assertIsNone(self.read(self.money[:-1]))
        self.money[-2][1] = 4
        self.assertIsNone(self.read(self.money))

    def test_intervening_sale_or_balance_before_drop(self):
        self.row["actions"].append(dict(id="other", t_s=4.25, action="sell"))
        self.assertIsNone(self.read(self.money))
        self.row["actions"].pop()
        self.money[6][1] = 5
        self.assertIsNone(self.read(self.money))

    def test_coin_needs_the_correct_amount_and_three_settled_frames(self):
        self.q["name"] = "盟约之币"
        self.assertIsNone(self.read(self.money))
        for n in (1, 2):
            delayed = [[round(3.4+i*.1, 3), 4 if i < 5 else None if i < 15 else 4+n] for i in range(18)]
            self.assertEqual(self.read(delayed)["after"], 4+n)
            self.assertIsNone(self.read(delayed[:-1]))
            self.assertIsNone(self.read(delayed[:7]+delayed[14:]))
        self.row["actions"].append(dict(id="next", t_s=5.3, proof=dict(drag_start=4.7)))
        self.assertIsNone(self.read(delayed))

    def test_passbook_growth_is_bounded_by_elapsed_rounds(self):
        self.q["name"] = "定期存折"
        self.row["round"] = 4
        self.assertIsNone(self.read(self.money))
        self.row["round"] = 5
        self.assertEqual(self.read(self.money)["after"], 5)

    def test_next_gesture_bounds_read_even_when_counter_becomes_visible_late(self):
        self.q["name"] = "盟约之币"
        self.row["actions"].append(dict(id="next", t_s=5.2, proof=dict(drag_start=4.9)))
        samples = [dict(t=t, gold=2 if n else n, mode="open") for t, n in self.money]
        samples.append(dict(t=5., gold=3, mode="open"))
        views = {"drag": dict(item_rule=[1, 0])}
        prep_effects.collect(self.row, views, samples, [], {}, {})
        result = views["drag"]["activation"]
        self.assertEqual(result["result"]["after"], 2)
        self.assertLess(result["samples"][-1][0], 4.9)

    def test_cash_requires_no_competing_hover(self):
        self.assertEqual(prep_effects.brief(self.targets, self.q)["slot"], "h8")
        for patch in [dict(t=3.94), dict(full=True), dict(x=964), dict(score=.85)]:
            samples = deepcopy(self.targets)
            samples[2].update(patch)
            self.assertIsNone(prep_effects.brief(samples, self.q))

    def test_refresh_debit_precedes_visual_settle(self):
        self.row["actions"].append(dict(id="other", action="refresh", t_s=5.1, before_s=4.74))
        frames = [dict(t=t, gold=n, mode="open") for t, n in self.money]
        frames.extend(dict(t=t, gold=4, mode="open") for t in (4.8, 4.9, 5.))
        views = {"drag": dict(item_rule=[3, 0])}
        prep_effects.collect(self.row, views, frames, [], {}, {})
        result = views["drag"]["activation"]
        self.assertEqual(result["result"]["after"], 5)
        self.assertIsNone(self.read(self.money+[[4.8, 5]]))
        self.row["actions"][1]["before_s"] = 4.65
        self.assertIsNone(self.read(self.money))

    def test_same_shop_target_across_repeated_slots(self):
        self.q["name"] = "人事部记录"
        result = self.read(self.offers)
        self.assertEqual(result["slots"], [0, 1, 3])
        self.assertEqual(result["name"], "unit")
        for value in (None, "other", False):
            samples = deepcopy(self.offers)
            samples[-1]["cards"][1] = value
            self.assertIsNone(self.read(samples))

    def test_do_not_reuse_paid_or_free_reroll(self):
        self.q["name"] = "人事部记录"
        for field in ("gold", "free"):
            self.rolls["roll"]["frames"][0][field] += 1
            self.assertIsNone(self.read(self.offers))
            self.rolls["roll"]["frames"][0][field] -= 1
        self.changes["roll"]["cause"] = "earlier"
        self.assertIsNone(self.read(self.offers))

    def test_different_item_or_missing_title_does_not_create_a_spend(self):
        self.q["name"] = "unknown"
        self.assertIsNone(self.read(self.money))
        self.q["name"] = "人事部记录"
        self.q["proof"]["name_frames"] = 1
        self.assertIsNone(self.read(self.offers))

    def test_badge_needs_a_repeated_pair_and_unchanged_neighbors(self):
        self.q["name"] = "随身身份牌"
        self.assertEqual(self.read(self.cells)["gains"], [[3, 45, 48], [4, 39, 42]])
        self.assertIsNone(self.read(self.cells[:-2]))
        self.cells[-1]["cells"][0] = 89
        self.assertIsNone(self.read(self.cells))
        for s in self.cells:
            s["cells"][:3] = [None]*3
        self.assertIsNone(self.read(self.cells))

    def test_no_transfer_across_another_drag_or_late_read(self):
        self.q["name"] = "随身身份牌"
        self.row["actions"].append(dict(id="other", t_s=5., proof=dict(drag_start=4.61)))
        self.assertIsNone(self.read(self.cells))
        self.cells[-1]["t"] += .45
        self.assertIsNone(prep_bonds.assess(self.q, self.cells))

    def test_review_recomputes_roll_link(self):
        self.q["name"] = "人事部记录"
        result = self.read(self.offers)
        step = dict(flags=["activation_confirmed"], rack=dict(result=dict(kind="consume", effect=result)),
                    evidence=dict(activation=dict(result=result, samples=self.offers)))
        self.assertEqual(len(prep_effects.validate(self.row, self.q, step, self.changes, self.rolls)), 3)
        self.changes["roll"]["status"] = "active"
        with self.assertRaises(ValueError):
            prep_effects.validate(self.row, self.q, step, self.changes, self.rolls)
