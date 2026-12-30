"""Exercise the portrait grid with synthetic cards and no local recordings."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import cv2
import numpy as np

from vodpipe.board_cards import CardReader


class CardTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"cards.npz"
        rng = np.random.default_rng(101)
        a, b = [cv2.resize(im, (66, 95), interpolation=cv2.INTER_CUBIC)
                for im in rng.integers(0, 255, (2, 12, 11, 3), np.uint8)]
        self.names = [("A", "one"), ("A", "two"), ("B", "coat")]
        self.art = np.stack([a, a, b])
        self.reader = self.make_reader(self.names, self.art)

    def make_reader(self, names, images):
        np.savez(self.path, names=names, portraits=images)
        return CardReader(self.path)

    def scene(self, t=0, first=0, offset=0):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[0, 0] = t
        x = 781+offset
        if first is not None:
            frame[109:204, x:x+66] = self.art[first]
        frame[109:204, 870:936] = self.art[0]
        frame[274:369, 767:833] = self.art[2]
        # Last position of the staggered lower row.
        frame[274:369, 1123:1189] = 59
        cv2.line(frame, (1133, 338), (1177, 294), (84, 84, 84), 2)
        return frame

    def test_slot_order_duplicates_and_variant_grouping(self):
        frame = self.scene()
        original = frame.copy()
        slots = self.reader.read([frame, self.scene(1, offset=2)])
        self.assertEqual([s["slot"] for s in slots], list(range(1, 11)))
        self.assertEqual([s["name"] for s in slots if s["name"]], ["A", "A", "B"])
        self.assertEqual(slots[5]["name"], "B")
        v = slots[0]["votes"][-1]
        self.assertEqual(v["offset"], [2, 0])
        self.assertEqual(v["second"], "B")
        self.assertGreater(v["gap"], .12)
        self.assertTrue(slots[9]["empty"])
        self.assertFalse(slots[9]["name"])
        self.assertFalse(slots[3]["empty"])
        self.assertIsNone(slots[3]["name"])
        json.dumps(slots, allow_nan=False)
        np.testing.assert_array_equal(frame, original)

    def test_repeated_copy_and_one_clear_frame_cannot_decide(self):
        frame = self.scene()
        result = self.reader.read([frame, frame.copy()])
        self.assertTrue(result[0]["votes"][1]["duplicate"])
        self.assertTrue(all(not s["empty"] and not s["name"] for s in result))
        result = self.reader.read([frame, self.scene(1, first=None)])
        self.assertIsNone(result[0]["name"])
        self.assertEqual(result[0]["reason"], "insufficient")

    def test_competing_names_and_mixed_empty_are_unresolved(self):
        frames = [self.scene(i) for i in range(3)]
        frames[-1] = self.scene(2, first=2)
        frames[-1][274:369, 1123:1189] = self.art[2]
        result = self.reader.read(frames)
        for site in (result[0], result[9]):
            self.assertIsNone(site["name"])
            self.assertFalse(site["empty"])
            self.assertEqual(site["reason"], "conflict")

    def test_single_name_and_tied_names_do_not_pass(self):
        for ids in ([0, 1], [0, 2]):
            names = [self.names[i] for i in ids]
            reader = self.make_reader(names, self.art[:2])
            result = reader.read([self.scene(1), self.scene(2)])
            self.assertIsNone(result[0]["name"])
            self.assertEqual(result[0]["votes"][0]["gap"], 0.)

    def test_occluded_votes_require_a_clear_confirmation(self):
        frames = [self.scene(1), self.scene(2)]
        for frame in frames:
            # Cover two middle tiles with a featureless obstruction.
            frame[144:171, 789:825] = 218
        first = self.reader.read(frames)[0]
        self.assertTrue(all(v["method"] == "blocks" and v["accepted"] == "A"
                            for v in first["votes"]), first)
        self.assertIsNone(first["name"])
        confirmed = self.reader.read(frames + [self.scene(3)])[0]
        self.assertEqual(confirmed["name"], "A")
        self.assertGreaterEqual(confirmed["votes"][0]["blocks"]["count"], 5)

    def test_missing_invalid_and_unregistered_inputs(self):
        for names, images in ((self.names, self.art[:2]), (self.names, self.art[:, :90]),
                              (self.names, self.art.astype(np.float32)), ([("A", "")], self.art[:1]),
                              (np.array(self.names, object), self.art)):
            with self.assertRaises(ValueError):
                self.make_reader(names, images)
        np.savez(self.path, names=self.names)
        with self.assertRaises(ValueError):
            CardReader(self.path)
        with self.assertRaises(ValueError):
            self.reader.read([self.scene()])
        for bad in (None, self.scene()[:, :-1], self.scene().astype(np.float32)):
            with self.assertRaises(ValueError):
                self.reader.read([bad, self.scene()])


if __name__ == "__main__":
    unittest.main()
