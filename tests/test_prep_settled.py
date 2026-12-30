from copy import deepcopy
import unittest

from vodpipe import prep_guard, prep_guard_cover, prep_overflow, prep_settled


def card(ref, name, tier=4):
    return dict(ref=ref, name=name, tier=tier)


def shot(t, ranks, names, *, red=False):
    poses = {k: dict(t=t, top=name, score=.81, gap=.18, passed=True) for k, name in names.items()}
    return dict(t=t, ranks=ranks.copy(), poses=poses, overflow=red)


def arm(t, slot):
    return dict(slot=slot, t=t, score=.95, flip=False, x=450, y=465, size=24)


class SettlementTests(unittest.TestCase):
    def setUp(self):
        s, d = self.s, self.d = "4,11", "5,12"
        self.cards = {s: card("one", "A"), d: card("two", "B")}
        a = {s: 4, d: 4, "h1": 2}
        self.view = dict(before=dict(times=[1.1, 1.2], slots=a, names={s: dict(name="A", times=[1.1, 1.2])}),
                         after=dict(times=[2.2, 2.3], slots=a.copy(), names={}),
                         press=dict(slot=s, times=[1.2, 1.3, 1.4]),
                         changes={s: dict(same=[.38, 43]), d: dict(same=[.25, 52])},
                         compass=dict(agreed=True, dest=d, selected="左", landed="左", facing="左",
                                      arrows=[[t, "左"] for t in (2.2, 2.3, 2.4)],
                                      prompts=[[t, "左"] for t in (1.8, 1.9, 2.)], conflict=False))
        self.q = dict(action="drag", name="A", t_s=2., flags=["unchanged_or_obscured"],
                      proof=dict(name_frames=3, aim_frames=2, drag_start=1.5), origin=None, dest=d)
        self.path = dict(name="A", applied=False, basis="unconfirmed_swap", origin=s, dest=d, flags=[])
        self.data = dict(before=[shot(t, a, {s: "A"}) for t in (1.1, 1.2, 1.3)],
                         after=[shot(t, a, {d: "A", s: "B"}) for t in (2.4, 2.5, 2.6)])

    def confirm(self):
        return prep_settled.confirm(self.q, self.view, self.cards, self.path, self.data)

    def test_two_distinct_names_can_trade_places_but_a_repeated_frame_is_not_a_vote(self):
        result = self.confirm()
        self.assertEqual((result["basis"], result["other"], result["verb"]), ("settled_swap", "B", "swap"))
        p = self.data["after"][0]["poses"][self.s]
        p["top"] = "X"
        self.assertFalse(self.confirm()["applied"])
        p["top"] = "B"
        self.view["compass"]["conflict"] = True
        self.assertFalse(self.confirm()["applied"])
        self.view["compass"]["conflict"] = False
        self.data["after"] = self.data["after"][:1]*3
        self.assertFalse(self.confirm()["applied"])

    def test_flickering_hand_badge_must_return_during_both_pose_hits(self):
        self.view["after"]["slots"].pop("h1")
        self.assertTrue(self.confirm()["applied"])
        self.data["after"][0]["ranks"].pop("h1")
        self.assertFalse(self.confirm()["applied"])

    def test_only_one_clear_pose_of_dragged_card_needs_separate_peer_and_aim(self):
        for i in (0, 2):
            self.data["after"][i]["poses"][self.d].update(score=.51, gap=.08, passed=False)
        self.assertEqual(self.confirm()["settled"]["method"], "peer_pose")
        self.view["compass"]["agreed"] = False
        self.assertFalse(self.confirm()["applied"])

    def test_tracked_peer_needs_an_independent_landing_and_unchanged_neighbour(self):
        self.view["before"]["names"][self.d] = dict(name="B", times=[1.1, 1.2])
        self.view["after"]["names"][self.s] = dict(name="B", times=[2.3])
        for side in ("before", "after"):
            self.view[side]["slots"]["6,12"] = 4
            self.view[side]["names"]["6,12"] = dict(name="C", times=self.view[side]["times"])
        self.view["changes"]["6,12"] = dict(same=[.6, 18])
        for f in self.data["after"]:
            f["poses"].pop(self.d)
        self.assertEqual(self.confirm()["settled"]["method"], "peer_tracked")
        self.view["after"]["names"]["6,12"]["name"] = "D"
        self.assertFalse(self.confirm()["applied"])

    def test_two_possible_shield_owners_do_not_create_a_peer_or_a_facing(self):
        s, d = self.s, self.d
        self.path.update(basis="aim_conflict")
        self.q["proof"].update(left=[s], right=["h3"])
        self.q.update(origin=s, flags=["aim_conflict"])
        self.cards.pop(d)
        a, b = (self.view[k]["slots"] for k in ("before", "after"))
        for k in ("4,12", "6,12"):
            self.cards[k] = card(k, "涤火杰西卡")
            a[k] = b[k] = 4
        b["h3"] = b.pop(s)
        self.view["compass"].update(agreed=False, landed=None)
        for f in self.data["after"]:
            f.update(shield=arm(f["t"], "h3"), ranks=b, poses={d: f["poses"][d]})
        result = self.confirm()
        self.assertEqual(result["settled"]["plan"]["adjacent"], ["4,12", "6,12"])
        self.assertIsNone(result["facing"])
        self.assertIsNone(result["other"])
        self.assertNotIn("return_to", result)
        self.cards[d] = card("two", "B")
        self.assertFalse(self.confirm()["applied"])
        self.cards.pop(d)
        self.data["after"][0]["shield"]["score"] = .88
        self.assertFalse(self.confirm()["applied"])

    def overflow(self):
        s, d = self.s, self.d
        self.cards[d]["tier"] = 5
        self.q.update(action="move", origin=s, flags=[])
        self.path.update(basis="concurrent")
        a = {**{"h"+str(i): 4 for i in range(10)}, s: 4, d: 5}
        b = dict(a)
        b[d] = b.pop(s)
        self.view["before"]["slots"] = a
        self.view["after"]["slots"] = b
        for f in self.data["after"]:
            f.update(overflow=True, poses={d: f["poses"][d]}, ranks=b, shields=[arm(f["t"], "h2")])
        return self.confirm()

    def test_overflow_all_ten_badges_and_a_new_warning_are_both_required(self):
        self.assertEqual(self.overflow()["basis"], "overflow_move")
        self.data["before"][0]["overflow"] = True
        self.assertFalse(self.confirm()["applied"])
        self.data["before"][0]["overflow"] = False
        self.view["before"]["slots"].pop("h9")
        self.assertFalse(self.confirm()["applied"])

    def test_delay_cannot_use_the_next_drag(self):
        move = self.overflow()
        step = dict(move, before=self.cards, after={self.d: dict(self.cards[self.s], facing="左")},
                    ref="one", evidence=self.view)
        with self.assertRaises(ValueError):
            prep_settled.validate(self.q, step, 1., 2.5)

    def test_return_preserves_only_a_single_known_displaced_card(self):
        move = self.overflow()
        d = self.d
        a = self.view["after"]["slots"]
        a["6,11"], a["h1"] = 4, 2
        b = {**a, "6,11": 2, "h1": 4, "h2": 5}
        e = dict(move, t_s=2., id="overflow", before=self.cards, after={d: self.cards[self.s]}, evidence=self.view)
        def side(slots, t):
            return dict(slots=slots, times=[t, t+.1], names={})
        x = dict(id="swap", t_s=3., basis="reciprocal_extra", verb="swap", applied=True, origin="h1",
                 dest="6,11", other="涤火杰西卡", peer="owner", before={}, after={},
                 evidence=dict(before=side(a, 2.7), after=side(b, 3.2)))
        slots = {"h1": card("owner", x["other"])}
        step = dict(applied=False, basis="missing_destination", origin="h1", name=x["other"])
        v = dict(before=side(b, 3.4), after=side(b, 3.8))
        v["after"]["names"]["h2"] = dict(name="B", times=v["after"]["times"])
        def recover():
            return prep_overflow.recover([e, x], "drag", step, v, slots)
        self.assertEqual(recover()["ref"], "two")
        slots["h4"] = card("duplicate", "B", 5)
        self.assertIsNone(recover())
        slots.pop("h4")
        e["settled"]["after"].pop()
        self.assertIsNone(recover())


