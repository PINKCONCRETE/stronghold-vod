import unittest
from copy import deepcopy

from vodpipe import prep_after_buy as delayed
from vodpipe.prep_actions import event
from vodpipe.prep_paths import _view


def example():
    buy = event("buy", 2., 2.2, 3., slot=1, name="A", kind_of_card="chess",
                before=dict(gold=4, level=4, free=0), after=dict(gold=0, level=4, free=0), proof={})
    row = dict(start=1., t=10., actions=[buy], automatic=[])
    pre = dict(times=[1.8, 1.9], names={}, slots={"h2": 1}, shelf=[1, 0], layout="row")
    view = dict(before=pre, after=_view([], {}))
    shop = [dict(t=x, gold=4, segment=1, view="confirm", status="cover", rest=["offer"]*3, width=4)
            for x in (2.2, 2.4, 2.6, 2.8)]
    shop.append(dict(shop[-1], t=3., gold=0, status="sold", view="shop"))
    frames = [dict(t=x, mode="shop", slots={"h2": [1, 150, .87], "h3": [4, 200, .85]},
                   shelf=[1, 0], layout="row") for x in (3., 3.033, 3.067, 3.10)]
    return row, buy, None, view, dict(shop=shop, frames=frames)


class DelayedTests(unittest.TestCase):
    def test_single_gain_and_validation(self):
        row, q, rc, view, data = example()
        after, proof = delayed._summary(row, q, rc, view, data)
        self.assertEqual((proof["slot"], proof["paid"]), ("h3", 4))
        view.update(after=after, delayed_purchase=dict(data, result=proof))
        step = dict(dest="h3", applied=True, basis="hand_gain", evidence=view)
        self.assertEqual(len(delayed.validate(row, q, step, rc)), 3)
        with self.assertRaises(ValueError):
            delayed.validate(row, q, dict(step, dest="h4"), rc)
        data["shop"][1]["status"] = "sold"
        with self.assertRaises(ValueError):
            delayed.validate(row, q, step, rc)

    def test_stop_at_next_contact_or_promotion(self):
        for key, other in (("actions", event("move", 3., 4., 4.2, proof=dict(drag_start=3.06))),
                           ("actions", event("sell", 2.4, 2.7, 3., proof={})),
                           ("automatic", event("promote", 3., 4., 4., proof={}))):
            row, q, rc, view, data = example()
            if key == "automatic":
                other["proof"]["cause"] = q["id"]
            row[key].append(other)
            self.assertIsNone(delayed._summary(row, q, rc, view, data))

    def test_require_continuous_cover_wallet_and_same_shop(self):
        for i, changes in ((1, dict(status="offer")), (2, dict(gold=3)), (3, dict(segment=2)),
                           (3, dict(view="full")), (2, dict(rest=["sold"]*3)), (2, dict(t=2.85)),
                           (4, dict(gold=None)), (4, dict(status="offer"))):
            args = example()
            args[-1]["shop"][i].update(changes)
            self.assertFalse(delayed._summary(*args))
        for which, changes in (("before", dict(gold=None)), ("after", dict(gold=4)),
                               ("after", dict(free=1)), ("after", dict(level=5))):
            args = example()
            args[1][which].update(changes)
            self.assertFalse(delayed._summary(*args))

    def test_incomplete_frame_conflict_and_multiple_gains(self):
        for n in range(6):
            args = example()
            frames = args[-1]["frames"]
            if n == 0:
                frames[0]["slots"]["h3"][0] = 3
            elif n == 1:
                for f in frames:
                    f["slots"]["h5"] = [1, 280, .92]
            elif n == 2:
                del frames[1:]
            elif n == 3:
                frames[2]["mode"] = "gap"
            elif n == 4:
                for f in frames:
                    f["slots"]["h3"][2] = .48
            else:
                frames[-1]["t"] = 3.65
            self.assertIsNone(delayed._summary(*args))

    def test_unrecognized_item_requires_independent_receipt(self):
        row, q, _, view, data = example()
        q.update(name=None, kind_of_card=None)
        rc = dict(accepted=True, slot=1, name="I", kind="item")
        for f in data["frames"]:
            f.update(shelf=[1, 2])
            f["slots"].pop("h3")
        for invalid in (None, dict(rc, slot=0), dict(rc, reward_bridge=True), dict(rc, accepted=False)):
            self.assertFalse(delayed._summary(row, q, invalid, view, data))
        self.assertEqual(delayed._summary(row, q, rc, view, data)[1]["slot"], "t1")
        other = deepcopy(view)
        other["before"]["layout"] = "second"
        self.assertFalse(delayed._summary(row, q, rc, other, data))
