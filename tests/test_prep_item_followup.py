"""Synthetic pointer, rack, balance and dialog sequences. No video or private labels."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vodpipe import prep_item_dialog as dialogs
from vodpipe import prep_item_followup as follow
from vodpipe import prep_item_outcome as outcome
from vodpipe import prep_item_probe as probe
from vodpipe import prep_source_context, prep_source_income
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_timeline import proposal


class ItemFollowupTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="item_drag", id="drag", t_s=1.2, name="Item", flags=[],
                      proof=dict(drag_start=1., name_times=[1., 1.12], name_frames=2))
        self.row = dict(game=3, round=5, start=0, t=4, actions=[self.q], automatic=[])
        self.gear = dict(id="drag", name="Item", hover=dict(slot="h0", full=False, pocket=0))
        self.book = Inventory(1, {"A": 4}, {"Item": 2, outcome.COIN: 1, "B": 4})
        self.book.slots.update(h0=dict(name="A", tier=4, ref="A1"), t1=dict(name=None, tier=2, ref="I1"))
        self.rule = [2, -1]
        self.header = self.prior = None
        self.view = dict(item_rule=self.rule, before=dict(names={}),
                         after=dict(names={}, times=[], shelf=None))
        self.make()

    def make(self, *, before=0, after=1, close=1.2, refill=None, layout=506):
        times = [round(n*.04, 3) for n in range(10, 62)]
        left, right = [3, self.rule[0], None, None, 4], [3, refill, None, None, 4]
        def scene(t, count, shelf):
            unit = dict(tier=4, high=False, count=count)
            return dict(t=t, mode="shop", layout=layout, shelf=shelf[:], units={"h0": unit},
                        camera="folded" if layout == 527 else "open")
        d = dict(panel=[[t, 1. <= t <= close] for t in times],
                 before=[scene(t, before, left) for t in times if .60 <= t <= .88],
                 after=[scene(t, after, right) for t in times if .14 < t-close < .63],
                 press=[], release=[], prompts=[], pairs=[])
        for t in times:
            p = dict(t=t, x=layout+109, y=490 if layout == 527 else 396, score=.78, margin=.31, gray=.7)
            if 1-.44 <= t <= 1+.045:
                d["press"].append(p)
            if 1.2-.25 <= t <= 1.2+.11:
                d["release"].append(dict(p, active=[0]*5))
            if 1 <= t <= 1.2:
                d["prompts"].append(dict(t=t, active=[150, 506, .94], full=[0, 0, .1]))
        for i in (0, -1):
            icons = [[[.93, 7] for _ in left] for _ in left]
            if left != right:
                icons[1][1] = [.23, 39]
            d["pairs"].append(dict(before=d["before"][i]["t"], after=d["after"][i]["t"], icons=icons,
                                   shapes=[[.95]*5 for _ in left], units={"h0": [.93, 5]}))
        self.data = d

    def decide(self):
        return outcome.decide(self.row, [self.q], 0, self.gear, self.view, self.book.freeze(),
                              self.data, self.rule, self.header, {}, self.prior)

    def integrate(self, options=None):
        reader = SimpleNamespace(item_rules={"Item": [2, -1], outcome.COIN: [1, 0]},
                                 sources=SimpleNamespace(coins=True))
        before = self.book.freeze()
        history = SimpleNamespace(steps=[], options=lambda *args: options)
        with patch.object(probe, "capture", return_value=self.data):
            result = follow.recover(reader, history, self.book, self.row, [self.q], 0, {"drag": self.gear},
                                    self.view, before, {})
        self.assertIsNotNone(result)
        follow.settle(self.book, self.view, result["item_followup"]["result"])
        step = dict(result, before=before, after=self.book.freeze(), action="item_drag",
                    id="drag", t_s=1.2, evidence=self.view)
        self.verify(step)
        return step

    def verify(self, step):
        follow.validate(self.row, [self.q], 0, dict(steps=[step]), {"drag": self.gear})

    def test_late_neighbour_retains_its_instance_and_refill_gets_a_new_one(self):
        self.make(refill=3)
        self.book.slots["t4"] = dict(ref="peer", name="B", tier=4)
        for v in self.data["after"][:6]:
            v["shelf"][4] = None
        self.data["pairs"][0]["after"] = self.data["after"][6]["t"]
        self.view["after"].update(times=[1.36, 1.44, 1.52], slots={}, shelf=[3, 3, None, None, None])
        step = self.integrate()
        self.assertEqual(step["after"]["t4"]["ref"], "peer")
        self.assertEqual(step["after"]["h0"]["gear"], [dict(name="Item", ref="I1")])
        self.assertNotEqual(step["after"]["t1"]["ref"], "I1")
        self.assertEqual(step["after"]["t1"]["tier"], 3)
        self.assertIsNone(self.view["after"]["shelf"][4])
        step["after"]["t1"]["ref"] = "I1"
        with self.assertRaises(ValueError):
            self.verify(step)

    def test_reject_conflicting_observations_and_intervening_actions(self):
        for reason in ("name", "tier", "gap", "occluded", "wrong_hover", "second_gain", "neighbour",
                       "action", "early_buy", "candidate", "late_pair", "low_pointer", "issue"):
            with self.subTest(reason=reason):
                self.setUp()
                d = self.data
                if reason == "name":
                    self.book.slots["t1"]["name"] = "Other"
                elif reason == "tier":
                    d["after"][4]["shelf"][4] = 6
                elif reason == "gap":
                    d["panel"].remove([1.08, True])
                elif reason == "occluded":
                    d["before"] = d["before"][-2:]
                elif reason == "wrong_hover":
                    self.gear["hover"]["slot"] = "h1"
                elif reason == "second_gain":
                    for v in d["after"]:
                        v["units"]["h1"] = dict(tier=4, count=1, high=False)
                elif reason == "neighbour":
                    for v in d["after"]:
                        v["shelf"][4] = None
                elif reason == "action":
                    self.row["automatic"].append(dict(id="a", action="promote", t_s=1.55))
                elif reason == "early_buy":
                    self.row["actions"].append(dict(id="b", action="buy", t_s=2.1, before_s=1.45))
                elif reason == "candidate":
                    self.gear["loadout"] = dict(supported=True)
                elif reason == "late_pair":
                    d["pairs"][1]["after"] += .5
                elif reason == "low_pointer":
                    for v in d["press"]:
                        v["margin"] = .01
                else:
                    self.q["flags"] = ["conflicting_name"]
                self.assertIsNone(self.decide())

    def test_late_ocr_cannot_replace_an_observed_positive_tier(self):
        self.view["after"]["shelf"] = [3, 2, None, None, 4]
        self.assertIsNone(self.decide())
        self.view["after"]["shelf"] = None
        self.view["after"]["slots"] = {"h0": 5}
        self.assertIsNone(self.decide())

    def test_same_tier_refill_needs_a_unique_source_and_a_real_gain(self):
        self.make(refill=2)
        self.assertTrue(self.decide()["refill"])
        for s in self.data["before"]+self.data["after"]:
            s["shelf"][4] = 2
        self.assertIsNone(self.decide())
        self.make(refill=2, after=0)
        step = self.integrate()
        self.assertFalse(step["applied"])
        self.assertEqual(step["basis"], "rack_steady")
        self.assertIsNone(proposal(self.q, step))
        self.assertEqual(step["before"], step["after"])

    def test_unlabelled_frame_then_header_and_exact_source(self):
        self.q.update(name=None, proof=dict(drag_start=1., name_times=[], name_frames=0))
        self.gear["name"] = None
        self.view.pop("item_rule")
        self.assertIsNone(self.decide())
        self.header = [dict(t=t, name="Item", other="B", score=.88, margin=.2) for t in (1., 1.08, 1.16)]
        self.view["item_header"] = dict(samples=self.header)
        self.assertEqual(self.decide()["title"], "header")
        step = self.integrate(dict(items=[dict(slot="t1", ref="I1")]))
        self.assertEqual(step["ref"], "I1")
        self.assertIsNone(self.q["name"])
        bad = deepcopy(step)
        bad["item_followup"]["header"][0]["name"] = "B"
        with self.assertRaises(ValueError):
            self.verify(bad)
        with self.assertRaises(ValueError):
            prep_source_context.validate(self.row, {"steps": [step]}, None, None, [self.q])

    def test_verified_count_can_expose_a_gap_without_reusing_old_gear(self):
        self.book.slots["h0"]["gear"] = [dict(name="B", ref="stale")]
        self.assertTrue(self.decide()["history_gap"])
        step = self.integrate()
        self.assertIn("gear_history_gap", step["flags"])
        self.assertEqual(step["after"]["h0"]["gear"], [dict(ref="I1", name="Item")])

    def test_move_to_empty_requires_fade_at_the_actual_destination(self):
        for f in self.data["after"]:
            f["shelf"][2] = 2
        for p in self.data["pairs"]:
            p["icons"][2][2] = [.20, 41]
        for f in self.data["after"]+self.data["before"]:
            f["units"]["h0"]["count"] = 0
        self.gear.pop("hover")
        for f in self.data["prompts"]:
            f["active"] = [0, 0, .2]
        for f in self.data["release"]:
            f.update(x=724, y=485, active=[50]*5 if f["t"] < 1.2 else [0]*5)
        self.assertEqual(self.decide()["dest"], "t2")
        for f in self.data["release"]:
            f["x"] = 635
        self.assertIsNone(self.decide())

    def test_folded_tray_and_suppressed_stale_proof(self):
        self.make(layout=527, after=0, refill=2)
        self.assertEqual(self.decide()["origin"], "t1")
        step = self.integrate()
        for field in ("item_followup", "flags"):
            bad = dict(step, **{field: []})
            with self.assertRaises(ValueError):
                self.verify(bad)
        self.data["after"][2]["camera"] = "open"
        self.assertIsNone(self.decide())

    def coin(self):
        self.q["name"] = self.gear["name"] = outcome.COIN
        self.rule[:] = [1, 0]
        self.book.slots["t1"]["tier"] = 1
        self.make(after=0, refill=1)
        d = self.data
        for p in d["prompts"]:
            p["bench"] = [150, 506, .91, 41]
        d["wallet"] = [[t, 8 if t < 1 else 10] for t, active in d["panel"]
                       if 1-.48 <= t < 1-.04 or 1.2+.285 <= t <= 1.2+.8]
        d["denomination"] = dict(games=[1, 2], hits=[
            dict(t=t, icon=[2, .93, .44], digit=[2, .96, .17])
            for t, active in d["panel"] if 1.2-.17 <= t <= 1.21])

    def test_custom_target_coin_and_same_tier_refill(self):
        self.coin()
        self.book.tiers.clear()
        self.book.custom = {"A": {4, 6}}
        step = self.integrate()
        self.assertEqual(step["basis"], "consumed")
        self.assertIn("custom_tier", step["flags"])
        self.assertEqual(step["after"]["h0"], step["before"]["h0"])
        self.assertNotEqual(step["after"]["t1"]["ref"], step["ref"])
        self.assertEqual(step["item_followup"]["result"]["amount"]["value"], 2)
        step["item_followup"]["samples"]["wallet"][-1][1] = 9
        with self.assertRaises(ValueError):
            self.verify(step)

    def test_coin_blocks_own_game_wrong_delta_conflict_and_wrong_target(self):
        for reason in ("own", "debit", "opposite", "hover", "few", "wallet"):
            with self.subTest(reason=reason):
                self.setUp()
                self.coin()
                d = self.data
                if reason == "own":
                    d["denomination"]["games"].append(3)
                elif reason == "debit":
                    for p in d["wallet"]:
                        if p[0] > 1.2:
                            p[1] = 9
                elif reason == "opposite":
                    d["denomination"]["hits"][-1]["digit"] = [1, .93, .22]
                elif reason == "hover":
                    d["prompts"][-1]["bench"][0] = 244
                elif reason == "few":
                    d["denomination"]["hits"].pop()
                else:
                    d["wallet"].pop(0)
                self.assertIsNone(self.decide())

    def test_one_weak_channel_needs_multiple_votes_and_exact_money(self):
        self.coin()
        r = self.data["denomination"]
        for p in r["hits"]:
            p["digit"] = [1, .83, .04]
        self.assertIsNone(prep_source_income.denomination(3, self.q, r))
        self.assertEqual(self.decide()["amount"]["cue"], "repeated_icon")
        for p in r["hits"]:
            p["digit"] = [2, .94, .16]
            p["icon"] = [2, .52, .11]
        self.assertIsNone(self.decide())
        r["hits"][-1]["icon"] = [2, .82, .36]
        self.assertEqual(self.decide()["amount"]["cue"], "repeated_digit")

    def dialog(self, *, cancel=False):
        self.make(before=2, after=2, close=1.76, refill=2 if cancel else 3)
        self.gear["hover"].update(full=True, pocket=None)
        self.book.slots["h0"]["gear"] = [dict(ref="lost", name="X"), dict(ref="kept", name="B")]
        for v in self.data["prompts"]:
            v["full"] = [174, 506, .93]
        plain = dict(normal=.94, left=0., right=0., red=.7)
        selected = dict(normal=.4, left=.18, right=.16, red=.73)
        def label(name):
            return dict(name=name, score=.88, margin=.22)
        self.data["dialog"] = [
            dict(t=t, x=600 if cancel and t>1.58 else 875, y=550, score=.75, margin=.22,
                 target=label("A"), options=[label("X"), label("B")],
                 buttons=[plain if t<1.52 else selected, plain])
            for t, _ in self.data["panel"] if 1.2+.1 <= t <= 1.76]

    def test_selected_then_cancelled_is_not_a_replacement(self):
        self.dialog(cancel=True)
        self.assertTrue(self.decide()["dialog"]["mark"])
        result = self.integrate()
        self.assertFalse(result["applied"])
        self.assertEqual(result["before"], result["after"])
        self.assertNotIn("replacement", result)

    def test_full_replacement_must_match_label_click_and_result(self):
        self.dialog()
        decision = self.decide()
        self.assertEqual(dialogs.replacement(decision, self.book.freeze())["lost"], "X")
        result = self.integrate()
        self.assertEqual(result["replaced_ref"], "lost")
        self.assertEqual([v["ref"] for v in result["after"]["h0"]["gear"]], ["kept", "I1"])
        result["replacement"]["chosen"] = 1
        with self.assertRaises(ValueError):
            self.verify(result)

    def test_replacement_rejects_wrong_owner_and_ambiguous_choices(self):
        for reason in ("owner", "side", "title", "tray", "conflict", "unchanged"):
            with self.subTest(reason=reason):
                self.setUp()
                self.dialog()
                if reason == "owner":
                    self.data["dialog"][-1]["target"]["name"] = "Other"
                elif reason == "side":
                    self.gear["dialog"] = dict(pointer=1)
                elif reason == "title":
                    self.data["dialog"][-1]["options"][0]["name"] = "B"
                elif reason == "tray":
                    for v in self.data["after"]:
                        v["shelf"][1] = 2
                elif reason == "conflict":
                    self.book.slots["h0"]["gear"][0]["name"] = "Other"
                else:
                    for v in self.data["dialog"]:
                        v["buttons"][0] = v["buttons"][1]
                self.assertIsNone(self.decide())
