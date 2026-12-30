"""Cross-check consumables without making a pool deduction into a visible unit."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import json

from vodpipe import prep_bond_use as bond
from vodpipe.prep_inventory import Inventory


class BondUseTests(unittest.TestCase):
    def setUp(self):
        self.group = dict(first="x", members=dict(A=4, B=2, C=3))
        self.inv = Inventory(1, self.group["members"], {bond.PAGER: 4, bond.RADIO: 2})
        self.inv.slots = {"2,3": dict(ref="c", name="A", tier=4, promotion="origin",
                                      facing_basis="previous_opening"),
                          "t1": dict(ref="i", name=bond.PAGER, tier=4, received="ready")}
        self.q = dict(id="drag", name=bond.PAGER, action="equip", t_s=2., flags=["target_unseen"],
                      proof=dict(name_frames=4, result="pick", drag_start=1.65))
        self.reward = dict(id="pick", parent="drag", action="reward", reason="item_offer",
                           kind_of_card="chess", flags=[], status="candidate", before_s=2.35, t_s=3.,
                           options=["C", "A", "B"], name="B")
        self.row = dict(actions=[self.q, self.reward])
        self.gear = dict(id="drag", name=bond.PAGER,
                         hover=dict(slot="2,3", t=1.97, start=1.9, pocket=0, full=False))
        self.view = dict(item_rule=[4, 0], pockets=dict(slot="2,3"))
        for key, times, tier in (("before", [1.4, 1.5], 4), ("after", [2.3, 2.5], None)):
            self.view[key] = dict(times=times, slots={"2,3": 4}, names={}, layout=506,
                                  shelf=[2, tier, 3, 3, 1])
            self.view["pockets"][key] = [dict(t=t, tier=4, count=0, high=False,
                pose=dict(top="C", passed=False, score=.52, gap=.02)) for t in times]
        self.view["tray"] = dict(pairs=[dict(before=a, after=b, unit=[.97, 9],
            icons=[[.98, 5], [.53, 27], [.95, 7], [.96, 9], [.96, 10]])
            for a, b in ((1.4, 2.3), (1.5, 2.5))])

    def inspect(self):
        return bond.inspect(self.row, self.q, self.gear, self.view, self.inv.slots, self.group)

    def use(self):
        before = self.inv.freeze()
        result = bond.apply(self.inv, self.row, self.q, self.gear, self.view, {"A": self.group})
        step = dict(result, before=before, after=self.inv.freeze(), evidence=self.view)
        self.assertEqual(len(bond.validate(self.row, self.q, self.gear, step)), 2)
        self.assertNotIn("t1", self.inv.slots)
        self.assertIn("bond_target_inferred", step["flags"])
        return step

    def test_matching_draft_preserves_target_and_checks_against_raw_offer(self):
        self.view["after"]["shelf"][1] = 2
        step = self.use()
        self.assertIn("shelf_refilled", step["flags"])
        self.assertEqual((step["target"], step["target_ref"]), ("A", "c"))
        self.reward["options"][0] = "D"
        with self.assertRaises(ValueError):
            bond.validate(self.row, self.q, self.gear, step)

    def test_different_member_late_panel_or_nonunique_pick_abstains(self):
        for change in (dict(parent="other"), dict(before_s=3.5), dict(options=["A", "A", "B"]),
                       dict(options=["A", "D", "B"]), dict(name="other"), dict(flags=["unknown_name"])):
            with self.subTest(change=change):
                self.row["actions"] = [self.q, dict(self.reward, **change)]
                self.assertIsNone(self.inspect())

    def test_identity_gaps_gear_changes_and_counterevidence_block_use(self):
        for path, value in (
            (("pockets", "before", 0, "pose", "passed"), True),
            (("pockets", "after", 0, "count"), 1),
            (("tray", "pairs", 1, "unit"), [.45, 52]),
            (("tray", "pairs", 0, "icons", 1), [.95, 5]),
            (("tray", "pairs", 1, "icons", 3), [.18, 47]),
            (("after", "shelf", 4), 3),
            (("after", "names"), {"2,3": dict(name="B")}),
        ):
            v = deepcopy(self.view)
            a = v
            for key in path[:-1]:
                a = a[key]
            a[path[-1]] = value
            self.assertIsNone(bond.inspect(self.row, self.q, self.gear, v, self.inv.slots, self.group))
        self.inv.slots["2,3"]["facing_basis"] = "unknown"
        self.assertIsNone(self.inspect())

    def radio(self):
        self.row["actions"] = [self.q]
        self.q.update(name=bond.RADIO, action="item_drag", flags=["item_result_unseen"],
                      proof=dict(name_frames=3, right=["h7"], left=[], drag_start=1.65))
        self.gear.update(name=bond.RADIO, flags=["item_result_unseen"])
        self.inv.slots["t1"].update(name=bond.RADIO, tier=2)
        self.view["item_rule"] = [2, 0]
        self.view["before"]["shelf"][1] = 2
        self.view["after"]["slots"]["h7"] = 2
        for key in ("before", "after"):
            self.view["pockets"][key][0]["pose"] = dict(top="A", score=.71, gap=.23, passed=True)

    def test_radio_report_only_and_no_fabricated_acquisition(self):
        self.radio()
        step = self.use()
        self.assertEqual(step["bond_use"]["result"]["possible"], "B")
        self.assertNotIn("h7", step["after"])

    def test_radio_requires_unique_member_by_tier_and_no_other_action(self):
        self.radio()
        self.group["members"]["D"] = 2
        self.assertIsNone(self.inspect())
        del self.group["members"]["D"]
        self.row["actions"].append(dict(id="buy", t_s=2.15))
        self.assertIsNone(self.inspect())
        self.row["actions"].pop()
        self.view["after"]["names"]["h7"] = dict(name="C")
        self.assertIsNone(self.inspect())

    def test_first_bond_includes_others_secondary_members_without_hidden_copies(self):
        with TemporaryDirectory() as temp:
            file = Path(temp)/"chess.json"
            visible = dict(visible=True, tier=2, bonds=["x"])
            file.write_text(json.dumps({
                "a": dict(visible, name="A", tier=4),
                "b": dict(visible, name="B", bonds=["y", "x"]),
                "c": dict(visible, name="C", isHidden=True),
                "d": dict(visible, name="D", isGolden=True),
            }), encoding="utf8")
            self.assertEqual(bond.catalogue(file)["A"], dict(first="x", members=dict(A=4, B=2)))
