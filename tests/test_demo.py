"""Exercise the public workflow without a studio, annotations, network or OCR."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from vodpipe import __version__
from vodpipe.io import field_id, records
from vodpipe.rules import assemble
from vodpipe.export import export


class SyntheticWorkflow(unittest.TestCase):
    def test_cli_version(self):
        version = subprocess.check_output([sys.executable, "-m", "vodpipe", "--version"], text=True)
        self.assertEqual(version.strip(), f"vodpipe {__version__}")

    def test_video_to_reviewed_labels(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "sample run"
            subprocess.run([sys.executable, "-X", "utf8", "-m", "examples.demo", "--out", out],
                           check=True, stdout=subprocess.PIPE)
            self.assertTrue((out / "roi.html").is_file())
            self.assertTrue((out / "review.html").is_file())
            saved = records(out / "candidates.jsonl")
            self.assertEqual(assemble(out), saved)
            buy, refresh = saved
            self.assertEqual((buy["action"], buy["slot"], buy["name"]), ("buy", 1, "B"))
            self.assertEqual((refresh["action"], refresh["payment"]), ("refresh", "unknown"))
            self.assertIn("unknown_payment", refresh["flags"])

            # Simulated decisions for the test only. The demo itself never confirms a label.
            changes = {buy["id"]: {"choice": "keep", "action": "buy", "slot": 1, "name": "B"},
                       refresh["id"]: {"choice": "skip"}}
            review = out / "review.local.json"
            review.write_text(json.dumps({"digest": field_id(saved), "changes": changes}), "utf8")
            destination = out / "labels.jsonl"
            self.assertEqual(export(out, review, destination), 1)
            event, = records(destination)
            self.assertEqual(event["name"], "B")
            self.assertEqual(set(event), {"schema", "game", "round", "action", "slot",
                                          "name", "payment", "source_group", "reviewed"})
            self.assertNotIn(str(out), (out / "review.html").read_text("utf8"))
