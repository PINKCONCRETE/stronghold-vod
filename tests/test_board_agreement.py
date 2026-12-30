from unittest import TestCase
from unittest.mock import patch

from vodpipe.board_agreement import crosscheck
from vodpipe.board_frames import preparation


def fit(t, actor="A", score=.90, gap=.16, passed=True):
    return dict(t=t, dt=round(t*1000), top=actor, score=score, gap=gap,
                coverage=.65, passed=passed)


EMPTY = dict(hits=[], candidate=None)


class Views(TestCase):
    def test_cross_phase_conflict_holds_both_names(self):
        body = dict(hits=[fit(.2, "B", .70, .08, False), fit(.4, "B", .69, .10, False)])
        battle = [fit(.2), fit(.6)]
        self.assertEqual(crosscheck("A", "battle", EMPTY, body, [], battle),
                         (None, "identity_conflict", "B"))
        self.assertEqual(crosscheck("A", "battle", EMPTY, dict(hits=body["hits"][:1]*2),
                                    [], battle), ("A", "battle", None))

    def test_distinct_lock_can_support_an_isolated_pose(self):
        body = dict(hits=[fit(.25, score=.70, passed=False), fit(.45, score=.71, passed=False)])
        self.assertEqual(crosscheck(None, "single_vote", EMPTY, body, [], [fit(.2)]),
                         ("A", "cross_checked", None))
        self.assertEqual(crosscheck(None, "weak_pose", EMPTY, body, [], [])[0], None)
        self.assertEqual(crosscheck(None, "late_bar", EMPTY, body, [], [fit(.2)])[0], None)
        self.assertEqual(crosscheck(None, "single_vote", EMPTY, body, [dict(stable=True)], [fit(.2)])[0], None)
        other = dict(hits=[fit(.1), fit(.31)], candidate="A")
        self.assertEqual(crosscheck(None, "weak_pose", EMPTY, other, [], [])[1], "locked_consensus")

    def test_single_flash_does_not_outvote_both_views(self):
        lock = dict(hits=[fit(.2), fit(.4)], candidate="A")
        flash = fit(.6, "B", .76, .07)
        def check(*evidence):
            return crosscheck(None, "identity_conflict", lock, EMPTY, [], evidence)
        self.assertEqual(check(fit(.2), flash), ("A", "cross_checked", "B"))
        self.assertIsNone(check(fit(.6), flash)[0])  # two fits on the same frame
        self.assertIsNone(check(fit(.2), flash, fit(.8, "B", .76, .07))[0])
        self.assertIsNone(check(fit(.2), fit(.6, "B"))[0])
        self.assertIsNone(check(flash)[0])

    def test_waiting_requires_three_observations_plus_a_strong_battle_match(self):
        waiting = dict(candidate="A", hits=[fit(.2), fit(.4), fit(.6)])
        def check(*evidence):
            return crosscheck(None, "late_bar", EMPTY, EMPTY, [], evidence, waiting=waiting)
        self.assertEqual(check(fit(.8)), ("A", "waiting_match", None))
        for votes in ([], [fit(.8, "B")], [fit(.8), fit(1., "B")], [fit(.8, score=.76)]):
            self.assertIsNone(check(*votes)[0])
        waiting["hits"][1] = fit(.2)
        self.assertIsNone(check(fit(.8))[0])

    def test_waiting_cannot_splice_or_replace_a_locked_group(self):
        class UI:
            @staticmethod
            def prep(image):
                return image
        def run(*modes):
            stream = [(k/5, mode) for k, mode in enumerate(modes)]
            with patch("vodpipe.board_frames.sample", return_value=stream), \
                    patch("vodpipe.board_frames.register", side_effect=lambda x: x), \
                    patch("vodpipe.board_frames.visible_count", return_value=8):
                return [mode for _, _, mode in preparation(None, UI(), 0, 12, {})]
        ready = ["ready_wait"]*4
        self.assertEqual(run(*ready, "skip", "gone"), ready)
        self.assertEqual(run(*ready, "waiting"), [])
        self.assertEqual(run(*ready[:2], "skip", *ready[:2]), [])
        self.assertEqual(run(*ready, *(["skip"]*36)), [])
        self.assertEqual(run(*ready, "folded", "folded", "gone"), ["folded", "folded"])
