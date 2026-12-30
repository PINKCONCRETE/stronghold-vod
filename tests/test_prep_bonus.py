from copy import deepcopy
import unittest

from vodpipe import prep_bonus, prep_continuity
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import _key, promote, replay
from vodpipe.prep_payment import settle
from vodpipe.prep_receipts import reward_after
from vodpipe.prep_timeline import event_time, order_entries, proposal


def shop_offer():
    buy = event("uncertain", 3., 7.1, 7.1, flags=["conflicting_changes", "interrupted_view"], proof={})
    pick = event("reward", 3.5, 6., 6.3, slot=1, name="X", options=["B", "X", "D"], proof={},
                 kind_of_card="chess", reason="unbound_chess_offer")
    readings = [dict(slot=k, name="A", tier=2, t=2.9, start=2.5) for k in ("h3", "h4")]
    readings.extend([dict(slot="h5", name="A", tier=2, t=4.2, start=4.)])
    row = dict(game=1, round=1, source="video", board_key="opening", t=10., start=1., reprise=True,
               actions=[pick, buy], automatic=[], sightings=readings, reserve=[])
    row["key"] = _key(row)
    receipt = dict(slot=0, accepted=True, recovered=True, name="A", price=2, reward_bridge=True, kind="chess",
                   proof=dict(linked=[], reward=dict(id=pick["id"], t=3.5), covers=[3.1, 3.2]),
                   immediate=dict(times=[3., 3.1, 3.27, 3.34], paid=2, before=4, after=2))
    view = {k: dict(times=times, names={}, slots={"h5": 2}, shelf=None, layout=None)
            for k, times in (("before", [5.5, 5.7]), ("after", [6.3, 6.5]))}
    shot = dict(game=1, round=1, source="video", t=10., key="opening", cells=[], opening_warning=None)
    return row, buy, pick, receipt, view, shot


