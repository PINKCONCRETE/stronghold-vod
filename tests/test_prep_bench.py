"""Synthetic drag windows, no local footage or templates required."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from vodpipe import prep_bench as bench
from vodpipe.prep_inventory import Inventory


class BenchTests(TestCase):
    def setUp(self):
        self.q = dict(action="drag", t_s=2., name="A", flags=["destination_unseen"],
                      proof=dict(drag_start=1.5, name_frames=4, aim_frames=0))
        self.book = Inventory(2, {"A": 3, "B": 3}, {})
        self.book.slots = {"h1": self.book.create("A", 3, gear=[dict(ref="I1", name="drum")])}
        self.v = dict(before=dict(times=[1.2, 1.3], slots={"h1": 3}, names={}),
                      after=dict(times=[2.3, 2.4], slots={"h5": 3}, names={}), changes={}, compass={})
        self.base = dict(applied=False, basis="missing_destination", flags=[])
        def cursor(t, x, y):
            return dict(x=x, y=y, t=t, score=.81, gray=.63, margin=.34)
        self.data = dict(press=[cursor(t, 294, 469) for t in (1.23, 1.27, 1.32, 1.38)],
                         release=[cursor(t, 641, 601) for t in (1.90, 1.94, 1.98)],
                         before=[], after=[])
        for side, ts in (("before", [1.22, 1.28, 1.33]), ("after", [2.2, 2.24, 2.28, 2.6, 2.7, 2.8])):
            for t in ts:
                f = dict(t=t, hand=self.v[side]["slots"].copy(), board={"4,10": 5}, camera="shop", offset=0)
                if side == "after":
                    f.update(same=[[.31, 44], [.28, 48]], pair=[.42, 36], cross=[[.95, 9], [.93, 8]])
                self.data[side].append(f)

    def actor(self, name="B"):
        self.book.slots["h5"] = self.book.create(name, 3, gear=[dict(ref="I2", name="hammer")])
        for side in ("before", "after"):
            self.v[side]["slots"].update(h1=3, h5=3)
            for frame in self.data[side]:
                frame["hand"] = dict(self.v[side]["slots"])
        self.v["before"]["names"] = {k: dict(name=c["name"], times=[1.2, 1.3])
                                       for k, c in self.book.slots.items()}

    def result(self, high=3.):
        return bench.resolve(self.q, self.v, self.book.slots, self.data, 1., high)

    def play(self):
        before = self.book.freeze()
        with patch.object(bench, "measure", return_value=self.data):
            out = bench.recover(None, True, {}, self.q, self.v, before, self.base, 1., 3.)
        if out["applied"]:
            self.book.transfer(out, self.v, 2.)
        step = dict(out, before=before, after=self.book.freeze(), evidence=deepcopy(self.v))
        self.assertTrue(bench.validate(self.q, step, 1., 3.))
        return step

    def test_move_and_wide_hand_keep_instance(self):
        for f in self.data["before"]+self.data["after"]:
            f.update(camera="folded")
        for h in self.data["press"]:
            h.update(x=267, y=599)
        self.v["before"].update(times=[], slots={})
        step = self.play()
        self.assertEqual(step["verb"], "reorder")
        self.assertEqual(step["before"]["h1"], step["after"]["h5"])
        self.assertNotIn("h1", step["after"])

    def test_same_tier_swap_needs_a_return(self):
        self.actor()
        for f in self.data["after"]:
            f["cross"][1] = [.30, 35]
        self.assertIsNone(self.result())
        for f in self.data["after"][-2:]:
            f["cross"][1] = [.94, 7]
        step = self.play()
        self.assertEqual(step["verb"], "swap")
        self.assertEqual(step["after"]["h1"], step["before"]["h5"])
        step["after"]["h1"]["gear"] = []
        with self.assertRaises(ValueError):
            bench.validate(self.q, step, 1., 3.)

    def test_stationary_copy_is_only_a_template(self):
        self.actor()
        self.book.slots["h3"] = self.book.create("A", 3)
        for side in ("before", "after"):
            self.v[side]["names"]["h3"] = dict(name="A", times=self.v[side]["times"])
            self.v[side]["slots"]["h3"] = 3
            for f in self.data[side]:
                f["hand"]["h3"] = 3
        for f in self.data["after"]:
            f.update(template=[.90, 14], control=[.98, 6])
            f["cross"][0] = [.41, 45]
        step = self.play()
        self.assertEqual(step["bench"]["result"]["template"], "h3")
        self.assertEqual(step["before"]["h3"], step["after"]["h3"])
        self.assertEqual(step["before"]["h1"], step["after"]["h5"])

    def test_same_name_needs_synchronous_motion_and_settled_portraits(self):
        self.actor("A")
        self.assertIsNone(self.result())
        for f in self.data["after"][:3]:
            f["pair"] = [.99, 4]
        self.assertIsNone(self.result())
        for f in self.data["after"][-3:]:
            f["same"] = [[.97, 6], [.96, 7]]
        step = self.play()
        self.assertEqual(step["bench"]["result"]["method"], "copies")
        self.assertNotEqual(step["ref"], step["peer"])
        self.assertEqual(step["after"]["h5"]["gear"][0]["ref"], "I1")
        self.assertEqual(step["after"]["h1"]["gear"][0]["ref"], "I2")

    def test_still_hand_is_not_a_move(self):
        self.v["after"]["slots"] = dict(h1=3)
        for f in self.data["after"]:
            f["hand"] = dict(h1=3)
            f["same"][0] = [.98, 6]
        step = self.play()
        self.assertFalse(step["applied"])
        self.assertEqual(step["basis"], "held")
        self.assertIsNone(step["dest"])
        self.assertEqual(step["before"], step["after"])

    def test_covered_badge_needs_unique_actor_and_visual_arrival(self):
        for f in self.data["before"]:
            f["hand"] = {}
        self.v["before"]["slots"] = {}
        self.assertEqual(self.result()["method"], "covered")
        self.book.slots["h6"] = self.book.create("A", 3)
        self.assertIsNone(self.result())

    def test_reject_interruption_repeated_frame_conflict_or_badge_flicker(self):
        self.assertIsNone(self.result(high=2.55))
        self.data["release"][0]["t"] = self.data["release"][1]["t"]
        self.assertIsNone(self.result())
        self.data["release"][0]["t"] = 1.9
        self.v["press"] = dict(slot="h2")
        self.assertIsNone(self.result())
        self.v.pop("press")
        self.data["after"][1]["hand"]["h2"] = 2
        self.assertIsNone(self.result())
