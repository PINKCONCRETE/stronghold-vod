from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from vodpipe import prep_shield_route as route
from vodpipe.prep_inventory import Inventory


class ShieldRouteTests(TestCase):
    def setUp(self):
        self.src, self.dest, self.owner = "7,10", "8,11", "7,11"
        self.slots = {self.src: dict(name="A", ref="A1", tier=4, elite=True, gear=[{"name": "tool"}]),
                      self.owner: dict(name=route.OWNER, ref="J1", tier=4)}
        tiers = {s: 4 for s in (self.src, self.dest, self.owner)}
        self.q = dict(action="drag", name="A", t_s=4., proof=dict(drag_start=3.5, name_frames=6), flags=[])
        self.view = dict(before=dict(slots=tiers.copy(), times=[3.1, 3.3], names={}),
                         after=dict(slots=tiers.copy(), times=[4.2, 4.35], names={}),
                         changes={s: dict(same=[.30, 48]) for s in tiers},
                         press=dict(slot=self.src, times=[3.2, 3.24, 3.28, 3.32]),
                         compass=dict(dest=self.dest, outline=[3.7, 3.8, 3.9], conflict=False,
                                      prompts=[[3.83, "右"], [3.87, "右"]], selected="右", facing="右"))
        self.path = dict(applied=False, basis="unconfirmed_swap", flags=[])

    def samples(self):
        p = route.plan(self.q, self.view, self.slots)
        data = dict(before=[], after=[])
        for key, ts, unit, shield in (("before", (3.15, 3.2, 3.25, 3.3), p["src"], p["source"]),
                                      ("after", (4.4, 4.45, 4.5, 4.55), p["dest"], p["result"])):
            for t in ts:
                h = dict(top=p["name"], passed=True, t=t, score=.82, gap=.2)
                f = dict(t=t, poses={unit: h}, ranks=self.view[key]["slots"].copy())
                if shield:
                    f["emblem"] = dict(t=t, slot=shield, part="full" if shield.startswith("h") else "top",
                                       score=.89, full=.56, x=720, y=303, size=21, flip=False)
                data[key].append(f)
        return data

    def result(self, samples=None):
        reader = Mock()
        reader.read.return_value = samples or self.samples()
        return route.inspect(reader, {}, self.q, self.view, self.slots, self.path, 3., 5.)

    def replay(self):
        book = Inventory(1, {"A": 4, route.OWNER: 4}, {})
        book.slots = deepcopy(self.slots)
        moved = self.result()
        book.transfer(moved, self.view, 4.)
        step = dict(moved, before=self.slots, after=book.freeze(), evidence=self.view)
        self.assertTrue(route.validate(self.q, step, 3., 5.))
        return step

    def test_only_operator_is_transferred(self):
        step = self.replay()
        self.assertEqual((step["basis"], step["ref"]), ("shield_cross", "A1"))
        self.assertEqual(step["after"][self.dest]["gear"], [{"name": "tool"}])
        self.assertNotIn(self.src, step["after"])
        self.assertNotIn("peer", step)
        step["guard"]["current"].pop()
        with self.assertRaises(ValueError):
            route.validate(self.q, step, 3., 5.)

    def test_hand_return_with_unknown_facing(self):
        self.source_to_hand()
        self.slots[self.src]["tier"] = 3
        self.view["before"]["slots"][self.src] = self.view["after"]["slots"][self.dest] = 3
        self.view["compass"].update(conflict=True, landed="上", facing=None)
        proof = self.result()
        self.assertEqual((proof["basis"], proof["guard"]["result"]), ("shield_hand", "h3"))
        self.assertIsNone(proof["facing"])
        self.slots["h3"] = dict(name="B", ref="B1", tier=4)
        self.assertIsNone(route.plan(self.q, self.view, self.slots))

    def source_to_hand(self):
        self.q.update(action="move", origin=self.src, dest=self.dest)
        self.view["after"]["slots"].pop(self.src)
        self.view["after"]["slots"]["h3"] = 4
        self.path["basis"] = "concurrent"

    def test_grant_requires_new_instance_and_separate_duplicate(self):
        self.q.update(name=route.OWNER)
        self.path["basis"] = "incomplete_transition"
        self.view["press"]["slot"] = "h2"
        self.view["compass"].update(landed="右", arrows=[[4.2, "右"]]*3)
        self.view["changes"]["h2"] = dict(same=[.2, 62])
        self.view["changes"][self.owner] = dict(same=[.93, 7])
        for side in ("before", "after"):
            self.view[side]["names"][self.owner] = {"name": route.OWNER}
            self.view[side]["slots"]["h2"] = 4
        del self.view["before"]["slots"][self.dest]
        self.slots["h2"] = dict(ref="J2", name=route.OWNER, tier=4)
        self.assertIsNone(route.plan(self.q, self.view, self.slots))
        self.slots["h2"]["received"] = "buy"
        step = self.replay()
        self.assertEqual((step["verb"], step["ref"]), ("deploy", "J2"))
        self.assertEqual(step["after"][self.owner]["ref"], "J1")
        self.view["after"]["names"].clear()
        self.assertIsNone(route.plan(self.q, self.view, self.slots))

    def test_occlusion_has_to_be_stable_and_simultaneous(self):
        for change in ("part", "pose", "late", "adjacent", "badge", "other", "full"):
            data = self.samples()
            for f in data["after"][:2]:
                if change == "part":
                    f["emblem"]["part"] = "bottom"
                elif change == "pose":
                    f["poses"] = {}
                elif change == "late":
                    f["t"] = 5.
                elif change == "adjacent":
                    del f["ranks"][self.owner]
                elif change == "badge":
                    f["emblem"]["score"] = .72
                elif change == "other":
                    f["poses"][self.dest]["top"] = "B"
                elif change == "full":
                    f["emblem"]["full"] = .36
            self.assertIs(self.result(data), self.path, change)

    def test_deny_other_operators_and_second_owner(self):
        self.slots[self.dest] = dict(ref="B1", name="B", tier=4)
        self.assertIsNone(route.plan(self.q, self.view, self.slots))
        del self.slots[self.dest]
        self.slots["8,10"] = dict(ref="J2", name=route.OWNER, tier=4)
        for key in ("before", "after"):
            self.view[key]["slots"]["8,10"] = 4
        self.assertIsNone(route.plan(self.q, self.view, self.slots))
