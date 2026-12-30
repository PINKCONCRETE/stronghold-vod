"""Keep review-only neighbors and outside references out of automatic labels."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from vodpipe.board_audit import audit, compare
from vodpipe.board_flags import alerts, needs_supplement, snapshots
from vodpipe.board_peers import _bank, _similarity, peers
from vodpipe.board_view import PosePreview
from vodpipe.io import jsonl, records


def row(name="甲", game=1):
    cell = dict(cell="5,10", name=name, facing="右", kind="operator" if name else "unknown",
                reason="corroborated" if name else "weak_pose", review=not name,
                route="standard" if name else "bond_dim")
    return dict(game=game, round=2, t=54., key=f"k{game}", source=f"s{game}",
                origin="indexed", status="ok" if name else "partial",
                tier="I" if name else "II", cells=[cell])


def ref(**kwargs):
    return dict(dict(game=1, round=2, source="s1", cell="5,10", t=55.,
                     basis="manual", name="甲", facing="右"), **kwargs)


class AuditTests(unittest.TestCase):
    def test_screened_snapshots_do_not_leak_risky_or_late_names(self):
        risky = row("疑似邻格")
        risky["cells"][0].update(reason="battle", prep={},
                                  evidence=[dict(dt=t, passed=True, score=.81, dx=7, dy=0)
                                            for t in (0, 200)])
        late = dict(row("幸存者", 2), origin="late_view")
        gap = dict(row("甲", 3), interrupted=True)
        source = [risky, late, gap, row(None, 4)]
        raw = deepcopy(source)
        first, second, third, fourth = snapshots(source)
        self.assertEqual(source, raw)
        self.assertEqual(first["status"], "partial")
        item = first["cells"][0]
        self.assertEqual(item["flags"], ["offset"])
        self.assertTrue(item["review"])
        self.assertIsNone(item["name"])
        self.assertIsNone(item["facing"])
        self.assertNotIn("疑似邻格", str(first))
        self.assertEqual(second["cells"], [])
        self.assertEqual(second["opening_warning"], "late_view")
        self.assertEqual(third["opening_warning"], "interrupted")
        self.assertEqual(third["status"], "partial")
        self.assertEqual(third["cells"][0]["name"], "甲")
        self.assertIsNone(fourth["cells"][0]["facing"])

    def test_screened_audit_is_separate_and_rejects_outdated_output(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jsonl(root/"boards.jsonl", [row()])
            jsonl(root/"board_snapshots.jsonl", list(snapshots([row()])))
            jsonl(root/"ref.jsonl", [ref()])
            stats = audit(root, root/"ref.jsonl", screened=True)
            self.assertEqual(stats["manual"]["identity_same"], 1)
            self.assertTrue((root/"snapshot_audit.json").is_file())
            self.assertFalse((root/"board_audit.json").exists())
            self.assertTrue((root/"snapshot_pairs.jsonl").is_file())
            jsonl(root/"boards.jsonl", [row("乙")])
            with self.assertRaisesRegex(ValueError, "snapshots"):
                audit(root, root/"ref.jsonl", screened=True)

    def test_separate_groups_and_arrow(self):
        stats, pairs = compare([row()], [ref(), ref(basis="weak", name="乙")])
        self.assertEqual(stats["manual"]["identity_same"], 1)
        self.assertEqual(stats["weak"]["identity_same"], 0)
        self.assertEqual(stats["weak"]["identity_answered"], 1)
        self.assertEqual(pairs[1]["observed"], "甲")
        stats, _ = compare([row(None)], [ref()])
        self.assertEqual(stats["manual"]["pending"], 1)
        self.assertEqual(stats["manual"]["identity_answered"], 0)
        self.assertEqual(stats["manual"]["facing_same"], 1)

    def test_gaps_and_empty_cells(self):
        for board, state in (([], "missing_round"), ([dict(row(), t=48.)], "time_mismatch"),
                             ([dict(row(), origin="late_view")], "late_view"),
                             ([dict(row(), status="missing_view")], "no_board"),
                             ([dict(row(), cells=[])], "miss")):
            stats, pairs = compare(board, [ref()])
            self.assertEqual(pairs[0]["state"], state)
            self.assertEqual(stats["manual"]["located"], 0)
            self.assertEqual(stats["manual"]["identity_refs"], 1)
            self.assertEqual(stats["manual"]["identity_answered"], 0)
        refs = [ref(kind="empty", name=None, facing=None, cell=c) for c in ("5,10", "5,12")]
        stats, _ = compare([row()], refs)
        self.assertEqual(stats["manual"], {"references": 2, "empty": 1, "extra": 1})
        stats, _ = compare([row()], [ref(kind="shield", name=None, facing=None)])
        self.assertEqual(stats["manual"]["wrong_kind"], 1)
        self.assertEqual(stats["manual"]["located"], 1)

    def test_bad_references_and_duplicates(self):
        for refs in ([ref(), ref()], [ref(cell="2,6")], [ref(t=float("nan"))],
                     [ref(kind="shield")], [ref(basis="reviewer")], [ref(source="different")], []):
            with self.assertRaises(ValueError):
                compare([row()], refs)
        with self.assertRaises(ValueError):
            compare([row(), row()], [ref()])
        with self.assertRaises(ValueError):
            compare([row()], [ref()], -1)

    def test_audit_is_read_only_on_candidates(self):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            jsonl(out/"boards.jsonl", [row()])
            jsonl(out/"ref.jsonl", [ref()])
            self.assertEqual(audit(out, out/"ref.jsonl")["manual"]["matched"], 1)
            self.assertTrue((out/"board_audit.json").exists())
            self.assertEqual(records(out/"board_pairs.jsonl")[0]["state"], "matched")
            self.assertEqual(records(out/"boards.jsonl"), [row()])


class FlagTests(unittest.TestCase):
    def test_late_consensus_check_is_not_a_new_vote(self):
        def hit(t):
            return dict(dt=t, top="A", passed=True)
        cell = dict(name="A", fixed=False, battle_pair=[0, 200],
                    evidence=[hit(0), hit(200), hit(600)])
        self.assertFalse(needs_supplement(cell))
        cell["evidence"].pop()
        self.assertTrue(needs_supplement(cell))
        cell["name"] = None
        self.assertFalse(needs_supplement(cell))

    def test_weak_offset_and_locked_rival_are_only_warnings(self):
        snapshot = row()
        c = snapshot["cells"][0]
        evidence = dict(passed=True, score=.80, dx=-7, dy=1)
        h = dict(top="乙", t=1., score=.77, gap=.10)
        c.update(reason="battle", evidence=[evidence, dict(evidence, dx=7)],
                 prep=dict(hits=[h, dict(h, t=1.2)]))
        before = deepcopy(snapshot)
        self.assertEqual(list(alerts([snapshot]))[0]["flags"], ["offset", "other_pose"])
        self.assertEqual(snapshot, before)
        self.assertEqual(list(alerts([dict(snapshot, origin="late_view")])), [])
        c["evidence"][1]["dx"] = 0
        c["prep"]["hits"][1]["t"] = 1.01
        self.assertEqual(list(alerts([snapshot])), [])


class PreviewTests(unittest.TestCase):
    def test_does_not_guess_between_similar_skin_frames(self):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            images = np.zeros((3, 140, 160, 4), np.uint8)
            images[1, 30:80, 60:90] = (10, 100, 200, 255)
            meta = np.array([["A", "skin", "back"]]*2 + [["B", "skin", "front"]])
            np.savez(out/"poses.npz", names=meta, bgra=images)
            preview = PosePreview(out, out)
            raw = dict(top="A", skin="skin", face="back", flip=True)
            target = {}
            preview.attach(target, raw)
            self.assertEqual(target, {})
            preview.attach(target, dict(raw, pose_index=1))
            self.assertEqual(target["side"], "back")
            self.assertTrue(target["flip"])
            self.assertTrue((out/"board-poses"/target["sprite"]).is_file())
            other = {}
            preview.attach(other, dict(raw, top="B", face="front"))
            self.assertNotEqual(target["sprite"], other["sprite"])


class PeerTests(unittest.TestCase):
    @staticmethod
    def crop():
        x = np.random.default_rng(9).uniform(50, 220, size=(30, 24, 4)).astype("float32")
        x[:, :, 3] = 1
        return x

    def test_masked_correlation(self):
        x = self.crop()
        dark = x.copy()
        dark[:, :, :3] = dark[:, :, :3] * .4 + 16
        blank = np.zeros_like(x)
        scores = _similarity([dark], _bank([x, blank]))
        self.assertAlmostEqual(scores[0], 1., places=5)
        self.assertEqual(scores[1], -1)
        self.assertEqual(_similarity([blank], _bank([x]))[0], -1)

    def test_different_source_distinct_frames_and_no_relabelling(self):
        tile = self.crop()
        times = [100, 120]
        def tiles(folder, r, c, shadow):
            for dt in times if shadow else [200]:
                yield dict(t=10, dt=dt, image="f.jpg", bars={"5,10": [2, 4]}), [tile]
        query = row(None)
        other = row(game=2)
        with TemporaryDirectory() as directory, patch("vodpipe.board_peers._tiles", tiles):
            self.assertEqual(peers([query, other], directory), [])
            times.append(300)
            self.assertEqual(peers([query, dict(other, source="s1")], directory), [])
            self.assertEqual(peers([query, dict(other, origin="late_view")], directory), [])
            before = deepcopy(query)
            result = peers([query, other], directory)
            self.assertEqual(result[0]["peer"]["label"], "甲")
            self.assertEqual(result[0]["peer"]["count"], 3)
            self.assertEqual(records(Path(directory)/"board_neighbors.jsonl"), result)
            self.assertEqual(query, before)
            other["cells"][0]["reason"] = "prep_only"
            self.assertEqual(peers([query, other], directory)[0]["peer"]["basis"], "prep_only")
            with patch("vodpipe.board_peers._similarity", return_value=np.array([.66])):
                self.assertEqual(peers([query, other], directory), [])
            self.assertEqual(records(Path(directory)/"board_neighbors.jsonl"), [])


if __name__ == "__main__":
    unittest.main()
