from copy import deepcopy
import unittest

from vodpipe import prep_proceeds, prep_quicksale
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory


def side(t, slots, names=None):
    times = [t, t+.1]
    return dict(times=times, slots=slots,
                names={k: dict(name=name, times=times) for k, name in (names or {}).items()})


class ShortSales(unittest.TestCase):
    def test_isolated_hand_loss_without_visible_balance(self):
        samples = [dict(mode="open", t=t, gold=1 if t != 2.5 else None,
                        slots={k: [2, 90, .88, False] for k in (("h2", "h3") if t < 2.5 else ("h2",))})
                   for t in (2., 2.2, 2.5, 2.7)]
        row = dict(actions=[], automatic=[])
        plans = prep_quicksale.plans
        first, = plans(row, samples)
        self.assertEqual(first[-1], "h3")
        row["automatic"].append(event("promote", 2.2, 2.3, 2.4, proof={}))
        self.assertFalse(list(plans(row, samples)))
        row["automatic"].clear()
        samples[2]["gold"] = 2
        self.assertFalse(list(plans(row, samples)))
        samples[2]["gold"] = None
        samples[1]["slots"]["h3"][2] = .63
        self.assertFalse(list(plans(row, samples)))

    def test_income_must_have_four_votes_before_a_new_spend(self):
        values = [(2., 3), (2.1, 3), (2.2, None), (2.25, 4), (2.29, 4), (2.36, 4), (2.42, 4), (2.46, 3)]
        samples = [dict(t=t, gold=g) for t, g in values]
        calc = prep_quicksale.income
        self.assertEqual(calc(samples, [2.2])["after"], 4)
        for i in (0, 3, 4, 5, 6):
            self.assertIsNone(calc(samples[:i]+samples[i+1:], [2.2]))
        samples[3]["gold"] = 5
        self.assertIsNone(calc(samples, [2.2]))
        self.assertIsNone(calc(samples, []))

    def test_popup_and_seller_are_bound_to_the_original_hand(self):
        pre = side(2., {"h1": 1, "h2": 3}, {"h2": "A"})
        post = side(2.5, {"h1": 1})
        funds = [dict(t=t, gold=g) for t, g in ((2.1, 1), (2.14, 1), (2.2, None),
                 (2.26, 2), (2.3, 2), (2.35, 2), (2.4, 2))]
        quick = dict(rows=funds, gain=prep_quicksale.income(funds, [2.2]),
                     boxes=[dict(t=2.2, x=51, y=343)], x=50, reward=None,
                     votes=[dict(t=t, passed=True, top="A", score=.83, gap=.18) for t in pre["times"]])
        proof = dict(old_gold=1, gold=2, income=1, panels=[2.2], grouped=1, left=["h2"], right=[],
                     slot_times=dict(before=pre["times"], after=post["times"]), seller_seen=2.1,
                     gain_at=2.26, quick=quick)
        row = dict(start=1., t=4., actions=[], automatic=[])
        view = dict(before=pre, after=post)
        def verify():
            q = event("sell", 2., 2.2, 2.6, name="A", origin="h2", flags=["quick_sale"], proof=proof)
            prep_quicksale.validate(q, row, view)
        verify()
        quick["boxes"][0]["y"] = 320
        with self.assertRaises(ValueError):
            verify()
        quick["boxes"][0]["y"] = 343
        post["slots"]["h1"] = 3
        with self.assertRaises(ValueError):
            verify()


