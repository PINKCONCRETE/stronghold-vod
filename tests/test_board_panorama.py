"""Synthetic overview geometry, temporal votes and isolation from the opening pass."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from vodpipe.board_panorama import (_Battle, _eligible, _overview, _visible, bars, diagnose,
                                    locate, observe, project, verify_panorama)
from vodpipe.io import field_id, jsonl, records


POINTS = {(1, 9), (1, 10), (2, 10), (3, 10), (1, 11), (2, 11)}


def image(ref, points):
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[622:654, 620:662] = ref[:, :, None]
    for p in points:
        x, y = project("right", p)
        frame[y-1:y+3, x-31:x+31] = (225, 185, 115)
    return frame


def opening():
    cells = [dict(cell="%d,%d" % p, review=p == (1, 9), evidence=[], high=False,
                  xy=[250+p[0]*80, 450-(p[1]-9)*70], reason="weak_pose")
             for p in sorted(POINTS)]
    frames = [dict(dt=dt, mode="boss", view=True, bars={c["cell"]: c["xy"] for c in cells})
              for dt in (0, 200)]
    return dict(game=1, round=14, source="clip", key="k", profile="p", schema=1, frames=frames,
                cells=cells, t=10., status="partial", origin="indexed", prep_stage=None,
                transition=dict(t=7.9, confirmed=8., color="red"))


def reading(t, pose=None, texture=None):
    def hit(name):
        return dict(top=name, passed=bool(name), score=.82, gap=.17)
    return dict(t=t, pose=hit(pose), texture=hit(texture))


class PanoramaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)
        self.ref = np.random.default_rng(16).integers(0, 256, (32, 42), dtype=np.uint8)

    def test_cue_requires_a_nonconstant_registered_grayscale_patch(self):
        path = self.out/"overview.npz"
        np.savez(path, overview=self.ref)
        target = _overview(self.out)
        self.assertTrue(_visible(image(self.ref, POINTS), target))
        self.assertFalse(_visible(image(255-self.ref, POINTS), target))
        for invalid in (self.ref[:, 1:], self.ref.astype(float), np.zeros_like(self.ref)):
            np.savez(path, overview=invalid)
            with self.assertRaises(ValueError):
                _overview(self.out)

    def test_projected_bars_exclude_flashes_and_respect_zero_column(self):
        points = POINTS | {(0, 12)}
        frame = image(self.ref, points)
        x, y = project("left", (7, 11))
        frame[y-15:y+15, x-33:x+33] = (225, 185, 115)
        self.assertEqual(bars(frame), dict(left=set(), right=points))

    def test_unique_footprint_requires_three_contiguous_samples(self):
        def run(left, right=POINTS):
            return [(t, dict(left=left, right=right)) for t in (-1000, -800, -600)]
        good = run(set())
        proof, reason = locate(POINTS, good)
        self.assertIsNone(reason)
        self.assertEqual(proof["side"], "right")
        mirror = {(10-x, y) for x, y in POINTS}
        for seq in (run(POINTS), run(mirror), run({(9-x, y) for x, y in POINTS}),
                    run(mirror, set()), run(set(), POINTS | {(4, 9)}), good[:2],
                    good[:1]*3, good[:1]+good[-1:], good+[(-400, dict(left=POINTS, right=set()))]):
            self.assertIsNone(locate(POINTS, seq)[0])
        self.assertIsNone(locate({(1, 10)}, good)[0])

    def test_only_unlocked_own_pending_boss_windows(self):
        row = opening()
        self.assertTrue(_eligible(row))
        self.assertTrue(_eligible(dict(row, prep_stage="ready_wait", prep_times=[1., 1.1])))
        for kw in (dict(round=13), dict(origin="late_view"), dict(origin="unconfirmed"),
                   dict(prep_stage="folded", prep_times=[1., 1.1]), dict(status="ok"),
                   dict(interrupted=True), dict(cells=[])):
            self.assertFalse(_eligible(dict(row, **kw)))

    def test_keep_channels_and_opening_votes_separate(self):
        cell = dict(evidence=[], reason="weak_pose", cell="2,10")
        for seq in ([reading(1., "a")]*4, [reading(1., "a"), reading(1.099, "a")],
                    [reading(1., "a"), reading(1.6, "a")],
                    [reading(1., "a"), reading(1.1, texture="a")],
                    [reading(t, texture="a") for t in (1., 1.05, 1.1)]):
            self.assertIsNone(diagnose(cell, seq)["candidate"])
        pose = [reading(t, "a") for t in (1., 1.1)]
        self.assertEqual(diagnose(cell, pose)["reason"], "pose")
        both = [reading(t, "a", "a") for t in (1., 1.1, 1.2)]
        answer = diagnose(cell, both)
        self.assertEqual((answer["candidate"], answer["reason"], answer["review"]), ("a", "both", True))
        conflict = diagnose(cell, both+[reading(1.3, "b")])
        self.assertIsNone(conflict["candidate"])
        self.assertEqual(conflict["texture"]["candidate"], "a")
        self.assertEqual(conflict["pose"]["reason"], "identity_conflict")
        rival = dict(cell, evidence=[dict(top="other", passed=True)])
        self.assertIsNone(diagnose(rival, both)["candidate"])
        self.assertIsNone(diagnose(rival, [])["candidate"])
        self.assertIsNone(diagnose(dict(cell, reason="identity_conflict"), both)["candidate"])

    def test_time_and_view_guards_before_any_fit(self):
        cap = Mock()
        cap.get.side_effect = lambda prop: 30 if prop == cv2.CAP_PROP_FPS else 600
        job = dict(start=7., until=10.1)
        frames = [(dt, 10+dt/1000, image(self.ref, POINTS)) for dt in (-1000, -800, -600)]
        row = opening()
        with patch("vodpipe.board_panorama.sparse", return_value=frames[:2]) as decode:
            result = observe(cap, job, row, self.ref, (), self.out)
            self.assertEqual(result["status"], "unconfirmed_layout")
            self.assertEqual(decode.call_args.args[-2:], (8., 10.))
            for changed in (dict(row, t=10.1), dict(row, t=6.)):
                with self.assertRaises(ValueError):
                    observe(cap, job, changed, self.ref, (), self.out)
            row["frames"][1]["view"] = False
            self.assertEqual(observe(cap, job, row, self.ref, (), self.out)["status"], "unconfirmed_own")
            decode.assert_called_once()
        texture, pose = Mock(), Mock()
        cut = [(0, 9., image(255-self.ref, POINTS))]
        with patch("vodpipe.board_panorama.sparse", side_effect=[frames, cut]):
            result = observe(cap, job, opening(), self.ref, (texture, pose), self.out)
        self.assertEqual(result["status"], "overview_cut")
        pose.fit.assert_not_called()

    def test_batch_identity_and_independent_evidence(self):
        clip = self.out/"clip"
        clip.write_bytes(b"synthetic")
        job = dict(game=1, round=14, source="clip", video=str(clip), start=7., until=11.)
        board = opening()
        board["key"] = field_id(["p", job, clip.stat().st_size, clip.stat().st_mtime_ns])
        file = self.out/"boards.jsonl"
        jsonl(file, [board])
        before = file.read_bytes()
        np.savez(self.out/"overview.npz", overview=self.ref)
        cap = Mock()
        cap.get.side_effect = lambda prop: 30 if prop == cv2.CAP_PROP_FPS else 600
        frames = [(dt, 10+dt/1000, image(self.ref, POINTS)) for dt in (-1000, -800, -600)]
        with (patch("vodpipe.board_panorama.video", return_value=cap),
              patch("vodpipe.board_panorama.sparse", return_value=frames),
              patch("vodpipe.board_panorama.LockMatcher") as lock,
              patch("vodpipe.board_panorama._Battle") as battle):
            lock.return_value._inspect.return_value = dict(hits=[reading(0, texture="a")["texture"]])
            battle.return_value.fit.return_value = reading(0, "a")["pose"]
            self.assertEqual(verify_panorama([job], self.out, self.out), {"suggestions": 1})
            cap.release.assert_called_once()
        result = records(self.out/"board_panorama.jsonl")[0]
        self.assertEqual(len(result["cells"]), 1)
        self.assertEqual(result["cells"][0]["candidate"], "a")
        for hit in result["cells"][0]["readings"]:
            self.assertTrue((self.out/hit["image"]).is_file())
        self.assertEqual(before, file.read_bytes())
        for other in (dict(job, round=15), dict(job, until=13.), dict(job, source="other")):
            with self.assertRaises(ValueError):
                verify_panorama([other], self.out, self.out)
        jsonl(file, [board, dict(board, round=15, profile="other")])
        with self.assertRaises(ValueError):
            verify_panorama([job], self.out, self.out)
        jsonl(file, [board])
        clip.write_bytes(b"new recording")
        with self.assertRaises(ValueError):
            verify_panorama([job], self.out, self.out)

    def test_native_patch_uses_the_supplemental_motion_dictionary(self):
        sprites = np.zeros((2, 140, 160, 4), np.uint8)
        sprites[:, 44:110, 50:100, 3] = 255
        names = np.array([["a", "skin", "back"], ["b", "skin", "front"]])
        np.savez(self.out/"poses.npz", names=names, bgra=sprites)
        np.savez(self.out/"boss_poses.npz", names=names[:1], bgra=sprites[:1], motion=["idle"])
        model = _Battle(self.out)
        self.assertEqual(len(model.names), 3)
        visible = POINTS | {(0, 10)}
        for point in ((1, 9), (0, 10)):
            hit = model.fit(image(self.ref, visible), "right", point, visible)
            self.assertFalse(hit["passed"])
