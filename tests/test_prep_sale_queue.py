import unittest

from vodpipe.prep_actions import event
from vodpipe.prep_sale_queue import identify
from vodpipe.prep_timeline import proposal


def setup_case():
    hand = {f"h{i}": dict(name=str(i), ref=f"C-{i}", tier=1) for i in range(10)}
    hand["h9"].update(name="A", tier=3)
    slots = {k: c["tier"] for k, c in hand.items()}
    pre = dict(times=[1., 1.1, 1.2, 1.3], slots=slots, names={"h9": dict(name="A", times=[1., 1.2])})
    post = dict(times=[2.1, 2.2, 2.3, 2.4], slots={k: slots[k] for k in slots if k != "h9"}, names={})
    stamps = [1.5, 1.6, 1.7, 1.8, 1.9, 2.]
    dialog = [dict(pose="A", tier=3, t=t, score=.89) for t in stamps]
    q = event("sell", 1., 2., 2.5, name="A", origin="h9",
              proof=dict(grouped=1, panels=stamps, old_gold=4, gold=5, from_pose=True, gain_at=2.3,
                         left=["h9"], right=[], seller_seen=1.8))
    return q, dict(exit=dict(before=pre, after=post, dialog=dialog)), hand


class QueueSales(unittest.TestCase):
    def test_all_nine_survivors_required_after_hold(self):
        q, v, hand = setup_case()
        q.pop("origin")
        q["proof"].update(left=[], seller_seen=None)
        v["exit"]["before"] = dict(times=[], slots={}, names={})
        hand["h3"].update(name="A", tier=3)
        post = v["exit"]["after"]
        post["slots"]["h3"] = 3
        post["names"] = {k: dict(name=hand[k]["name"], times=[2.1, 2.2]) for k in post["slots"]}
        linked = identify(q, v, hand)
        self.assertEqual((linked["origin"], linked["basis"]), ("h9", "sale_held"))
        del post["names"]["h3"]
        self.assertIsNone(identify(q, v, hand))

    def test_one_interrupted_badge_cannot_be_another_seller(self):
        for side in ("before", "after"):
            q, v, hand = setup_case()
            v["exit"][side]["slots"].pop("h0")
            q["proof"]["right" if side == "before" else "left"].append("h0")
            self.assertEqual(identify(q, v, hand)["basis"], "sale_edge")
            hand["h0"]["name"] = "A"
            self.assertIsNone(identify(q, v, hand))
            hand["h0"]["name"] = "B"
            v["exit"]["after"]["slots"]["h1"] = 2
            self.assertIsNone(identify(q, v, hand))

    def test_refill_requires_two_matching_departures_and_later_name(self):
        q, v, hand = setup_case()
        hand["h1"]["name"] = "0"
        post = v["exit"]["after"]["slots"]
        post.pop("h0")
        post.pop("h1")
        post["h9"] = 1
        q["proof"].update(left=["h0", "h1", "h9"], right=["h9"])
        self.assertIsNone(identify(q, v, hand))
        later = dict(slot="h9", name="0", tier=1, start=2.4, t=2.8, hits=2)
        v["exit"]["later"] = later
        self.assertEqual(identify(q, v, hand)["basis"], "sale_overlap")
        later["t"] += 1
        self.assertIsNone(identify(q, v, hand))
        later["t"] -= 1
        q["proof"]["gold"] += 1
        self.assertIsNone(identify(q, v, hand))

    def test_unbound_dialog_is_an_observation(self):
        q, _, _ = setup_case()
        q["projection"] = dict(intent=dict(t="g.sell"), observed={})
        self.assertIsNone(proposal(q, dict(action="sell", basis="unconfirmed_sale", applied=False)))