class Proceeds(unittest.TestCase):
    def test_first_frame_of_next_sale_is_not_an_extra_credit(self):
        shared = dict(grouped=2, gain_at=3., old_gold=1, gold=2, right=[])
        a = event("sell", 2., 2.5, 3., proof=dict(shared, panels=[2.5], left=["h1"]))
        b = event("sell", 2.7, 3., 3.2, proof=dict(shared, panels=[3.], left=[]))
        c = event("sell", 2.9, 3.15, 3.7, proof=dict(grouped=1, gain_at=3.5, old_gold=2, gold=3,
                  panels=[3.033, 3.15], left=["h2"], right=[]))
        steps = {b["id"]: dict(applied=False)}
        for q, k in ((a, "h1"), (c, "h2")):
            steps[q["id"]] = dict(applied=True, origin=k, ref=k, name=k, before={k: dict(ref=k)}, after={})
        links = prep_proceeds.continuations
        self.assertEqual(links([a,b,c], steps)[b["id"]]["panel"], c["id"])
        c["proof"]["panels"][0] = 3.1
        self.assertFalse(links([a,b,c], steps))
        c["proof"]["panels"][0] = 3.033
        steps[a["id"]]["applied"] = False
        self.assertFalse(links([a,b,c], steps))

    def test_covered_first_sale_needs_recent_sighting_second_dialog_and_middle_view(self):
        a, b, c = {"h1": 2, "h2": 3, "h3": 4}, {"h2": 3, "h3": 4}, {"h3": 4}
        actions, views = [], {}
        for i, (source, result, name) in enumerate(((a, b, "A"), (b, c, "B"))):
            t, slot = 2.+i*.5, "h"+str(i+1)
            proof = dict(grouped=2, gain_at=2.7, gold=4, old_gold=2, panels=[t], left=[slot],
                         right=[], from_pose=True, seller_seen=t-.1)
            q = event("sell", t-.3, t, t+.3, name=name, origin=slot, proof=proof, flags=["shared_income"])
            actions.append(q)
            before = side(t-.3, source, {slot: name})
            before["times"] = before["times"]+[t-.1]
            frame = dict(t=t, pose=name, score=.86, tier=3) if i else dict(t=t)
            views[q["id"]] = dict(exit=dict(before=before, after=side(t+.15, result), dialog=[frame]))
        chains = prep_proceeds.chains
        self.assertEqual(chains(actions, views)[actions[0]["id"]]["covered_at"], 1.9)
        for i, key, val in ((0, "seller_seen", 1.7), (0, "left", []), (1, "left", ["h1"])):
            invalid = deepcopy(actions)
            invalid[i]["proof"][key] = val
            self.assertFalse(chains(invalid, views))
        views[actions[1]["id"]]["exit"]["dialog"] = [dict(t=2.5)]
        self.assertFalse(chains(actions, views))

    def test_repeated_name_requires_stable_intermediate_hand(self):
        a, b, c = {"h1": 2, "h2": 2, "h3": 3}, {"h1": 2, "h3": 3}, {"h3": 3}
        actions, views = [], {}
        for i, (source, result) in enumerate(((a, b), (b, c))):
            t = 2.+i*.4
            proof = dict(grouped=2, gain_at=2.7, gold=4, old_gold=2, panels=[t], left=[],
                         right=[], from_pose=True)
            q = event("sell", t-.1, t, t+.12, name="A", proof=proof, flags=["shared_income"])
            actions.append(q)
            names = {k: "A" for k in source if source[k] == 2}
            views[q["id"]] = dict(exit=dict(before=side(t-.2, source, names),
                                           after=side(t+.2, result), dialog=[dict(t=t, pose="A", score=.84, tier=2)]))
        after = views[actions[0]["id"]]["exit"]["after"]
        after["times"] = [2.25]
        linked = prep_proceeds.chains(actions, views)
        self.assertEqual([v["origin"] for v in linked.values()], ["h2", "h1"])
        self.assertIn(2.25, linked[actions[0]["id"]]["between"])
        for k, val in (("times", []), ("times", [2.45]), ("slots", a), ("slots", {"h1": 2, "h3": 4})):
            with self.subTest(k=k, val=val):
                invalid = deepcopy(views)
                invalid[actions[0]["id"]]["exit"]["after"][k] = val
                self.assertFalse(prep_proceeds.chains(actions, invalid))
        views[actions[1]["id"]]["exit"]["dialog"][0]["tier"] = 3
        self.assertFalse(prep_proceeds.chains(actions, views))

    def test_pooled_income_requires_disjoint_sales_with_independent_names(self):
        a, b, c = {"h1": 2, "h2": 2, "h3": 3}, {"h2": 2, "h3": 3}, {"h3": 3}
        actions, views = [], {}
        for i, (source, result, name) in enumerate(((a, b, "A"), (b, c, "B"))):
            t, origin = 2.+i*.5, f"h{i+1}"
            proof = dict(grouped=2, gain_at=2.8, gold=4, old_gold=2, panels=[t], left=[origin],
                         right=[], from_pose=True)
            q = event("sell", t-.2, t, t+.2, name=name, origin=origin, proof=proof, flags=["shared_income"])
            actions.append(q)
            views[q["id"]] = dict(exit=dict(before=side(t-.25, source, {origin:name}),
                                            after=side(t+.15, result), dialog=[dict(pose=name, score=.84, tier=2)]))
        linked = prep_proceeds.chains(actions, views)
        self.assertEqual([v["origin"] for v in linked.values()], ["h1", "h2"])
        self.assertFalse(prep_proceeds.chains(actions+[event("buy", 2., 2.2, 2.3, proof={})], views))
        invalid = deepcopy(views)
        invalid[actions[1]["id"]]["exit"]["dialog"][0]["pose"] = "A"
        self.assertFalse(prep_proceeds.chains(actions, invalid))
        actions[1]["proof"]["gold"] = 5
        self.assertFalse(prep_proceeds.chains(actions, views))

    def test_old_pose_can_name_only_a_previously_sold_instance(self):
        q = event("sell", 3.5, 3.7, 4., name="A", origin="h3", proof=dict(
                  grouped=1, gain_at=3.9, panels=[3.7], old_gold=1, gold=2,
                  from_pose=True, seller_seen=2., left=["h3"], right=[]))
        view = dict(before=side(3.4, {"h1": 2, "h3": 3}), after=side(3.9, {"h1": 2}))
        book = Inventory(1, {"B": 3}, {})
        earlier = event("sell", 2.1, 2.3, 2.4, origin="h3", name="A", proof={})
        gained = event("buy", 3., 3.1, 3.2, kind_of_card="chess", name="B", proof={})
        card = book.create("B", 3, received=gained["id"])
        book.slots["h3"] = card
        book.gains[gained["id"]] = card["ref"]
        seen = {gained["id"]: gained}
        def verify():
            return prep_proceeds.verify(q, view, book, seen)
        self.assertIsNone(verify())
        seen[earlier["id"]] = earlier
        self.assertEqual(verify()["name"], "B")
        self.assertIn("prior_seller", verify()["flags"])
        book.gains.clear()
        self.assertIsNone(verify())
