"""No game data. A synthetic sprite exercises the optional review-only path."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from vodpipe import board_summons as module
from vodpipe.board_summons import Summons, observe, suggest, targets, verify_summons
from vodpipe.io import jsonl


def sprite():
    canvas = np.zeros((140, 160, 4), np.uint8)
    cv2.circle(canvas, (80, 95), 15, (255, 255, 255, 255), -1)
    cv2.circle(canvas, (73, 92), 4, (25, 25, 25, 255), -1)
    cv2.rectangle(canvas, (76, 105), (79, 118), (35, 35, 155, 255), -1)
    return canvas


def vote(dt, score=.65, name="small", digest=None):
    return dict(unit=name, score=score, passed=True, dt=dt, digest=digest or str(dt))


def example():
    s = dict(key="abc", game=3, round=15, t=1., source="local", status="partial",
             cells=[dict(cell="5,10", kind="unknown", name=None, review=True,
                         reason="weak_pose", combat_only=True),
                    dict(cell="6,11", kind="operator", review=False,
                         name="owner", reason="lock_texture")])
    raw = {**s, "cells": [dict(s["cells"][0], xy=[300, 400]), dict(s["cells"][1], xy=[410, 320])]}
    return raw, s


class Comparisons(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"summons.npz"

    def bank(self, names, images):
        np.savez(self.path, names=np.array(names), bgra=np.array(images))
        return Summons(self.path)

    def test_perspective_and_mirror(self):
        bank = self.bank([["small", "owner", "idle"]], [sprite()])
        for row, poses in bank.bank.items():
            for _, _, index, flip, scale, dx, dy, gray, _ in poses:
                crop = np.full((118, 112, 3), 144, np.uint8)
                y, x = 93+dy, 56+dx
                crop[y:y+gray.shape[0], x:x+gray.shape[1]] = gray[:, :, None]
                result = bank.fit(crop, row)
                self.assertTrue(result["passed"])
                self.assertEqual((index, flip, [0, 0]), (result["index"], result["mirror"], result["offset"]))
                self.assertAlmostEqual(scale, result["scale"], places=4)
        self.assertFalse(bank.fit(np.full_like(crop, 144), 10)["passed"])

    def test_competing_identities_do_not_count_as_pose_variants(self):
        bank = self.bank([["small", "A", "x"], ["similar", "B", "x"]], [sprite(), sprite()])
        gray = bank.bank[9][0][-2]
        crop = np.full((118, 112, 3), 144, np.uint8)
        crop[45:45+gray.shape[0], 37:37+gray.shape[1]] = gray[:, :, None]
        fit = bank.fit(crop, 9)
        self.assertGreater(fit["score"], .8)
        self.assertFalse(fit["passed"])
        self.assertEqual(fit["gap"], 0.)

    def test_reject_malformed_or_unregistered_sprites(self):
        labels = [["small", "owner", "x"]]
        for metadata, imgs in [
                ([["", "owner", "x"]], [sprite()]),
                (labels, [sprite().astype(np.float32)]),
                (labels, [sprite()[:, :120]]),
                (labels, [sprite()*0]),
                (labels, [np.roll(sprite(), 40, 1)]),
                (labels + [["small", "other", "y"]], [sprite(), sprite()])]:
            with self.assertRaises(ValueError):
                self.bank(metadata, imgs)

    def test_duplicate_times_frozen_images_and_late_sightings(self):
        def result(readings, owners=("owner",)):
            return suggest(readings, {"small": "owner"}, owners)
        good = [vote(0), vote(300), vote(400)]
        self.assertEqual(result(good), ("small", "summon_template"))
        self.assertEqual(result(good, ())[1], "missing_owner")
        self.assertEqual(result(good+[vote(600, name="other")])[1], "conflict")
        for bad in ([], good[:2], [vote(0), vote(1), vote(300)], [vote(0), vote(0), vote(500)],
                    [vote(0), vote(200), vote(800, digest="200")],
                    [vote(t, .53) for t in (0, 400, 700)], [vote(t) for t in (1600, 1900, 2200)]):
            self.assertIsNone(result(bad)[0])

    def test_only_combat_only_unknowns_can_trigger(self):
        raw, snap = example()
        self.assertEqual(targets(snap), ["5,10"])
        for changes in [dict(opening_warning="late_view"), dict(round=13), dict(t=None), dict(status="ok")]:
            self.assertEqual(targets(dict(snap, **changes)), [])
        for changes in [dict(name="unit"), dict(kind="shield"), dict(review=False), dict(combat_only=False)]:
            self.assertEqual(targets(dict(snap, cells=[dict(snap["cells"][0], **changes)])), [])

    def exercise(self, times, *, lost=False, camera=False, visible=True, duplicate=False, owner=True,
                 sparse_votes=None):
        raw, snap = example()
        if not owner:
            snap["cells"][1]["reason"] = "battle"
        original = deepcopy((raw, snap))
        cap, bank, ui = Mock(), Mock(), Mock()
        cap.get.side_effect = lambda k: 30 if k == cv2.CAP_PROP_FPS else 300
        bank.owners = {"small": "owner"}
        bank.fit.side_effect = lambda *_: vote(42)
        if sparse_votes is not None:
            bank.fit.side_effect = [dict(vote(t), passed=t in sparse_votes) for t in times]
        ui.battle.return_value = "boss" if visible else "other"
        frames = [(t, 1+t/1000, np.full((720, 1280, 3), 42 if duplicate else i, np.uint8))
                  for i, t in enumerate(times)]
        bars = [{"5,10": [300, 400]} if not lost or t in (0, 400, 500, 600) else {} for t in times]
        with (patch.object(module, "sparse", return_value=iter(frames)) as decoder,
              patch.object(module, "same_view", return_value=not camera),
              patch.object(module, "anchors", side_effect=bars)):
            item = observe(cap, {"start": 0., "until": 4.}, raw, snap, ui, bank, self.path.parent)
        self.assertEqual((raw, snap), original)
        if owner:
            self.assertEqual(decoder.call_args.args[-1], 4.)
        else:
            decoder.assert_not_called()
        self.assertEqual(len(item["cells"]), 1)
        cell = item["cells"][0]
        self.assertTrue(cell["review"])
        for hit in cell["readings"]:
            if hit["passed"]:
                self.assertTrue((self.path.parent/hit["image"]).is_file())
            else:
                self.assertNotIn("image", hit)
        return cell

    def test_stops_after_confirmation_and_never_mutates_opening(self):
        item = self.exercise(range(0, 1600, 100))
        self.assertEqual(item["candidate"], "small")
        self.assertEqual(len(item["readings"]), 5)
        self.assertEqual(self.exercise(range(0, 700, 100), owner=False)["reason"], "missing_owner")

    def test_never_bridge_cuts_or_missing_bar(self):
        for kwargs in (dict(lost=True), dict(camera=True), dict(visible=False), dict(duplicate=True)):
            self.assertIsNone(self.exercise(range(0, 700, 100), **kwargs)["candidate"])

    def test_only_early_evidence_justifies_denser_sampling(self):
        times = [*range(0, 1501, 100), 1533, 1567, 1600]
        item = self.exercise(times, sparse_votes={200, 1533, 1567})
        self.assertEqual(item["candidate"], "small")
        self.assertTrue(item["dense"])
        self.assertEqual(item["readings"][-1]["dt"], 1567)
        late = self.exercise(times, sparse_votes={1533, 1567, 1600})
        self.assertFalse(late["dense"])
        self.assertIsNone(late["candidate"])

    def test_stale_inputs_fail_before_decoding(self):
        out = self.path.parent
        raw, snap = example()
        job = dict(game=3, round=15, start=0, end=2, source="local", video="clip")
        jsonl(out/"boards.jsonl", [raw])
        jsonl(out/"board_snapshots.jsonl", [dict(snap, key="stale")])
        with (patch.object(module, "check_jobs"), patch.object(module, "snapshots", return_value=[snap]),
              patch.object(module, "video") as decoder):
            with self.assertRaisesRegex(ValueError, "snapshots"):
                verify_summons([job], out, out, out, None, self.path)
            decoder.assert_not_called()
