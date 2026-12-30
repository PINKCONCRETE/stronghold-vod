import unittest
from copy import deepcopy

import numpy as np

from vodpipe import prep_grid as grid
from vodpipe import prep_guard as guard


class GeometryTests(unittest.TestCase):
    def test_rear_row_needs_two_left_anchors_and_one_uncontested_reading(self):
        f = dict(mode="shop", layout=292, slots={"h0": [2, 202, .93, False]})
        hits = [(340, 5, .9, False), (403, 3, .81, False)]
        self.assertEqual(set(grid.fill(f, hits)), {"1,12", "2,12"})
        self.assertFalse(grid.fill(dict(f, layout=543), hits))
        self.assertFalse(grid.fill(dict(f, layout=None), hits))
        self.assertFalse(grid.fill(dict(f, mode="zoom"), hits))
        self.assertFalse(grid.fill(dict(f, slots={"h0": [2, 232, .93, False]}), hits))
        self.assertEqual(set(grid.fill(f, hits+[(341, 4, .96, True)])), {"2,12"})
        f["slots"]["1,12"] = [3, 340, .82, True]
        self.assertNotIn("1,12", grid.fill(f, hits))
        self.assertFalse(grid.fill(f, [(403, 3, .71, False)]))


class ShieldTests(unittest.TestCase):
    @staticmethod
    def event():
        q = dict(action="move", name="A", flags=[], t_s=2., proof=dict(name_frames=4, drag_start=1.6))
        src, dest, owner = "3,12", "3,11", "2,11"
        slots = {src: dict(name="A", tier=6, ref="C1"), owner: dict(name="涤火杰西卡", tier=4, ref="C2")}
        view = dict(before=dict(slots={owner: 4, src: 6, dest: 4}, names={}, times=[1.2, 1.4]),
                    after=dict(slots={owner: 4, dest: 6}, names={}, times=[2.2, 2.4]),
                    compass=dict(dest=dest, conflict=False, agreed=True, facing="左"))
        path = dict(origin=src, dest=dest, applied=False, basis="concurrent", name=q["name"])
        obs = dict(before=[dict(slot=dest, t=t, score=.9, flip=True, size=20, x=480, y=236)
                           for t in (1., 1.1, 1.3)], after=[])
        return q, path, view, slots, obs

    def test_unnamed_shield_leaves_the_board_without_fabricating_a_peer(self):
        q, path, view, slots, obs = self.event()
        hit = guard.decide(q, path, view, slots, obs)
        self.assertIsNone(hit["result"])
        self.assertEqual(hit["owner_ref"], "C2")
        step = dict(path, applied=True, guard=hit, evidence=view, before=slots,
                    basis="shield_contact", verb="move")
        self.assertEqual(guard.validate(q, step, .2, 3.), [["原格盾牌", 1.3]])
        with self.assertRaises(ValueError):
            guard.validate(q, step, 1.05, 3.)
        with self.assertRaises(ValueError):
            guard.validate(q, dict(step, peer="C3"), .2, 3.)

    def test_cost_or_an_unrelated_owner_is_not_enough(self):
        q, path, view, slots, obs = self.event()
        self.assertIsNone(guard.decide(q, path, view, slots, dict(obs, before=obs["before"][:1])))
        rival = {**slots, "3,11": dict(name="B", tier=4, ref="C3")}
        self.assertIsNone(guard.decide(q, path, view, rival, obs))
        self.assertIsNone(guard.decide(q, path, view, {"3,12": slots["3,12"]}, obs))
        alternate = deepcopy(view)
        alternate["after"]["slots"]["6,11"] = 3
        self.assertIsNone(guard.decide(q, path, alternate, slots, obs))
        view["compass"]["conflict"] = True
        self.assertIsNone(guard.decide(q, path, view, slots, obs))

    def test_missing_title_requires_pose_and_explicit_sustained_aim(self):
        q, path, view, slots, obs = self.event()
        src, dest = path["origin"], path["dest"]
        q.update(origin=src, dest=dest, name=None)
        view["press"] = dict(slot=src, times=[1.35, 1.4, 1.5])
        view["before"]["names"][src] = dict(name="A", times=[1.2, 1.4])
        view["compass"].update(selected="左", prompts=[[t, "左"] for t in (1.7, 1.8, 1.9)])
        self.assertEqual(guard.decide(q, path, view, slots, obs)["source"], dest)
        view["compass"]["prompts"][1][1] = "右"
        self.assertIsNone(guard.decide(q, path, view, slots, obs))

    def test_owner_swap_requires_shield_at_both_ends_and_no_invented_facing(self):
        q, path, view, slots, obs = self.event()
        src, dest = path["origin"], path["dest"]
        slots = {src: slots["2,11"]}
        path.update(name=slots[src]["name"], basis="unconfirmed_swap")
        q.update(name=path["name"], dest=dest, action="drag")
        view["press"] = dict(slot=src, times=[1.35, 1.4, 1.5])
        view["before"]["names"][src] = dict(name=q["name"], times=[1.2, 1.4])
        view["before"]["slots"] = view["after"]["slots"] = {src: 4, dest: 4}
        view["compass"].update(agreed=False, facing=None, prompts=[[1.9, "右"]])
        self.assertIsNone(guard.decide(q, path, view, slots, obs))
        obs["after"] = [dict(obs["before"][0], slot=src, t=t, score=.94) for t in (2.2, 2.3, 2.4)]
        self.assertEqual(guard.decide(q, path, view, slots, obs)["result"], src)
        self.assertIsNone(view["compass"]["facing"])
        obs["before"] = [dict(obs["before"][0], t=t, score=.76) for t in (.9, 1., 1.1, 1.2, 1.3)]
        self.assertIsNone(guard.decide(q, path, view, slots, obs))
        view["compass"].update(agreed=True, facing="右")
        self.assertTrue(guard.decide(q, path, view, slots, obs)["partly_hidden"])
        obs["before"][2]["x"] += 3
        self.assertIsNone(guard.decide(q, path, view, slots, obs))

    def test_displaced_shield_needs_a_matching_destination(self):
        q, path, view, slots, obs = self.event()
        path.update(basis="displaced", applied=True, return_to="h2")
        view["after"]["slots"]["h2"] = 4
        self.assertIsNone(guard.decide(q, path, view, slots, obs))
        obs["after"] = [dict(v, t=v["t"]+1.1, slot="h2") for v in obs["before"]]
        self.assertEqual(guard.decide(q, path, view, slots, obs)["result"], "h2")

    def test_mirror_match_uses_only_the_plaque_neighborhood(self):
        rng = np.random.default_rng(17)
        gray = rng.integers(0, 30, (720, 1280), dtype=np.uint8)
        icon = rng.integers(0, 255, (22, 24), dtype=np.uint8)
        gray[218:240, 474:498] = icon[:, ::-1]
        hit = guard.score(gray, "3,11", [4, 461, .9, False], icon)
        self.assertTrue(hit["flip"])
        self.assertGreater(hit["score"], .98)
        self.assertLess(guard.score(gray, "4,11", [4, 526, .9, False], icon)["score"], .5)
