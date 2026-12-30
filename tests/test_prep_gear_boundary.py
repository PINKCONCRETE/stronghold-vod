from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from vodpipe import prep_boundary_probe as probe
from vodpipe import prep_gear_boundary as edge


def snapshot(t, n):
    unit = dict(high=False, tier=3, x=513, score=.89 if n else .33, margin=.17, count=n)
    return dict(t=t, units={"5,9": unit}, shelf=[None]*5, layout=506)


class EquipmentBoundaryTests(TestCase):
    def setUp(self):
        self.first = dict(source="clip", game=3, round=9, start=1., t=6., actions=[], automatic=[])
        self.second = dict(self.first, round=10, start=15., t=21.)
        self.site = "5,9"
        self.old = dict(ref="a", name="A", tier=3, gear=[dict(ref="X", name="hammer")])
        self.data = dict(before=[snapshot(t, 1) for t in (5., 5.1, 5.2)],
                         after=[snapshot(t, 0) for t in (15.2, 15.3, 15.4)],
                         pairs=[dict(before=a, after=b, units={"5,9": [.94, 9.]})
                                for a, b in ((5., 15.2), (5.2, 15.4))])

    def proof(self, steps=()):
        return edge.prove(self.first, self.second, steps, self.old, self.site, self.data)

    def test_whole_slot_loss_retains_prior_item_as_evidence(self):
        previous = dict(opening=[], key="prev", final={self.site: self.old}, steps=[])
        current = dict(previous_key="prev", initial=deepcopy(previous["final"]))
        with patch.object(probe, "observations", return_value={self.site: self.data}):
            current["gear_edges"] = edge.apply(None, self.first, self.second, [], previous["final"],
                                               current["initial"], [5.], [15.2])
        self.assertEqual(current["initial"][self.site]["gear"], [])
        self.assertEqual(previous["final"][self.site]["gear"], [dict(ref="X", name="hammer")])
        self.assertEqual(edge.validate(self.first, previous, self.second, current)[0]["earlier"], ["hammer"])
        current["initial"][self.site]["ref"] = "B"
        with self.assertRaises(ValueError):
            edge.validate(self.first, previous, self.second, current)

    def test_two_to_one_does_not_guess_the_surviving_item(self):
        self.old["gear"].append(dict(name="badge", ref="Y"))
        for f in self.data["before"]:
            f["units"][self.site].update(count=2)
        for f in self.data["after"]:
            f["units"][self.site].update(count=1, score=.86)
        before = {self.site: self.old}
        after = deepcopy(before)
        with patch.object(probe, "observations", return_value={self.site: self.data}):
            hits = edge.apply(None, self.first, self.second, [], before, after, [5.], [15.2])
        self.assertEqual(hits[0]["result"]["earlier"], ["hammer", "badge"])
        self.assertEqual(after[self.site]["gear"], [None])

    def test_clipped_bars_moved_actor_or_wrong_timing_block_the_update(self):
        self.assertIsNotNone(self.proof())
        self.assertIsNone(self.proof([dict(t_s=5.1, action="drag", before={}, after={})]))
        self.second["actions"] = [dict(t_s=15.27, action="buy")]
        self.assertIsNone(self.proof())
        self.second["actions"] = []
        self.data["after"][0]["units"][self.site]["score"] = .55
        self.assertIsNone(self.proof())
        self.data["after"][0]["units"][self.site]["score"] = .35
        self.data["pairs"][0]["units"][self.site] = [.57, 21.]
        self.assertIsNone(self.proof())

    def test_missing_shelf_is_distinct_from_a_malformed_shelf(self):
        frame = self.data["before"][0]
        for frame["shelf"] in ([], "", "12345", False, [1]*4):
            self.assertIsNone(self.proof())
        frame["shelf"] = None
        self.assertIsNotNone(self.proof())

    def test_boss_board_requires_registered_orientation_and_matching_layout(self):
        self.first["round"] = 13
        self.second["round"] = 14
        for f in self.data["after"]:
            f["layout"] = 543
            f["units"][self.site]["x"] += 34
        def result(mode):
            return edge.prove(self.first, self.second, [], self.old, self.site, self.data, dict(mode=mode))
        self.assertIsNotNone(result("same"))
        self.assertIsNone(result("mirror"))
        self.data["after"][-1]["layout"] = 292
        self.assertIsNone(result("same"))

    def test_layout_shift_of_hand_is_independent_of_board_mirror(self):
        before, after = dict(x=425), dict(x=433)
        for f in self.data["after"]:
            f["layout"] = 292
        self.assertTrue(edge._aligned(14, "h3", before, after, self.data, dict(mode="mirror")))
        self.assertFalse(edge._aligned(14, "h3", before, dict(x=463), self.data, dict(mode="mirror")))

    def test_sampling_excludes_a_late_item_drop_and_a_new_press(self):
        row = dict(self.first, actions=[dict(t_s=4., action="item_drag", proof=dict(drag_start=3.))])
        frames = [dict(t=i/10, mode="open", slots={"5,9": 1, "h3": 2}) for i in range(10, 60)]
        self.assertGreater(min(probe.schedule(frames, row, True)), 4.2)
        self.assertLess(max(probe.schedule(frames, row, False)), 3.)