class ShieldTests(unittest.TestCase):
    def test_blocked_crest_requires_both_top_crops_and_health_strip_to_switch(self):
        src, dest = "1,12", "2,12"
        plan = dict(owner=src, source=dest)
        def patch(s, x, dark):
            return dict(slot=s, x=x, rank=4, texture=28., dark=dark, high=False, score=.91)
        a = [dict(patch(dest, 390, .01), t=t, owner=patch(src, 325, .41)) for t in (1., 1.1, 1.2)]
        b = [dict(patch(src, 325, .01), t=t, owner=patch(dest, 390, .41)) for t in (2.4, 2.5, 2.6)]
        cross = [dict(before=x["t"], after=y["t"], owner=[.91, 15], shield=[.95, 11],
                      same=[[.3, 40], [.27, 38]]) for y in b for x in a]
        samples = dict(before=a, after=b, cross=cross)
        self.assertTrue(prep_guard_cover.consistent(plan, samples))
        for key, value in (("dark", .45), ("x", 344), ("score", .5), ("rank", 3)):
            bad = deepcopy(samples)
            bad["after"][0][key] = value
            self.assertFalse(prep_guard_cover.consistent(plan, bad))
        self.assertFalse(prep_guard_cover.consistent(plan, dict(samples, cross=cross[:-1])))
        for v in cross:
            v["owner"] = [.72, 18]
        self.assertFalse(prep_guard_cover.consistent(plan, samples))

    def test_shield_recall_during_owner_exchange_requires_prior_direction_and_paired_ref(self):
        s, d = "5,12", "6,11"
        cards = {s: card("one", "A"), d: card("two", "涤火杰西卡")}
        q = dict(action="drag", name="A", dest=d, t_s=2., flags=["aim_conflict"],
                 proof=dict(drag_start=1.5, name_frames=3, aim_frames=2, left=[], right=["h3"]))
        before = dict(times=[1.1, 1.2], slots={s: 4, d: 4}, names={d: dict(name=cards[d]["name"], times=[1.1, 1.2])})
        after = dict(times=[2.2, 2.3], slots={s: 4, d: 4, "h3": 4}, names={})
        view = dict(before=before, after=after, press=dict(slot=s, times=[1.2, 1.3, 1.4]),
                    compass=dict(dest=d, agreed=True, conflict=False, prior=[[1.1, "下"]], landed="左",
                                 facing="左", arrows=[[t, "左"] for t in (2.2, 2.3, 2.4)]),
                    changes={k: dict(same=[.4, 40]) for k in (s, d)})
        path = dict(name="A", applied=False, dest=d, basis="aim_conflict")
        obs = dict(before=[arm(t, "6,10") for t in (1., 1.1, 1.2)], after=[arm(t, "h3") for t in (2.3, 2.4, 2.5)])
        hit = prep_guard.decide(q, path, view, cards, obs)
        step = dict(path, basis="shield_swap", guard=hit, ref="one", peer="two", other=cards[d]["name"],
                    facing="左", origin=s, verb="swap", applied=True, before=cards, after={d: cards[s], s: cards[d]},
                    evidence=view)
        self.assertTrue(prep_guard.validate(q, step, .5, 3.))
        with self.assertRaises(ValueError):
            prep_guard.validate(q, dict(step, peer="one"), .5, 3.)
        view["compass"]["prior"].append([1.2, "上"])
        self.assertIsNone(prep_guard.decide(q, path, view, cards, obs))
