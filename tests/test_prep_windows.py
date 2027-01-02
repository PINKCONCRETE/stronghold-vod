"""Shop expansion must be tied to the exact source, manifest and opening."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vodpipe.board_end import source_for
from vodpipe.io import field_id, jsonl, records
from vodpipe.prep_windows import plan, scan, verify


class MeasuredShopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clip = self.root/"video.dat"
        self.clip.write_bytes(b"fixture")
        self.job = dict(source="a", video=str(self.clip), game=7, round=1, start=5., end=9.)
        self.jobs = [self.job, dict(self.job, start=21., end=25., round=2)]
        self.board = dict(game=7, round=1, source="a", profile="match", t=18.,
                          key=self.key(dict(self.job, until=21.), "match"))

    def key(self, job, profile):
        st = self.clip.stat()
        return field_id([profile, job, st.st_size, st.st_mtime_ns])

    def test_round_truncation_and_earlier_opening_are_both_supported(self):
        for t in (7., 19.):
            board = dict(self.board, t=t)
            (job, boundary), = plan(self.jobs, [self.job], [board])
            self.assertEqual(job["end"], t)
            self.assertEqual(self.job["end"], 9.)
            row = dict(game=7, round=1, source="a", frames=10, through=boundary,
                       profile="shop", key=self.key(job, "shop"))
            self.assertEqual(source_for(row, self.job), self.clip)
            verify(row, board)
            with self.assertRaises(ValueError):
                verify(row, dict(board, t=t+.1))
            with self.assertRaises(ValueError):
                source_for(row, dict(self.job, end=10.))
            with self.assertRaises(ValueError):
                source_for(dict(row, through=dict(boundary, until=17.5)), self.job)

    def test_unselected_round_still_bounds_search(self):
        for t in (5., 21.01, float("nan")):
            with self.assertRaises(ValueError):
                list(plan(self.jobs, [self.job], [dict(self.board, t=t)]))
        with self.assertRaises(ValueError):
            list(plan(self.jobs, [self.job], []))

    def test_video_replacement_fails_closed(self):
        self.clip.write_bytes(b"other recording")
        with self.assertRaises(ValueError):
            list(plan(self.jobs, [self.job], [self.board]))

    def test_only_the_scanner_receives_the_adjusted_job(self):
        def fake_scan(jobs, *args, shop_font, shop_art):
            self.assertEqual(jobs[0]["end"], 18.)
            self.assertEqual(shop_font, self.root/"test.ttf")
            self.assertEqual(shop_art, self.root/"data"/"version")
            return [dict(game=7, round=1, key=self.key(jobs[0], "shop"),
                         profile="shop", source="a", frames=0)]
        jsonl(self.root/"boards.jsonl", [self.board])
        with patch("vodpipe.scan.scan", fake_scan):
            result = scan(self.jobs, [self.job], self.root, self.root, None, 10, False, {}, None, None,
                          shop_font=self.root/"test.ttf", shop_art=self.root/"data"/"version")
        self.assertEqual(records(self.root/"windows.jsonl"), result)
        self.assertEqual(source_for(result[0], self.job), self.clip)
        self.assertEqual(result[0]["through"]["board"], self.board["key"])
        verify(dict(game=7, round=1, source="a", frames=0), self.board)
