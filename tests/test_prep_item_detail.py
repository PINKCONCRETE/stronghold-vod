"""A stronger header or a moving cursor alone cannot authorize a spend."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from vodpipe import prep_effects, prep_item_detail as detail, prep_item_identity, prep_rack
from vodpipe.prep_inventory import Inventory


class ItemDetailTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(id="i", action="item_drag", name=None, t_s=4., flags=["unknown_name", "item_result_unseen"],
                      proof=dict(drag_start=3.87, name_frames=0))
        self.row = dict(start=2., t=6., round=9, actions=[self.q], automatic=[])
        self.money = [[3.55, 0], [3.62, 0], [3.7, 0], [3.76, None], [4.36, None],
                      [4.4, 2], [4.433, 2], [4.467, 2], [4.55, 2]]
        self.cue = [dict(x=338, y=y, score=s, t=t, full=False)
                    for t, y, s in [(3.90, 503, .53), (3.933, 504, .82), (3.967, 505, .87), (4., 513, .41)]]
        self.hits = [dict(t=t, name="盟约之币", other="B", score=.69, margin=.14)
                     for t in (3.9, 3.933, 3.967)]
        self.view = dict(brief_target=self.cue)
        self.gear = dict(name=None, flags=[], id="i")
        self.book = Inventory(2, {"unit": 4}, {"盟约之币": 1, "A": 1})
        self.book.locate("h2", "unit", 4, 3.)
        self.book.locate("t0", None, 1, 3.)
        self.samples = dict(press=[dict(t=t, x=541, y=390, score=.78, margin=.2, gray=.6)
                                   for t in (3.65, 3.72, 3.8)], pairs=[])
        for side, stamps in (("before", [3.5, 3.6, 3.7]), ("after", [4.2, 4.3, 4.4])):
            shelf = [1 if side == "before" else None, 2, None, None, None]
            self.samples[side] = [dict(t=t, shelf=shelf, layout=506,
                                       units={"h2": dict(count=0, tier=4, high=False, x=355, score=.2)})
                                  for t in stamps]
            self.view[side] = dict(slots={"h2": 4}, times=stamps, names={}, layout=506, shelf=shelf)
        for old, new in ((3.5, 4.2), (3.7, 4.4)):
            self.samples["pairs"].append(dict(before=old, after=new, units={"h2": [.92, 10]}))

    def collect(self):
        with patch.object(detail, "detail_samples", return_value=self.hits):
            detail.collect(self.row, {"i": self.view}, {"i": []}, None, {"盟约之币": (1, 0), "A": (1, -1)})

    def probe(self, strip=None):
        with patch.object(detail, "_read", return_value=self.money), patch.object(prep_item_identity, "read",
                                                                                return_value=strip):
            return detail.probe(None, self.row, self.q, self.gear, self.view, self.book.freeze(),
                                self.samples, 3., 5., None)

    def play(self, strip=None):
        v, data, decision = self.probe(strip)
        before = self.book.freeze()
        result = prep_rack.apply(self.book, self.q, v, decision)
        step = dict(result, action="item_drag", before=before, after=self.book.freeze(), evidence=v,
                    rack=dict(result=decision, samples=data))
        self.assertTrue(prep_rack.validate(self.q, self.gear, step, 3., 5.))
        prep_effects.validate(self.row, self.q, step, {}, {})
        return step

    def test_title_needs_isolated_frames_and_an_unread_item(self):
        for change in (dict(action="drag"), dict(name="B"), dict(proof=dict(name_frames=2)),
                       dict(proof=dict(result="already"))):
            with patch.dict(self.q, change):
                self.collect()
                self.assertNotIn("item_header", self.view)
        self.hits[0]["name"] = "Z"
        self.collect()
        self.assertNotIn("item_header", self.view)
        self.hits[0]["name"] = "盟约之币"
        self.collect()
        self.assertEqual(self.view["item_header"]["rule"], [1, 0])
        self.assertIsNone(self.q["name"])

    def test_payment_needs_uninterrupted_stable_balance_before_and_after(self):
        def pay(samples):
            return detail.payment(self.row, self.q, "盟约之币", samples)

        self.assertEqual(pay(self.money), dict(kind="income", before=0, after=2, times=[3.7, 4.4, 4.467]))
        for bad in (self.money[1:], self.money[:-2], self.money+[[4.6, 3]], self.money+[[4.55, 2]],
                    self.money[:4]+[[4.18, None]]+self.money[4:], self.money[:5]+[[4.38, 1]]+self.money[5:],
                    [[t, 3 if amount else amount] for t, amount in self.money]):
            self.assertIsNone(pay(bad))
        self.row["automatic"].append(dict(id="gift", t_s=4.2))
        self.assertIsNone(pay(self.money))
        self.row["automatic"].clear()
        self.row["actions"].append(dict(id="next", action="buy", t_s=4.95, before_s=4.54))
        self.assertIsNone(pay(self.money))

    def test_tail_rejects_full_slots_wandering_and_competing_targets(self):
        self.assertEqual(detail.tail(self.cue, self.q)["slot"], "h2")
        for index, change in ((0, dict(full=True)), (1, dict(score=.8)), (1, dict(x=350)),
                              (2, dict(x=897)), (2, dict(t=3.933)), (0, dict(score=.94))):
            with patch.dict(self.cue[index], change):
                self.assertIsNone(detail.tail(self.cue, self.q))
        self.q["proof"]["drag_start"] = 3.6
        self.assertIsNone(detail.tail(self.cue, self.q))

    def test_verify_spend_and_reject_modified_receipts_or_header(self):
        self.collect()
        step = self.play()
        self.assertEqual(step["basis"], "consumed")
        self.assertNotIn("t0", step["after"])
        self.assertEqual(step["before"]["h2"], step["after"]["h2"])
        self.assertIn("item_detail_check", step["flags"])
        with self.assertRaises(ValueError):
            prep_rack.validate(self.q, self.gear, step, 3., 4.5)
        invalid = deepcopy(step)
        invalid["evidence"]["activation"]["samples"][5][1] = 1
        with self.assertRaises(ValueError):
            prep_effects.validate(self.row, self.q, invalid, {}, {})
        invalid = deepcopy(step)
        invalid["evidence"]["activation"].pop("settled_cash")
        with self.assertRaises(ValueError):
            prep_effects.validate(self.row, self.q, invalid, {}, {})
        step["evidence"]["item_header"]["samples"][0]["name"] = "B"
        with self.assertRaises(ValueError):
            prep_rack.validate(self.q, self.gear, step, 3., 5.)

    def test_requires_same_origin_and_receiver_and_a_real_effect(self):
        self.collect()
        with patch.dict(self.book.slots["t0"], name="A"):
            self.assertIsNone(self.probe())
        with patch.dict(self.samples, press=[]):
            self.assertIsNone(self.probe())
        with patch.dict(self.view["item_header"], rule=[2, 0]):
            self.assertIsNone(self.probe())
        with patch.dict(self.samples, item_icon={"name": "other"}):
            self.assertIsNone(self.probe())
        with patch.dict(self.view["after"]["slots"], h2=2):
            self.assertIsNone(self.probe())
        self.money.pop()
        self.money.pop()
        self.assertIsNone(self.probe())

    def setup_strip(self, gain=False):
        if gain:
            for f in self.samples["after"]:
                f["units"]["h2"].update(count=1, score=.92)
            for h in self.hits:
                h["name"] = "A"
        self.collect()
        self.samples["pairs"][-1]["units"]["h2"] = [.51, 38.]
        strip = dict(slot="h2", scores=[[[.9, 12] for _ in range(4)] for _ in range(4)])
        for k, start in (("before", 3.6), ("after", 4.22)):
            f = self.samples[k][0]
            strip[k] = [dict(t=round(start+.033*i, 3), shelf=f["shelf"][:], unit=f["units"]["h2"].copy())
                        for i in range(4)]
        return strip

    def test_complete_block_allows_occluded_edges_for_gain_and_rechecks_the_stamps(self):
        strip = self.setup_strip(gain=True)
        self.assertIsNone(self.probe())
        strip["scores"][-1] = [[.5, 30]]*4
        for row in strip["scores"]:
            row[0] = [.5, 30]
        step = self.play(strip)
        self.assertEqual(step["after"]["h2"]["gear"][0]["name"], "A")
        times = step["rack"]["result"]["detail"]["strip"]
        self.assertEqual((len(times["before"]), len(times["after"])), (3, 3))
        strip["before"][1]["t"] = strip["before"][2]["t"]
        with self.assertRaises(ValueError):
            prep_rack.validate(self.q, self.gear, step, 3., 5.)

    def test_rejects_scattered_support_changed_slot_and_nonmatching_bar(self):
        strip = self.setup_strip()
        for side, key, value in (("before", "tier", 3), ("after", "x", 367), ("after", "count", 1)):
            with patch.dict(strip[side][0]["unit"], {key: value}):
                self.assertIsNone(self.probe(strip))
        with patch.dict(strip, slot="h1"):
            self.assertIsNone(self.probe(strip))
        with patch.dict(strip["after"][1], shelf=strip["before"][0]["shelf"]):
            self.assertIsNone(self.probe(strip))
        with patch.dict(strip, after=strip["after"][:-1]):
            self.assertIsNone(self.probe(strip))
        strip["scores"][1][1] = [.79, 1]
        self.assertIsNone(self.probe(strip))
        strip["scores"][1][1] = [.99, 20]
        self.assertIsNone(self.probe(strip))
        strip["scores"][1][1] = [.89, 16]
        self.assertEqual(self.play(strip)["basis"], "consumed")

    def test_existing_title_still_requires_payment_and_a_target(self):
        self.q.update(name="盟约之币", proof=dict(drag_start=3.87, name_frames=2, name_times=[3.90, 3.967]))
        self.view["item_rule"] = [1, 0]
        self.gear["name"] = self.q["name"]
        for times in ([3.9], [3.5, 3.76], [3.93, 3.93], [3.967, 3.90], [3.87, 3.89]):
            with patch.dict(self.q["proof"], name_times=times):
                self.assertIsNone(self.probe())
        with patch.dict(self.view, brief_target=[]):
            self.assertIsNone(self.probe())
        self.assertEqual(self.play()["rack"]["result"]["detail"]["source"], "trace")
