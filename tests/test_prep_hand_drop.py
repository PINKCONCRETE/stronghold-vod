"""Synthetic equal-cost deployments, interrupted drags and delayed shield returns."""
import json
import unittest
from copy import deepcopy

from vodpipe import prep_guard as guard
from vodpipe import prep_hand_drop as hand
from vodpipe import prep_late_outline as outline


def side(slots, start):
    return dict(times=[start, start+.1], slots=slots, names={})


def pointing(src, dest):
    return dict(press=dict(times=[1.2, 1.24, 1.28], slot=src),
                compass=dict(dest=dest, facing="右", selected="右", landed="右", agreed=True,
                             arrows=[[t, "右"] for t in (2., 2.05, 2.1)],
                             prompts=[[t, "右"] for t in (1.8, 1.84, 1.89)]))


class HandDropTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="drag", name="A", flags=[], dest="4,9", proof=dict(name_frames=4))
        self.h = dict(applied=False, dest="4,9", basis="incomplete_transition", flags=[])
        self.view = pointing("h1", "4,9")
        self.view.update(before=side({"h1": 4, "h2": 4}, 1.),
                         after=side({"h1": 4, "h2": 4, "4,9": 4}, 2.),
                         changes={"h1": dict(same=[.25, 50]), "h2": dict(same=[.95, 4])})
        self.roster = {"h1": dict(name="A", tier=4, ref="a", received="prize")}

    def detect(self):
        return hand.recover(self.q, self.view, self.roster, self.h)

    def step(self):
        result = self.detect()
        after = {"4,9": self.roster["h1"]}
        extra = {}
        if result["verb"] == "swap":
            after["h1"] = self.roster["4,9"]
            extra["peer"] = "b"
        return dict(result, ref="a", before=self.roster, after=after, evidence=self.view, **extra)

    def test_replaced_source_does_not_inherit_the_moving_ref(self):
        result = self.step()
        self.assertEqual(result["basis"], "hand_refilled")
        hand.validate(self.q, result)
        result["after"]["h1"] = self.roster["h1"]
        with self.assertRaises(ValueError):
            hand.validate(self.q, result)

    def test_refill_requires_a_verified_origin_changed_sprite_and_landing(self):
        self.roster["h1"].pop("received")
        self.assertIs(self.detect(), self.h)
        self.view["before"]["names"]["h1"] = dict(name="A", times=[1., 1.1])
        self.assertTrue(self.detect()["applied"])
        self.view["changes"]["h1"]["same"] = [.91, 5]
        self.assertIs(self.detect(), self.h)
        self.view["changes"]["h1"]["same"] = [.2, 50]
        self.view["after"]["names"]["h1"] = dict(name="A")
        self.assertIs(self.detect(), self.h)

    def test_another_origin_or_direction_blocks_deployment(self):
        self.view["compass"]["arrows"][0][1] = "下"
        self.assertIs(self.detect(), self.h)
        self.view["compass"]["arrows"][0][1] = "右"
        self.view["changes"]["h2"]["same"] = [.5, 34]
        self.assertIs(self.detect(), self.h)

    def test_exchange_with_a_readable_peer(self):
        self.view["before"]["slots"]["4,9"] = 4
        self.h.update(basis="unconfirmed_swap", origin="h1")
        self.view["changes"]["4,9"] = dict(same=[.31, 43])
        self.roster["4,9"] = dict(name="B", tier=4, ref="b")
        self.view.pop("press")
        self.assertIs(self.detect(), self.h)
        self.view["before"]["names"]["4,9"] = dict(name="B", times=[1., 1.1])
        self.assertEqual(self.detect()["other"], "B")
        hand.validate(self.q, self.step())
        self.view["after"]["names"]["h1"] = dict(name="C")
        self.assertIs(self.detect(), self.h)


class OutlineTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="drag", name="A", t_s=2., proof=dict(name_frames=3, drag_start=1.4), flags=[])
        self.view = pointing("3,10", None)
        self.view.update(before=side({"3,10": 1}, 1.), after=side({"3,11": 1}, 2.2))
        self.view["before"]["names"]["3,10"] = dict(name="A", times=[1., 1.1])
        self.samples = [dict(t=t, slot="3,11", corners=[[.46, .10, 0, 0] for _ in range(4)])
                        for t in (1.8, 1.84, 1.88, 1.92)]
        self.samples[-1]["corners"][2][1] = .78

    def confirm(self):
        return outline.confirm(self.q, self.view, self.samples)

    def test_one_direction_vote_only_confirms_the_tile(self):
        cue = self.confirm()
        self.assertEqual(cue["dest"], "3,11")
        self.assertIsNone(cue["facing"])
        self.view.update(compass=cue, late_outline=self.samples)
        step = dict(evidence=self.view, applied=True, flags=["rechecked_outline"], origin="3,10", dest="3,11",
                    name="A", ref="one", after={"3,11": dict(ref="one")})
        outline.validate(self.q, json.loads(json.dumps(step)))
        with self.assertRaises(ValueError):
            outline.validate(self.q, dict(step, facing="右"))

    def test_weak_vertex_requires_registered_corners_and_a_selection(self):
        for s in self.samples:
            s["corners"][1][0] = .36
        self.assertTrue(self.confirm())
        self.samples[-1]["corners"][2][1] = .10
        self.assertIsNone(self.confirm())
        self.samples[-1]["corners"][2][1] = .78
        for s in self.samples:
            s["corners"][2][2] = 10
        self.assertIsNone(self.confirm())

    def test_other_arrival_different_tile_or_late_frames_are_not_proof(self):
        self.view["after"]["slots"]["3,9"] = 1
        self.assertIsNone(self.confirm())
        del self.view["after"]["slots"]["3,9"]
        self.samples[0]["slot"] = "2,11"
        self.assertIsNone(self.confirm())
        self.samples[0]["slot"] = "3,11"
        self.samples[-1]["t"] = 2.1
        self.assertIsNone(self.confirm())


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(action="drag", name="涤火杰西卡", dest="3,10", t_s=2.,
                      flags=["aim_conflict"], proof=dict(name_frames=4, drag_start=1.4))
        self.view = pointing("3,12", "3,10")
        self.view.update(before=side({"3,12": 4, "4,12": 4}, 1.), after=side({"h9": 4}, 2.2))
        self.roster = {"3,12": dict(name=self.q["name"], ref="A", tier=4)}
        self.p = dict(applied=False, basis="aim_conflict", dest="3,10", name=self.q["name"])
        def marks(slot, times, y=450):
            return [dict(slot=slot, t=t, x=500, y=y, size=25, score=.91, flip=False) for t in times]
        late = [2.63, 2.67, 2.71, 2.75]
        self.obs = dict(before=marks("4,12", [1., 1.1]),
                        after=marks("h9", [2.2, 2.3], y=442)+marks("h9", late),
                        arrival=[dict(slot="3,10", t=t, tier=4, score=.96, high=False, x=500) for t in [2.2]+late])

    def decide(self):
        return guard.decide(self.q, self.p, self.view, self.roster, self.obs)

    def test_only_concurrent_late_shield_and_plaque_count(self):
        h = self.decide()
        self.assertEqual([s["t"] for s in h["arrival"]], [2.63, 2.67, 2.71, 2.75])
        step = dict(guard=h, applied=True, basis="shield_recall", verb="move", origin="3,12",
                    name=self.q["name"], facing="右", ref="A", dest="3,10",
                    evidence=self.view, before=self.roster, after={"3,10": self.roster["3,12"]})
        self.assertEqual(guard.validate(self.q, step, .5, 3.)[-1][1], 2.75)
        invalid = deepcopy(step)
        invalid["guard"]["arrival"][-1]["t"] = 2.93
        with self.assertRaises(ValueError):
            guard.validate(self.q, invalid, .5, 3.)

    def test_a_cost_plate_without_simultaneous_shield_is_inconclusive(self):
        self.obs["after"] = self.obs["after"][:2]
        self.assertIsNone(self.decide())

    def test_conflicting_name_or_additional_disappearance_blocks_recall(self):
        self.view["before"]["slots"]["4,11"] = 4
        self.assertIsNone(self.decide())
        del self.view["before"]["slots"]["4,11"]
        self.view["after"]["names"]["h9"] = dict(name="operator")
        self.assertIsNone(self.decide())