class BonusTests(unittest.TestCase):
    def test_order_an_interrupted_purchase_before_its_automatic_effect(self):
        row, buy, pick, receipt, _, _ = shop_offer()
        merge, = prep_bonus.supplements(row, {buy["id"]: receipt}, {"A": 3})
        entries = [pick, dict(buy, receipt=receipt), merge]
        order_entries(entries)
        self.assertEqual([v["action"] for v in entries], ["uncertain", "promote", "reward"])
        self.assertEqual((entries[0]["event_s"], entries[0]["t_s"]), (3.1, 7.1))
        order_entries(entries)
        self.assertEqual(entries[0]["id"], buy["id"])
        self.assertNotIn("event_s", buy)
        guess = proposal(entries[0], None)
        self.assertEqual(event_time(buy, dict(guess, policy_checks=["shop_balance_review"])), 7.1)
        with self.assertRaises(ValueError):
            event_time(buy, dict(guess, observed={"confirmed_s": 1.5}))

    def test_observed_transition_across_a_delayed_receipt(self):
        row, buy, pick, receipt, view, shot = shop_offer()
        checks = {buy["id"]: receipt}
        self.assertFalse(prep_bonus.supplements(row, checks, {}))
        row["sightings"][2:] = [dict(name="A", tier=2, t=t, start=6.4, slot="h5") for t in (6.6, 6.8)]
        row["key"] = _key(row)
        merge, = prep_bonus.supplements(row, checks, {})
        self.assertEqual(merge["proof"]["required"], 3)
        self.assertEqual(merge["proof"]["rule"], "observed")
        self.assertIn("missing_catalogue", merge["flags"])
        self.assertEqual(merge["proof"]["receipt_s"], 3.1)
        trial, = replay([(row, shot, {pick["id"]: view}, {})], {"X": 3}, {},
                        receipts={row["key"]: checks}, rechecks={row["key"]: dict(automatic=[merge])})
        self.assertEqual(trial.get("extra_automatic"), [merge])
        self.assertEqual(trial["landings"][0]["basis"], "pose")
        self.assertTrue(trial["final"]["h5"]["elite"])
        self.assertFalse(prep_bonus.pose_landing(merge, trial["steps"][0],
                         [dict(trial["landings"][0], basis="plaques")]))
        row["sightings"][-1]["tier"] = 3
        self.assertFalse(prep_bonus.supplements(row, checks, {}))
        row["sightings"][-1]["tier"] = 2
        row["actions"].append(event("move", 6.2, 7.4, 7.6, proof={"drag_start": 6.3}))
        self.assertFalse(prep_bonus.supplements(row, checks, {}))

    def test_missing_catalogue_rejects_multiple_survivors_or_uncertain_debit(self):
        row, buy, pick, rc, _, _ = shop_offer()
        row["sightings"][2:] = [dict(name="A", tier=2, t=t, start=6.1, slot="h5") for t in (6.2, 6.4)]
        for invalid in (dict(rc, accepted=False), dict(rc, immediate=dict(rc["immediate"], times=[3., 3.7])),
                        dict(rc, proof=dict(rc["proof"], covers=[3.1]))):
            self.assertFalse(prep_bonus.supplements(row, {buy["id"]: invalid}, {}))
        row["sightings"][-1]["slot"] = "h6"
        self.assertFalse(prep_bonus.supplements(row, {buy["id"]: rc}, {}))

    def test_one_receipt_one_grant_and_no_second_click(self):
        row, buy, pick, receipt, view, shot = shop_offer()
        original = deepcopy(row)
        checks = {buy["id"]: receipt}
        extra = prep_bonus.supplements(row, checks, {"A": 3})
        self.assertEqual(len(extra), 1)
        tracking, = replay([(row, shot, {pick["id"]: view}, {})], {"A": 2, "X": 3}, {},
                           receipts={row["key"]: checks}, rechecks={row["key"]: dict(automatic=extra)})
        automatic, selection = tracking["steps"]
        self.assertEqual(automatic["basis"], "merge")
        self.assertEqual(selection["action"], "reward")
        self.assertEqual(len({v["ref"] for v in automatic["sources"]}), 3)
        self.assertEqual(automatic["sources"][-1]["cause"], buy["id"])
        self.assertTrue(tracking["final"]["h5"]["elite"])
        self.assertIsNone(proposal(extra[0], automatic))
        self.assertEqual(proposal(dict(buy, receipt=receipt), None)["observed"]["confirmed_s"], 3.1)
        self.assertEqual(prep_bonus.supplements(dict(row, automatic=extra), checks, {"A": 3}), [])
        self.assertEqual(row, original)

    def test_missing_copy_discards_trial_from_replay(self):
        row, buy, pick, receipt, view, shot = shop_offer()
        row["sightings"].pop(0)
        row["key"] = _key(row)
        checks = {buy["id"]: receipt}
        extra = prep_bonus.supplements(row, checks, {"A": 3})
        self.assertTrue(extra)
        def run(actions):
            data, = replay([(row, shot, {pick["id"]: view}, {})], {"A": 2}, {},
                           receipts={row["key"]: checks}, rechecks={row["key"]: dict(automatic=actions)})
            return data
        self.assertEqual(run(extra), run([]))

    def test_do_not_consume_existing_elite(self):
        row, buy, _, receipt, _, _ = shop_offer()
        q, = prep_bonus.supplements(row, {buy["id"]: receipt}, {"A": 3})
        book = Inventory(1, {"A": 2}, {})
        for s in ("h3", "h4", "5,10"):
            book.locate(s, "A", 2, 2.)
        book.slots["5,10"]["elite"] = True
        q["proof"]["before"]["slots"].append("5,10")
        before = book.freeze()
        clicked = dict(buy, action="buy", name="A", kind_of_card="chess", t_s=3.1)
        step = promote(book, q, {buy["id"]: clicked})
        self.assertTrue(step["applied"])
        self.assertIn("prior_elite_excluded", step["flags"])
        self.assertEqual(book.slots, {"5,10": before["5,10"]})
        self.assertTrue(prep_bonus.compatible(q, dict(step, before=before, after=book.freeze())))
        self.assertFalse(promote(book, q, {buy["id"]: clicked})["applied"])

    def test_source_and_time_guards(self):
        row, buy, pick, receipt, _, _ = shop_offer()
        self.assertEqual(reward_after(buy, row, [3.1, 3.2])["id"], pick["id"])
        for rc in (dict(receipt, recovered=False), dict(receipt, kind="item"), dict(receipt, price=3),
                   dict(receipt, proof=dict(receipt["proof"], linked=["duplicate"])),
                   dict(receipt, reward_bridge=False), dict(receipt, immediate=None)):
            self.assertEqual(prep_bonus.supplements(row, {buy["id"]: rc}, {"A": 3}), [])
        row["actions"].append(event("sell", 3., 3.3, 3.6, name="A", proof={}))
        self.assertIsNone(reward_after(buy, row, [3.1, 3.2]))
        self.assertFalse(prep_bonus.supplements(row, {buy["id"]: receipt}, {"A": 3}))

    def test_exact_last_confirmation_frame_may_contain_debit(self):
        stamps = [1., 1.1, 1.4, 1.5, 1.6]
        def check(data):
            return settle([dict(t=t, gold=z) for t, z in zip(stamps, data)], [1.1, 1.5])
        self.assertEqual(check([4, 4, 4, 2, 2])["paid"], 2)
        self.assertIsNone(check([4, 4, 2, 2, 2]))
        self.assertIsNone(check([4, 4, 4, 2, 4]))

    def test_interrupted_reward_is_not_an_additional_selection(self):
        row, buy, pick, receipt, _, _ = shop_offer()
        window = event("reward_window", 3.5, 4.1, 4.1, kind_of_card="chess", name=None,
                       flags=["selection_unseen", "offer_not_cleared"], options=pick["options"], proof={})
        pick["before_s"] = 4.7
        bonus = event("reward", 6.2, 6.8, 7., slot=0, name="B", kind_of_card="chess",
                      options=["B", "C", "A"], reason="insufficient_copies", proof={})
        auto = event("promote", 3.1, 3.5, 3.5, automatic=True, proof=dict(grant=window["id"]))
        window.update(parent=auto["id"], reason="promotion")
        row.update(actions=[buy, window, pick, bonus], automatic=[auto])
        links = prep_bonus.links(row)
        self.assertEqual(links[pick["id"]]["parts"], 2)
        self.assertEqual(links[window["id"]]["pick"], pick["id"])
        self.assertEqual(links[bonus["id"]]["reason"], "reprise_extra")
        row["reprise"] = False
        self.assertNotIn(bonus["id"], prep_bonus.links(row))
        pick["before_s"] = 5.9
        self.assertEqual(prep_bonus.links(row), {})

    def test_four_frames_and_independent_anchors(self):
        merge = event("promote", 3., 3.5, 3.5, name="A", automatic=True,
                      proof=dict(before=dict(slots=["5,10", "h1"]), required=3))
        row = dict(t=7., actions=[], automatic=[merge])
        samples = [dict(t=t, mode="open", shop=True, slots={
            k: [2, 400, .84, False] for k in ("5,10", "5,11", "h2")}) for t in (4., 4.2, 4.4, 4.6)]
        result = prep_continuity.landings(row, samples)
        self.assertEqual(result[merge["id"]]["slot"], "5,10")
        self.assertFalse(prep_continuity.landings(row, samples[:3]))
        samples[2]["slots"]["h1"] = [2, 250, .9, False]
        self.assertFalse(prep_continuity.landings(row, samples))
        samples[2]["slots"].pop("h1")
        row["actions"].append(event("drag", 3., 4.9, 5.1, proof=dict(drag_start=4.3)))
        self.assertFalse(prep_continuity.landings(row, samples))
