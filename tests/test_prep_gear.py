import unittest

from vodpipe.prep_actions import event
from vodpipe.prep_gear import from_prompt, link_loadouts, resolve
from vodpipe.prep_gym import journal


class GearChecks(unittest.TestCase):
    drag = event("item_drag", 4.5, 5., 5., name="item", flags=["item_result_unseen"])
    hand = dict(slot="h4", pocket=1, full=False)
    panel = dict(pointer=1, first="itemA", second="itemB", target="A")

    def test_two_pockets_and_hand_offsets(self):
        self.assertEqual(from_prompt(571, 506, False), ("h4", 1))
        self.assertEqual(from_prompt(338, 506, False), ("h2", 0))
        self.assertEqual(from_prompt(1014, 506, True), ("h9", None))
        self.assertEqual(from_prompt(720, 281, True), ("6,10", None))
        self.assertEqual(from_prompt(744, 281, False), ("6,10", 1))
        self.assertIsNone(from_prompt(744, 200, False))

    def test_stable_hover_is_not_an_equip(self):
        samples = [dict(t=4.9, hover=self.hand), dict(t=5., hover=self.hand)]
        seen = [dict(t=4., slot="h4", name="A")]
        gear = resolve(samples, self.drag, seen, [])
        self.assertEqual(gear["hover"]["prior_name"], "A")
        self.assertEqual(gear["action"], "item_drag")
        self.assertIn("item_result_unseen", gear["flags"])
        self.assertIsNone(gear["dialog"])
        late = [event("move", 4., 4.2, 4.3)]
        self.assertNotIn("prior_name", resolve(samples, self.drag, seen, late)["hover"])
        self.assertIsNone(resolve(samples[:1], self.drag, seen, [])["hover"])
        self.assertIsNone(resolve([dict(t=4.92, hover=dict(self.hand, slot="h2")), samples[-1]],
                                  self.drag, seen, [])["hover"])

    def test_replacement_hover_preserves_both_options_and_no_click(self):
        rows = [dict(t=5.3, dialog=dict(self.panel, pointer=0)),
                dict(t=5.5, dialog=self.panel), dict(t=5.7, dialog=self.panel)]
        item = dict(self.drag, target_name="B")
        gear = resolve(rows, item, [], [])
        self.assertEqual(gear["dialog"]["options"], ["itemA", "itemB"])
        self.assertEqual(gear["dialog"]["target"], "A")
        self.assertEqual(gear["dialog"]["pointer"], 1)
        self.assertIn("target_conflict", gear["flags"])
        self.assertIn("replacement_unconfirmed", gear["flags"])
        self.assertNotIn("replaceUid", gear)
        self.assertIsNone(resolve(rows[:2], item, [], [])["dialog"]["pointer"])
        self.assertIsNone(resolve(rows[:1], item, [], [])["dialog"])
        with self.assertRaises(ValueError):
            resolve(rows+rows, item, [], [])

    def test_compare_later_panel_for_same_visible_target_only(self):
        def card(at, name, slot="h4"):
            dialog = dict(start=at, t=at+.5, pointer=1, target="A", options=["itemA", name])
            return dict(id=str(at), name="new", hover=dict(slot=slot), dialog=dialog, flags=[])
        for after in (card(2, "new", "h5"), card(60, "new"), card(2, "other")):
            before = card(1, "itemB")
            link_loadouts([before, after])
            self.assertNotIn("later", before)
        before = card(1, "itemB")
        link_loadouts([before, card(4, "new")])
        self.assertEqual(before["later"]["lost"], "itemB")
        self.assertTrue(before["later"]["pointer_agrees"])

    def test_reading_a_dialog_never_fabricates_a_replacement_uid(self):
        equip = event("equip", 4.5, 5., 5., name="item", flags=["target_unseen"])
        panel = [dict(t=5.3, dialog=self.panel), dict(t=5.5, dialog=self.panel)]
        evidence = resolve(panel, equip, [], [])
        row = dict(source="x", game=1, round=1, key="k", actions=[equip])
        observation = dict(trace_key="k", items=[evidence])
        projected, = journal([row], [observation])
        self.assertIn("replaceUid", projected["missing"])
        self.assertNotIn("replaceUid", projected["intent"])
        self.assertEqual(projected["observed"]["equipment"]["dialog"]["target"], "A")
        with self.assertRaises(ValueError):
            list(journal([row], [dict(observation, trace_key="stale")]))
