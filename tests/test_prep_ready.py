from copy import deepcopy
import unittest

from vodpipe import prep_ready
from vodpipe.io import field_id
from vodpipe.prep_actions import event
from vodpipe.prep_index import _tags
from vodpipe.prep_ledger import replay
from vodpipe.prep_review import project
from vodpipe.prep_timeline import timeline


def frames(state, start, n=6, *, touch=False, white=True):
    samples = []
    for i in range(n):
        stamp = round(start+i/30, 3)
        row = dict(t=stamp, rest=.99, round_label=.97, own=True, folded=.98,
                   ready=.95 if state == "open" else .30, unready=.94 if state == "waiting" else .2,
                   waiting=.97 if state == "waiting" else .15, blue=.6 if state == "locked" else .07,
                   light=.80 if white else .02)
        if touch:
            row["pointer"] = dict(x=1140, y=92+i%2, score=.78, raw=.56, margin=.25)
        samples.append(row)
    return samples


class ReadyTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(game=1, source="test", round=1, start=1., t=10., board_key="board",
                        actions=[], automatic=[], sightings=[], reserve=[])
        self.row["key"] = field_id(self.row)
        self.gap, = prep_ready.gaps(self.row)
        self.active = frames("open", 3., touch=True)
        self.lock = frames("locked", 3.2)

    def test_ready_button_clears_on_a_visible_pickup(self):
        samples = frames("waiting", 3.)+frames("open", 3.2)
        for f in samples[6:]:
            f["hand_light"] = [1, 2, 7, 31, 63, 72, 86, 96, 94, 45]
        hit = prep_ready.interpret([2., 5., False, False], samples)
        self.assertFalse(hit["ready"])
        self.assertEqual(hit["t_s"], 3.2)
        samples[-1]["hand_light"][7] = 31
        with self.assertRaises(ValueError):
            prep_ready.interpret([2., 5., False, False], samples)

    def package(self, samples):
        return dict(gap=list(self.gap), samples=samples, result=prep_ready.interpret(self.gap, samples))

    def play(self, samples):
        row = self.row
        shot = dict(source="test", game=1, round=1, key="board", t=10., cells=[], opening_warning=None)
        context = dict(source="test", game=1, round=1, t=10., board_key="board", previous=[],
                       buys=[], changes=[], hints=[], reserve=[])
        context["key"] = field_id(context)
        more = {row["key"]: dict(buttons=[self.package(samples)])}
        ledgers = list(replay([(row, shot, {}, {})], {}, {}, rechecks=more))
        self.assertEqual(ledgers[0]["steps"], [])
        page = project([row], [context], [], ledgers=ledgers)
        item, = timeline(page)
        self.assertIsNone(item["original_intent"])
        self.assertFalse(item["reviewed"])
        self.assertEqual(page["rounds"][0]["entries"][0]["candidate"], item["proposal"])
        return item

    def test_terminal_arrow_without_pointer_or_under_time_pressure_is_an_observation(self):
        for source in (frames("open", 3.), frames("open", 3., touch=True, white=False)):
            q = self.play(source+self.lock)
            self.assertIn("lockOnly", set(_tags(q)))
            self.assertIsNone(q["proposal"])
            self.assertEqual(q["kind"], "observation")

    def test_nonurgent_clock_cursor_then_lock_is_flagged_not_a_confirmed_click(self):
        q = self.play(self.active+self.lock)
        self.assertIn("directReady", set(_tags(q)))
        self.assertEqual(q["proposal"]["intent"], {"t": "g.ready", "ready": True})
        self.assertIn("indirect_ready", q["proposal"]["policy_checks"])
        self.assertIn("ready_from_lock", q["flags"])
        self.assertIn("锁定箭头", [k for k, _ in q["evidence"]])

    def test_cursor_near_timer_or_passing_by_does_not_count(self):
        for motion in ("above", "passes", "weak"):
            sample = deepcopy(self.active)
            for i, f in enumerate(sample):
                if motion == "above":
                    f["pointer"]["y"] = 53
                if motion == "passes":
                    f["pointer"]["x"] = 1085+i*18
                if motion == "weak":
                    f["pointer"]["margin"] = .01
            q = self.play(sample+self.lock)
            self.assertIsNone(q["proposal"])

    def test_real_waiting_button_can_be_brief_without_pointer(self):
        q = self.play(frames("open", 3.)+frames("waiting", 3.2, 3))
        self.assertEqual(q["proposal"]["intent"]["ready"], True)
        self.assertIn("briefReady", set(_tags(q)))
        self.assertNotIn("indirect_ready", q["proposal"]["policy_checks"])

    def test_no_fill_across_spectator_cut_new_activity_or_flash(self):
        for mid in ([dict(self.active[0], t=3.2, own=False)], frames("waiting", 3.2, 1)):
            self.assertIsNone(prep_ready.interpret(self.gap, self.active+mid+frames("locked", 3.24)))
        self.assertIsNone(prep_ready.interpret(self.gap, self.active+frames("waiting", 3.2, 2)))
        self.assertIsNone(prep_ready.interpret(self.gap, self.active+frames("open", 3.2)))
        self.assertIsNone(prep_ready.interpret(self.gap, self.active+frames("locked", 4.)))

    def test_no_new_decision_after_real_ready(self):
        a = event("ready", 2., 2.1, 2.2, ready=True)
        b = event("ready", 4., 4.1, 4.2, ready=False)
        self.assertFalse(list(prep_ready.gaps(dict(self.row, actions=[a]))))
        self.assertEqual(list(prep_ready.gaps(dict(self.row, actions=[a, b]))), [(4.2, 10., True, True)])
        self.assertEqual(list(prep_ready.gaps(dict(self.row, actions=[b])))[0], (1., 4., True, False))
        gap = (2.2, 4., False, False)
        hit = prep_ready.interpret(gap, frames("waiting", 3.)+frames("open", 3.2))
        self.assertFalse(hit["ready"])
        self.assertIsNone(prep_ready.interpret((1., 4., True, False), self.active+self.lock))

    def test_reject_repeated_stale_and_modified_observations(self):
        p = self.package(self.active+self.lock)
        stamps = deepcopy(p["samples"])
        stamps[0]["t"] = 0.
        for packages in ([p, p], [dict(p, samples=stamps)], [dict(p, gap=[2., 4., True, False])],
                         [dict(p, result=dict(p["result"], t_s=3.5))]):
            with self.assertRaises(ValueError):
                list(prep_ready.reconstruct(self.row, packages))

    def test_query_is_clipped_and_never_covers_a_complete_sequence(self):
        rows = [dict(t=1.7, mode="open"), dict(t=2.2, mode="waiting")]
        plan, = prep_ready.windows(self.row, rows)
        self.assertGreaterEqual(plan[1][0], 1.)
        self.assertLess(plan[1][1], 3.)
        a = event("ready", 2., 2.1, 2.2, ready=True)
        self.assertEqual(list(prep_ready.windows(dict(self.row, actions=[a]), rows)), [])

    def test_three_visible_edges_between_two_cancels(self):
        cancel = event("ready", 5., 5.1, 5.2, ready=False)
        row = dict(self.row, actions=[cancel])
        gap = list(next(prep_ready.gaps(row)))
        samples = frames("open", 3.)+frames("waiting", 3.2)+frames("open", 3.4)+frames("waiting", 3.6)
        q = prep_ready.transitions(row, gap, samples)
        self.assertEqual([e["ready"] for e in q], [True, False, True])
        p = dict(gap=gap, samples=samples, result=q[0], further=q[1:])
        self.assertEqual(list(prep_ready.reconstruct(row, [p])), q)
        with self.assertRaises(ValueError):
            list(prep_ready.reconstruct(row, [dict(p, further=[])]))
        self.assertFalse(prep_ready.transitions(row, gap, samples[:-6]))
        samples[7]["own"] = False
        self.assertFalse(prep_ready.transitions(row, gap, samples))

    def test_terminal_arrow_must_follow_the_last_action(self):
        row = dict(self.row, actions=[event("buy", 3.1, 3.5, 3.8)])
        self.assertEqual(prep_ready.transitions(row, self.gap, self.active+self.lock), [])
