"""Payments can arrive before offer recognition, and animations can mimic a payment."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from vodpipe import prep_roll_context as context
from vodpipe.prep_roll import analyze
from vodpipe.prep_timeline import event_time, proposal


class ShopContextTests(unittest.TestCase):
    def transition(self, covered=False):
        end = 5.3 if covered else 7.
        self.q = dict(id="f", action="refresh", intent="g.refresh", before_s=5., t_s=end, after_s=end,
                      flags=["unknown_payment"], payment="unknown")
        self.row = dict(shop_key="s", start=3., t=9., actions=[self.q], automatic=[])
        price = 3 if covered else 1
        cards = "ooos"
        frames = []
        for i in range(-30, 17 if covered else 68):
            stamp = round(5+i/30, 3)
            amount = price if not covered or i <= -17 else None
            frames.append(dict(t=stamp, gold=amount if i < 4 else price-1, free=0, frozen=False,
                               cards=cards if i < 4 else "oooo", layout="canvas"))
        self.data = dict(id="f", shop_key="s", count=4, frames=frames[14:],
                         before=[f["t"] for f in frames if 4.85 < f["t"] <= 5],
                         after=[f["t"] for f in frames if end <= f["t"] < end+.15],
                         comparisons=[dict(slot=i, matches=2, detail=.21, title=.38, art=.36, symbol=.4)
                                      for i in range(4)])
        if covered:
            self.data["lead"] = frames[:14]
        self.state, buy = analyze(self.row, self.q, self.data)
        self.assertIsNone(buy)
        self.assertEqual(self.state["status"], "uncertain")

    def settle(self):
        return context.settle(self.row, self.q, self.state, self.data)

    def test_recover_paid_refill_once_and_keep_original_timestamp(self):
        for covered in (True, False):
            self.transition(covered)
            raw = deepcopy(self.q)
            result = self.settle()
            self.assertEqual(result["context"], "covered_balance" if covered else "late_shop")
            self.assertEqual(result["debit"]["after"], 2 if covered else 0)
            entry = dict(self.q, roll=result)
            guess = proposal(entry, None)
            self.assertEqual(guess["observed"]["payment"], "paid")
            self.assertEqual(event_time(entry, guess), 5.133)
            self.assertEqual(self.q, raw)
            self.assertEqual(entry["t_s"], raw["t_s"])
            guess["observed"]["confirmed_s"] = 4.9
            with self.assertRaises(ValueError):
                event_time(entry, guess)

    def test_covered_balance_needs_same_cards_and_adjacent_clean_earlier_reads(self):
        self.transition(True)
        for change in (dict(gold=2), dict(gold=4), dict(gold=True), dict(layout="different"),
                       dict(cards="sooo"), dict(free=1), dict(t=3.2), dict(frozen=True)):
            with patch.dict(self.data["lead"][1], change):
                self.assertEqual(self.settle(), self.state)
        self.data.pop("lead")
        self.assertEqual(self.settle(), self.state)

    def test_reject_competing_costs_unknown_free_credits_and_intervening_actions(self):
        self.transition()
        for change in (dict(gold=3), dict(free=1), dict(free=None), dict(frozen=True),
                       dict(cards="ooooo"), dict(cards="ocoo")):
            with patch.dict(self.data["frames"][-6], change):
                self.assertEqual(self.settle(), self.state)
        for other in (dict(id="sale", action="sell", t_s=4.9, after_s=5.2),
                      dict(id="buy", action="buy", before_s=6.9, t_s=7.3),
                      dict(id="m", action="drag", t_s=7.5, proof=dict(drag_start=6.95)),
                      dict(id="x", action="refresh", t_s=5.4)):
            with patch.dict(self.row, actions=[self.q, other]):
                self.assertEqual(self.settle(), self.state)
        self.row["automatic"].append(dict(id="merge", action="promote", t_s=5.2))
        self.assertEqual(self.settle(), self.state)

    def test_continuity_required_through_an_ocr_delay(self):
        self.transition()
        self.data["frames"] = [v for v in self.data["frames"] if not 5.8 < v["t"] < 6.1]
        self.assertEqual(self.settle(), self.state)
        self.transition()
        self.data["frames"] = [v for v in self.data["frames"] if v["t"] != 5.133]
        self.assertEqual(self.settle(), self.state)

    def test_refuses_refill_without_a_sold_card_or_duplicate_payment(self):
        self.transition()
        for key in ("sale", "buy", "cause"):
            with patch.dict(self.state, {key: "other"}):
                self.assertEqual(self.settle(), self.state)
        for f in self.data["frames"]:
            f["cards"] = "oooo"
        self.assertEqual(self.settle(), self.state)

    def test_freeze_needs_existing_button_and_all_original_cards(self):
        self.transition(True)
        self.state.update(stable=[0], changed=[])
        for m in self.data["comparisons"]:
            m.update(art=.77, detail=.95)
        for f in self.data["frames"]:
            f.update(gold=0, cards="oooo", frozen=f["t"] > 5)
        self.assertEqual(self.settle(), self.state)
        self.row["actions"].append(dict(id="ice", action="freeze", t_s=5.16,
                                        proof=dict(trigger=dict(to_frozen=True))))
        result = self.settle()
        self.assertEqual(result["context"], "ice")
        self.assertEqual(result["linked"], ["ice"])
        self.assertIsNone(proposal(dict(self.q, roll=result), None))
        self.data["comparisons"][1]["art"] = .4
        self.assertEqual(self.settle(), self.state)

    def test_reward_confirmation_frames_belong_to_the_selected_slot(self):
        self.transition()
        self.row["actions"].append(dict(id="gift", action="reward", t_s=6.6, before_s=4.8, after_s=6.8,
                                        options=["A", "B", "C"], slot=1, proof=dict(covers=[6.5, 6.6])))
        for f in self.data["frames"]:
            t = f["t"]
            f.update(cards="oooo" if t >= 6.8 else "soco" if 6.5 <= t <= 6.6 else "sooo",
                     gold=2, frozen=t >= 6.8)
        result = self.settle()
        self.assertEqual(result["status"], "reward_return")
        self.assertEqual(result["linked"], ["gift"])
        self.assertIsNone(proposal(dict(self.q, roll=result), None))
        with patch.dict(self.row["actions"][-1], slot=0):
            self.assertEqual(self.settle(), self.state)
        with patch.dict(self.row["actions"][-1]["proof"], covers=[6.4, 6.5]):
            self.assertEqual(self.settle(), self.state)
        for f in self.data["frames"]:
            f["frozen"] = False
        self.assertEqual(self.settle(), self.state)
