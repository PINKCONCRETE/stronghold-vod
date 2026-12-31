"""Offline workbench contract. Only temporary generated videos and synthetic labels."""
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from importlib.resources import files
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

import cv2
import numpy as np

from vodpipe.desk_jobs import load_source
from vodpipe.desk_media import byte_range
from vodpipe.desk_review import Batch, Conflict
from vodpipe.io import jsonl, records, save
from vodpipe.workbench import Desk, Handler, demo_config


def event(key, action="drag", **kwargs):
    result = dict(id=key, game=1, round=1, action=action, kind="observation", reviewed=False,
                  t_s=1.5, before_s=1, after_s=2, evidence=[["seen", 1.3]], proposal=None,
                  track=dict(name="A", dest="3,7", basis="missing_view", applied=False, flags=[]))
    result.update(kwargs)
    return result


def prep_fixture(root):
    jsonl(root/"jobs.jsonl", [dict(game=1, round=1, video=str(root/"offline.avi"), source="hidden_id",
                                  start=0, end=3)])
    jsonl(root/"timeline.jsonl", [
        event("drag"),
        event("fee", "refresh", track=dict(roll=dict(status="credit_visible", credit=1, changed=[0, 2])),
              proposal=dict(intent=dict(t="g.refresh"), observed={}, missing=[])),
        event("lock", "refresh", track=dict(roll=dict(status="freeze")),
              proposal=dict(intent=dict(t="g.freeze"), observed=dict(action="freeze"), missing=[])),
        event("item", "refresh", track=dict(roll=dict(status="item"))),
    ])
    jsonl(root/"notes.jsonl", [dict(game=1, round=1, id="drag", original=dict(reviewed=True, note="local only"))])
    return dict(sources=[dict(id="src", name="source", file=root/"jobs.jsonl")],
                batches=[dict(id="prep", name="test", source="src", timeline=root/"timeline.jsonl",
                              itemNotes=root/"notes.jsonl")])


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = prep_fixture(self.root)
        self.desk = Desk(self.root/"work", self.config)
        self.batch = self.desk.batches["prep"]
        self.req = dict(batch=self.batch.key, digest=self.batch.digest)

    def review(self, rid, state="keep", rev=0, **fields):
        return self.desk.call("review", dict(self.req, id=rid,
                              value=dict(state=state, note="private annotation", rev=rev, fields=fields)))

    def test_prior_evidence_is_not_a_confirmation(self):
        self.assertEqual(self.batch.by_id["drag"]["focus"], "loose")
        self.assertEqual(self.batch.by_id["fee"]["focus"], "rollCost")
        self.assertEqual(self.batch.by_id["lock"]["action"], "freeze")
        self.assertEqual(self.batch.by_id["item"]["action"], "observe")
        self.assertIn(["变化卡槽", "1、3"], self.batch.detail("fee")["facts"])
        self.assertEqual(self.batch.detail("drag")["prior"][0], "local only")
        self.assertEqual(self.desk.call("events", self.req)["edits"], {})
        with self.assertRaises(ValueError):
            self.desk.call("export", dict(self.req, kind="labels"))
        with self.assertRaises(ValueError):
            self.review("fee")
        with self.assertRaises(ValueError):
            self.review("drag", action="swap", origin="")
        with self.assertRaises(ValueError):
            self.review("drag", facing="north")

    def test_filtered_export_never_rewrites_inputs_or_includes_notes(self):
        path = self.root/"timeline.jsonl"
        before = path.read_bytes()
        self.review("drag", action="swap", origin="h4", dest="h6", peer="A", facing="左",
                    target="old hidden field", unexpected="do not export")
        self.review("fee", "later")
        self.review("lock", "skip")
        checked, = self.desk.call("export", dict(self.req, kind="labels"))
        self.assertEqual(checked["schema"], "vodpipe.reviewed-prep.1")
        self.assertIs(checked["reviewed"], True)
        self.assertEqual((checked["action"], checked["peer"], checked["name"]), ("swap", "A", "A"))
        self.assertFalse(set(checked) & {"id", "t_s", "evidence", "target", "source", "note", "unexpected"})
        for bad in ("hidden_id", "private", "local only", str(self.root)):
            self.assertNotIn(bad, json.dumps(checked))
        self.assertEqual(path.read_bytes(), before)
        reopened = Desk(self.root/"work", self.config)
        self.assertEqual(reopened.call("export", dict(self.req, kind="labels")), [checked])

    def test_undo_preserves_revisions_and_rejects_a_stale_tab(self):
        self.assertEqual(self.review("fee", payment="free")["rev"], 1)
        with self.assertRaises(Conflict):
            self.review("fee", payment="paid")
        self.assertEqual(self.review("fee", "pending", 1)["rev"], 2)
        with self.assertRaises(Conflict):
            self.review("fee", "later", 1)
        self.assertEqual(self.desk.call("export", dict(self.req, kind="backup"))["edits"], {})
        self.assertEqual(self.review("fee", rev=2, payment="paid")["rev"], 3)
        with self.assertRaises(Conflict):
            self.desk.call("detail", dict(self.req, digest="stale", id="fee"))

    def test_transactional_restore_preserves_local_differences(self):
        self.review("fee", payment="paid")
        self.review("lock", "skip")
        backup = self.desk.call("export", dict(self.req, kind="backup"))
        other = Desk(self.root/"other", self.config)
        request = dict(self.req, backup=deepcopy(backup))
        request["backup"]["edits"]["lock"]["state"] = "unrecognized"
        with self.assertRaises(ValueError):
            other.call("restore", request)
        self.assertEqual(other.call("events", self.req)["edits"], {})
        with self.assertRaises(ValueError):
            other.call("restore", dict(self.req, backup=dict(backup, digest="other")))
        other.call("review", dict(self.req, id="lock", value=dict(rev=0, state="later")))
        self.assertEqual(list(other.call("restore", dict(self.req, backup=backup))), ["fee"])
        self.assertEqual(other.call("restore", dict(self.req, backup=backup)), {})
        self.assertEqual(other.call("events", self.req)["edits"]["lock"]["state"], "later")

    def test_stale_configuration_and_untrusted_inputs(self):
        req = self.desk.initial()["settings"]
        saved = self.desk.call("settings", req)
        self.assertEqual(saved["rev"], 1)
        with self.assertRaises(Conflict):
            self.desk.call("settings", req)
        for change in [dict(hz=True), dict(hz=100), dict(hz=float("nan")), dict(studio="elsewhere"),
                       dict(roi={}), dict(bank="swapped"), dict(moves="yes"), dict(itemSources=True),
                       dict(dense=True, recheck=False), dict(cues={"rest": {}})]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.desk.call("settings", dict(rev=1, value={**saved["value"], **change}))
        self.assertEqual(self.desk.initial()["settings"], saved)
        self.assertFalse(self.desk.initial()["sources"][0]["games"][0]["ready"])
        with self.assertRaises(ValueError):
            self.desk.call("scan", dict(source="src", mode="shop", windows=[[1, 1]], rev=1))
        with self.assertRaises(ValueError):
            self.desk.call("add-source", dict(name="x", windows=[dict(media="../unknown.mp4")]))

    def test_job_and_candidate_boundaries(self):
        a = records(self.root/"jobs.jsonl")[0]
        for rows in ([a, a], [a, dict(a, round=2, video="other.mp4")], [dict(a, start=-1)]):
            with self.assertRaises(ValueError):
                load_source("s", "test", rows)
        f = self.root/"bad.jsonl"
        for rows in ([event("q"), event("q")], [event("q", game=4)], [event("../unsafe")]):
            jsonl(f, rows)
            with self.assertRaises(ValueError):
                Batch("id", "test", self.batch.source, f)

    def test_byte_ranges(self):
        for header, expected in [(None, (0, 8)), ("bytes=-4", (5, 8)), ("bytes=4-", (4, 8)),
                                 ("bytes=1-2", (1, 2)), ("bytes=0-42", (0, 8))]:
            self.assertEqual(byte_range(header, 9), expected)
        for header in ("bytes=-0", "bytes=9-", "bytes=6-1", "bytes=-", "bytes=0-3,4-5", "bad"):
            with self.assertRaises(ValueError):
                byte_range(header, 9)

    @unittest.skipUnless(shutil.which("node"), "Optional JS parser")
    def test_javascript_syntax(self):
        subprocess.run(["node", "--check", str(files("vodpipe")/"workbench.js")], check=True)


class DeskIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)/"sample desk"
        cls.config = demo_config(cls.folder)
        cls.video = cls.folder/"sample-v1"/"shop.avi"

    def setUp(self):
        self.workspace = self.folder/self._testMethodName
        self.desk = Desk(self.workspace, self.config)
        self.addCleanup(self.desk.frames.close)
        self.addCleanup(self.desk.runner.close)

    def test_demo_shop_decisions_and_valid_slots(self):
        batch = self.desk.batches["sample"]
        buy, roll = batch.rows
        self.assertEqual((buy["slot"], buy["action"], roll["action"]), (1, "buy", "refresh"))
        with self.assertRaises(ValueError):
            batch.decision(buy["id"], dict(state="keep", fields=dict(slot=5)))
        with self.assertRaises(ValueError):
            batch.decision(roll["id"], dict(state="keep"))
        checked = batch.decision(buy["id"], dict(state="keep", fields=dict(slot=0, name="A")))
        row, = batch.labels({buy["id"]: checked})
        self.assertEqual((row["schema"], row["name"], row["slot"]), ("vodpipe.action.1", "A", 0))

    def test_source_windows_and_scans_survive_restart(self):
        media, = self.desk.call("media", {})
        segment = dict(game=3, round=1, start=0, end=3, media=media["id"])
        for windows in ([dict(segment, end=4)], [dict(segment, start=2, end=1)],
                        [segment, dict(segment, round=2, start=1)]):
            with self.assertRaises(ValueError):
                self.desk.call("add-source", dict(name="test", windows=windows))
        source = self.desk.call("add-source", dict(name="test", windows=[segment], reprise=True))
        launch = dict(source=source["id"], mode="shop", rev=0, windows=[[3, 1]])
        for change in [dict(mode="shell"), dict(windows=[]), dict(windows=[[3, 1], [3, 1]]),
                       dict(windows=[[3, 1.0]]), dict(rev=1)]:
            with self.assertRaises(ValueError):
                self.desk.call("scan", {**launch, **change})
        job = self.desk.call("scan", launch)
        runner = self.desk.runner
        with self.assertRaises(Conflict):
            runner.launch(self.desk.sources[source["id"]], launch)
        runner.worker.join(timeout=45)
        self.assertEqual(runner.summary()[0]["state"], "done", runner.summary()[0].get("error"))
        other = Desk(self.workspace, self.config)
        events = other.batches[job["id"]].rows
        self.assertEqual([e["action"] for e in events], ["buy", "refresh"])
        self.assertTrue(all(e["game"] == 3 for e in events))
        folder = self.workspace/"runs"/job["id"]
        manifest = json.loads((folder/"preset.json").read_text("utf-8"))
        self.assertEqual(manifest["hz"], 10)
        jobfile = folder/"jobs.jsonl"
        jsonl(jobfile, [dict(records(jobfile)[0], video="different.avi")])
        detached = Desk(self.workspace, self.config)
        self.assertEqual(detached.runner.summary()[0]["state"], "offline")
        self.assertNotIn(job["id"], detached.batches)

    def test_stop_keeps_candidate_sources_untouched(self):
        before = (self.folder/"sample-v1"/"candidates.jsonl").read_bytes()
        job = self.desk.call("scan", dict(source="sample", mode="shop", rev=0, windows=[[1, 1]]))
        self.desk.call("cancel", dict(id=job["id"]))
        self.desk.runner.close()
        self.assertEqual(self.desk.runner.summary()[0]["state"], "stopped")
        self.assertNotIn(job["id"], self.desk.batches)
        self.assertEqual((self.folder/"sample-v1"/"candidates.jsonl").read_bytes(), before)

    def test_reference_search_respects_draft_samples_and_threshold(self):
        from vodpipe.vision import canonical
        frames = self.desk.frames
        image = cv2.cvtColor(canonical(frames.read(self.video, 0)), cv2.COLOR_BGR2GRAY)
        y, x = np.unravel_index(np.argmax(image), image.shape)
        y, x = int(y), int(x)
        patch = image[y-8:y+8, x-8:x+8]
        self.assertGreater(patch.std(), 2)
        self.workspace.mkdir(exist_ok=True)
        (self.workspace/"ref.png").write_bytes(cv2.imencode(".png", patch)[1].tobytes())
        meta = dict(file="ref.png", xyxy=[x-8, y-8, x+8, y+8], search_xyxy=[x-11, y-11, x+11, y+11])
        save(self.workspace/"manifest.json", json.dumps(dict(templates=[dict(id="rest", canonical=meta)])))
        desk = Desk(self.workspace, dict(self.config, resources=dict(controls=self.workspace)))
        self.addCleanup(desk.frames.close)
        draft = deepcopy(desk.presets.default)
        draft["cues"]["rest"] = dict(threshold=.87)
        request = dict(value=draft, cue="rest", source="sample", game=1, t=0)
        result = desk.call("inspect", request)
        self.assertGreater(result["score"], .99)
        self.assertEqual(result["threshold"], .87)
        self.assertEqual(desk.presets.get()["value"]["cues"], {})
        cue, = desk.presets.cues
        draft["cues"]["rest"].update(disabled=[cue["samples"][0]["sha"]])
        self.assertIsNone(desk.call("inspect", request)["score"])
        draft["cues"]["rest"]["extra"] = [dict(png=result["png"])]
        with self.assertRaises(ValueError):
            desk.presets.validate(draft)

    def test_loopback_access_and_byte_ranges(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.desk = self.desk
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)

        def fetch(url, data=None, **headers):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=12)
            try:
                conn.request("POST" if data is not None else "GET", url, data, headers)
                reply = conn.getresponse()
                return reply.status, reply.headers, reply.read()
            finally:
                conn.close()

        status, headers, body = fetch("/")
        self.assertEqual(status, 200)
        self.assertIn(self.desk.token.encode(), body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for page in ("/desk.css", "/desk.js"):
            self.assertEqual(fetch(page)[0], 200)
        self.assertEqual(fetch("/desk.sqlite3")[0], 404)
        self.assertEqual(fetch("/video?source=other&game=1")[0], 404)
        self.assertEqual(fetch("/", Host="example.invalid")[0], 403)
        self.assertEqual(fetch("/", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        navigate = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        self.assertEqual(fetch("/", **navigate)[0], 200)
        self.assertEqual(fetch("/video?source=sample&game=1", **navigate)[0], 403)
        auth = {"Content-Type": "application/json", "X-Desk-Key": self.desk.token}
        self.assertEqual(fetch("/api/bootstrap", b"{}")[0], 403)
        self.assertEqual(fetch("/api/bootstrap", b"{}", Origin="https://example.invalid", **auth)[0], 403)
        self.assertEqual(fetch("/api/bootstrap", b"{}", **auth)[0], 200)
        status, headers, video = fetch("/video?source=sample&game=1", Range="bytes=10-31")
        self.assertEqual((status, video), (206, self.video.read_bytes()[10:32]))
        self.assertEqual(fetch("/video?source=sample&game=1", Range="bytes=-0")[0], 416)
        status, headers, image = fetch("/frame?source=sample&game=1&t=1.2&size=tiny")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(cv2.imdecode(np.frombuffer(image, np.uint8), 1).shape[1], 160)
        self.assertEqual(fetch("/frame?source=sample&game=1&t=nan")[0], 400)
        self.assertEqual(fetch("/frame?source=sample&game=1&t=100")[0], 400)
