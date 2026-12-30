"""Synthetic two-frame shelf templates. No stream images or version data."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from vodpipe import prep_item_icons as icons
from vodpipe.prep_scan import digest


def source(name):
    return icons.recording({"source": name})


class IconBankTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(813)
        a, b, c = rng.integers(0, 256, (3, 2, 110, 78, 3), dtype=np.uint8)
        self.clips = np.stack((a, a, b, b, c))
        self.rules = {"A": (1, -1), "B": (1, 0), "C": (2, 0)}
        self.rows = [dict(event=f"e{i}", game=i+1, round=2, source=source(str(i)),
                          name=name, tier=self.rules[name][0], layout=506, index=1, times=[1., 1.2])
                     for i, name in enumerate("AABBC")]
        self.plan = dict(game=8, source=source("query"), tier=1, layout=506, index=0, times=[1.1, 1.3])
        self.bank = icons.Bank(self.rows, self.clips, self.rules, "test")

    def test_match_needs_two_independent_events_and_a_rival_at_the_same_tier(self):
        hit = self.bank.match(self.plan, self.clips[0])
        self.assertEqual((hit["name"], hit["rule"]), ("A", [1, -1]))
        self.assertEqual([v["rival"] for v in hit["votes"]], ["B", "B"])
        self.assertEqual(len(hit["votes"][0]["refs"]), 2)
        for changes in (dict(game=1), dict(source=source("1")), dict(tier=2), dict(tier=4)):
            self.assertIsNone(self.bank.match(dict(self.plan, **changes), self.clips[0]))
        self.assertIsNone(self.bank.match(self.plan, self.clips[0][:1]))
        self.assertIsNone(self.bank.match(self.plan, np.stack((self.clips[0, 0], self.clips[2, 1]))))
        self.assertIsNone(self.bank.match(self.plan, np.zeros_like(self.clips[0])))
        labels = deepcopy(self.rows)
        labels[2]["name"] = "A"
        labels[1]["name"] = "B"
        self.assertIsNone(icons.Bank(labels, self.clips, self.rules, "test").match(self.plan, self.clips[0]))

    def test_leave_recording_and_game_out(self):
        self.assertEqual(self.bank.audit()["totals"], dict(total=5, abstain=5, unrepresented=1))
        rows = self.rows + [dict(self.rows[0], game=6, source=source("5"), event="e5")]
        bank = icons.Bank(rows, self.clips[[0, 1, 2, 3, 4, 0]], self.rules, "test")
        self.assertEqual(bank.audit()["by_name"]["A"], dict(total=3, agree=3))
        rows = deepcopy(rows)
        rows[-1]["source"] = rows[0]["source"]
        bank = icons.Bank(rows, bank.clips, self.rules, "test")
        self.assertEqual(bank.audit()["by_name"]["A"], dict(total=3, agree=1, abstain=2))
        rows[-1]["event"] = rows[0]["event"]
        with self.assertRaises(ValueError):
            icons.Bank(rows, bank.clips, self.rules, "test")

    def test_audit_shows_the_actual_conflicting_class(self):
        clips = self.clips.copy()
        clips[0] = self.clips[2]
        report = icons.Bank(self.rows, clips, self.rules, "test").audit()
        self.assertEqual(report["totals"]["different"], 1)
        self.assertEqual(report["disagreements"][0]["predicted"], "B")

    def test_counterfeit_votes_or_stale_identifiers_are_rejected(self):
        for change in (lambda v: v.update(gap=.04), lambda v: v.update(gap=float("inf")),
                       lambda v: v.update(name="B"), lambda v: v.update(rival="A"),
                       lambda v: v["refs"][0].update(game=8),
                       lambda v: v["refs"][0].update(source=source("query")),
                       lambda v: v["refs"][1].update(v["refs"][0]),
                       lambda v: v["refs"][1].update(score=.15)):
            hit = self.bank.match(self.plan, self.clips[0])
            change(hit["votes"][0])
            self.assertFalse(icons.check(hit, self.plan["source"], 8))

    def test_local_round_trip_detects_version_and_pixel_changes(self):
        with TemporaryDirectory() as tmp:
            items, dest = Path(tmp)/"items.json", Path(tmp)/"local.npz"
            items.write_text(json.dumps({n: dict(name=n, tier=t, duration=d, itemType="EQUIP")
                                         for n, (t, d) in self.rules.items()}), encoding="utf8")
            bank = icons.Bank(self.rows, self.clips, self.rules, digest(items))
            bank.save(dest)
            self.assertEqual(icons.Bank.load(dest, items).key, bank.key)
            with self.assertRaises(ValueError):
                bank.save(items)
            with np.load(dest, allow_pickle=False) as archive:
                clips, meta = archive["clips"], archive["meta"]
            clips[0, 0, 0, 0, 0] ^= 1
            np.savez(dest, meta=meta, clips=clips)
            with self.assertRaisesRegex(ValueError, "Stale"):
                icons.Bank.load(dest, items)
            bank.save(dest)
            items.write_text("{}", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Different version"):
                icons.Bank.load(dest, items)

    def test_exclusions_exact_version_and_separate_event_keys(self):
        with TemporaryDirectory() as tmp:
            f = Path(tmp)/"exclude.json"
            key = icons.field_id(self.rows[1])
            data = dict(schema=icons.SCHEMA, version="test", disabled=[key])
            f.write_text(json.dumps(data), encoding="utf8")
            self.assertEqual(icons.exclusions(f, "test"), {key})
            self.assertEqual(icons.exclusions(None, "test"), set())
            with self.assertRaises(ValueError):
                icons.exclusions(f, "other")
            with self.assertRaises(ValueError):
                icons.Bank(self.rows, self.clips, self.rules, "test", disabled=[key])
            enabled = [0, 2, 3, 4]
            bank = icons.Bank([self.rows[i] for i in enabled], self.clips[enabled], self.rules,
                              "test", disabled=[key])
            self.assertIsNone(bank.match(self.plan, self.clips[0]))
            self.assertEqual(bank.disabled, [key])
            f.write_text(json.dumps(dict(data, disabled=[key, key])), encoding="utf8")
            with self.assertRaises(ValueError):
                icons.exclusions(f, "test")

    def test_review_embeds_only_crops_and_links_and_rechecks_claims(self):
        from unittest.mock import patch
        from vodpipe import prep_icon_review as review
        samples, keys, counts = review.catalogue(self.bank)
        self.assertEqual(counts["abstain"], 5)
        self.assertEqual(len(keys), 5)
        result = self.bank.match(self.plan, self.clips[0])
        evidence = dict(key=self.bank.key, times=self.plan["times"],
                        scores=[v["score"] for v in result["votes"]],
                        gaps=[v["gap"] for v in result["votes"]])
        rack = dict(kind="gain", origin="t0", layout=506, tier=1, item_icon=evidence)
        q = dict(game=8, round=2, track=dict(rack=rack, name="A", flags=["item_from_icon"], applied=True,
                                             target="</script><bad>"))
        with patch.object(review, "images", return_value=self.clips[0]):
            hit = review.compare(self.bank, keys, q, dict(source="query"), None)
            self.assertEqual({r["i"] for r in hit["votes"][0]["refs"]}, {0, 1})
            html = review.render(self.bank, samples, counts, [hit])
            self.assertNotIn("</script><bad>", html)
            self.assertNotIn(self.rows[2]["source"], html)
            self.assertNotIn("__ICON_DATA__", html)
            evidence["scores"][0] = .20
            with self.assertRaisesRegex(ValueError, "reproduce"):
                review.compare(self.bank, keys, q, dict(source="query"), None)
            evidence["key"] = "different"
            with self.assertRaisesRegex(ValueError, "exact"):
                review.compare(self.bank, keys, q, dict(source="query"), None)

    def test_no_surviving_exclusions_or_templates_causes_no_publish(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            items, exclude, output = [root / v for v in ("items.json", "exclusions.json", "test.npz")]
            items.write_text('{"a":{"itemType":"EQUIP","name":"A","tier":1,"duration":-1}}', encoding="utf8")
            example = self.rows[0]
            data = dict(schema=icons.SCHEMA, version=digest(items), disabled=[icons.field_id(example)])
            exclude.write_text(json.dumps(data), encoding="utf8")
            fixture = dict(source="recording", game=1, round=2, key="abc", board_key="abc")
            with (patch.object(icons, "bounded_jobs", return_value=[fixture]),
                  patch.object(icons, "records", return_value=[fixture]),
                  patch.object(icons, "source_for", return_value="video"),
                  patch.object(icons, "video") as video,
                  patch.object(icons, "examples", return_value=[example]),
                  patch.object(icons, "images", return_value=self.clips[0]) as images):
                with self.assertRaisesRegex(ValueError, "No multi-frame"):
                    icons.build([], root, [1], items, output, exclude=exclude)
                images.assert_not_called()
                video.return_value.release.assert_called_once()
                self.assertFalse(output.exists())
                exclude.write_text(json.dumps(dict(data, disabled=["a"*64])), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "Stale"):
                    icons.build([], root, [1], items, output, exclude=exclude)
                self.assertFalse(output.exists())
                self.assertEqual(icons.build([], root, [1], items, output)["total"], 1)
                self.assertEqual(icons.Bank.load(output, items).rows, [example])

    def test_source_requires_native_title_and_linked_trace(self):
        q = dict(id="q", name="A", action="equip", t_s=2.,
                 proof=dict(name_frames=3, name_times=[1.6, 1.7, 1.8], drag_start=1.5))
        info = dict(source="recording", game=1, round=1)
        row = dict(info, start=1., t=3., actions=[q])
        step = dict(id="q", origin="t0", name="A", applied=True, ref="ref", flags=[],
                    evidence=dict(before=dict(times=[1.2, 1.3], shelf=[1, None, None, None, None], layout=506)))
        ledger = dict(info, steps=[step])

        def trained():
            row["key"] = ledger["trace_key"] = icons._key(row)
            ledger["key"] = icons._key(ledger)
            return list(icons.examples(row, ledger, self.rules))
        self.assertEqual(trained()[0]["source"], source("recording"))
        for flag in ("item_from_icon", "item_detail_check"):
            step["flags"] = [flag]
            self.assertEqual(trained(), [])
        step["flags"].clear()
        q["proof"]["name_frames"] = 2
        self.assertEqual(trained(), [])
        q["proof"].update(name_frames=3, name_times=[1.8]*3)
        self.assertEqual(trained(), [])
        q["proof"]["name_times"] = [1.6, 1.7, 1.8]
        step["evidence"]["before"]["times"][-1] = 1.6
        self.assertEqual(trained(), [])
        row["source"] = "different"
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            list(icons.examples(row, ledger, self.rules))
