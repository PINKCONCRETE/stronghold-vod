import unittest

import numpy as np

from vodpipe import prep_pose_title as paired, prep_settle_hand, prep_titles


def pose(name, t):
    return dict(name=name, times=[t, t+.1])


def side(t, slots, **names):
    return dict(times=[t, t+.1], names={k: pose(n, t) for k, n in names.items()}, slots=slots)


def compass(dst):
    return dict(dest=dst, selected="右", landed="右", facing="右", agreed=True, conflict=False,
                prompts=[[t, "右"] for t in (3.85, 3.9, 3.95)], arrows=[[t, "右"] for t in (4.1, 4.2, 4.3)])


class TitleSourceTests(unittest.TestCase):
    def setUp(self):
        s, d = "1,9", "2,9"
        self.cards = {s: dict(name="A", tier=4, ref="c1"), d: dict(name="B", tier=4, ref="c2")}
        self.prev = dict(id="x", action="move", name=None, t_s=2., origin="h0", dest=s, verb="deploy",
                         proof=dict(drag_start=1.5, left=["h0"], right=[s], name_frames=0), flags=[])
        self.q = dict(id="y", action="drag", name=None, t_s=4., origin=None, dest=d,
                      proof=dict(drag_start=3.4, name_frames=0, left=[], right=[], aim_frames=1), flags=[])
        ranks = {s: 4, d: 4, "h1": 4}
        self.old = dict(before=side(1., {"h0": 4, "h1": 4, d: 4}, h0="A"), after=side(2.1, ranks))
        self.v = dict(before=side(3., ranks, **{s: "A"}), after=side(4.2, ranks), compass=compass(d),
                      changes={s: dict(same=[.38, 41], cross={d: [.75, 22]}),
                               d: dict(same=[.44, 39], cross={}), "h1": dict(same=[.97, 8])})
        crops = [np.random.default_rng(i).integers(0, 255, size=(93, 216), dtype=np.uint8) for i in range(3)]
        self.panels = {k: [(t+j*.1, img) for j, img in enumerate(crops)] for k, t in (("x", 1.6), ("y", 3.6))}
        self.row = dict(actions=[self.prev, self.q], source="s", game=2, round=1, start=0.)
        self.views = {"x": self.old, "y": self.v}
        paired.collect(self.row, self.panels, self.views)

    def attempt(self):
        return paired.recover(self.q, self.v, self.cards, self.prev, self.old, "c1")

    def test_two_unread_captions_remain_local_to_a_known_deployment(self):
        hit = self.attempt()
        self.assertEqual((hit["verb"], hit["name"], hit["other"], hit["facing"]), ("swap", "A", "B", "右"))
        self.assertFalse(prep_titles.PanelBook().match(self.row, self.panels))
        self.assertIsNone(self.q["name"])
        self.v.pop("paired_title")
        paired.collect(dict(actions=[self.q]), self.panels, self.views)
        self.assertNotIn("paired_title", self.v)

    def test_same_name_new_instance_or_changed_neighbor_is_not_continuity(self):
        self.cards["1,9"]["ref"] = "c3"
        self.assertIsNone(self.attempt())
        self.cards["1,9"]["ref"] = "c1"
        self.v["changes"]["h1"]["same"] = [.42, 42]
        self.assertIsNone(self.attempt())

    def test_reused_frame_bad_time_or_opposite_arrow_cannot_confirm(self):
        hit = self.v["paired_title"]["hits"][0]
        hit["t"] = 3.7
        self.assertIsNone(self.attempt())
        hit["t"] = 3.6
        hit["anchor"]["t"] = 3.
        self.assertIsNone(self.attempt())
        hit["anchor"]["t"] = 1.6
        self.v["compass"]["arrows"][1][1] = "左"
        self.assertIsNone(self.attempt())

    def test_only_a_clipped_single_frame_suffix_can_expand(self):
        q = dict(action="move", name="C", flags=["brief_name"], verb="reorder", origin="h2", dest="h1",
                 proof=dict(name_frames=1, left=["h2"], right=["h1"]))
        title = dict(name="ABC", hits=[dict(text=.93, icon=.91, first=.92, margin=.6) for _ in range(3)])
        v = dict(before=side(1., {"h2": 3}, h2="ABC"), after=side(2., {"h1": 3}),
                 title=title, press=dict(slot="h2", times=[1., 1.05, 1.1]))
        slots = {"h2": dict(name="ABC", tier=3)}
        self.assertEqual(prep_titles.complete(q, v, slots), "ABC")
        q["proof"]["name_frames"] = 2
        self.assertIsNone(prep_titles.complete(q, v, slots))
        q["proof"]["name_frames"] = 1
        q["name"] = "A"
        self.assertIsNone(prep_titles.complete(q, v, slots))
        q["name"] = "C"
        v["after"]["names"] = {"h1": pose("D", 2.)}
        self.assertIsNone(prep_titles.complete(q, v, slots))


class DelayedReserveTests(unittest.TestCase):
    def test_unchanged_rank_requires_pointer_and_two_exclusive_sprite_changes(self):
        ranks = {"h1": 2, "h2": 2, "h3": 2}
        changes = {k: dict(same=[.4, 40] if k != "h3" else [.9, 7]) for k in ranks}
        v = dict(before=side(1., ranks, h1="A", h2="B"), after=side(2., ranks), changes=changes,
                 compass=dict(conflict=False), press=dict(slot="h1", times=[1., 1.04, 1.1]))
        q = dict(action="drag", flags=[], proof={})
        cards = {"h1": dict(name="A", tier=2), "h2": dict(name="B", tier=2)}
        def plan():
            return prep_settle_hand.plan(q, v, cards, dict(basis="missing_name", applied=False))
        self.assertEqual(plan()["dest"], "h2")
        changes["h3"]["same"] = [.25, 58]
        self.assertIsNone(plan())
        changes["h3"]["same"] = [.9, 6]
        v["press"]["times"].pop()
        self.assertIsNone(plan())
