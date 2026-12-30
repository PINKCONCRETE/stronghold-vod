"""A missing drag title never licenses a guess by cost alone."""
import unittest

from vodpipe import prep_exchange


class PointedTransferTests(unittest.TestCase):
    def setUp(self):
        self.src, self.dst, self.far = a, b, c = "4,9", "5,10", "5,11"
        self.roster = {k: dict(name=n, tier=i) for k, n, i in zip((a, b, c), "ABC", (3, 3, 1))}
        self.q = dict(action="drag", id="drag", dest=b, flags=["unknown_name"], proof=dict(aim_frames=1))
        self.path = dict(basis="missing_name", applied=False, dest=b, flags=[])
        tiles = {a: 3, b: 3, c: 1}
        self.view = dict(before=dict(slots=tiles.copy(), times=[1., 1.1], names={}),
                         after=dict(slots=tiles.copy(), times=[2., 2.1], names={}),
                         press=dict(slot=a, times=[1.2, 1.24, 1.28]),
                         compass=dict(dest=b, facing="右", selected="右", prompts=[[1.8, "右"], [1.84, "右"]]))
        weak, strong = [.42, 48], [.96, 8]
        self.mat = [[weak, strong], [[.80, 20], weak]]
        self.cue = dict(id="drag", src=a, dest=b, tier=3, before=[1., 1.1], after=[2., 2.1], pointed=True,
                        scores=[[[], [[weak, strong], [weak, weak]]], [[], self.mat]])
        self.view["exchange"] = self.cue

    def detect(self):
        return prep_exchange.confirm(self.q, self.view, self.roster, self.path)

    def landing(self):
        del self.roster[self.dst], self.view["exchange"]
        del self.view["before"]["slots"][self.dst]
        del self.view["after"]["slots"][self.src], self.view["after"]["slots"][self.far]
        self.view["compass"].update(landed="右", arrows=[[t, "右"] for t in (2., 2.05, 2.1)])

    def test_one_reverse_confirmation_required_with_two_forward_matches(self):
        out = self.detect()
        self.assertEqual((out["basis"], out["name"], out["other"]), ("pointed_swap", "A", "B"))
        self.assertTrue(prep_exchange.valid(self.q, self.view, self.cue))
        self.mat[1][0] = [.32, 60]
        self.assertIs(self.detect(), self.path)
        self.assertFalse(prep_exchange.valid(self.q, self.view, self.cue))

    def test_foreign_exchange_cannot_confirm_a_swap(self):
        for k, v in [("before", [0., .1]), ("id", "other"), ("src", self.dst), ("pointed", False)]:
            with self.subTest(k=k):
                self.view["exchange"] = dict(self.cue, **{k: v})
                self.assertIs(self.detect(), self.path)

    def test_block_contradictory_indications(self):
        self.view["title"] = dict(name="B")
        self.assertIs(self.detect(), self.path)
        self.view.pop("title")
        self.view["after"]["names"][self.src] = dict(name="A")
        self.assertIs(self.detect(), self.path)
        self.view["after"]["names"].clear()
        self.view["compass"]["prompts"][-1][-1] = "左"
        self.assertIs(self.detect(), self.path)

    def test_pointer_and_arrow_with_one_known_hidden_unit(self):
        self.landing()
        out = self.detect()
        self.assertEqual((out["basis"], out["origin"], out["name"]), ("pointed_landing", self.src, "A"))
        self.view["compass"]["arrows"].pop()
        self.assertIs(self.detect(), self.path)

    def test_disappearing_unknown_or_equal_cost_unit_is_ambiguous(self):
        self.landing()
        self.roster.pop(self.far)
        self.assertIs(self.detect(), self.path)
        self.roster[self.far] = dict(name="C", tier=3)
        self.view["before"]["slots"][self.far] = 3
        self.assertIs(self.detect(), self.path)

    def test_press_and_cost_without_stable_aim_are_insufficient(self):
        self.landing()
        self.view["press"]["times"] = [1.2, 1.3]
        self.assertIs(self.detect(), self.path)
        self.view["press"]["times"] = [1.2, 1.25, 1.3]
        self.q["flags"].append("aim_conflict")
        self.assertIs(self.detect(), self.path)
