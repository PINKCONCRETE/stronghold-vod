import json
import tempfile
import unittest
from pathlib import Path

from vodpipe.io import field_id, jsonl
from vodpipe.prep_actions import event
from vodpipe.prep_gym import decision, journal
from vodpipe.prep_review import build, project, render


def keyed(**row):
    return dict(row, key=field_id(row))


class ReviewPageTests(unittest.TestCase):
    def setUp(self):
        self.name = "A </script><script>danger()</script>"
        self.entry = event("buy", 4., 4.2, 4.6, name=self.name, slot=2)
        self.base = dict(game=1, round=1, source="film", t=10., board_key="board")
        self.row = keyed(**self.base, actions=[self.entry], automatic=[], sightings=[], start=3.)
        self.ledger = keyed(**self.base, previous=[], reserve=[], buys=[], hints=[], changes=[])

    def test_only_selected_evidence_is_embedded_and_names_are_safe(self):
        projection = project([self.row], [self.ledger], list(journal([self.row])))
        q, = projection["rounds"][0]["entries"]
        self.assertEqual(q["projection"]["intent"], dict(t="g.buy", slot=2))
        self.assertLess(q["evidence"][0][-1], q["before_s"])
        self.assertGreater(q["evidence"][-1][-1], q["after_s"])
        html = render(projection)
        self.assertNotIn(self.name, html)
        self.assertNotIn("/*INPUT*/", html)
        source = html.split('id="data">', 1)[1].split("</script>", 1)[0]
        parsed = json.loads(source)
        self.assertEqual(parsed["video"], "")
        self.assertEqual(parsed["rounds"][0]["entries"][0]["name"], self.name)

    def test_reject_shifted_journal_stale_context_and_bad_ranges(self):
        intents = list(journal([self.row]))
        with self.assertRaises(ValueError):
            project([self.row], [self.ledger], [])
        with self.assertRaises(ValueError):
            project([self.row], [dict(self.ledger, t=7.)], intents)
        with self.assertRaises(ValueError):
            project([dict(self.row, start=0.)], [self.ledger], intents)
        row = keyed(**self.base, actions=[dict(self.entry, t_s=9.)], automatic=[], start=3.)
        with self.assertRaises(ValueError):
            project([row], [self.ledger], list(journal([row])))
        with self.assertRaises(ValueError):
            project([self.row, self.row], [self.ledger], intents)

    def test_pre_shop_evidence_links_only_to_the_same_game_and_adjacent_round(self):
        buy = keyed(**dict(self.base, round=2, t=25.), actions=[], automatic=[], start=19.)
        context = keyed(**dict(self.base, round=2, t=25.), previous=[], reserve=[], buys=[], hints=[], changes=[])
        pick = event("choice", 15.5, 16., 16.4, panel="悬赏决策", screen_slot=1,
                     flags=["verify_draft_order"], proof=dict(opened=13., confirm=[15.8], marked=[16.2]))
        band = event("band", .6, 1., 1.4, band_id="band_bonus", proof=dict(selected=[1.4]))
        args = ([self.row, buy], [self.ledger, context], list(journal([self.row])))
        first = keyed(source="film", game=1, round=1, trace_key=self.row["key"], previous_key=None,
                      start=0., end=3., event=band, projection=decision(band))
        second = dict(source="film", game=1, round=2, trace_key=buy["key"], previous_key=self.row["key"],
                      start=11., end=19., event=pick, projection=decision(pick))
        result = project(*args, choices=[first, keyed(**second)])
        a, b = result["rounds"]
        self.assertEqual(a["entries"][0]["action"], "band")
        self.assertEqual(b["start"], 13.)
        self.assertEqual(b["entries"][0]["projection"]["missing"], ["idx"])
        self.assertIn(["本人标记", 16.2], b["entries"][0]["evidence"])
        for bad in (dict(start=8.), dict(source="other"), dict(projection=None),
                    dict(trace_key="stale"), dict(previous_key="stale")):
            with self.assertRaises(ValueError):
                project(*args, choices=[keyed(**dict(second, **bad))])

    def test_batch_and_single_game_have_their_own_local_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for batch in (True, False):
                dest = root if batch else root/"prep"/"game-1"
                jsonl(dest/"prep_trace.jsonl", [self.row])
                jsonl(dest/"prep_intents.jsonl", journal([self.row]))
                jsonl(dest/"board_context.jsonl", [self.ledger])
                path = build(root, 1, batch=batch)
                self.assertEqual(path.parent, dest)
                self.assertTrue(path.is_file())
                self.assertNotIn(str(root), path.read_text(encoding="utf8"))
                with self.assertRaises(ValueError):
                    build(root, 2, batch=batch)
