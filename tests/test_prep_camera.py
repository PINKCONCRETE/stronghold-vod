import unittest

from vodpipe import prep_camera
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import register


class EarlyCameraTests(unittest.TestCase):
    def test_first_automatic_merge_uses_only_the_board_before_purchase(self):
        event = dict(action="promote", id="p", before_s=2., t_s=2.2, proof={"receipt_s": 2.})
        slots = {f"{i},9": [i+1, 220+i, .85, False] for i in range(4)}
        sightings = [dict(slot=k, name=str(v[0]), tier=v[0], hits=2, start=1.2, t=1.6)
                     for k, v in slots.items()]
        row = dict(start=1., round=15, automatic=[event], sightings=sightings,
                   actions=[dict(id="later", action="reward", t_s=3.)])
        frames = [dict(mode="open", t=t, slots=slots) for t in (1.2, 1.4, 1.6, 1.8, 2., 2.5)]
        readings = prep_camera.collect(row, frames)
        book = Inventory(1, {}, {})
        for k, v in slots.items():
            book.locate(k, str(v[0]), v[0], 1.)
        later = {"later": dict(before=dict(times=[2.4, 2.6], slots={}, names={}))}
        result = register(book, row, later, readings)
        self.assertEqual((result["mode"], result["times"]), ("same", [1.2, 1.4, 1.6, 1.8]))
        self.assertEqual(result["direct"], [4, 0])
        readings["p"][-1]["t"] = 2.
        self.assertIsNone(prep_camera.anchors(row, event, readings["p"]))
        readings["p"][-1]["t"] = 1.8
        readings["p"][0]["slots"].pop("0,9")
        self.assertIsNone(prep_camera.anchors(row, event, readings["p"]))
        result = register(book, row, later, readings)
        self.assertEqual(result["mode"], "unregistered")
        self.assertFalse(book.slots)
