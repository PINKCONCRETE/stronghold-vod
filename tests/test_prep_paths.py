import unittest

from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import _retained
from vodpipe.prep_paths import resolve
from vodpipe.prep_press import dwell


def side(slots, names=None, at=1.):
    times = [at, at+.12]
    return dict(slots=slots, times=times, shelf=None, layout=None,
                names={k: dict(name=v, times=times) for k, v in (names or {}).items()})


def action(name="A", origin=None, dest="5,9", kind="drag", flags=None):
    return dict(id="m", t_s=2., action=kind, flags=flags or [], origin=origin, dest=dest, name=name,
                proof=dict(name_frames=3 if name else 0, name_times=[1.5, 1.6, 1.7] if name else [],
                           left=[], right=[], drag_start=1.4))


def view(before, after, a=None, b=None, **aim):
    defaults = dict(conflict=False, selected=None, previous=None, landed=None, dest=None,
                    agreed=False, facing=None, arrows=[], prompts=[])
    return dict(before=side(before, a), after=side(after, b, 2.15), changes={},
                compass={**defaults, **aim})


class MovementTests(unittest.TestCase):
    def test_unnamed_exact_transfer_requires_identity_support(self):
        v = view({"h1": 2}, {"5,9": 2}, selected="右", facing="右")
        q = action(None)
        self.assertFalse(resolve(q, v, {})["applied"])
        card = dict(name="A", tier=2)
        result = resolve(q, v, {"h1": card})
        self.assertEqual((result["name"], result["origin"], result["verb"], result["facing"]),
                         ("A", "h1", "deploy", "右"))
        self.assertIn("name_from_queue", result["flags"])
        self.assertFalse(resolve(q, v, {"h1": dict(card, tier=3)})["applied"])

    def test_two_ends_disagree_or_a_bad_rank_does_not_move_a_card(self):
        v = view({"h1": 2}, {"5,9": 2}, {"h1": "B"}, {"5,9": "A"})
        self.assertFalse(resolve(action(origin="h1"), v, {})["applied"])
        v = view({"h1": 2}, {"5,9": 3})
        self.assertFalse(resolve(action(origin="h1"), v, {})["applied"])
        v = view({"h1": 2}, {"5,9": 2})
        q = action(origin="h1")
        path = resolve(q, v, {})
        inv = Inventory(1, {"A": 3}, {})
        inv.transfer(path, v, 2.)
        self.assertFalse(path["applied"])
        self.assertFalse(inv.slots)

    def test_same_cost_does_not_swap_on_name_or_aim_alone(self):
        v = view({"h1": 2, "5,9": 2}, {"h1": 2, "5,9": 2},
                 {"h1": "A", "5,9": "B"}, {"5,9": "B"}, selected="上", facing="上")
        self.assertEqual(resolve(action(), v, {})["basis"], "unchanged")
        v["after"]["names"].clear()
        self.assertFalse(resolve(action(), v, {})["applied"])
        v["changes"] = {"h1": {"same": [.19, 46.]}, "5,9": {"same": [.21, 41.]}}
        self.assertEqual(resolve(action(), v, {})["verb"], "swap")

    def test_same_cost_reciprocal_swap_keeps_the_two_refs_and_never_turns_a_hand(self):
        v = view({"h2": 2, "5,9": 2}, {"h2": 2, "5,9": 2},
                 {"h2": "A", "5,9": "B"}, {"h2": "B", "5,9": "A"}, selected="上", facing="上")
        inv = Inventory(1, {"A": 2, "B": 2}, {})
        inv.read_side(v["before"])
        before = inv.freeze()
        path = resolve(action(), v, inv.slots)
        self.assertEqual(path["verb"], "swap")
        inv.transfer(path, v, 2.)
        self.assertEqual(inv.slots["5,9"]["ref"], before["h2"]["ref"])
        self.assertEqual(inv.slots["h2"]["ref"], before["5,9"]["ref"])
        self.assertNotIn("facing", inv.slots["h2"])
        self.assertEqual(inv.slots["5,9"]["facing"], "上")

    def test_swap_direction_is_not_guessed_if_only_the_pair_is_known(self):
        v = view({"h2": 2, "h5": 3}, {"h2": 3, "h5": 2}, {"h2": "A", "h5": "B"})
        inv = Inventory(1, {"A": 2, "B": 3}, {})
        inv.read_side(v["before"])
        path = resolve(action(name=None, dest=None), v, inv.slots)
        self.assertEqual(path["verb"], "pair")
        self.assertIsNone(path["origin"])
        self.assertIsNone(path["dest"])
        inv.transfer(path, v, 2.)
        self.assertEqual(inv.slots["h5"]["name"], "A")
        self.assertEqual(inv.slots["h2"]["name"], "B")

    def test_additional_disappearing_shield_is_not_the_origin(self):
        v = view({"5,10": 4, "5,11": 4}, {"5,9": 4}, {"5,10": "A"}, {"5,9": "A"})
        path = resolve(action(), v, {"5,10": dict(name="A", tier=4)})
        self.assertEqual(path["origin"], "5,10")
        self.assertTrue(path["applied"])
        self.assertIn("extra_change", path["flags"])

    def test_identical_copies_need_distinct_evidence_within_current_window(self):
        v = view({"5,10": 2, "h2": 2}, {"5,9": 2},
                 {"5,10": "A", "h2": "A"}, {"5,9": "A"}, selected="下", facing="下")
        q = action()
        scenes = [dict(start=2.45, t=2.7, slot="h2", name="A")]
        self.assertFalse(resolve(q, _retained(q, v, scenes, 2.6), {})["applied"])
        out = resolve(q, _retained(q, v, scenes, 2.9), {})
        self.assertEqual((out["origin"], out["dest"]), ("5,10", "5,9"))
        self.assertEqual(out["basis"], "delayed_peer")

    def test_changed_facing_is_distinct_from_a_cancel(self):
        v = view({"5,9": 2}, {"5,9": 2}, {"5,9": "A"}, {"5,9": "A"},
                 selected="下", landed="下", agreed=True, facing="下", previous="右")
        self.assertEqual(resolve(action(), v, {})["verb"], "turn")
        v["compass"]["previous"] = "下"
        self.assertFalse(resolve(action(), v, {})["applied"])

    def test_cursor_dwell_needs_two_timestamps_and_one_unambiguous_target(self):
        hit = dict(t=1.82, x=510, y=248, score=.73, gray=.62, margin=.25)
        centers = {"4,10": (512, 264), "5,10": (580, 264)}
        poses = [hit, dict(hit, t=1.89)]
        self.assertEqual(dwell(poses, centers, 2.)["slot"], "4,10")
        self.assertIsNone(dwell([hit, hit], centers, 2.))
        self.assertIsNone(dwell(poses, centers, 2.8))
        self.assertIsNone(dwell(poses+[dict(v, x=576) for v in poses], centers, 2.))
