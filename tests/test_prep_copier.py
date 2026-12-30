from copy import deepcopy
import unittest

import cv2
import numpy as np

from vodpipe import prep_copier as copier
from vodpipe import prep_fringe as fringe
from vodpipe.prep_inventory import Inventory


class CopierTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(id="drag", action="item_drag", name="copy", t_s=3.)
        old, new = [2, None, 5, None, None], [2, None, None, None, None]
        self.c = dict(name="A", board="3,12", slot="h2", tier=4, earned=None, clear=[],
                      before=[dict(shelf=old, slots={"h2": 4}, layout=292, t=t) for t in (2.2, 2.4)],
                      after=[dict(shelf=new, slots={"3,12": 4, "h4": 1, "4,9": 2}, layout=292, t=t,
                                  plaques={"3,12": [466, .92, False]})
                             for t in (3.4, 3.6, 3.8, 4.0)])
        self.c["loss"] = copier._loss(self.c)
        self.book = Inventory(1, {"A": 4}, {"copy": 5})
        self.book.locate("3,12", "A", 4, 1.)
        self.book.locate("h2", "A", 4, 1.)
        self.book.locate("t2", "copy", 5, 1.)
        self.view = dict(copier=self.c, before=dict(names={}))

    def test_copy_is_consumed_once_without_equipping_the_target(self):
        spent = self.book.slots["t2"]["ref"]
        result = copier.apply(self.q, self.view, self.book)
        self.assertEqual(result["ref"], spent)
        self.assertNotIn("t2", self.book.slots)
        self.assertEqual(result["basis"], "consumed")
        self.assertEqual(result["effective_s"], 3.6)
        self.assertIn("copier_spent", result["flags"])
        self.assertFalse(self.book.slots["h2"].get("gear"))

    def test_board_target_and_disappearing_hand_card_are_distinct(self):
        from vodpipe.prep_mimic import target
        q = dict(self.q, name="拟态物质", proof=dict(drag_start=2.6, name_frames=8, left=["h2"], right=[]))
        gear = dict(name=q["name"], hover=dict(slot="3,12", start=2.83, t=2.94, full=False))
        grant = dict(id="grant", action="reward", kind_of_card="chess", options=["X", "B", "C"],
                     before_s=3.23, t_s=4.3, proof={})
        row = dict(start=1., t=5., actions=[q, grant], automatic=[],
                   sightings=[dict(slot="h2", name="A", tier=4, t=t) for t in (2.1, 2.3)])
        info = target(row, q, gear)
        self.assertEqual((info["board_target"], info["slot"]), ("3,12", "h2"))
        self.c.update(info, fresh=None)
        self.c["before"].insert(1, dict(self.c["before"][0], t=2.3))
        for v in self.c["before"]:
            v["slots"]["3,12"] = 4
        self.c["poses"] = {k: [dict(t=t, passed=True, top="A", score=score, gap=.23)
                               for t in (2.2, 2.3, 2.4)] for k, score in (("h2", .63), ("3,12", .86))}
        self.assertTrue(copier.validate(row, q, gear, self.c))
        spent = copier.apply(self.q, self.view, self.book)
        self.assertEqual(spent["dest"], "3,12")
        self.assertEqual(spent["target_ref"], self.book.slots["3,12"]["ref"])
        self.c["poses"]["h2"][1]["top"] = "B"
        self.assertFalse(copier.validate(row, q, gear, self.c))
        self.c["poses"]["h2"][1]["top"] = "A"
        gear["hover"]["slot"] = "4,11"
        self.assertFalse(copier.validate(row, q, gear, self.c))
        q["proof"]["left"].append("h5")
        self.assertIsNone(target(row, q, gear))

    def test_hand_evidence_cannot_cross_another_reward_or_ambiguous_arrival(self):
        q = dict(id="grant", action="reward", t_s=5., name="B")
        old = dict(h2=2, h5=4, h7=6)
        frames = [dict(slots=old, t=t) for t in (4.1, 4.2, 4.3)]
        copier_data = dict(grant="grant", start=3.8, after=frames)
        used = dict(id="consume", evidence=dict(copier=copier_data), applied=True, basis="consumed")
        merged = dict(basis="merge", applied=True, sources=[dict(cause="consume")], t_s=3.8,
                      after={k: dict(tier=v) for k, v in old.items()})
        view = dict(before=dict(times=[]),
                    after=dict(times=[5.2, 5.4], slots=dict(old, h9=3), names=dict(h9=dict(name="B"))))
        self.assertEqual(copier.reward_hand(q, view, [used, merged])["slots"], old)
        self.assertIsNone(copier.reward_hand(dict(q, id="other"), view, [used, merged]))
        self.assertIsNone(copier.reward_hand(q, view, [merged, used]))
        view["after"]["slots"]["h8"] = 3
        self.assertIsNone(copier.reward_hand(q, view, [used, merged]))

    def test_panel_copy_requires_two_old_poses_and_the_same_survivor(self):
        from vodpipe.prep_mimic import panel_target
        from vodpipe.prep_promotions import catalogue_limits
        drag = dict(self.q, name="拟态物质", proof=dict(drag_start=2.6, name_frames=9))
        gear = dict(id=drag["id"], name=drag["name"],
                    hover=dict(slot="h2", start=2.8, t=2.95, full=True, prior_name="A"),
                    dialog=dict(start=3.4, t=3.8, target="A", options=["item1", "item2"]))
        grant = dict(id="grant", action="reward", kind_of_card="chess", options=["X", "B", "C"],
                     before_s=4.6, t_s=12., reason="unbound_chess_offer", proof={})
        row = dict(start=1., t=13., actions=[drag, grant], automatic=[])
        c = panel_target(row, drag, gear)
        left, right = [2.28, 2.36, 2.47], [5., 5.05, 5.10, 5.15, 5.20]
        c.update(tier=4, before=[dict(t=t, slots={"h2": 4, "3,12": 4}) for t in left],
                 after=[dict(t=t, slots={"3,12": 4}) for t in right],
                 poses={k: [dict(t=t, top="A", score=.8, gap=.22, passed=True) for t in left]
                        for k in ("h2", "3,12")},
                 survivors={"3,12": [dict(t=t, top="A", score=.64, gap=.15, passed=True) for t in right]})

        def planned(limits=None):
            return copier.panel_proposal(row, drag, gear, c, limits or {})

        merge = planned()
        self.assertEqual(merge["proof"]["grant"], grant["id"])
        self.assertEqual(catalogue_limits([merge]), {})
        self.assertEqual(copier.item_landing(merge)["times"], right[1:])
        self.assertFalse(planned({"A": 2}))
        c["after"][1]["slots"]["h2"] = 4
        self.assertFalse(planned())
        del c["after"][1]["slots"]["h2"]
        c["survivors"]["3,12"][1]["top"] = "B"
        self.assertFalse(planned())
        c["survivors"]["3,12"][1]["top"] = "A"
        c["poses"]["h2"][0]["top"] = "B"
        self.assertFalse(planned())
        c["poses"]["h2"][0]["top"] = "A"
        row["actions"].append(dict(id="other", action="sell", t_s=4.5, proof={}))
        self.assertFalse(planned())

    def test_elite_and_unrelated_reward_cannot_fill_in_as_normal_copies(self):
        self.book.slots["3,12"]["elite"] = True
        self.assertIsNone(copier.apply(self.q, self.view, self.book))
        del self.book.slots["3,12"]["elite"]
        self.c["earned"] = "other"
        self.assertIsNone(copier.apply(self.q, self.view, self.book))
        self.assertEqual(self.book.slots["t2"]["name"], "copy")

    def test_two_missing_items_do_not_prove_consumption(self):
        for f in self.c["after"]:
            f["shelf"] = [None]*5
        self.assertIsNone(copier._loss(self.c))

    def test_camera_change_or_second_survivor_blocks_a_delayed_landing(self):
        q = dict(t_s=3., proof=dict(after={}))
        self.assertEqual(copier.witness(q, self.c)["slot"], "3,12")
        for field, value in (("slots", {"h2": 4, "3,12": 4}), ("plaques", {"3,12": [479, .96, False]})):
            candidate = deepcopy(self.c)
            candidate["after"][2][field] = value
            self.assertIsNone(copier.witness(q, candidate))
        self.assertIsNone(copier.witness(q, dict(self.c, clear=[4.2, 4.3])))


class DiamondTests(unittest.TestCase):
    def test_border_must_form_one_complete_diamond(self):
        for boss in (False, True):
            img = np.zeros((720, 1280, 3), dtype=np.uint8)
            self.assertIsNone(fringe.detect(img, boss))
            corners = np.rint(fringe.corners("1,12", boss)).astype(np.int32)
            cv2.polylines(img, [corners], True, (245, 245, 245), 2)
            found = fringe.detect(img, boss)
            self.assertEqual(found["slot"], "1,12")
            self.assertNotIn("facing", found)
            q = dict(t_s=2., proof=dict(drag_start=1.6))
            reads = [dict(found, t=t) for t in (1.8, 1.9, 2.)]
            self.assertEqual(fringe.select(q, reads), "1,12")
            self.assertIsNone(fringe.select(q, reads[1:]))
            self.assertIsNone(fringe.select(q, reads[:2]+[dict(reads[-1], slot="2,12")]))
            self.assertIsNone(fringe.select(q, reads[:2]+[dict(reads[-1], t=2.3)]))
