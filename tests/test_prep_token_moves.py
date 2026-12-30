"""Only local, repeated, cross-checked observations can move a summon."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

import numpy as np

from vodpipe import prep_labels, prep_token_moves as moves
from vodpipe.prep_coordinates import project
from vodpipe.prep_index import _tags
from vodpipe.prep_timeline import proposal
from vodpipe.prep_token_probe import windows, _highlight


class SummonTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(start=1., t=5., key="x", actions=[], automatic=[])
        self.owner = dict(name="甲", ref="C1", tier=3)
        self.before = {"h9": [3, 886, .96, False], "4,10": [3, 514, .9, True]}
        self.after = {"7,9": [3, 722, .96, False], "4,10": [3, 514, .9, True]}
        self.c = dict(start=2., end=2.5, owners={"伙伴": ["甲"]},
                      labels=[dict(t=t, name="伙伴", other="别名", score=.83, margin=.23) for t in (2.1, 2.2)],
                      press=[dict(t=t, x=909, y=481, score=.82, gray=.76, margin=.24)
                             for t in (1.80, 1.86, 1.93)],
                      before=[dict(t=t, mode="shop", slots=self.before) for t in (1.7, 1.8, 1.9)],
                      after=[dict(t=t, mode="shop", slots=self.after) for t in (2.6, 2.7, 2.8)])
        self.ledger = dict(steps=[], initial={"4,10": self.owner}, token_contacts=[self.c], landings=[])

    def test_reserve_light_must_extend_beyond_spectator_banner(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        back = np.random.default_rng(190).integers(0, 255, (46, 50, 3), dtype=np.uint8)
        ui = SimpleNamespace(refs=dict(back=back), bank=SimpleNamespace(score=lambda *_: .98))
        im[621:650, 515:765] = (215, 210, 95)
        self.assertIsNone(_highlight(im, None, ui))
        im[578:647, 518:1000] = (215, 210, 95)
        self.assertTrue(_highlight(im, None, ui))
        im[200:246, 79:129] = back
        self.assertIsNone(_highlight(im, None, ui))

    def test_highlight_alone_requires_four_strong_title_frames(self):
        hit = dict(self.c["labels"][0], highlight=dict(back=.24, folded=.98, support=[.85]*4))
        self.c["labels"] = [dict(hit, t=t) for t in (2.1, 2.15, 2.2)]
        self.assertFalse(list(moves.resolve(self.row, self.ledger)))
        self.c["labels"].append(dict(hit, t=2.25))
        self.assertEqual(len(list(moves.resolve(self.row, self.ledger))[0]["glow"]), 4)
        self.c["labels"][0]["highlight"]["back"] = .75
        with self.assertRaises(ValueError):
            list(moves.resolve(self.row, self.ledger))

    def test_last_inside_pixel_requires_a_strong_dwell_and_empty_neighbour(self):
        for point in self.c["press"]:
            point["x"] = 872
        self.assertEqual(moves._press(self.c["press"], self.c["before"], 2.)["slot"], "h9")
        self.assertFalse(moves._press(self.c["press"][:2], self.c["before"], 2.))
        self.before["h8"] = [3, 810, .94, False]
        self.assertFalse(moves._press(self.c["press"], self.c["before"], 2.))

    def test_folded_hand_cannot_be_mistaken_for_a_deployment(self):
        for f in self.c["before"]+self.c["after"]:
            f["camera"] = "folded"
        self.c["camera"] = "folded"
        for point in self.c["press"]:
            point["y"] = 590
        hit, = moves.resolve(self.row, self.ledger)
        self.assertEqual(hit["basis"], "token_conflict")
        self.after["h7"] = self.after.pop("7,9")
        hit, = moves.resolve(self.row, self.ledger)
        self.assertEqual(hit["dest"], "h7")
        self.assertEqual(hit["camera"], "folded")
        self.assertEqual(hit["basis"], "token_transfer")

    def view(self):
        self.ledger["token_decisions"] = list(moves.resolve(self.row, self.ledger))
        return list(moves.replay(self.row, self.ledger))

    def test_visible_transfer_keeps_token_local(self):
        original = deepcopy(self.ledger["initial"])
        (event, step, stamps), = self.view()
        self.assertTrue(step["applied"])
        self.assertEqual((step["origin"], step["dest"], step["verb"]), ("h9", "7,9", "deploy"))
        self.assertEqual(self.ledger["initial"], original)
        self.assertEqual(step["before"]["h9"], step["after"]["7,9"])
        self.assertNotEqual(step["ref"], self.owner["ref"])
        self.assertNotIn("h9", step["after"])
        p = project(proposal(event, step), step, dict(mirrored=False))
        self.assertEqual(p["intent"], dict(t="g.move", to=dict(area="board", row=9, col=7)))
        self.assertEqual(p["observed"]["providers"][0]["ref"], "C1")
        self.assertEqual(p["missing"], ["uid", "dir"])
        tags = set(_tags(dict(event, track=step, proposal=p, kind="player_candidate")))
        self.assertIn("tokenMove", tags)
        self.assertIn("tokenBoard", tags)
        self.assertNotIn("boardCell", tags)
        self.assertIn(["按下位置", 1.93], stamps)

    def aim(self):
        from vodpipe import prep_token_aim
        self.row["round"] = 9
        self.owner["facing"] = "左"
        hit, = moves.resolve(self.row, self.ledger)
        self.ledger["token_decisions"] = [hit]
        angles = [[0., 0., 0.], [0., 0., 0.], [.84, .87, .88], [0., 0., 0.]]
        frames = [dict(t=t, s=deepcopy(angles), corners=[[.78] for _ in range(4)],
                       pointer=dict(x=933, y=437, score=.76, margin=.38, gray=.51))
                  for t in (2.25, 2.28, 2.31)]
        arrows = [dict(t=t, top="右", passed=True, arms=[17, 20], gap=.44, offset=[1, 2], score=.73)
                  for t in (2.6, 2.7, 2.8)]
        proof = dict(dest="7,9", frames=frames, markers=arrows)
        aim = prep_token_aim.infer(hit, False, prep_token_aim._plates(hit, self.c), proof)
        self.assertEqual(aim["side"], "右")
        self.ledger["token_aim"] = {hit["id"]: dict(proof=proof, aim=aim)}
        return proof

    def test_own_wheel_only_sets_direction_after_landing(self):
        self.aim()
        (event, step, stamps), = self.view()
        self.assertEqual(step["after"]["7,9"]["facing"], "右")
        self.assertEqual(step["before"]["4,10"]["facing"], "左")
        self.assertNotIn("facing", step["before"]["h9"])
        candidate = project(proposal(event, step), step, dict(mirrored=True))
        self.assertEqual(candidate["intent"]["dir"], "LEFT")
        self.assertEqual(candidate["missing"], ["uid"])
        self.assertIn("tokenFacing", _tags(dict(event, track=step, proposal=candidate, kind="player_candidate")))
        self.assertIn(2.31, [t for _, t in stamps])

    def test_direction_must_have_both_sides_of_the_same_contact(self):
        for change in (lambda p: p["markers"][0].update(top="上"),
                       lambda p: p["frames"].pop(), lambda p: p["markers"][0].update(t=2.65),
                       lambda p: p.update(dest="6,9"),
                       lambda p: p["frames"][0].update(t=1.85),
                       lambda p: [f.update(pointer=None) for f in p["frames"]]):
            proof = self.aim()
            change(proof)
            with self.assertRaises(ValueError):
                self.view()
        self.ledger["token_aim"] = {"wrong": {}}
        with self.assertRaises(ValueError):
            self.view()

    def test_provider_ambiguity_is_observable(self):
        self.ledger["initial"]["5,10"] = dict(self.owner, ref="C2")
        self.before["5,10"] = self.after["5,10"] = [3, 582, .91, True]
        (_, step, _), = self.view()
        self.assertTrue(step["applied"])
        self.assertIn("token_multiple", step["flags"])
        self.assertEqual(len(step["token"]["owners"]), 2)

    def test_no_use_of_later_owner_or_unseen_opening(self):
        self.ledger.update(initial={}, final={"4,10": self.owner})
        (event, step, _), = self.view()
        self.assertEqual(step["basis"], "token_owner")
        self.assertIsNone(proposal(event, step))
        self.ledger["steps"] = [dict(t_s=1.2, id="p", ref="C1", action="promote", after={})]
        link = dict(t=2.3, times=[2.2, 2.3], name="甲", promotion="p", ref="C1", slot="4,10", basis="pose")
        self.ledger["landings"] = [link]
        self.assertFalse(self.view()[0][1]["applied"])
        link.update(t=1.6, times=[1.5, 1.6])
        self.assertEqual(self.view()[0][1]["token"]["owners"][0]["landed_s"], 1.6)

    def test_panel_without_move_evidence(self):
        self.c["press"] = []
        self.assertEqual(self.view()[0][1]["basis"], "token_press")
        self.setUp()
        self.after.clear()
        self.after.update(self.before)
        self.assertEqual(self.view()[0][1]["basis"], "token_still")
        self.setUp()
        self.after["h6"] = [3, 660, .92, False]
        self.assertEqual(self.view()[0][1]["basis"], "token_arrival")
        self.setUp()
        self.ledger["initial"]["h9"] = dict(name="乙", ref="C2", tier=3)
        self.assertEqual(self.view()[0][1]["basis"], "token_conflict")
        self.setUp()
        self.c["labels"][0]["name"] = "异物"
        self.c["owners"]["异物"] = ["丙"]
        self.assertEqual(self.view(), [])

    def test_hand_swap_preserves_elite_and_items(self):
        peer = dict(ref="C2", name="乙", tier=1, elite=True, gear=[dict(ref="I1", name="装备")])
        self.ledger["initial"]["h7"] = peer
        self.before["h7"] = [1, 730, .91, False]
        self.after["h7"] = self.after.pop("7,9")
        self.after["h9"] = [1, 886, .91, False]
        (event, step, _), = self.view()
        self.assertEqual(step["verb"], "swap")
        self.assertEqual(step["after"]["h9"], peer)
        self.assertEqual(proposal(event, step)["intent"]["to"], dict(area="hand", idx=7))
        book = SimpleNamespace(slots=deepcopy(self.ledger["initial"]), seen={})
        moves.advance_hand(book, self.c)
        self.assertEqual(book.slots["h9"], peer)
        self.assertNotIn("h7", book.slots)
        self.assertEqual(book.seen, {"h7": 2.5, "h9": 2.5})

    def test_refill_only_with_a_different_tier(self):
        self.after["h9"] = [3, 886, .94, False]
        self.assertFalse(self.view()[0][1]["applied"])
        self.after["h9"][0] = 6
        self.assertEqual(self.view()[0][1]["token"]["refill_tier"], 6)

    def test_reject_duplicates_and_altered_destination(self):
        self.view()
        self.ledger["token_decisions"][0]["dest"] = "2,12"
        with self.assertRaises(ValueError):
            list(moves.replay(self.row, self.ledger))
        self.ledger["token_contacts"].append(self.c)
        with self.assertRaises(ValueError):
            self.view()
        self.setUp()
        self.c["after"][0]["t"] = 2.2
        with self.assertRaises(ValueError):
            self.view()

    def test_quiet_window_does_not_overlap_an_action(self):
        rows = [dict(mode="open", t=1., shop=True), dict(mode="other", t=1.2),
                dict(mode="open", t=1.3, gold=2), dict(mode="open", t=1.4),
                dict(mode="open", t=1.5, shop=True)]
        self.assertEqual(len(list(windows(self.row, rows))), 1)
        self.row["actions"].append(dict(t_s=1.8, proof=dict(drag_start=1.35)))
        self.assertFalse(list(windows(self.row, rows)))

    def test_title_is_left_anchored_and_competes_with_all_names(self):
        rng = np.random.default_rng(27)
        a, b = rng.integers(0, 256, (2, 19, 34), np.uint8)
        patch = np.zeros((25, 175), np.uint8)
        patch[2:21, 4:38] = a
        patch[2:21, 48:82] = b
        result = prep_labels.label(patch, {"甲一": [a], "乙二": [b]})
        self.assertEqual(result["name"], "甲一")
        self.assertGreater(result["margin"], .5)
        self.assertEqual(prep_labels.label(patch, {"甲一": [a], "乙二": [a]})["margin"], 0.)
