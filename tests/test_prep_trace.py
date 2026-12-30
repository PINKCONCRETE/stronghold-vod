"""Synthetic promotions, causality, and the review-only Gym projection."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

from vodpipe.prep_actions import INTENTS, event
from vodpipe.prep_gym import decision, journal
from vodpipe.prep_promotions import census, counts, promotions
from vodpipe.prep_trace import changes, item_results, summary, trace


def purchase(**kw):
    return event("buy", 4., 4.5, 7., slot=1, name="A", kind_of_card="chess",
                 proof=dict(confirm_frames=2), **kw)


def pick(t=5., kind="chess", name="B"):
    return event("reward", t, t+.3, t+.6, kind_of_card=kind, name=name, slot=1)


def sight(t, slot, name="A"):
    return dict(t=t, slot=slot, name=name)


class Automatic(unittest.TestCase):
    both = [sight(3, "h1"), sight(3, "4,9"), sight(6, "4,9")]

    def test_required_count_and_same_frame_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"catalogue.json"
            data = dict(a=dict(name="A", upgradeChessId="a2", upgradeNum=2),
                        a2=dict(name="A", upgradeChessId=None))
            path.write_text(json.dumps(data), encoding="utf8")
            self.assertEqual(counts(path), {"A": 2})
            data["a3"] = dict(name="A", upgradeChessId="a4", upgradeNum=3)
            path.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaises(ValueError):
                counts(path)
        moved = [sight(2, "h1"), sight(3, "4,9"), sight(6, "4,9")]
        self.assertEqual(census(moved, 0, 4)["A"]["slots"], ["4,9"])
        choices = [pick()]
        self.assertFalse(promotions([purchase()], choices, [], moved, [], {"A": 3}, True)[1])
        self.assertEqual(choices[0]["reason"], "insufficient_copies")
        self.assertEqual(len(promotions([purchase()], [pick()], [], moved, [], {"A": 2}, True)[1]), 1)

    def test_reprise_first_merge_and_bonus_share_one_cause(self):
        buy = purchase(flags=["interrupted_view"])
        choices = [pick(), pick(5.55, name="C")]
        gains, automatic = promotions([buy], choices, [], self.both, [], {"A": 3}, True)
        self.assertFalse(gains)
        self.assertEqual(len(automatic), 1)
        merge = automatic[0]
        self.assertEqual(merge["name"], "A")
        self.assertTrue(merge["automatic"])
        self.assertFalse(merge["flags"])
        self.assertIsNone(merge["intent"])
        self.assertEqual([q["reason"] for q in choices], ["promotion", "reprise_extra"])
        self.assertTrue(all(q["parent"] == merge["id"] for q in choices))
        entries = list(changes([buy]+choices, automatic, []))
        self.assertEqual([(v["name"], v["delta"]) for v in entries], [("B", 1), ("C", 1), ("A", 1), ("A", -2)])
        self.assertFalse(any(v["id"] == buy["id"] for v in changes([buy], automatic, [buy])))
        other = [pick(), pick(5.55)]
        promotions([buy], other, [], self.both, [], {"A": 3}, False)
        self.assertNotEqual(other[-1].get("reason"), "reprise_extra")

    def test_previous_unit_plus_rapid_confirmed_purchase_is_only_support(self):
        first = event("buy", 3., 3.2, 3.5, name="A", slot=0, kind_of_card="chess",
                      proof=dict(confirm_frames=2))
        old = [dict(cell="4,9", name="A")]
        sightings = [sight(3.7, "4,9"), sight(6, "4,9")]
        def infer(extra, seen=sightings):
            return promotions([*extra, purchase()], [pick()], old, seen, [], {"A": 3}, True)[1]
        merge, = infer([first])
        self.assertEqual(merge["proof"]["receipts"][0]["id"], first["id"])
        self.assertIn("copies_from_receipts", merge["flags"])
        self.assertFalse(infer([dict(first, flags=["cost_unverified"])]))
        self.assertFalse(infer([first], sightings[:1]))
        self.assertFalse(infer([first, event("sell", 3.5, 3.6, 3.7, name="A")]))
        self.assertFalse(infer([dict(first, after_s=4.3)]))

    def test_ambiguity_and_missing_copy_must_not_debit_roster(self):
        sale = event("sell", 3.1, 3.2, 3.4, name="A")
        buy = purchase()
        _, rows = promotions([buy, sale], [pick()], [], self.both, [], {"A": 3}, True)
        self.assertIn("possible_sale", rows[0]["flags"])
        self.assertFalse(list(changes([buy], rows, [])))
        self.assertFalse(promotions([buy], [pick(kind="item")], [], self.both, [], {"A": 3}, True)[1])
        self.assertFalse(promotions([], [pick()], [], self.both, [], {"A": 3}, True)[1])
        _, unseen = promotions([buy], [pick()], [], self.both[:2], [], {"A": 3}, False)
        self.assertIn("copy_change_unverified", unseen[0]["flags"])
        self.assertFalse(list(changes([buy], unseen, [])))

    def test_consumable_and_subsequent_grant(self):
        item = event("item_drag", 4.1, 4.3, 4.3, name="寻呼模块",
                     proof=dict(name_frames=2), flags=["item_result_unseen"])
        choices = [pick(name="A"), pick(5.75)]
        _, system = promotions([item], choices, [], self.both, [], {"A": 3}, True)
        self.assertEqual(choices[0]["reason"], "item_offer")
        self.assertEqual(len(system), 1)
        self.assertEqual(system[0]["proof"]["cause"], choices[0]["id"])
        item_results([item], choices, system)
        self.assertEqual(item["intent"], "g.equip")
        self.assertIn("target_unseen", item["flags"])
        self.assertIsNone(item["target_name"])

    def test_copy_item_with_unique_target_stays_review_only(self):
        item = event("item_drag", 4.1, 4.3, 4.3, name="拟态物质",
                     proof=dict(name_frames=2), flags=["item_result_unseen"])
        choices = [pick()]
        _, system = promotions([item], choices, [], self.both, [], {"A": 3}, True)
        item_results([item], choices, system)
        self.assertEqual(item["target_name"], "A")
        self.assertIn("copy_target_inferred", system[0]["flags"])
        self.assertFalse(list(changes([item], system, [])))

    def test_interrupted_shop_requires_sold_slot_same_segment(self):
        def q(t, state, segment=1):
            return dict(t=t, segment=segment, cards=[dict(status=state, name="A", kind="chess")])
        before = [q(4, "offer"), q(4.2, "offer"), q(4.4, "cover"), q(4.6, "cover")]
        after = [q(6, "sold"), q(6.1, "sold")]
        gains, system = promotions([], [pick()], [], self.both, before+after, {"A": 3}, True)
        self.assertEqual(len(gains), 1)
        self.assertIn("reward_bridge", system[0]["flags"])
        self.assertFalse(promotions([], [pick()], [], self.both, before+after[:1], {"A": 3}, True)[1])
        self.assertFalse(promotions([], [pick()], [], self.both, before+[q(6, "sold", 2)]+after[1:],
                                    {"A": 3}, True)[1])


class Review(unittest.TestCase):
    def test_native_intents_are_not_policy_ids(self):
        self.assertEqual(len(set(INTENTS.values())), 15)
        actions = [event(op, 1., 2., 3., ready=False, slot=0) for op in INTENTS]
        rows = [dict(source="x", game=1, round=1, key="y", actions=actions, automatic=[], sightings=[])]
        items = list(journal(rows))
        self.assertEqual(Counter(v["intent"]["t"] for v in items), Counter(INTENTS.values()))
        self.assertTrue(all(not q["reviewed"] for q in items))
        self.assertEqual(summary(rows)["by_intent"]["g.freeze"], 2)
        self.assertIsNone(decision(event("promote", 1, 1, 1, automatic=True)))
        self.assertIsNone(decision(event("drag", 1, 1, 1)))
        self.assertEqual(decision(pick())["intent"], {"t": "g.reward", "idx": 1})
        self.assertIn("uses_extra_shop_choice", decision(event("buy", 1, 1, 1, slot=5))["policy_checks"])
        self.assertIn("cancel_ready", decision(event("ready", 1, 1, 1, ready=False))["policy_checks"])

    def test_no_server_identifiers_or_unverified_coordinate_mapping(self):
        hand = decision(event("move", 1, 2, 3, dest="h0", verb="reorder"))
        self.assertEqual(hand["intent"]["to"], dict(area="hand", idx=0))
        self.assertIn("hand_reorder_or_swap", hand["policy_checks"])
        board = decision(event("move", 1, 2, 3, dest="2,10", name="A"))
        self.assertEqual(set(board["missing"]), {"uid", "to", "dir"})
        self.assertEqual(board["observed"]["dest"], "2,10")
        self.assertEqual(decision(event("sell", 1, 2, 3, name="A"))["missing"], ["uid"])
        equip = decision(event("equip", 1, 2, 3, replacement=True))
        self.assertEqual(set(equip["missing"]), {"itemUid", "targetUid", "replaceUid"})

    def test_trace_binding_and_timestamps(self):
        shot = dict(key="k", game=1, round=1, source="film", t=5., cells=[])
        rows = [dict(t=t, mode=m) for t, m in [(1., "open"), (1.1, "open"), (1.2, "waiting"), (1.3, "waiting")]]
        ev = dict(game=1, round=1, source="film", start=1., board_key="k", shop_key="w",
                  rows=rows, sale_checks=[], levels={}, sightings=[])
        def run(**changes):
            return trace(shot, None, [], [], dict(ev, **changes), {}, {}, True)
        self.assertEqual(run()["actions"][0]["intent"], "g.ready")
        self.assertEqual(run()["key"], run()["key"])
        for bad in [dict(board_key="old"), dict(source="different"), dict(rows=rows+rows),
                    dict(rows=[dict(t=7., mode="open")]), dict(sightings=[sight(float("nan"), "h1")])]:
            with self.assertRaises(ValueError):
                run(**bad)
