"""Synthetic video-time observations. No external models or recordings required."""
from pathlib import Path
import tempfile
import unittest

import numpy as np

from vodpipe.prep_actions import (direction_cell, event, moves, pager_picks, ready_changes, rewards,
                                  sales, shop_decisions)
from vodpipe.prep_levels import WIDTH, resolve
from vodpipe.prep_read import mode_of, positions as plaque_positions, read_cues
from vodpipe.prep_roster import _centers, _votes, last_hand


def level(t, num, gold, button=True):
    return dict(t=t, level=num, gold=gold, width=WIDTH[num-1], button=button)


def row(t, mode="open", **extra):
    return dict(t=t, mode=mode, **extra)


def positions(t, *slots, **extra):
    return row(t, slots={k: [tier, 100, .85] for k, tier in slots}, **extra)


def aiming(t, name="A", **extra):
    return row(t, name=name, drag="chess", direction=[653, 167], **extra)


class Levels(unittest.TestCase):
    jump = dict(id="u", from_level=1, to_level=3, action="upgrade", flags=["missed_level"],
                before_s=1., t_s=1.5, after_s=2.)
    checks = [level(.9, 1, 10), level(1., 1, 10), level(1.1, 2, 9), level(1.2, 2, 9),
              level(1.4, 3, 1), level(1.5, 3, 1)]

    def test_double_upgrade_needs_the_middle_observation_even_if_width_is_unchanged(self):
        events = list(shop_decisions([self.jump], {"u": self.checks}))
        self.assertEqual([(e["from_level"], e["to_level"], e["proof"]["gold"]) for e in events],
                         [(1, 2, 9), (2, 3, 1)])
        self.assertTrue(all(e["intent"] == "g.levelUp" and not e["flags"] for e in events))
        self.assertEqual(len(set(e["id"] for e in events)), 2)
        missing = self.checks[:2]+self.checks[4:]
        self.assertEqual(resolve(self.jump, missing), [])
        self.assertIn("tier_recheck", next(shop_decisions([self.jump], {"u": missing}))["flags"])
        wrong = self.checks[:2]+[dict(q, width=4) for q in self.checks[2:4]]+self.checks[4:]
        self.assertFalse(resolve(self.jump, wrong))

    def test_confirmation_preview_cancellation_and_late_spending(self):
        transition = dict(self.jump, to_level=2)
        preview = self.checks[:2]+[level(1.1, 2, 10, False), level(1.2, 2, 10, False)]
        self.assertFalse(resolve(transition, preview))
        actual = preview+[level(1.3, 2, 9), level(1.4, 2, 9)]
        self.assertEqual(resolve(transition, actual)[0]["t_s"], 1.3)
        self.assertFalse(resolve(transition, actual+[level(1.6, 1, 10), level(1.7, 1, 10)]))
        later = preview+[level(1.3, 2, 10), level(1.4, 2, 10), level(1.8, 2, 9), level(1.9, 2, 9)]
        self.assertIn("cost_unverified", next(shop_decisions([transition], {"u": later}))["flags"])
        with self.assertRaises(ValueError):
            resolve(transition, actual+actual[-1:])


