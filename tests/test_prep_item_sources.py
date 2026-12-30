"""Equipment provenance is advisory and never alters a ledger."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import numpy as np

from vodpipe import prep_item_sources as sources, prep_source_layers as layers


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.items = {"u": dict(name="First", tier=2), "v": dict(name="Second", tier=2),
                      "w": dict(name="Third", tier=1)}
        self.chess = {"c": dict(name="A", garrisonIds=["k"])}
        self.passives = {"k": dict(eventType="SERVER_GAIN", effectKey="SERVER_POOL_EQUIP",
                                   bb=dict(count=1), bbStr=dict(pool="p"))}
        self.choices = dict(pools=dict(p=dict(kind="equip", weighted=[["u", 5], ["v", 2], ["w", 1]],
                                              assumed=True)))
        self.bonds = {"b": dict(name="B", buffs=[dict(key="bond_layer_added_reward_equip",
                                                       bb=dict(layer=10, count=1), bbStr=dict(pool="p"))])}
        before = dict(layout=506, times=[1., 1.1], shelf=[None, None, 4, None, None])
        after = dict(layout=506, times=[1.5, 1.6], shelf=[None, 2, 4, None, None])
        old = dict(ref="I0", name=None, tier=4)
        self.item = dict(ref="I1", name=None, tier=2)
        self.step = dict(id="a", t_s=1.3, action="buy", basis="hand_gain", applied=True, name="A",
                         dest="h1", ref="C", before=dict(t2=old), evidence=dict(before=before, after=after),
                         after=dict(h1=dict(name="A", ref="C", received="a"), t1=self.item, t2=old))
        self.use = dict(id="b", t_s=2., action="equip", applied=True, ref="I1", basis="equipped",
                        origin="t1", before=deepcopy(self.step["after"]), after={}, name="Second")

    def rules(self):
        return sources.catalogue(self.chess, self.passives, self.items, self.choices, self.bonds)

    def test_named_pool_retains_all_options_and_flags_assumptions(self):
        gains, bonds = self.rules()
        source = sources.receipt(self.step, gains)
        self.assertEqual(source["names"], ["First", "Second"])
        self.assertTrue(source["assumed"])
        self.assertEqual(bonds["B"]["interval"], 10)
        self.assertEqual(bonds["B"]["tiers"][1], ["Third"])
        self.items.pop("u")
        self.assertEqual(self.rules(), ({}, {}))

    def test_exclude_non_gain_triggers_and_incomplete_landings(self):
        self.passives["k"].update(eventType="SERVER_PREP_START")
        self.assertFalse(self.rules()[0])
        self.passives["k"].update(eventType="SERVER_GAIN", effectKey="SERVER_GAIN_EQUIP",
                                  bbStr=dict(chess="u"))
        gains, _ = self.rules()
        self.assertEqual(sources.receipt(self.step, gains)["names"], ["First"])
        for attr in (dict(applied=False), dict(ref="other"), dict(action="promote"), dict(name="Z")):
            self.assertIsNone(sources.receipt(dict(self.step, **attr), gains))
        for change in (dict(layout=292), dict(times=[1.55]), dict(shelf=None),
                       dict(shelf=[2, 2, 4, None, None]), dict(shelf=[None, 2, 3, None, None])):
            step = deepcopy(self.step)
            step["evidence"]["after"].update(change)
            self.assertIsNone(sources.receipt(step, gains))

    def test_track_until_use_and_report_conflicts_without_rewriting_names(self):
        steps = [self.step, self.use]
        saved = deepcopy(steps)
        self.assertTrue(sources.audit(steps, self.rules()[0])[0]["use"]["matches"])
        self.assertEqual(steps, saved)
        self.use["name"] = "Different"
        self.assertFalse(sources.audit(steps, self.rules()[0])[0]["use"]["matches"])
        self.use["ref"] = "fresh"
        self.assertNotIn("use", sources.audit(steps, self.rules()[0])[0])

    def test_direct_receipt_follows_move_and_stops_at_a_gap(self):
        self.item.update(name="Second", received="a")
        self.step.update(basis="shelf_gain", dest="t1", ref="I1", name="Second")
        move = dict(action="move", basis="shelf_move", applied=True, before=self.step["after"],
                    ref="I1", origin="t1", dest="t3", after=dict(t3=self.item))
        self.use.update(origin="t3", before=move["after"])
        steps = [self.step, move, self.use]
        event, = sources.audit(steps, {})
        self.assertEqual((event["kind"], event["use"]["slot"]), ("buy", "t3"))
        move["before"] = {}
        self.assertNotIn("use", sources.audit(steps, {})[0])

    def test_repeated_unknown_gestures_do_not_spend_or_reserve_an_item(self):
        pending = dict(self.use, id="c", basis="unverified_item", applied=False, origin=None,
                       after=deepcopy(self.step["after"]), t_s=1.5)
        steps = [self.step, pending, dict(pending, id="d", t_s=1.6),
                 dict(pending, id="e", t_s=1.7, name=None),
                 dict(pending, id="f", t_s=1.8, origin="t3"), self.use]
        record, = sources.audit(steps, self.rules()[0])
        self.assertEqual(record["visible_at"], [dict(id="c", slot="t1"), dict(id="d", slot="t1")])
        self.assertEqual(record["use"]["id"], "b")

    def test_gold_conversion_is_a_distinct_receipt(self):
        self.item.update(name="Second", received="a")
        self.step.update(action="reward", basis="gear_merge", dest="t1", ref="I1", name="Second")
        self.assertIsNone(sources.receipt(self.step, {}))
        self.item.update(golden=True, merged_from="I0")
        self.assertEqual(sources.receipt(self.step, {})["kind"], "merge")


class LayerTests(unittest.TestCase):
    @staticmethod
    def pair(value, t, x=500, grade="I"):
        hit = [x, 69, .95, .88, .5, grade, [value, None, value]]
        return [(t, {"A": hit}), (t+.1, {"A": list(hit)})]

    def test_span_by_name_despite_reordered_badges(self):
        left = layers.pairs(self.pair(20, 1.), "A")
        right = layers.pairs(self.pair(60, 2., x=435), "A")
        self.assertEqual(layers.span(left, right, 15)["crossed"], [30, 45, 60])
        self.assertIsNone(layers.span(right, left, 15))
        self.assertIsNone(layers.span(left, layers.pairs(self.pair(18, 3.), "A"), 15))
        self.assertIsNone(layers.span(left, layers.pairs(self.pair(60, 3., grade="II"), "A"), 15))
        self.assertIsNone(layers.span(left+right, layers.pairs(self.pair(65, 4.), "A"), 15))
        self.assertEqual(layers.span(left, layers.pairs(self.pair(20, 3.), "A"), 15)["crossed"], [])

    def test_weak_or_contradictory_reads_abstain_instead_of_counting_zero(self):
        self.assertEqual(layers.pairs(self.pair(0, 1.), "A")[0]["value"], 0)
        for k, value in enumerate((577, 73, .7, .4, .94, "unknown", [10, 11, 10])):
            frames = self.pair(10, 1.)
            frames[1][1]["A"][k] = value
            self.assertEqual(layers.pairs(frames, "A"), [])
        self.assertEqual(layers.pairs(self.pair(10, 1.), "B"), [])
        with self.assertRaises(ValueError):
            layers.pairs(self.pair(10, 1.)*2, "A")

    def test_logo_and_corresponding_caption_are_both_required(self):
        rng = np.random.default_rng(222)
        image = rng.integers(0, 256, (120, 920, 3), np.uint8)
        logo = image[60:79, 487:513]
        label = image[94:108, 471:529]
        with patch.object(layers, "badge_grade", return_value="I"), patch.object(layers, "counter", return_value=12):
            hit = layers.probe(image, {"A": (logo, label), "B": (logo, image[94:108, 600:658])})
        self.assertEqual(set(hit), {"A"})
        self.assertEqual(hit["A"][:2], [500, 69])
        self.assertEqual(hit["A"][-1], [12, 12, 12])
