"""A mirror changes with the player's side, never simply with the round."""
from copy import deepcopy
import unittest

from vodpipe import prep_coordinates as coord
from vodpipe.prep_timeline import proposal


def move(dest="3,11", direction="左"):
    obs = dict(before=dict(layout=292, shelf=[1, None, 2, None, None], times=[2.4, 2.5]))
    step = dict(applied=True, action="move", basis="transfer", ref="C1-03", name="A", verb="deploy",
                origin="h4", dest=dest, facing=direction, flags=[], after={dest: dict(ref="C1-03")}, evidence=obs)
    return dict(id="m", t_s=3.5, before_s=2.7, after_s=3.7, proof=dict(drag_start=2.7), flags=[], action="move",
                track=step, evidence=[], intent="g.move")


def part(n, mode="mirror", layout=292):
    entry = move()
    entry["track"]["evidence"]["before"]["layout"] = layout
    camera = dict(mode=mode, direct=[1, 2], mirror=[7, 0], times=[2.2, 2.3])
    if mode == "same":
        camera.update(mirror=[1, 2], direct=[7, 0])
    return dict(n=n, start=1., end=6., entries=[entry], track=dict(camera=camera if n >= 14 else None))


class CoordinatesTests(unittest.TestCase):
    def test_normal_keeps_row_and_column_and_does_not_touch_observation(self):
        r = part(3, layout=506)
        q = r["entries"][0]
        raw = proposal(q, q["track"])
        original = deepcopy(raw)
        coord.attach([r])
        self.assertEqual(q["candidate"], proposal(q, q["track"]))
        self.assertEqual(q["candidate"]["intent"], dict(t="g.move", to=dict(area="board", row=11, col=3), dir="LEFT"))
        self.assertEqual(q["candidate"]["missing"], ["uid"])
        self.assertEqual(q["candidate"]["observed"]["screen_facing"], "左")
        self.assertIn("check_board_legality", q["candidate"]["policy_checks"])
        self.assertEqual(original, raw)
        self.assertEqual(raw["missing"], ["uid", "to", "dir"])

    def test_relative_mirror_then_same_or_switch_again(self):
        for mode, layout, col, direction in (("same", 292, 6, "RIGHT"), ("mirror", 543, 3, "LEFT")):
            rs = [part(13), part(14), part(15, mode, layout)]
            coord.attach(rs)
            q14, q15 = [r["entries"][0] for r in rs[1:]]
            self.assertEqual(q14["candidate"]["intent"]["to"]["col"], 6)
            self.assertEqual(q14["candidate"]["intent"]["dir"], "RIGHT")
            self.assertEqual(q15["candidate"]["intent"]["to"]["col"], col)
            self.assertEqual(q15["candidate"]["intent"]["dir"], direction)
            self.assertEqual(len(q15["evidence"]), 2)

    def test_without_camera_agreement_or_prior_no_conversion(self):
        for rows in ([part(14)], [part(13), part(14, layout=543)], [part(13), part(15)],
                     [part(13), part(14, "unregistered"), part(15)], [part(13), part(14, layout=506)]):
            coord.attach(rows)
            self.assertNotIn("board_view", rows[-1]["entries"][0])

    def test_no_late_or_inconsistent_proof(self):
        for bad in (dict(times=[2.5, 2.8]), dict(times=[2.4, 2.4]), dict(shelf=[None]*5)):
            r = part(14)
            q = r["entries"][0]
            q["track"]["evidence"]["before"].update(bad)
            coord.attach([part(13), r])
            self.assertNotIn("board_view", q)
        rs = [part(13), part(14)]
        rs[1]["track"]["camera"]["mirror"][1] = 1
        coord.attach(rs)
        self.assertNotIn("board_view", rs[1]["entries"][0])

    def test_direction_can_be_missing_or_vertical(self):
        for d, conflict in (("上", False), ("下", False), (None, False), ("右", True)):
            r = part(14)
            q = r["entries"][0]
            q["track"].update(facing=d, flags=["direction_conflict"] if conflict else [])
            coord.attach([part(13), r])
            candidate = q["candidate"]
            self.assertEqual(candidate["intent"].get("dir"), {"上": "UP", "下": "DOWN"}.get(d))
            self.assertEqual("dir" in candidate["missing"], not d or conflict)

    def test_outside_or_unverified_landing_never_projects(self):
        for dest in ("1,12", "4,8", "11,9", "3,11"):
            r = part(11)
            q = move(dest)
            if dest == "3,11":
                q["track"]["after"][dest]["ref"] = "other"
            r["entries"] = [q]
            coord.attach([r])
            self.assertNotIn("board_view", q)
