"""Player-selected operators can change tier across recordings."""
import json
from pathlib import Path
import tempfile
import unittest

from vodpipe.prep_inventory import custom_tiers, Inventory


class CustomOperatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.chess = root/"chess.json"
        self.backups = root/"backups.json"
        self.chess.write_text(json.dumps(dict(low=dict(isDiy=True, tier=5), high=dict(isDiy=True, tier=6),
                                              preset=dict(name="native", tier=2))), encoding="utf8")
        names = dict(a="flexible", b="reserve", c="native", d="a", e="a")
        self.pool = dict(units={k: dict(name=v) for k, v in names.items()},
                         diy=dict(operators={k: {} for k in names}, ownedPool=["a", "c", "d", "e"],
                                  prototypes={"5": ["b"]}, slots=dict(low=dict(tier=5), high=dict(tier=6))))

    def read(self):
        self.backups.write_text(json.dumps(self.pool), encoding="utf8")
        return custom_tiers(self.chess, self.backups)

    def test_variable_tiers_reserves_and_name_collisions(self):
        self.assertEqual(self.read(), {"flexible": {5, 6}, "reserve": {5}})
        self.assertEqual(custom_tiers(self.chess, None), {})
        self.pool["diy"]["slots"]["low"]["tier"] = 6
        with self.assertRaises(ValueError):
            self.read()

    def test_tier_requires_known_instance_and_two_compatible_plaques(self):
        book = Inventory(1, {}, {}, custom=self.read())
        proof = dict(target="flexible", dest="h5", bars=[dict(tier=5), dict(tier=5)])
        self.assertFalse(book.target_tier(proof))
        book.locate("h5", "flexible", 5, 1.)
        self.assertTrue(book.target_tier(proof))
        proof["bars"][-1]["tier"] = 6
        self.assertFalse(book.target_tier(proof))
        proof["bars"][0]["tier"] = 6
        self.assertFalse(book.target_tier(proof))
        book.locate("h5", "flexible", 6, 2.)
        self.assertTrue(book.target_tier(proof))
        book.locate("h5", "reserve", 6, 3.)
        self.assertFalse(book.target_tier(dict(proof, target="reserve")))