class Decisions(unittest.TestCase):
    def test_sequential_offer_selection_and_abstention(self):
        kinds = {c: "chess" for c in "ABCDEF"}
        first = [row(1, reward=list("ABC")), row(1.1, reward=list("ABC")),
                 row(1.2, reward=list("A#C"))]
        second = [row(1.4, reward=list("DEF")), row(1.5, reward=list("DEF")),
                  row(1.6, reward=list("#EF"))]
        end = [row(1.8, shop=True, level=4), row(1.9, shop=True, level=4)]
        events = list(rewards(first+second+end, kinds))
        self.assertEqual([(v["intent"], v["slot"], v["name"]) for v in events],
                         [("g.reward", 1, "B"), ("g.reward", 0, "D")])
        self.assertFalse(next(rewards(first, kinds))["intent"])
        self.assertFalse(next(rewards(first[:2]+end, kinds))["intent"])
        self.assertFalse(next(rewards(first+[row(1.3, reward=list("AB#"))]+end, kinds))["intent"])
        self.assertFalse(next(rewards(first+[row(1.3, reward=list("ABC"))]+end, kinds))["intent"])
        self.assertFalse(list(rewards(first[:1]+end, kinds)))

    def test_ready_and_cancel_without_inventing_a_timeout(self):
        rows = [row(.1), row(.2), row(.3, "waiting"), row(.4, "waiting"), row(.5), row(.6)]
        self.assertEqual([v["ready"] for v in ready_changes(rows)], [True, False])
        self.assertFalse(list(ready_changes(rows[:3]+rows[-2:])))
        self.assertFalse(list(ready_changes([row(.1), row(.2), row(4, "waiting"), row(5, "waiting")])))
        self.assertEqual(mode_of(False, True, True), "other")

    def test_ready_occlusion_requires_a_reappearance_and_sustained_wait(self):
        before = [row(.1), row(.2), row(.4, "other")]
        after = [row(.8, "other"), row(1., "waiting"), row(1.1, "waiting"), row(1.2, "waiting")]
        hint, = ready_changes(before+[row(.6)]+after)
        self.assertTrue(hint["ready"])
        self.assertEqual(hint["flags"], ["button_gap"])
        self.assertFalse(list(ready_changes(before+after)))
        self.assertFalse(list(ready_changes(before+[row(.6, drag="chess")]+after)))
        self.assertFalse(list(ready_changes(before+[row(.6)]+after[:-1])))

    def test_late_pager_click_needs_continuous_free_card_identity_without_payment(self):
        drag = event("item_drag", 1., 1.2, 1.2, name="寻呼模块", proof=dict(name_frames=2))
        choice = event("reward", 6., 6.8, 7., kind_of_card="chess", options=["M", "N", "O"])
        empty = [dict(status="sold") for _ in range(5)]
        rows = [row(i/10, last_free=True) for i in range(14, 59)]
        offers = [dict(t=i/10, gold=1 if i < 39 else 2,
                       cards=empty+[dict(status="offer", name="A", kind="chess")])
                  for i in range(14, 57, 2)]
        offers.extend(dict(t=t, gold=2, cards=empty+[dict(status="cover")]) for t in (5.7, 5.8))

        def pick(frames=offers, samples=rows):
            return list(pager_picks([drag], frames, [choice], samples))

        e, = pick()
        self.assertEqual((e["name"], e["t_s"], e["proof"]["gold"]), ("A", 5.8, 2))
        self.assertIn("held_offer", e["flags"])
        self.assertFalse(pick(samples=rows[:6]+rows[-6:]))
        self.assertFalse(pick(offers[:6]+offers[-6:]))
        for patch in (dict(gold=0), dict(segment=2), dict(perspective="spectator"),
                      dict(cards=empty+[dict(status="offer", name="B", kind="chess")])):
            modified = offers[:]
            modified[10] = dict(modified[10], **patch)
            self.assertFalse(pick(modified))
        self.assertFalse(pick(offers[:-1]))

    def test_single_pager_offer_requires_independent_zero_confirm_and_transition(self):
        drag = event("item_drag", 1., 1.2, 1.2, name="寻呼模块", proof=dict(name_frames=2))
        choices = [event("reward", 2., 2.3, 2.5)]
        rows = [row(t, last_free=True) for t in (1.4, 1.5)]
        fills = [dict(status="sold") for _ in range(5)]
        offers = [dict(t=t, gold=1, cards=fills+[dict(status="offer", name="A", kind="chess")])
                  for t in (1.4, 1.5)]
        offers += [dict(t=t, gold=1, cards=fills+[dict(status="cover")]) for t in (1.7, 1.8)]
        e, = pager_picks([drag], offers, choices, rows)
        self.assertEqual((e["name"], e["slot"], e["options"]), ("A", 0, ["A"]))
        self.assertIn("single_card_offer", e["flags"])
        self.assertFalse(list(pager_picks([drag], offers, choices, rows[:1])))
        self.assertFalse(list(pager_picks([drag], offers[:-1], choices, rows)))
        self.assertFalse(list(pager_picks([drag], offers, [], rows)))
        self.assertFalse(list(pager_picks([], offers, choices, rows)))
        self.assertFalse(list(pager_picks([drag], offers[:-1]+[dict(offers[-1], gold=0)], choices, rows)))

    def test_raised_board_and_hand_can_be_read_together(self):
        rng = np.random.default_rng(8)
        templates = rng.integers(256, size=(6, 18, 18), dtype=np.uint8)
        pixels = np.full((720, 1280, 3), 55, dtype=np.uint8)
        for x, y in [(584, 166), (425, 410)]:
            pixels[y-9:y+9, x-9:x+9] = templates[3, :, :, None]
        slots = plaque_positions(pixels, templates, False)
        self.assertEqual(set(slots), {"h3", "5,11"})
        self.assertTrue(slots["5,11"][3])
        self.assertFalse(slots["h3"][3])
        self.assertLess(_centers(slots)["5,11"][1], 250)

    def test_aim_is_not_drop_and_does_not_prove_direction(self):
        start = [positions(t, ("h2", 3), ("h3", 1)) for t in (.1, .3)]
        end = [positions(t, ("7,11", 3), ("h3", 1)) for t in (.8, 1.)]
        drag = [aiming(.4), aiming(.5)]
        self.assertEqual(direction_cell([653, 167]), "7,11")
        self.assertIsNone(direction_cell([653, 200]))
        deploy = next(moves(start+drag+end))
        self.assertEqual((deploy["origin"], deploy["dest"], deploy["verb"]), ("h2", "7,11", "deploy"))
        self.assertFalse(deploy["flags"])
        self.assertNotIn("dir", deploy)
        unchanged = [dict(r, t=r["t"]+.7) for r in start]
        self.assertEqual(next(moves(start+drag+unchanged))["action"], "drag")
        self.assertTrue(next(moves(start+[aiming(.4), aiming(.5, "B")]+end))["flags"])
        for gap in (row(.6, "other"), row(.6, "waiting"), row(.6, drag="item")):
            self.assertFalse(next(moves(start+drag+[gap]+end))["intent"])

    def test_hand_swap_retreat_and_reorder(self):
        start = [positions(t, ("7,11", 3), ("h0", 1)) for t in (.1, .2)]
        drag = [row(t, drag="chess", name="A") for t in (.3, .4)]
        end = [positions(t, ("h4", 3), ("h0", 1)) for t in (.6, .7)]
        self.assertEqual(next(moves(start+drag+end))["verb"], "retreat")
        hand = [positions(t, ("h1", 3), ("h0", 1)) for t in (.1, .2)]
        self.assertEqual(next(moves(hand+drag+end))["verb"], "reorder")
        board = [positions(t, ("7,11", 3), ("6,11", 2)) for t in (.1, .2)]
        changed = [positions(t, ("7,11", 2), ("6,11", 3)) for t in (.6, .7)]
        swap = next(moves(board+[aiming(.3), aiming(.4)]+changed))
        self.assertEqual((swap["verb"], swap["origin"]), ("swap", "6,11"))
        item = next(moves(hand+[row(t, drag="item", name="I") for t in (.3, .4)]+end))
        self.assertEqual(item["action"], "item_drag")
        self.assertIsNone(item["intent"])

    def test_sale_requires_context_menu_and_income_and_slot(self):
        before = [positions(t, ("h0", 1), ("h2", 2), gold=2) for t in (.1, .2, .3)]
        after = [positions(t, ("h2", 2), gold=3) for t in (.9, 1., 1.1)]
        menu = [row(t, popup=[1, 2], name="A") for t in (.4, .5)]
        e = next(sales(before+menu+after, [], []))
        self.assertEqual((e["name"], e["origin"], e["proof"]["income"], e["flags"]), ("A", "h0", 1, []))
        self.assertFalse(list(sales(before+after, [], [])))
        self.assertFalse(list(sales(before+menu+[dict(q, gold=2) for q in after], [], [])))
        self.assertFalse(list(sales(before+[aiming(.4), aiming(.5)]+after, [], [])))
        quick = menu+[row(.76, popup=[2, 3], name="B")]
        es = list(sales(before+quick+after, [], []))
        self.assertEqual(len(es), 2)
        self.assertTrue(all("shared_income" in q["flags"] for q in es))
        conflict = [dict(t=.2, slot="h0", name="B")]
        self.assertIn("conflicting_name", next(sales(before+menu+after, [], conflict))["flags"])

    def test_independent_pose_checks_and_final_hand(self):
        v = dict(t=.1, passed=True, top="A", score=.93, gap=.13)
        self.assertIsNone(_votes([v, v]))
        self.assertIsNone(_votes([v, dict(v, t=.4, top="B")]))
        self.assertEqual(_votes([v, dict(v, t=.4)])["name"], "A")
        hit = dict(t=.4, name="A", slot="h2", tier=2)
        self.assertEqual(last_hand([positions(.5, ("h2", 2))], [hit]), [hit])
        self.assertFalse(last_hand([positions(.5, ("h2", 2)), positions(.7, ("h2", 1))], [hit]))

    def test_sale_uses_slot_before_delayed_income_and_later_unrelated_purchase(self):
        left = ("h0", 1)
        other = ("h1", 2)
        before = [positions(t, left, other, gold=0) for t in (.1, .2, .3)]
        menu = [row(t, popup=[1, 2], name="A") for t in (.4, .5)]
        after = [positions(t, other) for t in (.7, .9)]
        income = [row(1.1, gold=1), row(1.2, gold=1)]
        later = [positions(t, other, ("h3", 5)) for t in (1.3, 1.5)]
        sale = next(sales(before+menu+after+income+later, [], []))
        self.assertEqual(sale["origin"], "h0")
        self.assertEqual(sale["proof"]["slot_times"]["after"], [.7, .9])
        self.assertFalse(sale["flags"])

    def test_named_recent_drag_is_supporting_evidence_only(self):
        foot = ("h1", 2)
        rows = [positions(.1, ("h3", 3), foot), row(.2, drag="chess", name="A"),
                row(.3, drag="chess"), positions(.5, ("h5", 3), foot, gold=0),
                positions(.7, ("h5", 3), foot, gold=0), row(.8, popup=[1, 2]),
                positions(1., foot, gold=1), positions(1.2, foot, gold=1)]
        links = list(moves(rows))
        sale = next(sales(rows, [], [], links))
        self.assertEqual((sale["name"], sale["origin"]), ("A", "h5"))
        self.assertIn("seller_from_move", sale["flags"])
        self.assertEqual(sale["proof"]["move_id"], links[0]["id"])
        alt = rows[:5]+[row(.75, "other")]+rows[5:]
        self.assertIsNone(next(sales(alt, [], [], links))["name"])

    def test_unseen_menu_is_not_an_executable_sale(self):
        rest = (("h1", 1), ("2,10", 4))
        before = [positions(t, *rest, ("h4", 3), gold=1) for t in (.1, .2, .3)]
        after = [positions(t, *rest, gold=2) for t in (.5, .7, .9)]
        hit = [dict(t=.2, slot="h4", name="A")]
        question = next(sales(before+after, [], hit))
        self.assertEqual(question["name"], "A")
        self.assertIsNone(question["intent"])
        self.assertIn("popup_unseen", question["flags"])
        self.assertFalse(list(sales(before+[aiming(.4)]+after, [], hit)))
        self.assertFalse(list(sales(before+after, [], [])))

    def test_fresh_purchase_can_only_name_a_new_isolated_slot(self):
        anchor = ("4,9", 2)
        before = [positions(t, anchor, gold=5) for t in (.1, .3)]
        added = [positions(t, anchor, ("h9", 1), gold=3) for t in (1.4, 1.6, 1.8)]
        menu = [row(t, popup=[1, 2], gold=3) for t in (1.9, 2.)]
        ends = [positions(t, anchor, gold=4) for t in (2.2, 2.4)]
        buy = event("buy", .3, .6, 1.4, name="A", kind_of_card="chess", proof=dict(confirm_frames=4),
                    before=dict(gold=5), after=dict(gold=3))
        def detect(pre=before, gap=(), shop=(buy,)):
            return next(sales(pre+list(gap)+added+menu+ends, [], [], shop=shop))
        hint = detect()
        self.assertEqual((hint["name"], hint["flags"]), ("A", ["seller_from_buy"]))
        self.assertEqual(hint["proof"]["buy_id"], buy["id"])
        self.assertIsNone(detect(pre=[positions(t, anchor, ("h9", 1), gold=5) for t in (.1, .3)])["name"])
        self.assertIsNone(detect(gap=[row(1., drag="chess")])["name"])
        self.assertIsNone(detect(shop=(buy, buy))["name"])
        self.assertIsNone(detect(shop=(dict(buy, flags=["interrupted_view"]),))["name"])

    def test_retreat_then_vanishing_without_menu_is_only_a_question(self):
        anchors = (("h1", 2), ("4,10", 1))
        start = [positions(.1, ("5,9", 1), *anchors), row(.2, drag="chess", name="A"),
                 row(.3, drag="chess", name="A")]
        mid = [positions(t, ("h3", 1), *anchors, gold=1) for t in (.5, .7, .9)]
        end = [positions(t, *anchors, gold=2) for t in (1.1, 1.3, 1.5)]
        rows = start+mid+end
        links = list(moves(rows))
        hint = next(sales(rows, [], [], links))
        self.assertEqual((hint["action"], hint["name"], hint["intent"]), ("sale_window", "A", None))
        self.assertFalse(hint["proof"]["from_pose"])
        self.assertEqual(hint["flags"], ["popup_unseen", "seller_from_move"])
        self.assertFalse(list(sales(start+[row(.4, "other")]+mid+end, [], [], links)))
        self.assertFalse(list(sales(rows, [], [], [dict(links[0], flags=["brief_name"])])))

    def test_two_menus_do_not_both_claim_the_entire_income(self):
        base = ("h2", 1)
        left = [positions(t, base, ("h3", 1), ("h4", 1), gold=0) for t in (.1, .2, .3)]
        first = [row(t, name="X", popup=[1, 2]) for t in (.4, .5)]
        gap = [positions(.7, base, ("h3", 1))]
        second = [row(t, name="Y", popup=[3, 4]) for t in (.9, 1.)]
        right = [positions(t, base, gold=2) for t in (1.2, 1.3)]
        results = list(sales(left+first+gap+second+right, [], []))
        self.assertEqual([(v["name"], v["origin"]) for v in results], [("X", "h4"), ("Y", "h3")])
        self.assertTrue(all(v["proof"]["income"] is None and "shared_income" in v["flags"] for v in results))

    def test_private_calibration_shape(self):
        with tempfile.TemporaryDirectory() as path:
            p = Path(path)/"cues.npz"
            random = np.random.default_rng(1)
            banks = dict(ranks=random.integers(256, size=(6, 18, 18), dtype=np.uint8),
                         sell=random.integers(256, size=(46, 56), dtype=np.uint8))
            np.savez(p, **banks)
            self.assertEqual(read_cues(p)["ranks"].shape[0], 6)
            np.savez(p, ranks=banks["ranks"], sell=np.zeros_like(banks["sell"]))
            with self.assertRaises(ValueError):
                read_cues(p)
