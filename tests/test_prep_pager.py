import unittest
from copy import deepcopy

from vodpipe import prep_cascade, prep_pager
from vodpipe.prep_actions import event
from vodpipe.prep_armory import pager_refill


def evidence():
    drag = event("equip", .7, 1., 1.1, name="寻呼模块", proof={})
    pick = event("reward", 1.2, 2., 2.1, parent=drag["id"], reason="item_offer", options=list("ABC"),
                 slot=0, name="A", kind_of_card="chess", proof=dict(covers=[1.9, 2.], cleared=2.1))
    drag["proof"]["result"] = pick["id"]
    grant = event("reward", 2.2, 2.9, 3., reason="insufficient_copies", options=list("DEF"),
                  slot=0, name="D", kind_of_card="chess", proof=dict(covers=[2.9], cleared=3.))
    row = dict(actions=[drag, pick, grant], automatic=[], sightings=[
        dict(t=t, slot="h0", name="A", tier=3) for t in (.4, .5)])
    def sample(t):
        return dict(times=[t-.1, t], slots={"h0": 3, "4,5": 3}, names={})
    views = {drag["id"]: dict(before=sample(.6), after=sample(1.5), pockets=dict(slot="h0")),
             pick["id"]: dict(before=sample(1.8))}
    initial = {"4,5": dict(name="A", ref="board")}
    return row, views, initial


class PagerTests(unittest.TestCase):
    def test_requires_unchanged_board_copy_and_confirmed_draw(self):
        row, views, initial = evidence()
        def proposed():
            return prep_cascade.proposals(row, views, {"A": 3}, initial)
        merge, = proposed()
        drag, pick, grant = row["actions"]
        self.assertEqual(merge["proof"]["grant"], grant["id"])
        self.assertEqual(merge["proof"]["cause"], pick["id"])
        self.assertEqual(merge["proof"]["before"]["slots"], ["4,5", "h0"])
        views[pick["id"]]["before"]["names"]["4,5"] = dict(name="B")
        self.assertFalse(proposed())
        views[pick["id"]]["before"]["names"].clear()
        row["actions"].append(event("move", .2, .3, .4, origin="4,5", dest="4,6"))
        self.assertFalse(proposed())
        row["actions"].pop()
        grant["parent"] = "unrelated"
        self.assertFalse(proposed())
        del grant["parent"]
        row["sightings"].pop()
        self.assertFalse(proposed())

    def test_consumed_target_and_landing_must_preserve_references(self):
        row, views, initial = evidence()
        merge, = prep_cascade.proposals(row, views, {"A": 3}, initial)
        steps = {row["actions"][0]["id"]: dict(applied=True, basis="consumed", name="寻呼模块", dest="h0",
                                                target="A", target_ref="hand"),
                 merge["id"]: dict(before={**initial, "h0": dict(ref="hand")}, ref="elite")}
        hits = [dict(promotion=merge["id"], ref="elite", slot="4,5", t=2.4)]
        self.assertTrue(prep_pager.compatible(merge, steps, initial, hits))
        self.assertFalse(prep_pager.compatible(merge, steps, {}, hits))
        self.assertFalse(prep_pager.compatible(merge, steps, initial, []))
        steps[row["actions"][0]["id"]]["target_ref"] = "other"
        self.assertFalse(prep_pager.compatible(merge, steps, initial, hits))

    def test_deployment_and_peer_must_be_visible_before_click(self):
        row, views, initial = evidence()
        drag, pick, grant = row["actions"]
        pick.update(flags=["held_offer", "single_card_offer"], options=["A"])
        pick["proof"].update(item=drag["id"], named=[1.2, 1.3, 1.6, 1.7], zero_frames=[1.2, 1.3, 1.6, 1.7, 1.9])
        move = event("move", 1.3, 1.5, 1.8, origin="h0", dest="4,6", name="A", verb="deploy",
                     proof=dict(left=["h0"], right=["4,6"], aim_frames=2, name_frames=2,
                                slot_times=dict(after=[1.7, 1.8])))
        row["actions"].append(move)
        row["sightings"].append(dict(t=1.7, name="A", tier=3, slot="4,5"))
        positions = views[pick["id"]]["before"]["slots"]
        positions["4,6"] = positions.pop("h0")
        def proposed():
            return prep_cascade.proposals(row, views, {"A": 3}, initial)
        merge, = proposed()
        self.assertEqual(merge["proof"]["pager"]["moved"], move["id"])
        positions["h0"] = 3
        self.assertFalse(proposed())
        del positions["h0"]
        move["proof"]["aim_frames"] = 1
        self.assertFalse(proposed())
        move["proof"]["aim_frames"] = 2
        row["sightings"].append(dict(t=1.8, name="A", tier=3, slot="4,7"))
        self.assertFalse(proposed())

    def test_full_tray_requires_exactly_one_icon_change_twice(self):
        drag = evidence()[0]["actions"][0]
        pair = dict(unit=[.95, 4], icons=[[.5, 37]]+[[.98, 3]]*4)
        view = dict(before=dict(shelf=[2, 1, 1, 3, 3], times=[.4, .5]),
                    after=dict(shelf=[2, 1, 1, 3, 3], times=[1.2, 1.3]),
                    tray=dict(pairs=[dict(deepcopy(pair), before=t, after=round(t+.8, 1)) for t in (.4, .5)]))
        self.assertEqual(pager_refill(drag, view, 2), 0)
        self.assertIsNone(pager_refill(drag, view, 3))
        self.assertIsNone(pager_refill(dict(drag, name="X"), view, 2))
        view["tray"]["pairs"][1]["icons"][4] = [.7, 32]
        self.assertIsNone(pager_refill(drag, view, 2))
