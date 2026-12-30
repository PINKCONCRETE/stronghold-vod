from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from vodpipe import prep_stationary as check
from vodpipe.prep_timeline import proposal


def image(t, names):
    poses = {k: dict(t=t, top=v, passed=True, score=.77, gap=.15) for k, v in names.items()}
    return dict(t=t, ranks={k: 3 for k in poses}, poses=poses)


class StationaryTests(TestCase):
    def setUp(self):
        self.s, self.d = "h5", "4,9"
        self.q = dict(action="drag", flags=[], origin=None, dest=self.d, t_s=4., proof=dict(drag_start=3.4))
        self.before = {self.s: dict(name="A", tier=3, ref="one"), self.d: dict(name="B", tier=3, ref="two")}
        a = {self.s: 3, self.d: 3}
        self.view = dict(before=dict(slots=a, times=[3.1, 3.2], names={}),
                         after=dict(slots=a.copy(), times=[4.2, 4.3], names={}),
                         changes={k: dict(same=[.93, 10.]) for k in a},
                         press=dict(slot=self.s, times=[3.1, 3.2, 3.3]),
                         compass=dict(dest=self.d, conflict=False))
        self.data = dict(before=[image(t, {self.s: "A"}) for t in (3.1, 3.2, 3.3)],
                         after=[image(t, {self.s: "A", self.d: "B"}) for t in (4.4, 4.5, 4.6)])
        self.path = dict(applied=False, basis="missing_name", flags=[], action="drag")

    def result(self):
        reader = Mock()
        reader.read.return_value = self.data
        return check.inspect(reader, {}, self.q, self.view, self.before, self.path, 3., 5.)

    def test_same_occupants_preserve_observation_only(self):
        result = self.result()
        self.assertEqual(result["basis"], "held")
        self.assertIsNone(proposal(self.q, result))
        step = dict(result, evidence=self.view, before=self.before, after=deepcopy(self.before))
        self.assertEqual(len(check.validate(self.q, step, 3., 5.)), 3)
        step["after"][self.d]["ref"] = "different"
        with self.assertRaises(ValueError):
            check.validate(self.q, step, 3., 5.)

    def test_rejects_late_contradictory_and_one_sided_poses(self):
        for change in ("later", "conflict", "missing", "repeated"):
            data = deepcopy(self.data)
            if change == "later":
                self.data["after"].append(image(5., {self.s: "A"}))
            elif change == "conflict":
                self.data["after"][1]["poses"][self.d]["top"] = "X"
            elif change == "missing":
                for f in self.data["after"]:
                    del f["poses"][self.s]
            else:
                self.data["before"] = self.data["before"][:1]*3
            self.assertIs(self.result(), self.path)
            self.data = data

    def test_dim_peer_needs_continuous_support_and_a_clear_source(self):
        frames = [image(t, {self.s: "A", self.d: "B"}) for t in (4.4, 4.45, 4.5, 4.55, 4.6)]
        for f in frames:
            f["poses"][self.d].update(score=.635, gap=.17)
        self.data["after"] = frames
        self.assertEqual(self.result()["basis"], "held")
        frames[2]["poses"][self.d].update(gap=.12)
        self.assertIs(self.result(), self.path)
        frames[2]["poses"][self.d].update(gap=.18)
        for f in frames:
            f["poses"][self.s].update(score=.635, gap=.17)
        self.assertIs(self.result(), self.path)

    def test_duplicate_must_remain_separately_visible(self):
        self.before["h2"] = dict(ref="other", tier=3, name="A")
        for side in ("before", "after"):
            self.view[side]["slots"]["h2"] = 3
        self.view["changes"]["h2"] = dict(same=[.4, 57])
        self.assertIs(self.result(), self.path)
        self.view["changes"]["h2"]["same"] = [.97, 4]
        self.assertEqual(self.result()["basis"], "held")
        self.q["name"] = "B"
        self.assertIs(self.result(), self.path)

    def test_same_cell_does_not_project_a_heading_or_explain_a_turn(self):
        self.view["press"]["slot"] = self.d
        self.data["before"] = [image(t, {self.d: "B"}) for t in (3.2, 3.3)]
        self.data["after"] = [image(t, {self.d: "B"}) for t in (4.4, 4.5, 4.6)]
        self.view["compass"].update(facing="右")
        self.assertEqual(self.result()["basis"], "same_position")
        self.assertIsNone(self.result()["facing"])
        self.before[self.d].update(facing="下")
        self.assertIs(self.result(), self.path)
