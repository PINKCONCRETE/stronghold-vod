"""Personal recordings and fonts are not needed to test a recovered title."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from vodpipe import prep_chevron, prep_drag_title as titles, prep_hand_landing as landing
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_press import dwell


class TitleTests(unittest.TestCase):
    def setUp(self):
        self.q = dict(id="a", action="drag", t_s=2., flags=["unknown_name"], dest="4,10",
                      proof=dict(drag_start=1.5, name_frames=0, aim_frames=2))
        self.samples = [dict(t=t, score=.77, margin=.14, name="A", other="C") for t in (1.55, 1.70, 1.86)]
        self.book = Inventory(2, {"A": 5, "B": 5}, {})
        self.book.slots = {"h1": self.book.create("A", 5, gear=[dict(ref="I1-1", name="hammer")]),
                           "4,10": self.book.create("B", 5, facing="上")}
        slots = {"h1": 5, "4,10": 5}
        pre = dict(slots=slots, times=[1.2, 1.4],
                   names={k: dict(name=c["name"], times=[1.2, 1.4]) for k, c in self.book.slots.items()})
        post = dict(slots=slots.copy(), times=[2.2, 2.3, 2.4], names={})
        cue = dict(dest="4,10", conflict=False, previous=None, selected=None, arrows=[], prompts=[],
                   landed=None, facing=None)
        changes = {s: dict(before=1.4, after=2.4, same=[.2, 45], cross={d: [.78, 16]})
                   for s, d in (("h1", "4,10"), ("4,10", "h1"))}
        self.view = dict(before=pre, after=post, compass=cue, changes=changes, drag_title=self.samples)
        self.base = dict(basis="missing_name", name=None, origin=None, dest="4,10", flags=[], applied=False)
        self.row = dict(round=2)
        arms = [[.88, .83, .82] if i == 2 else [.08, .1, .1] for i in range(4)]
        self.frames = [dict(t=t, s=arms, corners=[[.64]]*4) for t in (1.86, 1.90, 1.94)]
        self.reader = SimpleNamespace(read=lambda *_: self.frames, contacts=[])

    def press(self):
        hits = [dict(t=t, x=220, y=470, score=.75, gray=.5, margin=.17) for t in (1.3, 1.35, 1.4)]
        self.view["press"] = dwell(hits, {"h1": [220, 487]}, 1.5)

    def recover(self, path=None, previous=None):
        return titles.recover(self.reader, self.row, self.q, self.view, self.book.freeze(),
                              path or self.base, 2.6, previous)

    def finish(self, path):
        before = self.book.freeze()
        if path["applied"]:
            self.book.transfer(path, self.view, 2.)
            prep_chevron.apply(self.reader, self.row, self.q, self.view, path, self.book, 2.6)
        step = dict(path, action="drag", id=self.q["id"], t_s=2., before=before,
                    after=self.book.freeze(), evidence=deepcopy(self.view))
        prep_chevron.validate(self.q, self.row, step, 2.6)
        return step

    def test_consensus_rejects_conflicts_ties_duplicate_times_and_weak_votes(self):
        self.assertEqual(titles.identify(self.q, self.samples)[0], "A")
        self.assertIsNone(titles.identify(self.q, self.samples[:1]))
        for replacement in (dict(t=1.7), dict(t=2.15), dict(name="D"), dict(other="A"),
                            dict(score=1.1), dict(margin=-.2)):
            self.assertIsNone(titles.identify(self.q, self.samples[:2]+[dict(self.samples[2], **replacement)]))
        for replacement in (dict(margin=.085), dict(score=.62)):
            self.assertIsNone(titles.identify(self.q, [dict(h, **replacement) for h in self.samples]))

    def test_collect_only_unnamed_drags_on_the_header_crop(self):
        crop = np.zeros((93, 216), np.uint8)
        patches = {i: [(t, crop) for t in (1.6, 1.8)] for i in ("a", "b", "c", "d")}
        row = dict(actions=[self.q, dict(self.q, id="b", name="B"), dict(self.q, id="c", action="equip"),
                            dict(self.q, id="d")])
        old = deepcopy(row)
        views = {i: {} for i in patches}
        views["d"]["title"] = dict(name="D")
        with patch.object(titles.prep_labels, "label", return_value=dict(name="A", other="B", score=.8,
                                                                        margin=.2)) as match:
            titles.collect(row, views, patches, SimpleNamespace(patterns={}))
            self.assertEqual(match.call_count, 2)
            self.assertEqual(match.call_args.args[0].shape, (25, 193))
        self.assertEqual([k for k, v in views.items() if v.get("drag_title")], ["a"])
        self.assertEqual(row, old)

    def test_stroke_votes_bound_to_the_same_frames_and_vetoed_by_a_rival(self):
        weak = [dict(x, score=.45, margin=.04) for x in self.samples]
        extra = [dict(x, plain=w) for x, w in zip(self.samples, weak)]
        self.assertEqual(titles.identify(self.q, extra), titles.identify(self.q, self.samples))
        for change in (dict(t=1.615), dict(score=.57, margin=.07, name="Z"),
                       dict(score=.7, margin=.16, name="Z"), dict(plain=weak[0]), dict(score=-1.1)):
            bad = deepcopy(extra)
            bad[0]["plain"].update(change)
            self.assertIsNone(titles.identify(self.q, bad))
        self.assertIsNone(titles.identify(self.q, extra[:2]+self.samples[-1:]))
        self.assertIsNone(titles.identify(self.q, [dict(x, plain=x) for x in self.samples]))

    def test_filter_renders_only_after_an_inconclusive_read(self):
        crop = np.zeros((93, 216), np.uint8)
        crop[71:83, 3:8] = 255
        patches = [(t, crop) for t in (1.6, 1.8)]
        bank = SimpleNamespace(patterns={"A": [crop[69:88, 2:20]], "B": [crop[67:86, 5:18]]})
        good = dict(name="A", other="B", score=.8, margin=.2)
        weak = dict(good, score=.48, margin=.04)
        with patch.object(titles.prep_labels, "label", side_effect=[weak, weak, good, good]):
            hits = titles.detail_samples(patches, bank, self.q)
        self.assertEqual([p.shape[0] for p in bank.stroke_patterns["A"]], [19, 18])
        self.assertEqual(hits[0]["plain"], dict(weak, t=1.6))
        self.assertEqual(titles.identify(self.q, hits), ("A", [1.6, 1.8]))
        with patch.object(titles.prep_labels, "label", side_effect=[
                dict(name="B", other="A", score=.58, margin=.09), weak, good, good]):
            hits = titles.detail_samples(patches, bank, self.q)
        self.assertIsNone(titles.identify(self.q, hits))
        self.assertNotIn("plain", hits[0])

    def test_a_header_without_an_origin_is_only_a_review_hint(self):
        proof = titles.hint(self.q, self.base, self.samples)
        step = dict(self.base, title_hint=proof)
        self.assertEqual(titles.check_hint(self.q, step)[0][1], 1.55)
        self.assertIsNone(step["name"])
        self.assertFalse(step["applied"])
        for change in (dict(applied=True), dict(name="A"), dict(flags=["panel_conflict"])):
            with self.assertRaises(ValueError):
                titles.check_hint(self.q, dict(step, **change))
        self.assertIsNone(titles.hint(dict(self.q, action="sell"), self.base, self.samples))
        proof["name"] = "B"
        with self.assertRaises(ValueError):
            titles.check_hint(self.q, step)

    def test_crossed_tiles_need_repeated_release_and_preserve_gear(self):
        raw = deepcopy(self.q)
        path = self.recover()
        self.assertEqual(path["detail_name"]["method"], "cross")
        step = self.finish(path)
        self.assertTrue(titles.validate(self.q, step))
        self.assertEqual(self.q, raw)
        self.assertEqual(step["after"]["4,10"]["facing"], "右")
        self.assertEqual(step["after"]["4,10"]["gear"], step["before"]["h1"]["gear"])
        self.assertEqual(step["after"]["h1"]["ref"], step["before"]["4,10"]["ref"])
        for key in ("ref", "name"):
            broken = deepcopy(step)
            broken["after"]["h1"][key] = "bad"
            with self.assertRaises(ValueError):
                titles.validate(self.q, broken)
        step["detail_name"]["samples"][0]["name"] = "Z"
        with self.assertRaises(ValueError):
            titles.validate(self.q, step)

    def put_back(self):
        src = "4,10"
        self.q["dest"] = self.view["compass"]["dest"] = self.base["dest"] = None
        self.book.slots[src] = self.book.slots.pop("h1")
        for side in ("before", "after"):
            self.view[side]["slots"].pop("h1")
        pre = self.view["before"]["names"]
        pre[src] = pre.pop("h1")
        self.view["changes"][src]["same"] = [.75, 22]
        hits = [dict(t=t, x=430, y=265, score=.78, gray=.59, margin=.3)
                for t in (1.22, 1.26, 1.30, 1.35)]
        self.view["press"] = dwell(hits, {src: [430, 280]}, 1.5)
        self.frames = [dict(self.frames[0], t=t) for t in (1.81, 1.85, 1.89, 1.93)]

    def test_put_back_is_an_observation_without_a_certified_turn(self):
        self.put_back()
        step = self.finish(self.recover())
        self.assertEqual(step["basis"], "same_position")
        self.assertEqual(step["origin"], step["dest"])
        self.assertFalse(step["applied"])
        self.assertIsNone(step["facing"])
        self.assertEqual(step["before"], step["after"])
        self.assertEqual(len(titles.validate(self.q, step)), 4)
        for field in ("facing", "after", "self_drop"):
            bad = deepcopy(step)
            if field == "facing":
                bad[field] = "上"
            elif field == "after":
                bad[field]["4,10"]["gear"].clear()
            else:
                bad[field]["frames"].pop()
            with self.assertRaises(ValueError):
                titles.validate(self.q, bad)

    def test_put_back_needs_unambiguous_peers_and_four_recent_outlines(self):
        self.put_back()
        self.view["after"]["slots"]["2,10"] = 5
        self.assertNotIn("self_drop", self.recover())
        self.view["after"]["slots"].pop("2,10")
        self.frames[-1]["corners"] = [[.1]]*4
        self.assertNotIn("self_drop", self.recover())

    def test_swap_without_destination_requires_both_swapped_poses(self):
        self.q["dest"] = self.view["compass"]["dest"] = None
        self.view["after"]["names"]["4,10"] = dict(name="A", times=[2.2, 2.3])
        self.assertFalse(self.recover()["applied"])
        self.view["after"]["names"]["h1"] = dict(name="B", times=[2.2, 2.3])
        self.assertEqual(self.recover()["detail_name"]["method"], "poses")
        self.frames.clear()
        self.assertFalse(self.recover()["applied"])

    def test_reject_conflicting_pointer_or_direction_and_missing_pose(self):
        self.view["press"] = dict(slot="4,10", times=[1.3, 1.4])
        self.assertIs(self.recover(), self.base)
        self.view.pop("press")
        self.view["compass"]["arrows"] = [[2.2, "左"]]
        self.assertFalse(self.recover()["applied"])
        self.view["before"]["names"].clear()
        self.assertIs(self.recover(), self.base)

    def test_observation_cannot_create_a_gym_move_or_change_the_queue(self):
        from vodpipe.prep_timeline import proposal
        self.press()
        self.q["dest"] = self.view["compass"]["dest"] = None
        step = self.finish(self.recover())
        self.assertTrue(titles.validate(self.q, step))
        self.assertEqual(step["basis"], "missing_destination")
        self.assertEqual(step["before"], step["after"])
        self.assertIsNone(proposal(self.q, step))
        step["applied"] = True
        with self.assertRaises(ValueError):
            titles.validate(self.q, step)

    def test_identical_names_and_conflicting_arrows_do_not_establish_a_swap(self):
        self.press()
        self.book.slots["4,10"]["name"] = self.view["before"]["names"]["4,10"]["name"] = "A"
        self.assertFalse(self.recover()["applied"])
        self.q["flags"].append("aim_conflict")
        self.assertEqual(self.recover()["basis"], "aim_conflict")

    def test_return_requires_the_two_original_cards_and_fresh_evidence(self):
        first = self.finish(self.recover())
        self.press()
        self.q.update(id="b", name="B", flags=[])
        self.q["proof"].update(name_frames=3, name_times=[1.6, 1.7, 1.8])
        self.view.pop("drag_title")
        self.view["before"]["names"] = {}
        self.view["compass"].update(landed="右", arrows=[[t, "右"] for t in (2.1, 2.2, 2.3)])
        path = dict(self.base, name="B", basis="unconfirmed_swap")
        self.assertIs(self.recover(path, first), path)
        previous = dict(first, t_s=1.1)
        self.assertIs(self.recover(path, dict(previous, ref="another")), path)
        returned = self.finish(self.recover(path, previous))
        self.assertTrue(titles.validate(self.q, returned, previous))
        self.assertEqual(returned["detail_name"]["method"], "return")
        self.assertEqual(returned["after"]["h1"]["ref"], first["before"]["h1"]["ref"])
        self.assertEqual(returned["after"]["h1"]["gear"], first["before"]["h1"]["gear"])

    def hand(self, held=False):
        self.press()
        self.view.pop("drag_title", None)
        self.view["title"] = dict(name="A", hits=[dict(t=t, text=.94, first=.96, icon=.94, margin=.43)
                                                 for t in (1.6, 1.7, 1.8)])
        if held:
            self.view["after"]["names"]["h1"] = dict(name="A", times=[2.2, 2.4])
            for p in self.view["changes"].values():
                p.update(same=[.97, 6])
        else:
            self.view["compass"].update(prompts=[[1.85, "右"], [1.9, "右"]], selected="右")
        return dict(before=[1.2, 1.4], after=[2.2, 2.3, 2.4], baseline=[[.95, 4], [.96, 5]],
                    readings=[[deepcopy(v["same"]) for v in self.view["changes"].values()] for _ in range(3)])

    def hand_path(self, data, tiers=(5, 6)):
        with patch.object(landing, "measure", return_value=data):
            return landing.recover(self.reader, self.row, self.q, self.view, self.book.freeze(),
                                   self.base, 2.6, {"A": tiers})

    def test_custom_price_requires_local_instance_template_and_allowed_tier(self):
        data = self.hand()
        self.assertIs(self.hand_path(data, (6,)), self.base)
        self.assertIs(self.hand_path(data, ()), self.base)
        step = self.finish(self.hand_path(data))
        self.assertTrue(landing.validate(self.q, step))
        self.assertEqual(step["after"]["4,10"]["ref"], step["before"]["h1"]["ref"])
        step["hand_landing"]["readings"]["after"][0] = 2.17
        with self.assertRaises(ValueError):
            landing.validate(self.q, step)

    def copies(self):
        data = self.hand()
        self.view.pop("title")
        self.view["drag_title"] = self.samples
        self.view["before"]["names"]["4,10"].update(name="A")
        self.book.slots["4,10"].update(name="A", gear=[dict(ref="I1-2", name="staff")], elite=True)
        self.view["compass"].update(prompts=[[t, "右"] for t in (1.8, 1.85, 1.9)])
        self.view["after"]["times"] = [2.17, 2.2, 2.3, 2.4]
        data["motion"] = dict(times=list(self.view["after"]["times"]),
                              shifts=[[[.90, 3, 1], [.91, 2, 1]] for _ in range(3)])
        return data

    def test_matching_names_keep_separate_instances_gear_and_elite_status(self):
        data = self.copies()
        step = self.finish(self.hand_path(data))
        step["evidence"].pop("drag_title")
        self.assertTrue(landing.validate(self.q, step))
        self.assertNotEqual(step["ref"], step["peer"])
        self.assertEqual(step["after"]["4,10"]["gear"], step["before"]["h1"]["gear"])
        self.assertEqual(step["after"]["h1"]["gear"], step["before"]["4,10"]["gear"])
        self.assertTrue(step["after"]["h1"]["elite"])
        step["after"]["4,10"]["gear"] = []
        with self.assertRaises(ValueError):
            landing.validate(self.q, step)

    def test_matching_names_do_not_prove_motion_or_a_valid_destination(self):
        data = self.copies()
        for bad in (None, dict(data["motion"], times=[2.17, 2.2, 2.3, 2.5]),
                    dict(data["motion"], shifts=[[[.9, 3, 1], [.91, 0, 0]]]*3)):
            self.assertIs(self.hand_path(dict(data, motion=bad)), self.base)
        self.view["compass"]["arrows"] = [[2.2, "下"]]
        self.assertIs(self.hand_path(data), self.base)
        self.view["compass"]["arrows"] = []
        self.book.slots["h1"]["ref"] = self.book.slots["4,10"]["ref"]
        self.assertIs(self.hand_path(data), self.base)

    def test_shift_rejects_flat_tiles_and_measures_both_axes(self):
        rng = np.random.default_rng(82)
        image = rng.integers(0, 255, (40, 36, 3), dtype=np.uint8)
        self.assertEqual(landing._shift(image, np.roll(image, (1, 3), axis=(0, 1))), [1., 3, 1])
        self.assertEqual(landing._shift(np.zeros_like(image), image), [0., 0, 0])

    def test_changed_and_unchanged_tiles_are_different_observations(self):
        data = self.hand(held=True)
        step = self.finish(self.hand_path(data))
        self.assertEqual(step["basis"], "held")
        self.assertEqual(step["before"], step["after"])
        self.assertTrue(landing.validate(self.q, step))

    def test_one_animated_frame_or_third_changed_equal_cost_card_is_not_enough(self):
        data = self.hand()
        data["readings"][0][0] = [.9, 8]
        self.assertIs(self.hand_path(data), self.base)
        data = self.hand()
        for side in ("before", "after"):
            self.view[side]["slots"]["h4"] = 5
        self.view["changes"]["h4"] = dict(same=[.5, 37])
        self.assertIs(self.hand_path(data), self.base)
