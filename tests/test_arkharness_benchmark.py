"""Regression checks for the public scorer and report. No ArkHarness installation needed."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1] / "benchmarks" / "arkharness"
sys.path.insert(0, str(BENCH))
try:
    import benchmark
    import report
finally:
    sys.path.pop(0)


class ScoreTests(unittest.TestCase):
    def test_visual_match_without_id_is_not_actionable(self):
        case = dict(names=["A", "B", "C"], level=4, group="main")
        cards = [dict(index=2, name="A", chosen=True),
                 dict(index=3, name=None, chosen=False, source="reward_template", reason="weak_match"),
                 dict(index=4, name=None, chosen=False, source="reward_template",
                      template="portrait", reason="unresolved_id")]
        m = benchmark.score(case, dict(cards=cards, phase=True, level=4))
        self.assertEqual((m["correct"], m["wrong"], m["blank"]), (1, 0, 2))
        self.assertEqual((m["weak"], m["unresolved"], m["portrait"]), (1, 1, 1))
        self.assertEqual((m["offered"], m["whole"]), (1, 0))

    def test_whole_requires_the_exact_slots_and_no_extra_name(self):
        case = dict(names=["A", "B", "C"], level=2, group="operator")
        reading = dict(cards=[dict(index=i, name=s, chosen=bool(s))
                              for i, s in zip([4, 0, 1, 2, 3], [None, None, "A", "B", "C"])],
                       phase=True, level=2)
        self.assertEqual(benchmark.score(case, reading)["whole"], 1)
        reading["cards"][0]["name"] = "extra"
        self.assertEqual(benchmark.score(case, reading)["whole"], 0)
        reading["cards"][0].update(name=None, chosen=True)
        reading["cards"][-1]["chosen"] = False
        m = benchmark.score(case, reading)
        self.assertEqual((m["all_names"], m["whole"]), (1, 0))

    def test_excluded_paid_slots_and_missing_rows(self):
        case = dict(names=["A", None, "C", "D"], level=1, group="paid")
        reading = dict(cards=[], phase=None, level=None)
        self.assertEqual(benchmark.score(case, reading)["blank"], 3)
        reading["cards"] = [dict(index=i, name=s, chosen=False) for i, s in enumerate(["B", "E", None, "D"])]
        m = benchmark.score(case, reading)
        self.assertEqual((m["correct"], m["wrong"], m["blank"], m["offered"]), (1, 1, 1, 0))

    def test_manifest_rejects_missing_reward_answer_or_duplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "local.jsonl"
            row = dict(image="local.jsonl", level=3, names=["A", None, "B"])
            path.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "3 names"):
                benchmark.load_cases(path)
            row["names"][1] = "C"
            path.write_text((json.dumps(row) + "\n") * 2)
            with self.assertRaisesRegex(ValueError, "Repeated"):
                benchmark.load_cases(path)


class ReportTests(unittest.TestCase):
    def test_percentiles_and_trial_pairing(self):
        self.assertAlmostEqual(report.percentile([1, 2, 3, 5], .95), 4.7)
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "trials.csv"
            run = dict(device="pc", entry="cards", side="base", trial=1, peak_mib=1,
                       cold_ms=2, cpu_cores=1, ms="[1,2,3]")
            benchmark.write_csv(file, [run])
            with self.assertRaisesRegex(ValueError, "Unpaired"):
                report.trials(file)

    def test_published_tables_rebuild_and_account_for_each_frame_once(self):
        for folder in ("previous", "results"):
            path = BENCH / folder
            self.assertEqual(report.render(path), (path / "REPORT.md").read_text(encoding="utf8"))
            counts = report.counts(path / "counts.csv")
            times = report.trials(path / "trials.csv")
            for side in benchmark.SIDES:
                for entry, size in [("cards", 108), ("shop", 18)]:
                    n = sum(row[side]["frames"] for (_, kind, _), row in counts.items() if kind == entry)
                    self.assertEqual(n, 606)
                    measured = times["pc", entry, side]
                    self.assertEqual([trial["n"] for trial in measured.values()], [size] * 5)


if __name__ == "__main__":
    unittest.main()
