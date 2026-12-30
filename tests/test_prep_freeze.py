import unittest
from copy import deepcopy

from vodpipe.io import field_id
from vodpipe.prep_actions import event
from vodpipe.prep_freeze import collect, reconstruct
from vodpipe.prep_index import _tags
from vodpipe.prep_ledger import replay
from vodpipe.prep_review import project
from vodpipe.prep_timeline import timeline


def card(name, ice):
    return dict(status="offer", name=name, frozen=ice)


def frames(thaw=False):
    result = []
    for i in range(9):
        ice = (i >= 5) != thaw
        cards = [card(None, ice), card("A", ice), dict(status="sold"), card("B", ice)]
        result.append(dict(t=round(2+i/10, 2), view="shop", gold=0, level=2, anchor=.96,
                           button_frozen=(i >= 3) != thaw, segment=0, cards=cards))
    return result


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(game=1, source="test", round=1, start=1., t=10., board_key="board", shop_key="shop",
                        actions=[], automatic=[], sightings=[], reserve=[])
        self.row["key"] = field_id(self.row)

    def test_delayed_ice_and_matching_cards_do_not_require_the_item_name(self):
        for thaw in (False, True):
            items = collect(self.row, frames(thaw), {})
            q, = reconstruct(self.row, items, {})
            self.assertEqual(q["action"], "unfreeze" if thaw else "freeze")
            self.assertEqual(q["proof"]["matching"], [1, 3])
            self.assertEqual(q["t_s"], 2.3)
            self.assertGreater(q["proof"]["after_ice"][0], q["t_s"])

    def test_wait_past_a_temporary_loss_of_labels(self):
        sequence = frames()
        for i in [5, 6]:
            sequence[i]["cards"][1]["name"] = None
            sequence[i]["cards"][3]["name"] = None
        p, = collect(self.row, sequence, {})
        self.assertGreaterEqual(p["result"]["after_s"], 2.7)

    def test_ice_sweep_can_obscure_names_but_never_override_stable_pairs(self):
        sequence = frames()
        for f in sequence[3:5]:
            f["cards"][1]["name"] = None
            f["cards"][3]["name"] = "X"
        self.assertEqual(len(collect(self.row, sequence, {})), 1)
        sequence[3]["cards"][1]["name"] = "A"
        self.assertFalse(collect(self.row, sequence, {}))

    def test_changing_art_identity_occupancy_or_cash_is_not_a_toggle(self):
        for key, value in (("name", "X"), ("status", "sold"), ("frozen", False)):
            sequence = frames()
            for f in sequence[5:]:
                f["cards"][1][key] = value
            self.assertEqual(collect(self.row, sequence, {}), [])
        for key, value in (("gold", 1), ("segment", 1), ("view", "detail"), ("anchor", .50)):
            sequence = frames()
            for f in sequence[5:]:
                f[key] = value
            self.assertEqual(collect(self.row, sequence, {}), [])

    def test_refresh_clearing_the_freeze_is_not_an_unfreeze(self):
        refresh = event("refresh", 2.2, 2.4, 2.5)
        self.assertEqual(collect(dict(self.row, actions=[refresh]), frames(True), {}), [])

    def test_duplicate_direct_or_already_reinterpreted_toggle_is_suppressed(self):
        direct = event("freeze", 2., 2.4, 2.7)
        self.assertEqual(collect(dict(self.row, actions=[direct]), frames(), {}), [])
        roll = event("refresh", 1.95, 2.04, 2.2)
        self.assertEqual(collect(dict(self.row, actions=[roll]), frames(), {roll["id"]: dict(status="freeze")}), [])

    def test_stale_reversed_unproven_and_duplicate_events_are_rejected(self):
        packages = collect(self.row, frames(), {})
        p = packages[0]
        with self.assertRaises(ValueError):
            list(reconstruct(self.row, [p, p], {}))
        for key, value in (("shop_key", "other"), ("result", dict(p["result"], t_s=2.7)),
                           ("frames", list(reversed(p["frames"])))):
            with self.assertRaises(ValueError):
                list(reconstruct(self.row, [dict(p, **{key: value})], {}))
        changed = deepcopy(packages)
        for f in changed[0]["frames"]:
            f["button"] = False
        with self.assertRaises(ValueError):
            list(reconstruct(self.row, changed, {}))

    def test_projection_is_separate_from_the_original_journal_and_inventory(self):
        row = self.row
        shot = dict(source="test", game=1, round=1, key="board", t=10., cells=[], opening_warning=None)
        ctx = dict(source="test", game=1, round=1, t=10., board_key="board", previous=[],
                   buys=[], changes=[], hints=[], reserve=[])
        ctx["key"] = field_id(ctx)
        more = {row["key"]: dict(toggles=collect(row, frames(True), {}))}
        ledgers = list(replay([(row, shot, {}, {})], {}, {}, rechecks=more))
        page = project([row], [ctx], [], ledgers=ledgers)
        item, = timeline(page)
        self.assertEqual(item["proposal"]["intent"], dict(t="g.freeze"))
        self.assertEqual(item["proposal"]["observed"]["frozen"], False)
        self.assertIn("unfreeze", set(_tags(item)))
        self.assertIn("ice", set(_tags(item)))
        self.assertIsNone(item["original_intent"])
        self.assertEqual(ledgers[0]["steps"], [])
        self.assertFalse(item["reviewed"])
