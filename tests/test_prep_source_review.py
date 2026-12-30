"""Synthetic video evidence. No local game assets or player annotations are needed."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from vodpipe import prep_source_context as context, prep_source_decision as decision
from vodpipe import prep_source_income as income, prep_source_layers as layers
from vodpipe import prep_source_review as review
from vodpipe.io import field_id
from vodpipe.prep_inventory import Inventory


def event(key="q", a=1., b=1.2, name="Gear"):
    return dict(id=key, action="item_drag", t_s=b, name=name,
                proof=dict(drag_start=a, name_times=[a, b], name_frames=2))


def observation(when, counts, shelf, layout):
    units = {k: dict(tier=4, high=False, count=v) for k, v in counts.items()}
    return dict(t=when, mode="shop", layout=layout, units=units, shelf=shelf[:],
                light=[[0, 0] for _ in shelf])


def samples(left, right, count=1, *, layout=506, end=1.2):
    times = [round(n*.04, 3) for n in range(12, round(end/.04)+12)]
    data = dict(panel=[[t, 1 <= t <= end] for t in times],
                before=[observation(t, dict(h0=0), left, layout) for t in times if .68 <= t <= .88],
                after=[observation(t, dict(h0=count), right, layout) for t in times
                       if .13 < t-end < .40],
                press=[], release=[], pairs=[], prompts=[])
    for t in times:
        arrow = dict(t=t, x=layout+109, y=398, score=.76, margin=.3, gray=.7)
        if 1-.44 <= t <= 1+.045:
            data["press"].append(arrow)
        if end-.25 <= t <= end+.11:
            data["release"].append(dict(arrow, active=[0]*5))
        if max(1., end-.25) <= t <= end:
            data["prompts"].append(dict(t=t, active=[150, 506, .94], full=[0, 0, .15]))
    for k in (0, -1):
        icons = [[[.93, 8] for j in range(5)] for i in range(5)]
        icons[1][1] = [.22, 40]
        data["pairs"].append(dict(before=data["before"][k]["t"], after=data["after"][k]["t"],
                                  icons=icons, shapes=[[.31]*5 for i in range(5)], units={"h0": [.94, 8]}))
    return data


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.q = event()
        self.events = [self.q]
        self.items = {"q": dict(id="q", name="Gear")}
        self.book = Inventory(1, {"A": 4}, {"Gear": 2})
        self.book.slots.update(h0=dict(ref="U1", name="A", tier=4),
                               t1=dict(ref="I5", name="Gear", tier=2, received="buy"))
        self.view = dict(item_rule=[2, -1], before=dict(names={}))
        self.options = dict(name="Gear", pools=[], items=[
            dict(slot="t1", ref="I5", event="buy", t=.4, source="Gear", names=["Gear"])])
        self.left = [4, 2, None, None, None]
        self.right = [4, None, None, None, None]
        self.data = samples(self.left, self.right)
        self.prior = []

    def run_rule(self):
        return decision.decide(dict(game=1, round=4, start=0, t=4, actions=self.events, automatic=[]),
                               self.events, 0, len(self.events)-1, self.items, self.view["item_rule"],
                               self.book.freeze(), self.options, self.data, self.prior, {})

    def test_real_change_requires_target_instance_and_item_source(self):
        hit = self.run_rule()
        self.assertEqual((hit["kind"], hit["origin"], hit["dest"], hit["target_ref"]),
                         ("gain", "t1", "h0", "U1"))
        before = self.book.freeze()
        out = review._apply(self.book, self.q, self.view, hit)
        step = dict(out, before=before, after=self.book.freeze(), item_source=dict(linked="buy"))
        self.assertTrue(review._bound(step, hit))
        self.assertEqual(step["after"]["h0"]["gear"], [{"name": "Gear", "ref": "I5"}])
        step["after"]["h0"]["gear"][-1]["ref"] = "other"
        self.assertFalse(review._bound(step, hit))

    def test_no_support_missing_pointer_or_another_gaining_unit(self):
        for change in ("no_source", "pointer", "gap", "dialog", "other", "premature", "wrong_tier"):
            with self.subTest(change=change):
                self.setUp()
                if change == "no_source":
                    self.options = None
                elif change == "pointer":
                    for v in self.data["press"]:
                        v["margin"] = .02
                elif change == "gap":
                    self.data["panel"].remove([1.08, True])
                elif change == "dialog":
                    self.items["q"]["dialog"] = {"choice": 0}
                elif change == "other":
                    for v in self.data["after"]:
                        v["units"]["h1"] = dict(tier=4, high=False, count=1)
                elif change == "premature":
                    self.options["items"][0]["t"] = 1.1
                elif change == "wrong_tier":
                    self.book.slots["h0"]["tier"] = 3
                self.assertIsNone(self.run_rule())

    def test_different_copy_does_not_use_unique_receipt(self):
        self.book.slots["t2"] = dict(ref="I6", tier=2, name=None)
        self.data = samples([4, 2, 2, None, None], [4, 2, None, None, None])
        for v in self.data["press"]:
            v["x"] += 74
        for p in self.data["pairs"]:
            p["icons"][2][2], p["icons"][1][1] = p["icons"][1][1], p["icons"][2][2]
        hit = self.run_rule()
        self.assertEqual(hit["source"], "other_copy")
        result = review._apply(self.book, self.q, self.view, hit)
        self.assertEqual(result["ref"], "I6")
        self.assertEqual(self.book.slots["t1"]["ref"], "I5")

    def test_steady_observation_has_no_side_effect(self):
        self.data = samples(self.left, self.left, count=0)
        self.items["q"]["hover"] = dict(slot="h0", full=False, pocket=0)
        for p in self.data["pairs"]:
            p["shapes"][1][1] = .92
            p["icons"][1][1] = [.90, 8]
        hit = self.run_rule()
        self.assertEqual(hit["kind"], "steady")
        before = self.book.freeze()
        self.assertFalse(review._apply(self.book, self.q, self.view, hit)["applied"])
        self.assertEqual(self.book.freeze(), before)
        self.data["pairs"][1]["shapes"][1][1] = .3
        self.assertIsNone(self.run_rule())

    def test_pool_is_a_gate_and_cannot_assign_a_random_reward(self):
        self.options.update(items=[], pools=[dict(source="B", t=.33, crossed=[50],
                                                  assumed=True, names=["Gear", "Another"])])
        self.assertEqual(self.run_rule()["source"], "pool")
        self.q["proof"].update(name_times=[1.2], name_frames=1)
        self.assertIsNone(self.run_rule())

    def test_reuse_only_one_held_drag_with_unchanged_identity(self):
        self.data = samples(self.left, [4, None, None, 2, None], count=0, end=1.8)
        self.events.append(event("r", a=1.6, b=1.8))
        self.prior = [dict(id="q", basis="unverified_item", applied=False, before=self.book.freeze(),
                           after=self.book.freeze(), item_source=self.options)]
        self.items["r"] = dict(id="r", name="Gear")
        for f in self.data["release"]:
            f.update(active=[50]*5 if f["t"] < 1.8 else [0]*5, x=813, y=510)
        for f in self.data["prompts"]:
            f["active"][2] = .3
        for p in self.data["pairs"]:
            p["shapes"][1][3] = .88
        hit = self.run_rule()
        self.assertEqual((hit["kind"], hit["dest"], hit["parts"]), ("order", "t3", ["q"]))
        self.prior[0]["after"]["t1"]["ref"] = "replacement"
        self.assertIsNone(self.run_rule())
        self.prior[0]["after"]["t1"]["ref"] = "I5"
        self.data["panel"][self.data["panel"].index([1.4, True])][1] = False
        self.assertIsNone(self.run_rule())

    def test_swap_needs_both_icons_and_repeated_masked_grade(self):
        self.data = samples([None, 2, 3, None, None], [2, 1, 3, None, None], count=0, layout=292)
        for f in self.data["release"]:
            f.update(active=[60]*5 if f["t"] < 1.2 else [0]*5, x=282, y=518)
        for v in self.data["before"]:
            v["covered"] = [1, .74, .31]
        for p in self.data["pairs"]:
            p["shapes"][1][0] = p["shapes"][0][1] = .85
        hit = self.run_rule()
        self.assertTrue(hit["masked"])
        self.assertEqual(hit["left"][0], 1)
        self.data["before"][1]["covered"] = [2, .74, .31]
        self.assertIsNone(self.run_rule())
        self.data["before"][1]["covered"] = [1, .74, .31]
        self.data["pairs"][0]["shapes"][0][1] = .3
        self.assertIsNone(self.run_rule())

    def test_integrity_recomputes_receipt_and_effect_from_ledger(self):
        tables = dict(gains={}, layers={})
        data = dict(profile=field_id(tables), tables=tables, intervals={}, observations=[])
        q = self.q
        row = dict(game=1, round=4, start=0, t=4, actions=[q], automatic=[])
        buy = dict(action="buy", id="buy", t_s=.4)
        before = self.book.freeze()
        bought = dict(buy, before=dict(h0=before["h0"]), after=before,
                      name="Gear", dest="t1", applied=True, basis="shelf_gain", ref="I5", flags=[])
        history = context.History(data)
        bought["item_source"] = history.record(buy, bought)
        hit = self.run_rule()
        out = review._apply(self.book, self.q, self.view, hit)
        step = dict(out, before=before, after=self.book.freeze(), id="q", action="item_drag",
                    evidence=self.view, t_s=q["t_s"], source_review=dict(result=hit, samples=self.data))
        step["item_source"] = history.record(q, step)
        ledger = dict(steps=[bought, step], item_sources=data)
        self.assertEqual(step["item_source"]["linked"], "buy")
        context.validate(row, ledger, None, None, [buy, q], self.items)
        for part in ("linked", "source", "samples", "result", "stamp", "flags", "id"):
            with self.subTest(part=part):
                record = deepcopy(ledger)
                x = record["steps"][1]
                if part == "linked":
                    x["item_source"]["linked"] = "unknown"
                elif part == "source":
                    x["item_source"]["items"][0]["ref"] = "unknown"
                elif part == "samples":
                    for frame in x["source_review"]["samples"]["after"]:
                        frame["units"]["h0"]["count"] = 0
                elif part == "result":
                    x["source_review"]["result"]["target"] = "B"
                elif part == "stamp":
                    x["source_review"]["samples"]["panel"][0][0] = -.3
                elif part == "flags":
                    x["flags"] = []
                else:
                    x["id"] = "different"
                with self.assertRaises(ValueError):
                    context.validate(row, record, None, None, [buy, q], self.items)

    def test_refilled_slot_requires_a_gain_even_under_obstruction(self):
        self.options.update(items=[], pools=[dict(source="B", t=.33, crossed=[50],
                                                  assumed=True, names=["Gear"])])
        self.data = samples(self.left, self.left)
        for f in self.data["before"]:
            f["units"].clear()
            f["light"][1] = [0, .4]
        for f in self.data["after"]:
            f["light"][1] = [.55, 0]
        proof = dict(plan=dict(item="q"), pockets=[[0]*3 for _ in range(3)]+[[1]*3 for _ in range(2)])
        prev = dict(item_landing=proof, id="p", dest="h0", ref="U1", applied=True)
        move = dict(action="drag", id="p", t_s=.25)
        events = [move, self.q]
        row = dict(game=1, round=4, start=0, t=4, actions=events, automatic=[])
        def choose():
            return decision.decide(row, events, 1, 1, self.items, self.view["item_rule"],
                                   self.book.freeze(), self.options, self.data, [prev], {})
        self.assertTrue(choose()["refill"])
        proof["pockets"][2][0] = 1
        self.assertIsNone(choose())
        proof["pockets"][2][0] = 0
        for f in self.data["after"]:
            f["light"][1] = [0, .4]
        self.assertIsNone(choose())

    def test_interrupted_shop_window_is_not_a_single_drag(self):
        other = dict(id="other", action="refresh", t_s=1.1)
        row = dict(game=1, round=4, start=0, t=4, actions=[self.q, other], automatic=[])
        self.assertIsNone(decision.decide(row, self.events, 0, 0, self.items, self.view["item_rule"],
                                          self.book.freeze(), self.options, self.data, [], {}))


class IncomeTests(unittest.TestCase):
    def setUp(self):
        self.q = event(name="盟约之币")
        self.next = dict(id="r", action="refresh", t_s=1.86, before_s=1.3)
        self.row = dict(start=0, t=5, actions=[self.q, self.next], automatic=[])
        self.roll = {"r": dict(status="active", payment="paid",
                               debit=dict(before=7, after=6, times=[1.60, 1.64, 1.68, 1.72]))}
        self.readings = [[.8, 5], [.84, 5], [.88, 5], [1.52, 7], [1.56, 7], [1.6, 7], [1.64, 7],
                         [1.68, 6], [1.72, 6], [1.76, 6]]
        self.samples = dict(games=[2, 4], hits=[dict(t=t, icon=[2, .86, .50], digit=[2, .95, .12])
                                              for t in (1.12, 1.16, 1.2)])

    def test_wallet_must_show_both_credit_and_separate_debit(self):
        proof = income.income(self.row, self.q, self.readings, dict(value=2), self.roll)
        self.assertEqual((proof["before"], proof["after"], proof["refresh"]["after"]), (5, 7, 6))
        self.assertIsNone(income.income(self.row, self.q, self.readings, dict(value=1), self.roll))
        self.assertIsNone(income.income(self.row, self.q, self.readings, dict(value=2), {}))
        self.assertIsNone(income.income(self.row, self.q, self.readings[:-2], dict(value=2), self.roll))
        self.next.update(action="buy")
        self.assertIsNone(income.income(self.row, self.q, self.readings, dict(value=2), self.roll))

    def test_money_unchanged_or_later_income_is_not_a_use(self):
        self.row["actions"].pop()
        readings = [[t, 0] for t, _ in self.readings]
        self.assertIsNotNone(income.income(self.row, self.q, readings, None, {}))
        self.assertIsNone(income.income(self.row, self.q, readings, dict(value=2), {}))
        readings[-1][1] = 2
        self.assertIsNone(income.income(self.row, self.q, readings, None, {}))

    def test_two_readings_from_other_games_must_agree(self):
        proof = income.denomination(1, self.q, self.samples)
        self.assertEqual(proof["value"], 2)
        self.assertIsNone(income.denomination(2, self.q, self.samples))
        self.samples["hits"][-1]["digit"][0] = 1
        self.assertIsNone(income.denomination(1, self.q, self.samples))
        for hit in self.samples["hits"]:
            hit["digit"] = [2, .5, .12]
        self.assertIsNone(income.denomination(1, self.q, self.samples))

    def test_missing_template_class_after_excluding_current_game(self):
        with TemporaryDirectory() as root:
            f = Path(root)/"panels.npz"
            images = np.random.default_rng(44).integers(0, 256, (2, 78, 305, 3), dtype=np.uint8)
            np.savez(f, games=[1, 2], amounts=[1, 2], panels=images)
            self.assertIsNone(income.read(2, income.templates(f), [], self.q))
            np.savez(f, games=[1, 2], amounts=[1, 2], panels=images[:, 1:])
            with self.assertRaises(ValueError):
                income.templates(f)


class SourceIntegrityTests(unittest.TestCase):
    def setUp(self):
        rules = {"B": dict(tiers={"2": ["Gear"]}, assumed=True, interval=25)}
        tables = dict(gains={}, layers=rules)
        self.data = dict(profile=field_id(tables), tables=tables, observations=[])
        self.previous = dict(game=1, source="a", start=1., t=10., round=1)
        self.row = dict(game=1, source="a", start=20., t=40., round=2)

    @staticmethod
    def badges(t, value):
        return [[v, {"B": [570, 70, .9, .81, .31, "I", [value]*3]}] for v in (t, t+.1)]

    def test_layers_require_neighbor_and_cannot_cross_recordings(self):
        before = dict(self.data, observations=self.badges(9, 24))
        after = dict(self.data, observations=self.badges(20.2, 51))
        for prev in [dict(self.previous, game=2), dict(self.previous, source="b"), dict(self.previous, round=0)]:
            self.assertFalse(context.contextualize(after, self.row, prev, dict(item_sources=before))["intervals"])
        ctx = context.contextualize(after, self.row, self.previous, dict(item_sources=before))
        h = context.History(ctx)
        self.assertIsNone(h.options(event(a=20.15, b=20.35), "Gear", {}, [2, -1]))
        proof = h.options(event(a=21, b=22), "Gear", {}, [2, -1])
        self.assertEqual(proof["pools"][0]["crossed"], [25, 50])
        self.assertIsNone(h.options(event(a=21, b=22), "Other", {}, [2, -1]))
        after["observations"] = self.badges(41, 100)
        with self.assertRaises(ValueError):
            context.contextualize(after, self.row, self.previous, dict(item_sources=before))

    def test_unbound_source_marks_are_rejected(self):
        for extra in (dict(source_part="other"), dict(item_source={}), dict(flags=["source_recheck"]),
                      dict(basis="bench_before_item")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                context.validate(self.row, dict(steps=[extra]), None, None, [])
        with self.assertRaises(ValueError):
            context.contextualize(dict(self.data, profile="other"), self.row, None, None)
        with self.assertRaises(ValueError):
            review.validate(self.row, [event()], dict(steps=[dict(id="q", basis="item_continuation",
                                                                 source_part="x", applied=False)]), {})

    def test_cache_checks_row_and_content(self):
        with TemporaryDirectory() as root:
            from unittest.mock import patch
            row = dict(self.row, key="r")
            args = (Path(root), "p", row, None, None, {"B": None})
            with patch.object(layers, "edge_frames", return_value=self.badges(20.3, 5)) as read:
                self.assertEqual(layers.cached(*args), layers.cached(*args))
                self.assertEqual(read.call_count, 1)
                layers.cached(Path(root), "p", dict(row, key="r2"), None, None, {"B": None})
                self.assertEqual(read.call_count, 2)
                for file in Path(root).glob("*.json"):
                    file.write_text('{"key": "invalid"}', encoding="utf8")
                with self.assertRaises(ValueError):
                    layers.cached(*args)
