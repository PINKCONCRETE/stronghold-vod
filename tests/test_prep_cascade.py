from copy import deepcopy
import unittest

from vodpipe import prep_bonus, prep_cascade, prep_checkout
from vodpipe.prep_actions import event
from vodpipe.prep_promotions import catalogue_limits
from vodpipe.prep_timeline import proposal


def recruit(name, start, t, reason="unbound_chess_offer", parent=None):
    return event("reward", start, t, t+.3, slot=1, name=name, options=["A", name, "B"],
                 kind_of_card="chess", reason=reason, parent=parent, proof=dict(covers=[t], cleared=t+.3))


def checkout():
    covers = [3., 3.06, 3.16]
    purchase = dict(count=4, slot=1, shop_key="shop", reward=None, covers=covers,
                    cards=[dict(t=t, name="C", price=2, kind="chess") for t in (2.7, 2.8)],
                    sold=[dict(t=t, dark=23) for t in (3.4, 3.5)],
                    others=[dict(slot=k, matches=2, art=.93, detail=.75) for k in (0, 2, 3)],
                    payment=[dict(t=t, gold=v) for t, v in [(2.85, 2), (3., 2), (3.26, 0), (3.33, 0)]],
                    debit=dict(times=[2.85, 3., 3.26, 3.33], before=2, after=0, paid=2))
    return dict(start=1., t=10., shop_key="shop", actions=[], automatic=[]), purchase


class CheckoutTests(unittest.TestCase):
    def test_same_coin_bought_a_card_after_a_sale(self):
        samples = [dict(mode="open", shop=True, gold=g, t=t, width=6)
                   for t, g in ((2.8, 1), (2.9, 1), (3., 0), (3.1, 0))]
        sale = dict(t_s=2.67, action="sale_window", proof=dict(gold=1))
        row = dict(actions=[sale], automatic=[])
        plan, = prep_checkout.plans(row, samples)
        self.assertEqual(plan["after_sale"], sale["t_s"])
        sale["proof"]["gold"] = 2
        self.assertFalse(list(prep_checkout.plans(row, samples)))
        sale["proof"]["gold"] = 1
        sale["t_s"] = 2.8
        self.assertFalse(list(prep_checkout.plans(row, samples)))
        sale["t_s"] = 2.67
        row["actions"].append(dict(action="refresh", before_s=2.68, t_s=2.71, after_s=2.8))
        self.assertFalse(list(prep_checkout.plans(row, samples)))

    def test_zero_requires_a_stable_balance_and_no_other_spend(self):
        row, _ = checkout()
        samples = [dict(t=i/10, gold=2 if i<=30 else 0, shop=True, mode="open", width=4)
                   for i in range(26, 34)]
        self.assertEqual(list(prep_checkout.plans(row, samples)), [dict(a=3., b=3.1, old=2, count=4)])
        mixed = deepcopy(samples)
        mixed[3]["width"] = 5
        self.assertFalse(list(prep_checkout.plans(row, mixed)))
        row["actions"].append(event("uncertain", 2., 2.1, 3.1, proof={}))
        self.assertFalse(list(prep_checkout.plans(row, samples)))

    def test_sale_and_money_checks(self):
        row, proof = checkout()
        q = prep_checkout._interpret(row, proof)
        prep_checkout.validate(q, row)
        self.assertEqual(proposal(dict(q, additional="checkout"), None)["intent"], {"t": "g.buy", "slot": 1})
        for k, patch in (("sold", [dict(t=3.36, dark=25)]), ("covers", [3.]), ("reward", "no"),
                         ("others", proof["others"][1:]), ("slot", 0), ("shop_key", "old"),
                         ("cards", [dict(v, price=1) for v in proof["cards"]]),
                         ("payment", proof["payment"][:-1])):
            invalid = dict(q, proof=dict(checkout=dict(proof, **{k: patch})))
            with self.assertRaises(ValueError, msg=k):
                prep_checkout.validate(invalid, row)
        changed = deepcopy(q)
        changed["proof"]["checkout"]["others"][1]["art"] = .13
        with self.assertRaises(ValueError):
            prep_checkout.validate(changed, row)

    def test_missing_catalogue_requires_observed_consolidation(self):
        row, proof = checkout()
        choice = recruit("X", 3.4, 4.6)
        row["actions"].append(choice)
        proof.update(reward=choice["id"], sold=[dict(t=t, dark=23) for t in (5.2, 5.3)])
        buy = prep_checkout._interpret(row, proof)
        self.assertIsNotNone(buy)
        row["actions"].append(buy)
        row["sightings"] = [dict(name="C", tier=4, slot=k, start=2.4, t=2.8) for k in ("h1", "h3")]
        row["sightings"].extend(dict(name="C", tier=4, slot="h2", start=5., t=t) for t in (5.2, 5.4))
        promotion, = prep_checkout.promotions(row, {})
        self.assertEqual(promotion["proof"]["rule"], "observed")
        self.assertIn("missing_catalogue", promotion["flags"])
        self.assertEqual(list(prep_checkout.promotions(row, {"C": 2})), [])
        row["sightings"].pop()
        self.assertEqual(list(prep_checkout.promotions(row, {})), [])


