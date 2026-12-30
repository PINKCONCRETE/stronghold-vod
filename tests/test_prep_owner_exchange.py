"""Only a verified exchange can repair a conflicting aim onto the owner's shield."""
import unittest

from vodpipe import prep_guard as guard


class OwnerExchangeTests(unittest.TestCase):
    def setUp(self):
        name = "涤火杰西卡"
        a, b = "6,12", "7,12"
        self.q = dict(action="drag", name=name, origin=None, dest=b, t_s=2.,
                      proof=dict(drag_start=1.6, name_frames=4))
        self.slots = {a: dict(name=name, tier=4, ref="C1"), "6,10": dict(name=name, tier=4, ref="C2")}
        self.view = dict(before=dict(slots={a: 4, b: 4}, names={a: dict(name=name, times=[1.2, 1.4])},
                                     times=[1.2, 1.4]),
                         after=dict(slots={a: 4, b: 4}, names={b: dict(name=name, times=[2.4])},
                                    times=[2.2, 2.4]),
                         press=dict(slot=a, times=[1.32, 1.4, 1.49]),
                         compass=dict(dest=b, selected="右", landed="右", facing="右", agreed=True, conflict=False,
                                      prompts=[[1.93, "右"], [1.97, "右"]],
                                      arrows=[[2.1, "右"], [2.2, "右"], [2.3, "右"]]))
        self.path = dict(applied=False, name=name, origin=None, dest=b, basis="aim_conflict")
        sample = dict(score=.92, flip=False, size=21, x=561, y=177)
        self.obs = dict(before=[dict(sample, slot=b, t=t) for t in (1., 1.1, 1.3)],
                        after=[dict(sample, slot=a, t=t) for t in (2.32, 2.45, 2.54)])

    def hit(self):
        return guard.decide(self.q, self.path, self.view, self.slots, self.obs)

    def test_two_identical_providers_and_opposing_shield_sightings(self):
        hit = self.hit()
        self.assertEqual(hit["owner_ref"], "C1")
        self.assertTrue(hit["owner_exchange"])
        step = dict(self.path, applied=True, name=self.q["name"], verb="move", basis="shield_contact",
                    ref="C1", facing="右", guard=hit, evidence=self.view, origin="6,12",
                    before=self.slots, after={"7,12": self.slots["6,12"]})
        self.assertEqual(len(guard.validate(self.q, step, .6, 3.)), 2)
        with self.assertRaises(ValueError):
            guard.validate(self.q, dict(step, ref="C2"), .6, 3.)

    def test_disagreement_or_sliding_shield_does_not_move_owner(self):
        self.view["compass"]["landed"] = "下"
        self.assertIsNone(self.hit())
        self.view["compass"]["landed"] = "右"
        self.obs["after"][0]["t"] = 2.2
        self.assertIsNone(self.hit())
