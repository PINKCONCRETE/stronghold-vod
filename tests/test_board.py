"""Offline tests, including the public scan entry point on a tiny invented scene."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from vodpipe.__main__ import main
from vodpipe.board import choose, consensus, merge_facing, merge_identity, positions, validate_resume
from vodpipe.board_details import Details
from vodpipe.board_frames import BoardUI, Snapshot, gray, guard, sparse, truncated
from vodpipe.board_prep import locked_plate
from vodpipe.board_geometry import anchors, pointer, register, _wedge
from vodpipe.board_scan import bounded_jobs
from vodpipe.concealment import (Emblem, Emblems, badge_grade, effect_route,
                                 measured, stable_state)
from vodpipe.io import catalog, jsonl, load, records, save
from vodpipe.scan import video
from vodpipe.templates import Library


def bar_scene():
    frame = np.full((720, 1280, 3), 136, np.uint8)
    frame[334:337, 645:707] = (220, 187, 118)
    frame[338:341, 645:707] = (90, 153, 114)
    return frame


def shot(slot, image=None, mode="battle", view=True, xy=(676, 323)):
    return Snapshot(slot, 20+slot*.001, slot, image if image is not None else bar_scene(),
                    mode, {"5,11": list(xy)} if xy else {}, view)


class EvidenceTests(unittest.TestCase):
    def test_grade_ignores_progress_digits_and_single_frame(self):
        rng = np.random.default_rng(8)
        lit, off = rng.integers(0, 255, size=(2, 22, 28, 3), dtype=np.uint8)
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[59:81, 416:444] = lit
        frame[49:57, 429:431] = 244
        detector = Emblems(lit, off)
        self.assertEqual(detector.read(frame).state, "I")
        frame[49:57, 429:431] = 0
        for x in (427, 431):
            frame[49:57, x:x+2] = 244
        frame[81:93, 422:437] = 255
        two = detector.read(frame)
        self.assertEqual(two.state, "II")
        self.assertEqual(stable_state([(20, two), (90, two)]), "unknown")
        self.assertEqual(stable_state([(200, two), (600, two)]), "II")
        frame[59:81, 416:444] = off
        grey = detector.read(frame)
        self.assertEqual(grey.state, "grey")
        self.assertEqual(stable_state([(200, two), (600, two), (800, grey)]), "unknown")
        frame[49:57, 426:437] = 255
        self.assertEqual(badge_grade(frame, 430, 70), "unknown")
        absent = Emblem("not_seen", 0, 0, 0., 0.)
        self.assertEqual(stable_state([(200, absent), (200, absent)]), "unknown")

    def test_concealment_needs_visible_dark_tiles_and_direct_bars(self):
        mask = np.ones((148, 136), dtype=np.float32)
        def stats(value, visible):
            return measured(np.full((148, 136, 3), value, np.uint8), mask*visible, 1.)
        def seq(value=63, visible=1):
            return [dict(dt=t, view=True, hp=True, metrics=stats(value, visible)) for t in (0, 200, 600)]
        self.assertEqual(effect_route("II", seq())["mode"], "bond_dim")
        self.assertEqual(effect_route("I", seq())["mode"], "dim_unattributed")
        self.assertEqual(effect_route("II", seq(151))["mode"], "standard")
        self.assertEqual(effect_route("II", seq(0))["mode"], "standard")
        self.assertEqual(effect_route("II", seq(40, .15))["mode"], "unclear")
        frames = seq()
        frames[0]["hp"] = frames[1]["view"] = False
        self.assertEqual(effect_route("II", frames)["mode"], "unclear")

    def test_bar_localization_on_ice_and_elevated_row(self):
        im = bar_scene()
        self.assertEqual(set(anchors(im)), {"5,11"})
        self.assertLessEqual(abs(anchors(im)["5,11"][0]-676), 1)
        im[:] = (218, 169, 109)
        self.assertEqual(anchors(im), {})
        im[315:318, 645:707] = (220, 187, 118)
        im[319:324, 645:707] = (90, 153, 114)
        self.assertEqual(set(anchors(im)), {"5,11"})
        self.assertLess(anchors(im)["5,11"][1], 310)
        with self.assertRaises(ValueError):
            register(np.zeros((80, 80, 3), np.uint8))
        self.assertEqual(register(np.zeros((800, 1280, 3), np.uint8)).shape, im.shape)

    def test_pointer_no_default_axis(self):
        blank = bar_scene()
        self.assertIsNone(pointer(blank, [676, 323], 11))
        for face in ("左", "右", "上", "下"):
            image = blank.copy()
            _, _, xx, yy = _wedge(.945, face)
            image[yy+323-126, xx+676-68] = (12, 152, 247)
            self.assertEqual(pointer(image, [676, 323], 11), face)
        image[yy[xx < 68]+323-126, xx[xx < 68]+676-68] = 136
        self.assertIsNone(pointer(image, [676, 323], 11))

    def test_short_blue_rail_requires_a_real_second_track(self):
        im = np.full((720, 1280, 3), 110, np.uint8)
        im[334:336, 645:672] = (220, 187, 118)
        self.assertFalse(anchors(im))
        im[338:340, 645:704] = (18, 137, 217)
        self.assertEqual(set(anchors(im)), {"5,11"})
        im[334:336, 645:672] = 110
        self.assertFalse(anchors(im))

    def test_cyan_goal_is_not_an_elevated_bar_in_either_direction(self):
        for x in (396, 863):
            im = np.full((720, 1280, 3), 90, np.uint8)
            im[468:472, x-53:x+51] = (221, 187, 117)
            im[382:386, x-51:x+51] = (225, 192, 125)
            self.assertTrue(anchors(im))
            loop = np.int32([[x-10, 410], [x-26, 436], [x+6, 436]])
            cv2.polylines(im, [loop], True, (252, 237, 222), 3)
            cv2.line(im, (x-10, 420), (x-10, 428), (253, 242, 232), 2)
            self.assertFalse(anchors(im))

    def test_nearby_support_stays_inside_the_opening(self):
        for a, b in [(-300, 0), (367, 600), (833, 1000)]:
            self.assertIn("5,11", positions([shot(a), shot(b)])[0])
        for a, b in [(-933, -300), (-933, 600), (600, 1800), (1800, 2000)]:
            self.assertFalse(positions([shot(a), shot(b)])[0])
        self.assertFalse(positions([shot(-300, view=False), shot(0)])[0])
        self.assertFalse(positions([shot(0), shot(367, xy=(676, 303))])[0])

    def test_view_switch_blocks_both_sides_even_if_image_returns(self):
        shots = [shot(i, view=False) for i in (-600, -300, 0, 200, 600, 1200, 1467)]
        shots[1].mode = "overlay"
        shots[4].mode = "spectator"
        self.assertEqual(guard(shots).dt, 200)
        self.assertEqual([s.dt for s in shots if s.view], [0, 200])
        self.assertEqual(set(positions(shots)[0]), {"5,11"})
        shots[2].bars = {}
        fixed, weak = positions(shots)
        self.assertFalse(fixed)
        self.assertEqual(weak[0]["cell"], "5,11")
        self.assertFalse(positions([shot(200), shot(600, xy=(676, 304))])[0])

    def test_temporal_rules(self):
        for v in ([], [(0, "A")], [(0, "A"), (0, "A")], [(0, "A"), (99, "A")],
                  [(0, "A"), (1201, "A")], [(100, "A"), (300, "A"), (500, "B")]):
            self.assertIsNone(consensus(v))
        self.assertEqual(consensus([(1300, "A"), (100, "A")])["pair"], [100, 1300])
        self.assertEqual(choose([], {}, shield=True), (None, "shield"))
        v = [(0, "A"), (300, "A")]
        self.assertEqual(choose(v, {}, late=True), (None, "late_bar"))
        self.assertEqual(choose(v, {"candidate": "B"}), (None, "identity_conflict"))
        self.assertEqual(choose([], {"candidate": "A"}), ("A", "prep_only"))
        self.assertEqual(merge_identity(v, {}, {"candidate": "B"}, [], False, False)[0], None)
        local = dict(kind="operator", label="A", stable=True)
        self.assertEqual(merge_identity([], {}, {}, [local], False, False), ("A", "detail"))
        self.assertEqual(merge_identity(v, {}, {}, [dict(local, kind="review")], False, False),
                         (None, "appearance_check"))
        self.assertEqual(merge_facing([(0, "上")], dict(facing="下", reason="stable")), (None, "conflict"))
        self.assertEqual(merge_facing([], dict(facing="左", reason="stable")), ("左", "prep"))

    def test_reopening_requires_both_camera_and_preparation_evidence(self):
        shots = [shot(0), shot(200), shot(367, view=False, mode="overlay", xy=None)]
        self.assertFalse(truncated(shots))
        shots[1].bars["6,11"] = [762, 323]
        self.assertTrue(truncated(shots))
        before, after = shots[0].bars, shots[1].bars
        self.assertIsNone(validate_resume(before, {"6,11": [762, 323]}, 500, []))
        self.assertEqual(validate_resume(before, after, 3500, [])["delay"], 3500)
        self.assertIsNone(validate_resume(before, after, 6000, []))
        f = np.full((720, 1280, 3), 128, np.uint8)
        f[229:237, 697:736] = 24
        f[231:235, 701:716] = 239
        self.assertTrue(locked_plate(f, "6,11", False))
        self.assertFalse(locked_plate(f, "5,11", False))
        for mode in ("folded", "ready_wait"):
            prep = [(9.0, f, mode), (9.2, f, mode)]
            self.assertIsNone(validate_resume(before, after, 6000, prep[:1]))
            if mode == "folded":
                self.assertEqual(validate_resume(before, after, 6000, prep)["locked"], {"6,11": [9., 9.2]})
            else:
                self.assertIsNone(validate_resume(before, after, 6000, prep))

    def test_short_icon_dip_is_not_a_vote_or_a_scene_cut(self):
        shots = [shot(d, view=False) for d in (200, 600, 1200, 1300, 1467, 1633, 2000, 2333)]
        for i in (3, 4, 6):
            shots[i].mode = "weak_battle"
        guard(shots)
        self.assertEqual([s.dt for s in shots if s.view], [200, 600, 1200, 1633])
        # A positive spectator indicator is never bridged.
        for s in shots:
            s.view = False
        shots[3].mode = "spectator"
        guard(shots)
        self.assertEqual([s.dt for s in shots if s.view], [200, 600, 1200])

    def test_camera_bound_uses_unselected_jobs(self):
        jobs = [dict(source="x", start=20, until=32), dict(source="x", start=30),
                dict(source="y", start=22)]
        self.assertEqual(list(bounded_jobs(jobs, jobs[:1]))[0]["until"], 30)
        self.assertEqual(jobs[0]["until"], 32)

    def test_catalog_only_copies_timing(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            games, bands = [], []
            for game, band in (("one", "band_bonus"), ("two", "other")):
                bands.append(dict(game=game, evidence={"band": band}, partial=False))
                games.append(dict(game=game, source="source", partial=False,
                                  rounds=[dict(round=1, start=2., end=20.,
                                               capture=dict(t=60., labels=["SECRET"]))]))
            save(root/"media/high/source_p1.mp4", "")
            save(root/"data/desk/band_candidates_v40.json", json.dumps(dict(batch="a", games=bands)))
            save(root/"data/context/a/games.json", json.dumps(games))
            w, = list(catalog(root))
            self.assertEqual((w["prep_end"], w["battle"], w["end"]), (20., 60., 32.))
            self.assertNotIn("SECRET", json.dumps(w))
            self.assertEqual(len(list(catalog(root, all_bands=True))), 2)


class BoardIntegration(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        rng = np.random.default_rng(415)
        self.ui = {k: rng.integers(0, 255, size=(*shape, 3), dtype=np.uint8)
                   for k, shape in BoardUI.SHAPES.items()}
        np.savez(self.root/"emblems.npz", **self.ui)
        self.frame = bar_scene()
        frame = self.frame
        frame[0:54, 495:750] = rng.integers(30, 220, (54, 255, 3), dtype=np.uint8)
        frame[580:665, 350:1030] = rng.integers(20, 240, (85, 680, 3), dtype=np.uint8)
        pose = np.zeros((140, 160, 4), np.uint8)
        cv2.circle(pose, (80, 59), 23, (38, 61, 215, 255), -1)
        cv2.rectangle(pose, (61, 75), (94, 112), (192, 42, 144, 255), -1)
        cv2.circle(pose, (67, 62), 8, (232, 227, 226, 255), -1)
        body = frame[204:344, 596:756]
        on = pose[:, :, 3] != 0
        body[on] = pose[on, :3]
        np.savez(self.root/"poses.npz", names=[["A", "1", "front"], ["B", "1", "back"]],
                 bgra=np.stack([pose, pose[..., [1, 2, 0, 3]]]))
        manifest = []
        g = gray(frame)
        for key in ("battle", "rest", "folded", "level"):
            sample = g[65:105, 815:880] if key == "battle" else rng.integers(0, 255, (40, 65), dtype=np.uint8)
            file = key+".png"
            (self.root/file).write_bytes(cv2.imencode(".png", sample)[1].tobytes())
            meta = dict(file=file, xyxy=[815, 65, 880, 105], search_xyxy=[810, 60, 885, 110])
            manifest.append(dict(id=key, canonical=meta))
        save(self.root/"manifest.json", json.dumps(dict(templates=manifest)))
        self.bank = Library(self.root)

    def test_detailed_view_and_boss_require_return_control_to_be_absent(self):
        ui = BoardUI(self.root/"emblems.npz", self.bank)
        self.assertEqual(ui.battle(self.frame), "battle")
        self.assertEqual(ui.battle(self.frame, True), "no_battle")
        self.frame[12:42, 568:599] = self.ui["boss"]
        self.assertEqual(ui.battle(self.frame), "other_view")
        self.frame[625:647, 622:658] = self.ui["own"]
        self.assertEqual(ui.battle(self.frame), "boss")
        self.frame[391:437, 86:136] = self.ui["back"]
        self.assertEqual(ui.battle(self.frame), "spectator")

    def test_detail_bank_requires_paired_signals_for_identity(self):
        path = self.root/"details.npz"
        data = [dict(kind="operator", label="A", channel="contrast", offset=[0, -40],
                     search=[4, 4], scale=1., cutoff=.61)]
        np.savez(path, manifest=json.dumps(data), template0=np.ones((19, 22, 3), np.float32)*.3)
        with self.assertRaises(ValueError):
            Details(path, {"A"})
        sample = gray(self.frame)[65:105, 815:880]
        data[0].update(kind="review", label="prop", channel="gray", cutoff=.9, scale=1.025)
        np.savez(path, manifest=json.dumps(data), template0=sample)
        self.frame[283:323, 676:741] = sample[:, :, None]
        detail = Details(path, {"A"})
        one, = detail.match([shot(0, self.frame)], "5,11")
        self.assertFalse(one["stable"])
        two, = detail.match([shot(0, self.frame), shot(200, self.frame)], "5,11")
        self.assertTrue(two["stable"])

    def test_cli_round_trip_and_cache(self):
        file = self.root/"synthetic.avi"
        writer = cv2.VideoWriter(str(file), cv2.VideoWriter_fourcc(*"MJPG"), 10., (1280, 720))
        self.assertTrue(writer.isOpened())
        try:
            for _ in range(27):
                writer.write(self.frame)
        finally:
            writer.release()
        cap = video(file)
        try:
            times = [t for _, t, _ in sparse(cap, 1., (0, 20, 101, 700), 0., 2.)]
            self.assertEqual(times, [1., 1.1, 1.7])
        finally:
            cap.release()
        job = dict(game=1, round=1, video=str(file), source="synthetic", start=0., end=1.,
                   prep_end=.5, battle=1.)
        jsonl(self.root/"jobs.jsonl", [job])
        dest = self.root/"batch"
        save(dest/"candidates.jsonl", "existing")
        args = ["vodpipe", "scan", "--all", "--rounds", "all", "--jobs", str(self.root/"jobs.jsonl"),
                "--out", str(dest), "--controls", str(self.root), "--board", str(self.root), "--board-only"]

        def run(extra=()):
            with patch.object(sys, "argv", args+list(extra)), redirect_stdout(io.StringIO()):
                main()
            return records(dest/"boards.jsonl")[0]

        a = run()
        self.assertEqual(a["status"], "ok", a["views"])
        self.assertEqual([(c["cell"], c["name"]) for c in a["cells"]], [("5,11", "A")])
        self.assertEqual(load(dest/"candidates.jsonl"), "existing")
        self.assertNotIn(str(self.root), load(dest/"boards.html"))
        self.assertNotIn("/*BOARD_JSON*/", load(dest/"boards.html"))
        self.assertIn('"sprite":', load(dest/"boards.html"))
        self.assertTrue(list((dest/"board-poses").glob("*.png")))
        self.assertTrue((dest/"board_flags.jsonl").is_file())
        with patch("vodpipe.board_scan.video", side_effect=AssertionError("must hit cache")):
            self.assertEqual(a, run())
        filename = next(f["image"] for f in a["frames"] if "image" in f)
        image = dest/"board"/a["key"]/filename
        self.assertTrue(image.is_file())
        image.write_bytes(b"")
        self.assertEqual(a, run())
        self.assertGreater(image.stat().st_size, 0)
        self.assertNotEqual(a["key"], run(["--no-dim"])["key"])
        # A coarse legacy window has no battle field and must be verified visually.
        job.pop("battle")
        jsonl(self.root/"jobs.jsonl", [job])
        self.assertEqual(run()["origin"], "recovered")
