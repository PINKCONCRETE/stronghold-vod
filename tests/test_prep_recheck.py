"""Independent evidence and rejection paths for short video contacts."""
import unittest

from vodpipe import prep_continuity, prep_exchange, prep_obscured, prep_pick, prep_return
from vodpipe.io import field_id
from vodpipe.prep_inventory import Inventory


class RecheckTests(unittest.TestCase):
    def test_adjoining_shares_stamps_but_never_an_old_name(self):
        sites = {"5,9": 2, "6,9": 1}
        last = dict(times=[1., 1.12], slots=sites, names={"5,9": dict(name="A")})
        view = dict(before=dict(times=[1.12], slots=sites, names={}), after=dict(times=[2.1, 2.3]))
        q = dict(action="drag", name="B", t_s=2., dest="5,9", proof=dict(drag_start=1.2, name_frames=2))
        out = prep_continuity.adjoining(q, view, ("first", last))
        self.assertEqual(out["before"]["times"], last["times"])
        self.assertEqual(out["before"]["names"], {})
        self.assertEqual(view["before"]["times"], [1.12])
        for rival in (dict(last, times=[.3, 1.12]), dict(last, times=[1., 1.13]),
                      dict(last, slots={"5,9": 2})):
            self.assertIs(view, prep_continuity.adjoining(q, view, ("first", rival)))
        view["before"]["names"]["5,9"] = dict(name="C")
        self.assertIs(view, prep_continuity.adjoining(q, view, ("first", last)))

    def test_browsed_offer_needs_the_last_confirm_and_a_unique_new_name(self):
        q = dict(id="pick", action="reward_window", options=["A", "B", "C"], kind_of_card="chess",
                 flags=["selection_unseen"], proof=dict(covers=[1.8, 1.9, 2.], cleared=True),
                 before_s=1., t_s=2., after_s=2.7)
        row = dict(actions=[q], automatic=[], t=4.)
        samples = [dict(t=t, reward=names) for t, names in zip(q["proof"]["covers"],
                                                               [list("#BC"), list("A#C"), list("A#C")])]
        [(parent, hits)] = prep_pick.candidates(row, samples)
        self.assertIs(parent, q)
        proof = dict(hits=hits, slot=1, name="B", dest="h3", tier=3, sightings=[
            dict(t=t, top="B", score=.73, passed=True, gap=.21) for t in (2.3, 2.4)])
        view = dict(before=dict(times=[1.2, 1.5], slots=dict(h4=2, h5=1)),
                    after=dict(times=[2.3, 2.4], slots=dict(h4=2, h5=1, h3=3),
                               names=dict(h3=dict(name="B", times=[2.3, 2.4]))))
        prep_pick.validate(row, q, proof, view)
        for other in (dict(proof, dest="h2"), dict(proof, slot=0), dict(proof, name="C")):
            with self.assertRaises(ValueError):
                prep_pick.validate(row, q, other, view)
        view["after"]["slots"]["h7"] = 2
        with self.assertRaises(ValueError):
            prep_pick.validate(row, q, proof, view)
        samples[-1]["reward"] = list("AB#")
        self.assertFalse(list(prep_pick.candidates(row, samples)))

    def test_occluded_fourth_slot_must_be_the_same_unrelated_card(self):
        q = dict(id="pick", before_s=1., t_s=2., options=list("ABC"))
        row = dict(t=3., actions=[q], automatic=[], sightings=[
            dict(t=t, slot="h3", tier=2, name="D") for t in (1.1, 1.2, 2.1, 2.2)])
        proof = prep_pick._returning_edge(row, q, 2)
        self.assertEqual(proof["after"], [2.1, 2.2])
        for conflict in (dict(automatic=[dict(t_s=1.4)]), dict(sightings=row["sightings"][:-1])):
            self.assertIsNone(prep_pick._returning_edge(dict(row, **conflict), q, 2))
        self.assertIsNone(prep_pick._returning_edge(row, dict(q, options=list("ABD")), 2))
        self.assertIsNone(prep_pick._returning_edge(row, q, 3))
        row["sightings"][-1]["name"] = "E"
        self.assertIsNone(prep_pick._returning_edge(row, q, 2))

    def test_brief_offer_needs_dense_consistent_reads(self):
        frames = [dict(t=2.+.033*i, top="A", score=.71, passed=True, gap=.18) for i in range(5)]
        proof = dict(brief=True, name="A", sightings=frames)
        self.assertTrue(prep_pick.supports(proof))
        self.assertFalse(prep_pick.supports(dict(proof, sightings=frames[1:])))
        frames[2]["top"] = "B"
        self.assertFalse(prep_pick.supports(proof))

    def test_covered_drag_cannot_cross_another_event_or_lose_its_aim(self):
        row = dict(start=1., t=4., actions=[], automatic=[])
        q = dict(action="drag", before_s=1.8, t_s=2.2, after_s=2.3, flags=["hud_recheck"],
                 proof=dict(drag_start=2., missing_ready=[1.7, 2.4], sale_times=[2., 2.1, 2.2],
                            aim_times=[2., 2.1], aim_frames=2, name_times=[]))
        q["id"] = field_id(q)[:20]
        prep_obscured.validate(q, row)
        with self.assertRaises(ValueError):
            prep_obscured.validate(q, dict(row, automatic=[dict(t_s=2.15)]))
        with self.assertRaises(ValueError):
            prep_obscured.validate(dict(q, id="other"), row)
        del q["id"]
        q["proof"]["aim_times"] = [2., 2.]
        q["id"] = field_id(q)[:20]
        with self.assertRaises(ValueError):
            prep_obscured.validate(q, row)

    def test_swap_requires_reciprocal_evidence_in_both_comparisons(self):
        a, b = "4,9", "5,9"
        own, across = [.42, 48], [.94, 9]
        mat = [[own, across], [across, own]]
        roster = {a: dict(name="A", tier=2), b: dict(name="B", tier=2)}
        p = dict(id="swap", src=a, dest=b, tier=2, before=[1., 1.1], after=[2., 2.1],
                 scores=[[mat, mat], [mat, mat]])
        q = dict(id="swap", action="drag", dest=b, name="A", flags=[], proof=dict(name_frames=2))
        path = dict(origin=a, dest=b, applied=False, basis="unconfirmed_swap")
        view = {k: dict(slots={a: 2, b: 2}, names={}, times=p[k]) for k in ("before", "after")}
        view.update(compass=dict(agreed=True, selected="up", landed="up", facing="up"), exchange=p)
        out = prep_exchange.confirm(q, view, roster, path)
        self.assertEqual((out["basis"], out["name"], out["other"]), ("template_swap", "A", "B"))
        rival = dict(view, compass=dict(view["compass"], conflict=True))
        self.assertIs(path, prep_exchange.confirm(q, rival, roster, path))
        p["scores"][-1][1] = [[own, across], [own, across]]
        self.assertIs(path, prep_exchange.confirm(q, view, roster, path))

    def test_cross_row_swap_needs_a_unique_pair_press_and_landing(self):
        a, b, c = "4,9", "4,10", "5,9"
        roster = {k: dict(name=n, tier=3) for k, n in zip((a, b, c), "ABC")}
        q = dict(action="drag", name="A", dest=b, flags=[], proof=dict(name_frames=4, aim_frames=2))
        path = dict(origin=a, dest=b, applied=False, basis="unconfirmed_swap")
        tiles = {a: 3, b: 3, c: 3}
        known = {b: dict(name="B", times=[1., 1.1])}
        view = dict(before=dict(slots=tiles, times=[1., 1.1], names=known),
                    after=dict(slots=tiles, times=[2., 2.1], names={}),
                    press=dict(slot=a, times=[1., 1.03, 1.07]),
                    changes={a: dict(same=[.34, 31], cross={b: [.82, 18]}),
                             b: dict(same=[.25, 40]), c: dict(same=[.94, 7])},
                    compass=dict(dest=b, landed="右", facing="右", arrows=[[t, "右"] for t in (2., 2.1, 2.2)]))
        def run():
            return prep_exchange.confirm(q, view, roster, path)
        self.assertEqual(run()["basis"], "directed_swap")
        view["changes"][c]["same"] = [.60, 40]
        self.assertIs(run(), path)
        view["changes"][c]["same"] = [.94, 7]
        view["press"]["slot"] = b
        self.assertIs(run(), path)
        view["press"]["slot"] = a
        q["proof"]["name_frames"] = 1
        self.assertIs(run(), path)
        view.update(title=dict(name="A", hits=[1, 2, 3]))
        known[a] = dict(name="A", times=[1., 1.1])
        view["compass"].update(selected="右", agreed=True)
        self.assertEqual(run()["basis"], "directed_swap")
        view["compass"]["arrows"][1][1] = "左"
        self.assertIs(run(), path)

    def test_camera_return_creates_a_new_ref_and_drops_old_equipment(self):
        v = dict(slot="4,9", tier=2, before=[1., 1.2], after=[4., 4.1], correlation=.96,
                 difference=7., weakest=.92, alternatives={"5,9": .4},
                 votes=[dict(t=t, top="A", score=.8) for t in (4., 4.1)])
        old = {"4,9": dict(ref="old", name="A", tier=2, gear=["item"], elite=True, facing="up")}
        book = Inventory(2, {"A": 2}, {})
        previous, row = dict(start=.2, t=3.), dict(start=4., t=6., actions=[], automatic=[])
        self.assertFalse(prep_return.support(dict(v, alternatives={"5,9": .92}), old))
        [out] = prep_return.restore(book, previous, row, old, [v])
        self.assertTrue(out["reidentified"])
        self.assertNotEqual(out["ref"], "old")
        unit = book.slots["4,9"]
        self.assertEqual(unit["name"], "A")
        self.assertFalse(any(unit.get(k) for k in ("gear", "elite", "facing")))
        self.assertFalse(prep_return.support(v, book.slots))
