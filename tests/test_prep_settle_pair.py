"""Delayed exchanges when the two sprites emerge at different times."""
from copy import deepcopy
import unittest

from vodpipe import prep_settled


class PairTests(unittest.TestCase):
    def setUp(self):
        self.a = {"h2": 4, "h3": 4}
        self.b = dict(self.a, h0=2)
        self.slots = {"h2": dict(ref="2", name="B", tier=4),
                      "h3": dict(ref="3", name="A", tier=4)}
        sample = lambda name: dict(name=name, times=[.7, .8])
        self.v = dict(before=dict(times=[.7, .8], slots=self.a, names={"h2": sample("B"), "h3": sample("A")}),
                      after=dict(times=[1.75, 1.84], slots=self.b, names={}),
                      changes={s: dict(same=[.33, 55]) for s in self.a},
                      press=dict(slot="h3", times=[.78, .84, .90]),
                      compass=dict(dest=None, agreed=False, conflict=False))
        self.q = dict(action="drag", proof=dict(drag_start=1., aim_frames=0), flags=[], name=None,
                      origin=None, dest=None, t_s=1.6)
        self.path = dict(applied=False, basis="missing_name", origin=None, dest=None, flags=[])

        def image(t, **data):
            poses = {k: dict(t=t, top=name, passed=True, score=.80, gap=.16) for k, name in data.items()}
            return dict(t=t, ranks=self.b.copy(), poses=poses)

        self.shots = dict(before=[image(.7, h3="A"), image(.8, h3="A")],
                          after=[image(2., h2="A"), image(2.1, h2="A", h3="B"), image(2.2, h3="B")])

    def run_check(self):
        return prep_settled.confirm(self.q, self.v, self.slots, self.path, self.shots)

    def crossed(self):
        del self.b["h0"]
        del self.v["before"]["names"]["h2"]
        self.v["changes"]["h3"]["cross"] = {"h2": [.9, 16]}
        self.v["changes"]["h2"]["cross"] = {"h3": [.89, 18]}
        self.slots["h2"]["received"] = "earlier-purchase"
        for side, key, times in (("before", "h3", [.7, .8, .9]), ("after", "h2", [2., 2.1, 2.2])):
            self.shots[side] = [
                dict(t=t, ranks=self.a.copy(), poses={key: dict(t=t, top="A", score=.76, gap=.21, passed=True)})
                for t in times
            ]

    def test_crossed_sprites_and_followed_actor_preserve_unread_peer(self):
        self.crossed()
        v = self.run_check()
        self.assertEqual((v["origin"], v["dest"], v["other"]), ("h3", "h2", "B"))
        self.assertEqual(v["settled"]["method"], "reserve_cross")
        self.assertIn("peer_from_queue", v["flags"])
        for k in ("h2", "h3"):
            other = self.v["changes"][k].pop("cross")
            self.assertFalse(self.run_check()["applied"])
            self.v["changes"][k]["cross"] = other
        del self.slots["h2"]["received"]
        self.assertFalse(self.run_check()["applied"])

    def test_crossed_sprites_alone_cannot_overrule_missing_or_contradictory_poses(self):
        self.crossed()
        for side in ("before", "after"):
            last = self.shots[side].pop()
            self.assertFalse(self.run_check()["applied"])
            self.shots[side].append(last)
        h = self.shots["after"][1]["poses"]
        h["h3"] = dict(h["h2"], top="D")
        self.assertFalse(self.run_check()["applied"])
        del h["h3"]
        self.b["h0"] = 4
        self.assertFalse(self.run_check()["applied"])

    def test_dual_match_can_outlast_a_neighbouring_badge_change(self):
        result = self.run_check()
        self.assertEqual(result["settled"]["method"], "reciprocal_poses")
        self.assertEqual((result["origin"], result["dest"], result["other"]), ("h3", "h2", "B"))
        self.assertIsNone(result["facing"])
        self.b["h1"] = 3
        self.assertFalse(self.run_check()["applied"])

    def test_no_conflicting_peer_duplicate_or_ambiguous_press(self):
        self.slots["h2"]["name"] = "A"
        self.assertFalse(self.run_check()["applied"])
        self.slots["h2"]["name"] = "B"
        self.shots["after"][0]["poses"]["h3"] = dict(t=2., top="C", passed=True, score=.79, gap=.2)
        self.assertFalse(self.run_check()["applied"])
        del self.shots["after"][0]["poses"]["h3"]
        self.v["press"]["slot"] = "h0"
        self.assertFalse(self.run_check()["applied"])

    def test_no_one_sided_or_disjoint_pose_swap(self):
        for side in ("before", "after"):
            restored = deepcopy(self.shots)
            self.shots[side] = self.shots[side][:1]*3
            self.assertFalse(self.run_check()["applied"])
            self.shots = restored
        last = deepcopy(self.shots["after"][-1])
        last["t"] = last["poses"]["h3"]["t"] = 2.3
        self.shots["after"].append(last)
        del self.shots["after"][1]["poses"]["h3"]
        self.assertFalse(self.run_check()["applied"])
