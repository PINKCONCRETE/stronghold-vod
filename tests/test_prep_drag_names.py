"""The title reader may fill missing names, never infer a gesture or its result."""
from copy import deepcopy
import unittest

from vodpipe import prep_drag_names as names


def drag(t, kind="chess", **extra):
    return dict(mode="open", t=t, drag=kind, panel=True, **extra)


def evidence(name="A", times=(1., 1.1, 1.2)):
    return dict(name=name, times=list(times),
                samples=[dict(t=t, name=name, other="B", score=.74, margin=.13) for t in times])


class DragNameTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {"A": False, "B": False, "C": True}
        self.raw = dict(rows=[drag(1.), drag(1.1), drag(1.2), drag(1.3, "item"), drag(1.4, "item")])

    def test_only_confirmed_observations_are_filled(self):
        original = deepcopy(self.raw)
        title = evidence()
        title["samples"][1].update(score=.42)
        title["times"].pop(1)
        item = evidence("C", (1.3, 1.4))
        updated = names.restore(self.raw, [title, item], self.catalog)
        self.assertEqual([v.get("name") for v in updated["rows"]], ["A", None, "A", "C", "C"])
        self.assertEqual(original, self.raw)
        q = dict(t_s=1.2, proof=dict(name_times=[1., 1.2], drag_start=1.))
        fact = names.describe(q, [title, item])
        self.assertEqual((fact["name"], fact["frames"], fact["margin"]), ("A", 2, .13))

    def test_veto_one_frame_conflicts_type_mismatch_and_stale_evidence(self):
        for case in ("only_one", "rival", "weak_rival", "stale", "different", "missing", "wrong_kind"):
            title = evidence()
            if case == "only_one":
                for s in title["samples"][:2]:
                    s["score"] = .42
                title["times"] = [1.2]
            elif case.endswith("rival"):
                title["samples"][1].update(name="B", other="A", score=.58 if case == "weak_rival" else .8)
                title["times"].pop(1)
            elif case == "stale":
                title = evidence("A", (1., 1.1, 1.3))
            elif case == "different":
                title["name"] = "B"
            elif case == "missing":
                title = evidence("D")
            else:
                title = evidence("C")
            with self.subTest(case=case), self.assertRaises(ValueError):
                names.restore(self.raw, [title], self.catalog)
        with self.assertRaises(ValueError):
            names.restore(self.raw, [evidence(), evidence()], self.catalog)

    def test_no_relabeling_or_stitching_across_panels(self):
        rows = [drag(1.), drag(1.1, name="B"), drag(1.6), {"t": 1.7}, drag(1.8), drag(1.9)]
        self.assertEqual(list(names.groups(rows)), [("chess", [1.8, 1.9])])
        long = [drag(i/10) for i in range(41)]
        times = list(names.groups(long))[0][1]
        self.assertEqual(len(times), 8)
        self.assertEqual(times[0], 0.)
        self.assertEqual(times[-1], 4.)
        self.assertTrue(set(times) <= {q["t"] for q in long})
