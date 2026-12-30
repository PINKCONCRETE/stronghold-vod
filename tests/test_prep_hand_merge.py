from copy import deepcopy
import unittest

from vodpipe import prep_hand_merge as merge
from vodpipe.prep_actions import event
from vodpipe.prep_obscured import _local_marker


class HandMergeTests(unittest.TestCase):
    def sample(self):
        cause = event("reward", 1.1, 2., 2.2, name="A", proof={})
        auto = event("promote", 2., 2.3, 3.2, name="A", automatic=True,
                     proof=dict(before=dict(slots=["h0", "h1"]), required=3, cause=cause["id"], source="reward"))
        row = dict(start=1., t=6., actions=[cause], automatic=[auto])
        common = {"h3": 2, "h4": 6, "h5": 1}
        plan = dict(before=[dict(t=t, slots=dict(common, h0=6, h1=6)) for t in (1.3, 1.5, 1.7)],
                    after=[dict(t=t, slots=dict(common, h2=6)) for t in (2.5, 2.7, 2.9, 3.1)])
        votes = [dict(t=t, top="A", passed=True, score=.79, gap=.2) for t in (2.9, 3.05, 3.2)]
        return row, auto, plan, votes

    def test_relocated_elite_needs_unique_rank_map_and_repeated_name(self):
        row, auto, plan, votes = self.sample()
        self.assertEqual(merge.resolve(row, auto, plan, votes)["slot"], "h2")
        for field, value in (("top", "B"), ("score", .48), ("t", 3.4)):
            wrong = deepcopy(votes)
            wrong[1][field] = value
            self.assertIsNone(merge.resolve(row, auto, plan, wrong))
        plan["after"][1]["slots"].pop("h2")
        self.assertIsNone(merge.resolve(row, auto, plan, votes))

    def test_queued_pick_can_hide_one_bystander_but_neither_copy(self):
        row, auto, plan, votes = self.sample()
        old = plan["before"][-1]["slots"]
        plan["clipped"] = dict(t=1.87, slots={k: v for k, v in old.items() if k != "h3"})
        self.assertIsNone(merge.resolve(row, auto, plan, votes))
        auto["proof"].update(queued_extra="next", hand_tier=6)
        self.assertEqual(merge.resolve(row, auto, plan, votes)["slot"], "h2")
        auto["proof"]["hand_tier"] = 3
        self.assertIsNone(merge.resolve(row, auto, plan, votes))
        auto["proof"]["hand_tier"] = 6
        for missing in (("h1",), ("h0",), ("h3", "h4"), ()):
            plan["clipped"]["slots"] = {k: v for k, v in old.items() if k not in missing}
            self.assertIsNone(merge.resolve(row, auto, plan, votes))

    def test_later_click_or_an_extra_copy_blocks_the_join(self):
        row, auto, plan, votes = self.sample()
        row["actions"].append(event("sell", 3., 3.1, 3.5, proof={}))
        self.assertIsNone(merge.resolve(row, auto, plan, votes))
        row["actions"].pop()
        for f in plan["after"]:
            f["slots"]["h1"] = 6
        self.assertIsNone(merge.resolve(row, auto, plan, votes))

    def test_only_confirmed_left_edge_occlusion_can_restore_an_anchor(self):
        row, auto, plan, votes = self.sample()
        auto["proof"]["before"]["slots"] = ["h1", "h6"]
        for f in plan["before"]:
            f["slots"]["h6"] = f["slots"]["h0"]
            del f["slots"]["h5"]
        for f in plan["after"]:
            del f["slots"]["h5"]
        self.assertIsNone(merge.resolve(row, auto, plan, votes))
        plan["edge"] = [dict(t=v["t"], top="B", score=.9, gap=.4, passed=True)
                        for v in plan["before"]+plan["after"]]
        self.assertEqual(merge.resolve(row, auto, plan, votes)["slot"], "h2")
        self.assertNotIn("h0", plan["after"][0]["slots"])
        plan["edge"][-1]["top"] = "C"
        self.assertIsNone(merge.resolve(row, auto, plan, votes))
        plan["edge"].pop()
        self.assertIsNone(merge.resolve(row, auto, plan, votes))

    def test_local_controls_must_all_match_during_an_overlay(self):
        marker = dict(rest=.997, sale=.991, range=.99, coverage=.75, back=.25)
        self.assertTrue(_local_marker(marker))
        for k in marker:
            self.assertFalse(_local_marker(dict(marker, **{k: .71 if k == "back" else .52})))
