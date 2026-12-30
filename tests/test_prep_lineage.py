import unittest
from types import SimpleNamespace

from vodpipe import prep_coupon, prep_lineage
from vodpipe.prep_actions import event


def offer(a=3., t=4., **kw):
    raw = dict(name="A", reason="promotion", kind_of_card="chess", slot=0, options=list("ABC"),
               proof=dict(frames=6, covers=[t], cleared=t+.1))
    return event("reward", a, t, t+.1, **dict(raw, **kw))


def merge(buy, when):
    return event("promote", when, when, when, automatic=True, name="X",
                 proof=dict(source="buy", cause=buy["id"]))


class LineageTests(unittest.TestCase):
    def test_split_reward_has_one_decision_and_two_step_cascade(self):
        buy = event("buy", 1., 4.65, 4.7, proof={})
        buy["event_s"] = 1.5
        first = merge(buy, 2.)
        first["proof"]["radio_s"] = 1.6
        window = event("reward_window", 2., 2.7, 2.7, proof={})
        pick = offer(reason="unknown_offer")
        first["proof"]["grant"] = window["id"]
        link = dict(parent=first["id"], reason="promotion", parts=2, offer=window["id"], pick=pick["id"])
        window["reward_link"] = pick["reward_link"] = link
        second = merge(pick, 4.3)
        second["proof"]["source"] = "reward"
        data = [buy, first, window, pick, second]
        indices = prep_lineage.relations(data)
        self.assertEqual(indices[first["id"]]["children"], [pick["id"]])
        self.assertEqual(indices[window["id"]]["pick"], pick["id"])
        self.assertEqual(indices[pick["id"]]["children"], [second["id"]])
        self.assertEqual(indices[pick["id"]]["inferred"], "radio_draw")
        self.assertNotIn("parent", pick)
        self.assertEqual(pick["reason"], "unknown_offer")
        with self.assertRaises(ValueError):
            prep_lineage.relations([buy, first, pick, second])
        buy.pop("event_s")
        with self.assertRaises(ValueError):
            prep_lineage.relations(data)

    def test_group_never_assigns_the_original_parent_to_one_pick(self):
        a, b = [event("buy", t, t, t, proof={}) for t in (1., 1.5)]
        u, v = merge(a, 1.2), merge(b, 1.6)
        parents = u["grant_group"] = v["grant_group"] = [u["id"], v["id"]]
        x, y = offer(parent=v["id"]), offer(a=4.3, t=5.)
        for q in (x, y):
            q["reward_link"] = dict(reason="promotion_group", parent=None, parents=parents,
                                    parts=1, offer=q["id"], pick=q["id"])
        data = [a, u, b, v, x, y]
        index = prep_lineage.relations(data)
        self.assertEqual(index[x["id"]]["mode"], "group")
        self.assertEqual(index[y["id"]]["parents"], parents)
        self.assertEqual(index[u["id"]]["children"], [x["id"], y["id"]])
        self.assertEqual(x["parent"], v["id"])
        with self.assertRaises(ValueError):
            prep_lineage.relations(data[:-1])
        x["reward_link"]["parent"] = u["id"]
        with self.assertRaises(ValueError):
            prep_lineage.relations(data)

    def test_missing_source_is_distinct_from_an_unknown_reference(self):
        q = offer(reason="item_offer")
        self.assertEqual(prep_lineage.relations([q])[q["id"]]["mode"], "unbound")
        q["parent"] = "missing"
        with self.assertRaises(ValueError):
            prep_lineage.relations([q])


class CouponTests(unittest.TestCase):
    def setUp(self):
        self.buy = event("buy", 1., 1.2, 1.3, proof={})
        self.use = event("item_drag", 1.7, 2., 2.1, name=prep_coupon.COUPON,
                         flags=["brief_name", "item_result_unseen"], proof=dict(name_frames=1))
        self.pick = offer(a=2.4, t=3.4, reason="item_offer", kind_of_card="item")
        self.row = dict(actions=[self.buy, self.use, self.pick], automatic=[])
        self.view = dict(item_rule=[4, 0], tray=dict(press=dict(times=[1.45, 1.5, 1.6], slot="t1")),
                         hover=dict(start=1.8, t=1.95, full=False, samples=[{}, {}, {}]))
        self.rc = {self.buy["id"]: dict(name=prep_coupon.COUPON, kind="item", price=2, paid=2, accepted=True,
                                       proof=dict(before=[dict(name=prep_coupon.COUPON)]*3))}

    def test_brief_drag_needs_the_receipt_same_instance_and_full_draft(self):
        rc = prep_coupon.receipt(self.row, self.use, self.view, self.rc)
        self.assertEqual(rc["offer"], self.pick["id"])
        self.view["coupon"] = rc
        book = SimpleNamespace(gains={self.buy["id"]: "I1"}, slots={
            "t1": dict(name=prep_coupon.COUPON, ref="I1", tier=4, received=self.buy["id"])})
        self.assertTrue(prep_coupon.held(self.use, self.view, book))
        book.slots["t1"]["ref"] = "I2"
        self.assertFalse(prep_coupon.held(self.use, self.view, book))
        self.pick["options"][2] = None
        self.assertFalse(prep_coupon.receipt(self.row, self.use, self.view, self.rc))

    def test_only_verified_consumption_links_the_inventory_to_the_draft(self):
        use = dict(id=self.use["id"], action="item_drag", applied=True, basis="consumed", name=prep_coupon.COUPON,
                   origin="t1", dest="h1", ref="I1", target_ref="C1", flags=[],
                   before=dict(t1=dict(ref="I1"), h1=dict(ref="C1")), after=dict(h1=dict(ref="C1")))
        ledger = dict(steps=[use])
        links = prep_coupon.links(self.row, ledger)
        self.assertEqual(links[self.pick["id"]]["parent"], self.use["id"])
        use["after"]["h1"] = dict(ref="C2")
        self.assertFalse(prep_coupon.links(self.row, ledger))
        use["after"]["h1"] = dict(ref="C1")
        self.row["actions"].append(event("refresh", 2., 2.2, 2.4, proof={}))
        self.assertFalse(prep_coupon.links(self.row, ledger))
