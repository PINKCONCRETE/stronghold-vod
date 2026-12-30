import unittest

import numpy as np

from vodpipe.prep_badges import plan
from vodpipe.prep_checks import _title
from vodpipe.prep_targets import locate, resolve
from vodpipe.prep_titles import PanelBook, signature


def caption(index, name=None, *, kind="move", t=2.):
    return dict(action=kind, name=name, id=str(index), t_s=t, flags=[],
                proof=dict(drag_start=t-.4, name_times=[t-.3, t-.1] if name else [], name_frames=2 if name else 0))


def row(n, *events):
    return dict(round=n, game=1, source="test", actions=list(events),
                start=(n-1)*10.+1., t=n*10.)


def frames(q, pattern):
    return [(q["t_s"]-.3, pattern), (q["t_s"]-.1, pattern)]


def cue(seed):
    return np.random.default_rng(seed).integers(0, 255, size=(93, 216), dtype=np.uint8)


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.book = PanelBook()
        self.ref, self.q = caption(1, "A"), caption(2, t=3.)
        self.patch = cue(23)
        self.bank = {"1": frames(self.ref, self.patch), "2": frames(self.q, self.patch)}

    def test_from_earlier_anchors_only_and_review_checks_source_and_scores(self):
        first = row(1, self.ref, self.q)
        panel = self.book.match(first, self.bank)["2"]
        self.assertEqual(panel["name"], "A")
        self.assertIsNone(self.q["name"])
        links, sources = [], {(1, "1"): self.ref}
        _title(panel, self.q, first, sources, links)
        self.assertEqual(len(links), 2)
        self.assertLess(links[0][1], self.q["proof"]["drag_start"])
        with self.assertRaises(ValueError):
            _title(panel, self.q, first, {}, links)
        panel["hits"][1]["icon"] = .1
        with self.assertRaises(ValueError):
            _title(panel, self.q, first, sources, links)

    def test_missing_title_is_never_an_anchor(self):
        first = caption(1)
        self.assertEqual(self.book.match(row(1, first, self.q), self.bank), {})
        self.assertFalse(self.book.banks[0])
        a = caption(1, t=2.)
        b = caption(2, "A", t=3.)
        self.assertFalse(self.book.match(row(1, a, b), self.bank))

    def test_keep_only_same_game_consecutive_rounds(self):
        self.book.match(row(1, self.ref), {"1": self.bank["1"]})
        nxt = caption(2, t=12.)
        self.assertIn("2", self.book.match(row(2, nxt), {"2": frames(nxt, self.patch)}))
        nxt = caption(2, t=32.)
        self.assertEqual(self.book.match(row(4, nxt), {"2": frames(nxt, self.patch)}), {})
        self.book.match(row(1, self.ref), {"1": self.bank["1"]})
        self.assertEqual(self.book.match(dict(row(4, nxt), game=2), {"2": frames(nxt, self.patch)}), {})

    def test_one_frame_or_wrong_icon_cannot_match(self):
        first = row(1, self.ref, self.q)
        self.bank["2"] = self.bank["2"][:1]
        self.assertEqual(self.book.match(first, self.bank), {})
        other = self.patch.copy()
        other[:61] = cue(27)[:61]
        self.bank["2"] = frames(self.q, other)
        self.assertEqual(self.book.match(first, self.bank), {})
        self.bank["2"] = frames(self.q, self.patch)
        self.assertEqual(self.book.match(row(1, self.ref, dict(self.q, action="item_drag")), self.bank), {})

    def test_same_item_suffix_and_shared_icon_do_not_hide_a_prefix_change(self):
        left, right = (dict(x, action="item_drag") for x in (self.ref, self.q))
        altered = self.patch.copy()
        altered[69:91, :18] = cue(34)[69:91, :18]
        self.bank["2"] = frames(right, altered)
        self.assertEqual(self.book.match(row(1, left, right), self.bank), {})

    def test_reject_ambiguous_anchors_unrelated_frames_and_invalid_samples(self):
        b = caption(3, "B", t=4.)
        c = caption(4, t=5.)
        samples = dict(self.bank, **{"3": frames(b, self.patch), "4": frames(c, self.patch)})
        self.assertNotIn("4", self.book.match(row(1, self.ref, self.q, b, c), samples))
        with self.assertRaises(ValueError):
            self.book.match(row(1, self.ref), samples)
        with self.assertRaises(ValueError):
            self.book.match(row(1, self.q), {"2": [(1., self.patch)]})
        with self.assertRaises(ValueError):
            signature(self.patch[:, :-1])
        invalid = caption(1, "A")
        invalid["proof"]["name_times"].append(6.)
        with self.assertRaises(ValueError):
            plan(row(1, invalid))


class HoverTests(unittest.TestCase):
    def test_elevated_prompt_and_short_regular_target(self):
        self.assertEqual(locate(536, 265), ("4,10", 0, True))
        self.assertEqual(locate(618, 197), ("5,11", 0, True))
        self.assertEqual(locate(744, 281), ("6,10", 1, False))
        self.assertIsNone(locate(174, 489))
        self.assertIsNone(locate(618, 294))

    def test_last_hover_has_to_last_until_release(self):
        q = caption(1, "X", kind="item_drag")
        hits = [dict(t=round(1.9+i/30, 3), x=536, y=265, score=.94) for i in range(3)]
        self.assertEqual(resolve(hits, q)["slot"], "4,10")
        self.assertIsNone(resolve(hits[:2], q))
        self.assertIsNone(resolve([dict(h, t=h["t"]-.18) for h in hits], q))
        self.assertIsNone(resolve(hits+[dict(hits[-1], full=True, t=2.)], q))
        self.assertIsNone(resolve([dict(h, score=.76) for h in hits], q))
        self.assertIsNone(resolve(hits[:2]+[dict(hits[-1], x=618, y=197)], q))
