"""Regression checks for the public scorer and report. No ArkHarness installation needed."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

BENCH = Path(__file__).resolve().parents[1] / "benchmarks" / "arkharness"
sys.path.insert(0, str(BENCH))
try:
    import benchmark
    import burst
    import elite_replay
    import hybrid
    import hybrid_report
    import recheck
    import review_burst
    import reward_subset
    import static_shop
    import template_coverage
    import report
    if importlib.util.find_spec("cv2") is not None:
        import theme_probe
    else:
        theme_probe = None
finally:
    sys.path.pop(0)


class EvidenceTests(unittest.TestCase):
    def test_reference_pairing_cannot_use_landing_to_break_ties(self):
        step = dict(id="a", name="one", action="promote", basis="merge", applied=True, t_s=4.)
        row = dict(game=1, round=2, source="film", steps=[step], landings=[dict(promotion="a", slot="h2")])
        ref = {(2,): row}
        candidate = dict(row, steps=[dict(step, t_s=4.4)], landings=[dict(promotion="a", slot="h5")])
        result = elite_replay.alignment(ref, {(2,): candidate})
        self.assertEqual(result["different_slot"], 1)
        candidate["steps"].append(dict(step, id="b", t_s=4.1))
        candidate["landings"].append(dict(promotion="b", slot="h2"))
        result = elite_replay.alignment(ref, {(2,): candidate})
        self.assertEqual((result["ambiguous_reference"], result["paired"], result["unmatched_candidate"]), (1, 0, 2))
        with self.assertRaises(ValueError):
            elite_replay.alignment(ref, {(2,): dict(candidate, source="other")})

    def test_published_catalog_and_full_id_denominators(self):
        data = json.loads((BENCH / "elite/measurements.json").read_text(encoding="utf8"))
        art, field = data["coverage"], data["review"]
        for scope in art["groups"].values():
            self.assertEqual(scope["catalog"], scope["portraits"])
            self.assertEqual(scope["catalog"], scope["usable_pose"])
            self.assertLessEqual(scope["eligible"], scope["in_vocabulary"])
        self.assertEqual(art["equipment"]["required"], art["equipment"]["covered"])
        self.assertEqual(art["pose"]["usable"], art["pose"]["entries"])
        source = art["source_views"]
        self.assertEqual(source["front"] + source["back"] + source["additional_samples"], source["poses"])
        self.assertEqual(source["poses"], art["pose"]["entries"])
        for name in ("plain", "prior", "missing"):
            counts = field["cases"][name]
            for side in ("before", "after"):
                classified = sum(counts[f"{side}_{label}"] for label in ("ok", "blank", "wrong"))
                self.assertEqual(classified, field["frames"] - field["unmapped"])
        for name in ("plain", "stale", "mismatch", "missing"):
            self.assertEqual(field["cases"][name]["tracks_changed"], 0)
        replay = data["reference"]
        self.assertEqual(replay["board"] + replay["hand"], replay["promotions"])
        self.assertEqual(replay["status_confirmed"], replay["confirmed_board"] + replay["confirmed_hand"])
        self.assertEqual(sum(n for key, n in replay.items() if key.startswith("status_")), replay["promotions"])

    def test_published_static_shop_totals_and_click_probes(self):
        data = json.loads((BENCH / "elite/measurements.json").read_text(encoding="utf8"))
        shops = data["shop"]
        for row in shops.values():
            self.assertEqual(row["frames"], row.get("paid", 0) + row.get("rewards", 0))
            self.assertEqual(row["cards"], row["correct"] + row["blank"] + row["wrong"])
            for total, category in [("correct", "ok"), ("wrong", "wrong"), ("blank", "blank")]:
                self.assertEqual(row[total], sum(row.get(k + "_" + category, 0) for k in ("operator", "item")))
        pc = [v for k, v in shops.items() if k != "mobile"]
        for check in data["recheck"].values():
            self.assertEqual(check["frames"], sum(r.get("rewards", 0) for r in pc))
            self.assertEqual(check["choices"], check["matched"])
            self.assertEqual(check["negatives"], check["replaced"])
            self.assertEqual(check["false_taken"] + check["false_accept"] + check["weak_taken"], 0)
        self.assertEqual(data["recheck"]["both"]["complete_rows"], sum(r.get("reward_whole", 0) for r in pc))
        self.assertEqual(sum(data["themes"]["ui_samples"].values()), sum(r["frames"] for r in shops.values()))

    def test_field_replay_rejects_stale_weights_and_mismatched_checkouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "old", Path(tmp) / "updated"
            for root in (left, right):
                folder = root / "integrations/field-recognition"
                folder.mkdir(parents=True)
                for name in ("field_model.onnx", "field_gold.onnx", "field_meta.json"):
                    (folder / name).write_bytes(name.encode())
            hashes = review_burst.check_field_pair(left, right)
            (right / "tools").mkdir()
            (right / "tools/recognition.json").write_text(json.dumps({"files": hashes}), encoding="utf8")
            self.assertEqual(review_burst.check_field_pair(left, right), hashes)
            (left / "integrations/field-recognition/field_model.onnx").write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "Mismatched field_model"):
                review_burst.check_field_pair(left, right)
            (right / "integrations/field-recognition/field_model.onnx").write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "does not match"):
                review_burst.check_field_pair(left, right)

    @unittest.skipIf(theme_probe is None, "The theme diagnostic uses the VOD environment")
    def test_theme_requires_two_aligned_buttons_and_a_distinct_winner(self):
        def read(left=.86, right=.84, dy=2, other=.56):
            return theme_probe.classify([((left + right) / 2, "A", 1., left, right, dy),
                                         (other, "B", .82, other, other, 0),
                                         ((left + right) / 2 - .01, "A", .91, left - .01, right - .01, 1)])["theme"]
        self.assertEqual(read(), "A")
        self.assertIsNone(read(.59, 1.0))
        self.assertIsNone(read(.65, .65, other=.36))
        self.assertIsNone(read(dy=7))
        self.assertIsNone(read(other=.76))

    def test_static_shop_separates_visible_names_reward_actions_and_false_paid_offers(self):
        rows = [dict(group="paid", level=1, names=[None, "a", "b", "c"]),
                dict(group="operator", level=1, names=["a", "b", "c"])]
        paid = [dict(index=i, name=name, chosen=i == 2) for i, name in enumerate([None, "a", "x", "c"])]
        free = [dict(index=i, name=name, chosen=True) for i, name in enumerate(["a", "b", None])]
        data = static_shop.summarize(rows, [dict(cards=paid, phase=True, level=1),
                                            dict(cards=free, phase=True, level=1)], {"b"})
        self.assertEqual([data[k] for k in ("item_wrong", "item_ok", "empty_named", "empty")], [1, 1, 0, 1])
        self.assertEqual([data[k] for k in ("cards", "correct", "wrong", "blank")], [6, 4, 1, 1])
        self.assertEqual([data[k] for k in ("paid_offered", "paid_as_reward", "reward_whole")], [1, 1, 0])
        with self.assertRaises(ValueError):
            static_shop.summarize(rows, [])

    def test_drop_reward_id_removes_every_source_and_the_correct_title_columns(self):
        data = dict(version=np.array(1), portrait_labels=np.array(list("ABBC")),
                    observed_labels=np.array(list("BCB")), title_labels=np.array(list("ABC")),
                    titles=np.array([list("abbccc")]), widths=np.array([1, 2, 3]),
                    observed=np.arange(3), portrait=np.arange(4), zero_cost=np.array([8]))
        fewer = reward_subset.subset(data, ["B"])
        self.assertEqual(fewer["titles"].tolist(), [list("accc")])
        self.assertEqual(fewer["portrait"].tolist(), [0, 3])
        self.assertEqual(fewer["observed"].tolist(), [1])
        self.assertNotIn("zero_cost", fewer)
        self.assertNotIn("titles", reward_subset.subset(data, ["B"], keep_titles=False))
        for ids in (["D"], ["B", "C"]):
            with self.assertRaises(ValueError):
                reward_subset.subset(data, ids)

    def test_unresolved_variants_are_counted_outside_full_id_metrics(self):
        points = [dict(track="A", frame=i, name="op", tier=2, gold=True, region="bench", x=40, y=50, slot=2)
                  for i in range(3)]
        records = [dict(index=i, expected="a" if i < 2 else None, opposite="b" if i == 1 else None,
                        plain=None, prior=None, oracle=None, mismatch=None, stale=None, missing=None)
                   for i in range(3)]
        result = review_burst.compare(points, records, [dict(v, prior="a") for v in records])
        self.assertEqual(result["unmapped"], 1)
        self.assertEqual(result["cases"]["prior"]["gained"], 2)
        self.assertEqual(result["cases"]["prior"]["changed_unmapped"], 1)
        self.assertEqual(result["cases"]["stale"]["before_blank"], 1)
        self.assertEqual(result["cases"]["prior"]["tracks_changed"], 1)
        with self.assertRaises(ValueError):
            review_burst.compare(points, records, list(reversed(records)))

    def test_static_coverage_keeps_shared_images_and_protected_classes_separate(self):
        ids = ["a", "a", "b", "a", "c"]
        result = template_coverage.patterns(ids, np.array([1, 3, 2, 2, 4]))
        self.assertEqual(result, dict(entries=5, ids=3, unique=4, shared_by_multiple_ids=1))
        model = dict(vocab=["", "A", "B"], summons=[], substitutes=["B"])
        metrics = template_coverage.summary(dict(a="A", b="B", c="C"), set(ids), {"A", "B", "C"}, model)
        self.assertEqual((metrics["portraits"], metrics["usable_pose"], metrics["eligible"]), (3, 3, 1))

    def test_different_input_or_unsupported_landing_fails_pairing(self):
        rounds = {(1,): dict(trace_key="t", initial={}, final={}, opening={})}
        landing = dict(slot="h1", ref="a", name="A", t=2., basis="later")
        old = dict(action="promote", track=dict(applied=True, basis="merge", landing=landing))
        visual = dict(status="confirmed", top=[dict(slot="h1")])
        new = dict(old, track=dict(old["track"], elite_visual=visual,
                                   landing=dict(landing, t=1.8, basis="temporal_pose")))
        left = rounds, {(1, "event"): old}
        right = rounds, {(1, "event"): new}
        score = elite_replay.compare(left, right)
        self.assertEqual((score["earlier"], score["hand"], score["net_ms_earlier"]), (1, 1, 200))
        with self.assertRaises(ValueError):
            elite_replay.compare(left, ({(1,): dict(rounds[1,], trace_key="changed")}, right[1]))
        visual["top"][0]["slot"] = "h0"
        with self.assertRaises(ValueError):
            elite_replay.compare(left, right)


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


class HybridTests(unittest.TestCase):
    def test_recovery_attribution_distinguishes_missing_layout_and_card(self):
        good = dict(cards=[dict(name="A", template="portrait"), dict(name="B", source="model")])
        rows = [dict(group="paid", names=["A", "B"])] * 3
        missing = dict(cards=[])
        wrong_width = dict(cards=[dict(name="X")])
        normal = dict(cards=[dict(name="X"), dict(name=None)])
        changes = hybrid.recoveries(rows, [good] * 3, [missing, wrong_width, normal])
        self.assertEqual(changes["portrait"], dict(layout=1, width=1, wrong=1))
        self.assertEqual(changes["model"], dict(layout=1, width=1, blank=1))

    def test_reward_window_votes_on_whole_same_position_offers(self):
        cases = [dict(group=g, window="w", names=["A", "B", "C"], level=4) for g in ("early", "main", "late")]

        def offer(names, start=0):
            return dict(phase=True, level=4, cards=[
                dict(index=j, name=name, chosen=bool(name)) for j, name in enumerate(names, start)])

        right, wrong = offer("ABC"), offer("DBC")
        m = hybrid.reward_windows(cases, [wrong, right, right])
        self.assertEqual(m["first"]["wrong"], 1)
        self.assertEqual(m["agree"]["ok"], 1)
        m = hybrid.reward_windows(cases, [offer(["A", "B", None]), right, offer("ABC", 1)])
        self.assertEqual(m["first"]["ok"], 1)
        self.assertEqual(m["agree"]["blank"], 1)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            hybrid.reward_windows(cases[:2], [right, wrong])
        self.assertEqual(hybrid.reward_windows([dict(group="item")], [right]), {})

    def test_gain_loss_and_unobserved_sold_slots(self):
        paid = dict(level=1, names=["icon", None, "A", "B"], group="paid")
        free = dict(level=3, names=["B", "B2", "A"], group="early")

        def row(names, phase, n=0):
            return dict(cards=[dict(index=i, name=name, chosen=i >= n and phase is True and bool(name))
                               for i, name in enumerate(names)], phase=phase, level=1)

        old = [row(["I", None, "A", None], False), row([None, None, "B", None, "A"], None)]
        new = [row(["icon", "ghost", "B", "B"], False), row([None, None, "B", "B2", "A"], True, 2)]
        stats = hybrid.shop_metrics([paid, free], new, old, {"icon"})
        self.assertEqual(stats["empty"], dict(total=1, false_name=1, unobserved=0))
        self.assertEqual(stats["paid_item"]["gained"], 1)
        self.assertEqual(stats["paid_operator"], dict(ok=1, wrong=1, gained=1, lost=1, new_wrong=1))
        self.assertEqual(stats["free_operator"]["gained"], 1)
        self.assertEqual(stats["free"]["whole"], 1)
        # A 5-slot output for a 4-slot row has no comparable slot indices.
        for wrong_layout in ([], [None] * 5):
            result = hybrid.shop_metrics([paid], [row(wrong_layout, None)], old[:1], {"icon"})
            self.assertEqual(result["empty"]["unobserved"], 1)
            self.assertEqual(result["paid_operator"]["blank"], 2)
            self.assertEqual(result["paid_item"]["blank"], 1)

    def test_sprite_name_and_promotion_are_separate(self):
        labels = [dict(frame=21, region="bench", tier=3, gold=True, name="A")]
        old = [dict(name=None, gold=None, tier=None, verified=False)]
        new = [dict(name="A", gold=None, tier=None, verified=True)]
        stats = hybrid.field_metrics(labels, new, old)
        self.assertEqual(stats["21/all"], stats["21/bench"])
        self.assertEqual(stats["21/all"]["gained"], 1)
        self.assertEqual(stats["21/all"]["gold_blank"], 1)
        self.assertFalse(stats["21/all"]["joint_ok"])
        new[0].update(tier=3, gold=False)
        self.assertEqual(hybrid.field_metrics(labels, new, old)["21/all"]["gold_wrong"], 1)
        new[0]["gold"] = True
        self.assertEqual(hybrid.field_metrics(labels, new, old)["21/all"]["joint_ok"], 1)

    def test_unlabeled_worker_point_constraints(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "points.jsonl"
            record = dict(image=path.name, region="board", x=2, y=5, scale=1, frame=-6,
                          tier=1, gold=False, name="A")
            path.write_text(json.dumps(record))
            self.assertEqual(len(hybrid.load_points(path)), 1)
            for change in (dict(x=-1), dict(scale=0), dict(tier=True), dict(gold=0)):
                path.write_text(json.dumps(dict(record, **change)))
                with self.assertRaisesRegex(ValueError, "Invalid operator"):
                    hybrid.load_points(path)
            path.write_text((json.dumps(record) + "\n") * 2)
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                hybrid.load_points(path)

    def test_squad_filter_only_uses_changed_observations(self):
        rows = [dict(names=["A"]), dict(names=["B"]), dict(names=["C"])]
        old = [dict(cards=[dict(name="D")]), dict(cards=[dict(name=None)]), dict(cards=[])]
        new = [dict(cards=[dict(name="D", chosen=True)]), dict(cards=[dict(name="D")]), dict(cards=[])]
        self.assertEqual(recheck.changed_rows(rows, old, new), [rows[1]])
        with self.assertRaises(ValueError):
            recheck.changed_rows(rows, old, new[:2])

    def test_recheck_denominators_and_limits_do_not_use_the_answer_key(self):
        rows = [dict(device="pc", group=g, level=2, names=["A"]) for g in
                ("paid", "single", "single", "early", "early")]
        self.assertEqual(list(recheck.select(rows, "pc", 1)), [rows[1], rows[3]])
        cards = [dict(name="A", source="model", index=2, chosen=True)]
        checks = dict(choices=1, checked=1, matched=1, negatives=0, false_accept=0, false_taken=0)
        reads = [dict(level=2, phase=True, cards=cards, targets=checks)]
        summary = recheck.summarize([rows[1]], reads)
        self.assertEqual(summary["complete_rows"], 1)
        self.assertEqual(summary["negatives"], 0)
        rows[1]["names"] = ["B"]
        wrong = recheck.summarize([rows[1]], reads)
        self.assertEqual(wrong["complete_rows"], 0)
        self.assertEqual(wrong["matched"], 1)


class BurstTests(unittest.TestCase):
    def test_fill_only_blanks_for_an_agreeing_identity(self):
        anchor = dict(name="A", tier=None, gold=None)
        regular = dict(name="A", tier=4, gold=False)
        elite = dict(name="A", tier=4, gold=True)
        self.assertEqual(burst.fill(anchor, [regular]), regular)
        self.assertEqual(burst.fill(anchor, [elite, elite], 2), elite)
        self.assertEqual(burst.fill(anchor, [elite], 2), anchor)
        self.assertEqual(burst.fill(anchor, [regular, elite]), anchor)
        self.assertEqual(burst.fill(anchor, [regular, dict(regular, tier=5)]), anchor)
        self.assertEqual(burst.fill(anchor, [elite, dict(elite, name="B")]), anchor)
        self.assertEqual(burst.fill(regular, [elite, elite]), regular)
        unknown = dict(anchor, name=None)
        self.assertEqual(burst.fill(unknown, [elite]), unknown)
        self.assertIsNone(anchor["gold"])

    def test_track_validation_and_no_dropped_anchors(self):
        a = dict(region="bench", x=1, y=5, frame=0, track="a", name="A", tier=4, gold=True)
        b = dict(a, frame=3)
        reading = dict(name="A", tier=None, gold=None)
        other = dict(name="A", tier=4, gold=True)
        results = burst.summarize([a, b, dict(a, track="b")], [reading, other, reading])
        self.assertEqual(results["elite/one"]["joint_ok"], 1)
        self.assertEqual(results["elite/two"]["blank"], 2)
        self.assertEqual(results["elite/anchor"]["positions"], 2)
        for bad in ([b], [a, a], [a, dict(b, x=9)], [a, dict(b, gold=False)]):
            with self.assertRaises(ValueError):
                list(burst.tracks(bad))


class ReportTests(unittest.TestCase):
    def test_hybrid_report_rebuilds_and_rejects_corrupt_totals(self):
        path = BENCH / "hybrid"
        data = json.loads((path / "measurements.json").read_bytes())
        self.assertEqual(hybrid_report.render(data), (path / "REPORT.md").read_text(encoding="utf8"))
        row = data["original/pc/cards"]["counts"]["candidate"]["free_operator"]
        row["ok"] += 1
        with self.assertRaisesRegex(ValueError, "denominator"):
            hybrid_report.validate(data)
        row["ok"] -= 1
        row["gained"] += 1
        with self.assertRaisesRegex(ValueError, "Unpaired"):
            hybrid_report.validate(data)
        row["gained"] -= 1
        data["checks"]["pc/candidate"]["checked"] -= 1
        with self.assertRaisesRegex(ValueError, "coverage"):
            hybrid_report.validate(data)

    def test_hybrid_quantiles_pool_samples_but_keep_peak_process(self):
        runs = [dict(ms=[1, 4], cold_ms=100, peak_mib=5, cpu_cores=1),
                dict(ms=[2, 3], cold_ms=150, peak_mib=4, cpu_cores=2)]
        p50, p95, cold, peak, cores = hybrid_report.timing(runs, 2, 2)
        self.assertEqual((p50, cold, peak, cores), (2.5, 125, 5, 1.5))
        self.assertAlmostEqual(p95, 3.85)
        runs[0]["ms"] = [4, 1]
        with self.assertRaisesRegex(ValueError, "Invalid timings"):
            hybrid_report.timing(runs, 2, 2)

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
