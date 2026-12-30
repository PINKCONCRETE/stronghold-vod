import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vodpipe import prep_copier, prep_radio as radio
from vodpipe.prep_actions import event
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import promote


def grant(name, start, stop):
    return event("reward", start, stop, stop+.1, name=name, kind_of_card="chess", slot=1, parent=None,
                 reason="unbound_chess_offer", options=["B", name, "C"], proof=dict(covers=[stop], cleared=stop+.1))


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.q = q = event("item_drag", 2., 2.4, 2.4, name=radio.RADIO,
                           proof=dict(name_frames=4, drag_start=2.))
        self.gear = dict(id=q["id"], name=radio.RADIO,
                         hover=dict(slot="h1", t=2.37, start=2.28, pocket=0, prior_name="A", prior_t=1.8))
        self.row = dict(start=.5, t=6., actions=[q, grant("F", 2.7, 4.4)], automatic=[],
                        sightings=[dict(slot=k, name="A", t=1.8, tier=6) for k in ("h1", "4,11")])
        old, new = [2, 4, 4, 6, 1], [3, 4, 4, 6, 1]
        a = {"4,11": 6, "h1": 6, "h2": 1, "h3": 4}
        b = {k: v for k, v in a.items() if k != "h1"}
        self.view = dict(item_rule=[2, 0],
                         before=dict(times=[1.7, 1.8], names={}, slots=a, shelf=old, layout=506),
                         after=dict(times=[2.6, 2.75], names={}, slots=b, shelf=new, layout=506))
        self.rule = dict(bond="first", tier=6)
        left = [1.7, 1.8, 1.9]
        right = [2.6, 2.7, 2.8, 3.09, 3.2, 3.3, 3.4, 3.5, 3.6]

        def poses(stamps):
            return [dict(t=t, top="A", score=.81, gap=.15, passed=True) for t in stamps]

        self.c = dict(self.plan(), tier=6, poses={s: poses(left) for s in ("h1", "4,11")},
                      before=[dict(t=t, slots=a, shelf=old, layout=506) for t in left],
                      after=[dict(t=t, slots=b, shelf=new, layout=506) for t in right],
                      return_pose=poses(right[3:]))
        self.view["radio"] = self.c

    def plan(self):
        return radio.plan(self.row, self.q, self.gear, self.view, self.rule)

    def proposal(self):
        return radio.proposal(self.row, self.q, self.gear, self.view, self.c, {"A": 3})

    def test_bond_also_counts_a_different_operators_secondary_bonds(self):
        with TemporaryDirectory() as folder:
            file = Path(folder)/"chess.json"
            base = dict(name="A", visible=True, bonds=["rare"], upgradeNum=3, tier=6, upgradeChessId="up")
            other = dict(base, name="other", bonds=["common", "rare"])
            file.write_text(json.dumps(dict(a=base, b=dict(other, isHidden=True))), encoding="utf8")
            self.assertEqual(radio.singletons(file), {"A": dict(bond="rare", tier=6)})
            file.write_text(json.dumps(dict(a=base, b=other)), encoding="utf8")
            self.assertNotIn("A", radio.singletons(file))

    def test_preserve_item_and_three_distinct_cards_even_with_refill(self):
        merge = self.proposal()
        self.assertIn("radio_draw_inferred", merge["flags"])
        book = Inventory(1, {"A": 6}, {radio.RADIO: 2})
        for s in ("h1", "4,11"):
            book.locate(s, "A", 6, 1.)
        card = book.locate("t0", radio.RADIO, 2, 1.)
        self.assertFalse(radio.apply(self.q, self.view, book))
        card.update(received="source", golden=True)
        self.assertFalse(radio.apply(self.q, self.view, book))
        card["golden"] = False
        before = book.freeze()
        used = radio.apply(self.q, self.view, book)
        book.locate("t0", None, 3, 2.7)
        step = dict(used, t_s=self.q["t_s"], before=before, after=book.freeze(), evidence=self.view)
        radio.verify(merge, step)
        bad = deepcopy(step)
        bad["after"]["t0"]["ref"] = card["ref"]
        with self.assertRaises(ValueError):
            radio.verify(merge, bad)
        cause = dict(self.q, action="equip", target_name="A")
        result = promote(book, merge, {cause["id"]: cause})
        self.assertTrue(result["applied"])
        self.assertEqual(len({v["ref"] for v in result["sources"]}), 3)
        self.assertNotIn("h1", book.slots)
        self.assertEqual(book.slots["t0"]["tier"], 3)

    def test_an_earlier_independent_pose_must_be_in_the_raw_sightings(self):
        merge = self.proposal()
        shot = dict(t=3.44, start=3.19, name="A", tier=6, hits=2, slot="4,11")
        observed = dict(t=3.44, slot="4,11", name="A", promotion=merge["id"],
                        basis="pose", times=[3.19, 3.44], ref="elite")
        def ok(sightings):
            return prep_copier.matched_landing(merge, dict(ref="elite"), [observed], sightings)
        self.assertTrue(ok([shot]))
        self.assertFalse(ok([]))
        self.assertFalse(ok([dict(shot, slot="h1")]))
        self.assertFalse(ok([dict(shot, tier=5)]))

    def test_a_coincidental_offer_or_missing_peer_is_insufficient(self):
        self.assertTrue(self.proposal())
        self.row["actions"].insert(1, event("sell", 2.5, 2.6, 2.9))
        self.assertFalse(self.proposal())
        self.row["actions"].pop(1)
        self.c["return_pose"][2]["top"] = "B"
        self.assertFalse(self.proposal())
        self.c["return_pose"][2]["top"] = "A"
        self.row["sightings"].pop()
        self.assertFalse(self.proposal())

    def test_missing_second_hand_copy_requires_an_immediate_same_name_pick(self):
        self.row["sightings"].pop()
        pre, post = self.view["before"]["slots"], self.view["after"]["slots"]
        pre["h6"] = pre.pop("4,11")
        post["h1"] = post.pop("4,11")
        self.assertFalse(self.plan())
        reward = grant("A", .7, 1.6)
        self.row["actions"].append(reward)
        self.assertEqual(self.plan()["fresh_id"], reward["id"])
        self.assertEqual(self.plan()["keep"], "h1")
        reward["flags"] = ["selection_unseen"]
        self.assertFalse(self.plan())
