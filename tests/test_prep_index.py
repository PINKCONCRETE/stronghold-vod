"""Build local inboxes with synthetic, path-free events."""
from copy import deepcopy
from importlib.resources import files
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from vodpipe.io import field_id, jsonl, load, records, save
from vodpipe.prep_actions import event
from vodpipe.prep_index import build, _tags
from vodpipe.prep_review import render
from vodpipe.prep_timeline import timeline


def fixture(base, n, *, batch=False):
    folder = base/"local #1"/str(n)
    q = event("drag", .5, 1., 1.5, proof={}, name="A</script>", origin=None, dest="5,9")
    step = dict(applied=True, basis="transfer", ref="C1-000", origin="h2", dest="5,9", action="drag",
                verb="deploy", name=q["name"], flags=[])
    q.update(track=step, evidence=[["visible", 1.]])
    track = dict(key="local", opening=[dict(status="unverified", slot="5,9", ref=step["ref"],
                 predicted=q["name"], observed=None, facing=None, observed_facing=None, shield=None)], landings=[])
    rounds = [dict(n=1, trace="abc", track=track, entries=[q])]
    batch = f"-game-{n}" if batch else ""
    page = folder/f"ledger{batch}.html"
    data = dict(profile=field_id(rounds), rounds=rounds, schema=1, game=n)
    save(page, render(data, "private/recording.mp4"))
    export = folder/("prep_timeline.jsonl" if not batch else f"prep_timeline-{n}.jsonl")
    jsonl(export, timeline(data))
    return page, export


class IndexTests(unittest.TestCase):
    def test_reward_source_filter_includes_a_recovered_pick_only_once(self):
        t = dict(reward_reason="unbound_chess_offer")
        q = dict(action="reward_window", proposal=None, track=t, flags=[], kind="observation")
        self.assertNotIn("unknownReward", list(_tags(q)))
        t["pick"] = dict(slot=1, name="A", dest="h4")
        self.assertEqual(list(_tags(q)).count("unknownReward"), 1)
        t["reward_link"] = dict(reason="reprise_extra")
        self.assertNotIn("unknownReward", list(_tags(q)))

    @unittest.skipUnless(shutil.which("node"), "JavaScript syntax check requires Node")
    def test_review_scripts_parse_as_javascript(self):
        root = files("vodpipe")
        ledger = (root / "prep-ledger.js").read_text(encoding="utf8")
        for name in ("atlas.html", "board.html", "prep.html", "prep-index.html", "prep-icons.html"):
            with self.subTest(page=name):
                html = (root / name).read_text(encoding="utf8")
                script = html.rsplit("<script>", 1)[1].split("</script>", 1)[0]
                if name == "prep.html":
                    self.assertIn("/*LEDGER*/", script)
                    script = script.replace("/*LEDGER*/", ledger)
                p = subprocess.run(["node", "--check"], input=script.encode("utf8"), capture_output=True)
                self.assertEqual(p.returncode, 0, p.stderr.decode("utf8", errors="replace"))

    def test_batch_and_per_game_events_remain_distinct_and_safe(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p, a = fixture(root, 4)
            q, b = fixture(root, 2, batch=True)
            page = build(root, [q, p], separate=[2])
            self.assertEqual(page.name, "prep-index.html")
            self.assertEqual(records(root/"prep_timeline.all.jsonl"), records(a)+records(b))
            html = load(page)
            self.assertNotIn("A</script>", html)
            self.assertNotIn("private/recording", html)
            self.assertNotIn("/*INPUT*/", html)
            self.assertNotIn(str(root), html)
            self.assertIn("local%20%231", html)
            payload = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
            main, extra = payload["games"]
            self.assertFalse(main["separate"])
            self.assertTrue(extra["separate"])
            self.assertEqual("".join(payload["archive"].values()), load(root/"prep_timeline.all.jsonl"))
            self.assertIn("rescue", main["events"][0]["tags"])
            self.assertEqual(main["checks"][0]["id"], main["events"][0]["id"])

    def test_stale_export_missing_profile_and_duplicate_round_trip_fail_before_writing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p, a = fixture(root, 1)
            for pages, separate in (([p, p], []), ([p], [1]), ([p], [2]), ([], [])):
                with self.assertRaises(ValueError):
                    build(root, pages, separate=separate)
            jsonl(a, [dict(records(a)[0], reviewed=True)])
            with self.assertRaises(ValueError):
                build(root, [p])
            p, _ = fixture(root, 1)
            save(p, load(p).replace("C1-000", "C1-001"))
            with self.assertRaises(ValueError):
                build(root, [p])
            self.assertFalse((root/"prep_timeline.all.jsonl").exists())

    def test_disjoint_drag_and_shelf_counts_and_automatic_landings(self):
        q = dict(action="drag", kind="observation", proposal=None, track=dict(applied=False, basis="held"))
        saved = deepcopy(q)
        self.assertEqual(set(_tags(q)), {"motion", "idle", "clue"})
        self.assertEqual(q, saved)
        q["track"]["basis"] = "missing_destination"
        self.assertIn("loose", _tags(q))
        q["track"]["basis"] = "same_position"
        self.assertIn("inplace", _tags(q))
        q.update(action="item_drag", track=dict(applied=True, basis="shelf_move"))
        self.assertIn("trackedTemp", _tags(q))
        self.assertNotIn("motion", _tags(q))
        q.update(action="promote", kind="automatic", track=dict(applied=False, basis="late_receipt"))
        self.assertEqual(set(_tags(q)), {"promotion", "pending"})
        q["track"]["landing"] = dict(basis="delayed_receipt")
        self.assertEqual(set(_tags(q)), {"promotion", "indirect"})
