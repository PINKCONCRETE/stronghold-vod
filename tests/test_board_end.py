"""Offline outcome tests. No local templates, recordings or caches required."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from vodpipe.board_end import (AREAS, EndCues, clean_index, collect, observe, observe_spectator,
                               roster, source_for)
from vodpipe.io import field_id


class FakeCue:
    def hit(self, labels, name):
        return name in labels

    def cleared(self, labels):
        return 15 if "total" in labels else 14 if "total14" in labels else None


class EndTests(unittest.TestCase):
    def test_inverted_spectator_banner_never_counts_as_a_personal_finish(self):
        cue = EndCues.__new__(EndCues)
        rng = np.random.default_rng(8)
        cue.back = rng.integers(0, 255, (46, 50, 3), np.uint8)
        x, y, right, bottom, _ = AREAS["finish"]
        letters = rng.random((bottom-y, right-x)) > .7
        cue.templates = {"finish": np.where(letters, 0, 255).astype(np.uint8)}
        image = np.zeros((720, 1280, 3), np.uint8)
        image[y:bottom, x:right] = np.where(letters[..., None], 255, [28, 95, 234])
        self.assertIsNone(cue.spectator_finish(image))
        image[200:246, 76:126] = cue.back
        self.assertIsNotNone(cue.spectator_finish(image))
        self.assertFalse(cue.hit(image, "finish"))
        for v in ((0.,), (0., 0.), (0., .8), (0., .4)):
            events = {}
            stream = observe_spectator(((t, image) for t in v), cue, events)
            self.assertEqual(collect(stream, cue, True), (None, []))
            self.assertEqual(bool(events), v == (0., .4))

    def test_cues_are_calibrated_and_independent(self):
        gen = np.random.default_rng(7)
        image = gen.integers(0, 256, (720, 1280, 3), np.uint8)
        templates = {}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"end.npz"
            for name, (x, y, right, bottom, _) in AREAS.items():
                values = gen.integers(0, 256, (bottom-y, right-x), np.uint8)
                templates[name] = values
                image[y+3:bottom+3, x-4:right-4] = values[:, :, None]
            np.savez(path, **templates)
            cues = EndCues(path)
            for name in AREAS:
                self.assertTrue(cues.hit(image, name))
                self.assertFalse(cues.hit(np.zeros_like(image), name))
            self.assertEqual(cues.cleared(image), 15)
            alternative = gen.integers(0, 256, templates["total"].shape, np.uint8)
            np.savez(path, **templates, total14=alternative)
            cues = EndCues(path)
            x, y, right, bottom, _ = AREAS["total"]
            image[y:bottom, x:right] = alternative[:, :, None]
            self.assertEqual(cues.cleared(image), 14)
            np.savez(path, **dict(templates, total=alternative), total14=alternative)
            self.assertIsNone(EndCues(path).cleared(image))
            for invalid in (np.zeros_like(templates["finish"]), templates["finish"][1:],
                            templates["finish"].astype(float), None):
                alt = dict(templates, finish=invalid)
                if invalid is None:
                    del alt["finish"]
                np.savez(path, **alt)
                with self.assertRaises(ValueError):
                    EndCues(path)

    def test_no_singletons_duplicates_or_unrelated_result_screens(self):
        finish, cards = {"finish"}, {"complete", "total", "next"}
        screen = [(i*.4, cards) for i in range(5, 10)]
        for frames in ([], [(0, finish)], [(0, finish), (0, finish)],
                       [(0, finish), (.8, finish)], [(0, finish), (.2, set()), (.4, finish)]):
            self.assertEqual(collect(frames+screen, FakeCue(), True), (None, []))
        start = [(0., finish), (.4, finish)]
        self.assertEqual(collect(start+screen, FakeCue(), False), (start[0], []))
        self.assertEqual(collect(start+screen, FakeCue(), True), (start[0], screen))
        for bad in (screen[:2], [screen[0]]*4, screen[:2]+screen[-1:],
                    [(t, cards-{"next"}) for t, _ in screen],
                    [(t+60, cards) for t, _ in screen]):
            self.assertEqual(collect(start+bad, FakeCue(), True), (start[0], []))

    def test_disjoint_cards_never_join(self):
        labels = {"complete", "total", "next"}
        start = [(0., {"finish"}), (.4, {"finish"})]
        seq = [(i*.4, labels) for i in range(4, 14)]
        frames = start+seq[:2]+[(2.4, set())]+seq[3:6]+[(4., set())]+seq[7:]
        self.assertEqual(collect(frames, FakeCue(), True)[1], seq[3:6])
        self.assertEqual(collect(start+seq[:3]+seq[5:], FakeCue(), True)[1], seq[:3])
        failed = [(t, {"complete", "next", "total14"}) for t, _ in seq[2:5]]
        self.assertEqual(collect(start+seq[:2]+failed, FakeCue(), True)[1], failed)

    def test_cursor_outlier_does_not_become_the_middle_sample(self):
        a = np.zeros((720, 1280, 3), np.uint8)
        b = a.copy()
        b[120:147, 770:810] = 255
        self.assertIn(clean_index([(0., a), (.4, b), (.8, a)]), (0, 2))

    def test_counts_duplicate_identities_but_not_shields_or_missing_names(self):
        opening = dict(cells=[dict(name=n, kind="operator") for n in ("a", "a", "b")]
                       + [dict(kind="shield"), dict(kind="unknown")])
        slots = [dict(name=n, empty=not n) for n in ("a", "b", None, "a")]
        same = roster(opening, slots)
        self.assertTrue(same["equal"])
        self.assertEqual(same["same"], 3)
        self.assertIsNone(roster(dict(opening, opening_warning="late_view"), slots))
        self.assertIsNone(roster(opening, []))
        slots[-1]["name"] = "b"
        different = roster(opening, slots)
        self.assertEqual((different["only_opening"], different["only_cards"]), (["a"], ["b"]))
        slots[-1]["name"] = "a"
        slots[2]["empty"] = False
        unknown = roster(opening, slots)
        self.assertFalse(unknown["equal"])
        self.assertEqual(unknown["unreadable"], 1)

    def test_reject_changed_video_or_shifted_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"clip"
            path.write_bytes(b"same")
            job = dict(video=str(path), source="clip", start=1., until=9.)
            key = field_id(["p", job, path.stat().st_size, path.stat().st_mtime_ns])
            row = dict(source="clip", key=key, profile="p")
            self.assertEqual(source_for(row, job), path.resolve())
            for changed in (None, dict(job, source="other"), dict(job, until=10.)):
                with self.assertRaises(ValueError):
                    source_for(row, changed)
            path.write_bytes(b"replaced")
            with self.assertRaises(ValueError):
                source_for(row, job)

    def test_observe_stops_before_next_round(self):
        cap = Mock()
        cap.get.side_effect = [25., 2500.]
        job = dict(game=1, round=15, source="clip", start=0., until=11.5)
        raw = dict(t=10., key="k", origin="indexed")
        with patch("vodpipe.board_end.sparse", return_value=[]) as read:
            row = observe(cap, job, raw, {}, FakeCue(), None, None)
            self.assertEqual(row["status"], "no_finish")
            self.assertEqual(read.call_args.args[-1], 11.5)
            self.assertEqual(list(read.call_args.args[2]), [0, 400, 800, 1200])
            for missing in (dict(raw, origin="unconfirmed"), dict(raw, t=None)):
                self.assertEqual(observe(cap, job, missing, {}, None, None, None)["status"],
                                 "missing_anchor")
            self.assertEqual(read.call_count, 1)