class CascadeTests(unittest.TestCase):
    def setUp(self):
        first = recruit("C", 2., 3., "promotion", "first")
        self.initial = dict(action="promote", id="first", t_s=2., proof=dict(cause="buy", grant=first["id"]))
        self.row = dict(reprise=False, actions=[first, recruit("N", 3.3, 4.4)], automatic=[self.initial],
                        sightings=[dict(slot=k, name="C", tier=4, start=t-.2, t=t)
                                   for t, k in [(1.4, "5,11"), (2.8, "h2")]])
        self.views = {first["id"]: dict(before=dict(slots={"5,11": 4, "h2": 4}, times=[2.7, 2.83], names={}))}

    def test_observed_purchase_is_not_a_rule_for_a_later_reward(self):
        seen = dict(name="C", proof=dict(required=3, rule="observed"))
        other = dict(name="B", proof=dict(required=2))
        limits = catalogue_limits([seen, other])
        self.assertEqual(limits, {"B": 2})
        self.assertFalse(prep_cascade.proposals(self.row, self.views, limits))
        known = dict(name="C", proof=dict(required=3))
        self.assertTrue(prep_cascade.proposals(self.row, self.views, catalogue_limits([known])))
        for rules in ([known, seen], [seen, known], [known, dict(known, proof=dict(required=2))]):
            with self.assertRaises(ValueError):
                catalogue_limits(rules)

    def test_both_old_copies_must_still_have_plates(self):
        row, views = self.row, self.views
        q, = prep_cascade.proposals(row, views, {"C": 3})
        self.assertEqual(q["proof"]["source"], "reward")
        self.assertEqual(q["proof"]["before"]["slots"], ["5,11", "h2"])
        before = next(iter(views.values()))["before"]
        before["slots"]["h2"] = 3
        self.assertFalse(prep_cascade.proposals(row, views, {"C": 3}))
        before["slots"]["h2"] = 4
        row["actions"].append(event("sell", 3., 3.14, 3.31, proof={}))
        self.assertFalse(prep_cascade.proposals(row, views, {"C": 3}))

    def test_first_same_pick_may_name_one_new_hand_slot(self):
        pick = self.row["actions"][0]
        added = recruit("C", 3.2, 4.2, "reprise_extra", "first")
        added["options"][0] = "D"
        last = recruit("N", 4.4, 5.9)
        self.row.update(reprise=True, actions=[pick, added, last],
                        sightings=[dict(t=2.7, slot="5,11", name="C", tier=4)])
        both = {"5,11": 4, "h6": 4}
        self.views[pick["id"]] = dict(before=dict(times=[2.7, 2.8], slots={"5,11": 4}, names={}),
                                      after=dict(times=[3.2, 3.5], slots=both.copy(), names={}))
        self.views[added["id"]] = dict(before=dict(times=[3.9, 4.1], slots=both.copy(), names={}), after={})
        def proposed():
            return prep_cascade.proposals(self.row, self.views, {"C": 3})

        merge, = proposed()
        self.assertEqual(merge["proof"]["before"]["picked"]["slot"], "h6")
        step = dict(name="C", applied=True, basis="merge", after={},
                    before={"5,11": dict(name="C", ref="A"),
                            "h6": dict(name="C", ref="B", tier=4, received=pick["id"])},
                    sources=[dict(slot="5,11", ref="A"), dict(slot="h6", ref="B"),
                             dict(cause=added["id"], ref="D")])
        self.assertTrue(prep_bonus.compatible(merge, step))
        step["before"]["h6"]["received"] = "another"
        self.assertFalse(prep_bonus.compatible(merge, step))
        self.views[pick["id"]]["after"]["slots"]["h8"] = 4
        self.assertFalse(proposed())
        del self.views[pick["id"]]["after"]["slots"]["h8"]
        self.views[added["id"]]["before"]["names"]["h6"] = dict(name="X")
        self.assertFalse(proposed())
        self.views[added["id"]]["before"]["names"].clear()
        self.row["actions"].append(event("sell", 3.4, 3.6, 3.7))
        self.assertFalse(proposed())

    def test_first_pick_consumes_the_old_pair_before_the_second_pick(self):
        pick = self.row["actions"][0]
        extra = recruit("C", 3.2, 4.2)
        extra["options"][0] = "V"
        grant = recruit("N", 4.4, 5.4)
        both = {"h1": 4, "h4": 4}
        self.row.update(reprise=True, actions=[pick, extra, grant],
                        sightings=[dict(t=t, slot=k, name="C", tier=4)
                                   for t in (1.8, 1.97) for k in both])
        self.views[pick["id"]]["before"]["slots"] = both

        def plans(limits=None):
            return prep_cascade.proposals(self.row, self.views, limits or {})

        merge, = plans()
        self.assertEqual(merge["proof"]["cause"], pick["id"])
        self.assertEqual(merge["proof"]["queued_extra"], extra["id"])
        self.assertEqual(merge["proof"]["grant"], grant["id"])
        self.assertEqual(merge["proof"]["hand_tier"], 4)
        self.assertIn("missing_catalogue", merge["flags"])
        self.assertEqual(catalogue_limits([merge]), {})
        self.assertFalse(plans({"C": 2}))
        self.assertNotIn("missing_catalogue", plans({"C": 3})[0]["flags"])
        self.row["automatic"].append(merge)
        links = prep_bonus.links(self.row)
        self.assertEqual(links[extra["id"]]["parent"], "first")
        self.assertEqual(links[extra["id"]]["reason"], "reprise_extra")
        self.assertEqual(links[grant["id"]]["parent"], merge["id"])
        self.assertFalse(plans())
        self.row["automatic"].pop()
        self.row["actions"].append(event("sell", 3.2, 3.8, 3.9))
        self.assertFalse(plans())
        self.row["actions"].pop()
        both["h1"] = 3
        self.assertFalse(plans())
        both["h1"] = 4
        self.row["sightings"].pop()
        self.assertFalse(plans())

    def test_two_overlapping_grants_do_not_get_an_invented_order(self):
        row = self.row
        extra = recruit("D", 3.2, 4.3, "reprise_extra", "first")
        next_pick = recruit("E", 4.5, 5.5, "promotion", "second")
        last = recruit("F", 5.7, 6.9)
        row["actions"] = [row["actions"][0], extra, next_pick, last]
        row["automatic"].append(dict(id="second", action="promote", t_s=4.5,
                                     proof=dict(cause=extra["id"], grant=next_pick["id"])))
        self.assertFalse(prep_cascade.proposals(row, self.views, {"C": 3}))
        row["reprise"] = True
        q, = prep_cascade.proposals(row, self.views, {"C": 3})
        self.assertEqual(q["t_s"], 3.2)
        row["automatic"].append(q)
        groups = prep_cascade.groups(row)
        self.assertEqual(set(groups), {last["id"], next_pick["id"]})
        for g in groups.values():
            self.assertIsNone(g["parent"])
            self.assertEqual(g["parents"], [q["id"], "second"])
        self.assertEqual(next_pick["parent"], "second")

    def test_sale_trigger_cross_checks_cursor_and_quick_purchase(self):
        pick = recruit("X", 3.3, 4.)
        sale = event("sale_window", 2.5, 3., 3.4, origin="h2", name="吉星",
                     proof=dict(income=None, old_gold=5, gold=6))
        row = dict(actions=[sale, pick], automatic=[])
        card = dict(name="吉星", tier=3, ref="c", received="paid")
        gain = dict(before=5, after=6, old=[2.8, 2.83, 2.87], new=[3., 3.03, 3.07])
        cash = dict(slot="h2", source=sale["id"], name="吉星", votes=[2.8, 2.85], touch=dict(slot="h2"),
                    before=dict(slots={"h2": 3}), after=dict(slots={}), gain=gain, rapid=False)
        step = dict(id=sale["id"], t_s=3., action="sale_window", applied=True, name="吉星", origin="h2",
                    before={"h2": card}, after={}, basis="sale_by_cursor", ref="c", evidence=dict(cashout=cash))

        def linked():
            return prep_bonus.sales(row, [step], dict.fromkeys(pick["options"], 1))

        self.assertIn(pick["id"], linked())
        gain["after"] = 7
        self.assertFalse(linked())
        gain["after"] = 6
        cash["touch"]["slot"] = "h0"
        self.assertFalse(linked())
        sale.update(action="sell", origin=None, name=None, proof=dict(income=1, panels=[3.]))
        rapid = dict(sale=sale["id"], purchase="paid", slot="h2", name="吉星", tier=3)
        step.update(action="sell", basis="sale_on_receipt", evidence=dict(rapid_receipt=rapid))
        self.assertIn(pick["id"], linked())
        rapid["purchase"] = "another"
        self.assertFalse(linked())
        rapid["purchase"] = "paid"
        row["actions"].append(event("refresh", 3.04, 3.1, 3.35))
        self.assertFalse(linked())

    def test_special_recruitment_requires_a_sold_instance_and_three_matching_ranks(self):
        reward = recruit("X", 3.3, 5.)
        sale = event("sell", 2.8, 3., 3.4, name=None, origin="h2", proof=dict(panels=[3.], income=1))
        row = dict(actions=[sale, reward], automatic=[])
        card = dict(name="吉星", ref="c")
        step = dict(id=sale["id"], t_s=3., action="sell", applied=True, ref="c", name=card["name"],
                    before={"h2": card}, origin="h2", after={})
        def linked(rank=1):
            return prep_bonus.sales(row, [step], dict.fromkeys(reward["options"], rank))
        self.assertEqual(linked()[reward["id"]]["parent"], sale["id"])
        card["elite"] = True
        self.assertFalse(linked())
        self.assertEqual(linked(5)[reward["id"]]["tier"], 5)
        step["after"] = {"h1": card}
        self.assertFalse(linked(5))
        step["after"] = {}
        reward["parent"] = "already_claimed"
        self.assertFalse(linked(5))
        reward["parent"] = None
        self.assertFalse(prep_bonus.sales(row, [step], {"A": 5, "B": 5, "X": 4}))
        step["applied"] = False
        self.assertFalse(linked(5))
