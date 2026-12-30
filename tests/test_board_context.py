"""Masked names and temporal boundaries. Only synthetic operator IDs."""
import unittest

from vodpipe.board_context import track
from vodpipe.board_flags import snapshots


def cell(name=None, pos="2,10", *, evidence=(), **kw):
    return dict(cell=pos, name=name, review=name is None,
                kind="operator" if name else "unknown", facing=None, high=False,
                reason="lock_texture" if name else "identity_conflict", evidence=evidence, **kw)


def votes(name="A", score=.91):
    return [dict(top=name, score=score, passed=True, dt=stamp) for stamp in (0, 200, 400)]


def board(n, *cells, game=1, source="film", time=None):
    return dict(key="k"+str(n), source=source, game=game, round=n, t=time or 20*n,
                status="ok", origin="indexed", cells=list(cells))


def buy(identity="b", **changes):
    return dict(dict(id=identity, source="film", game=1, round=2, action="buy", slot=0,
                     kind_of_card="chess", name="A", before_s=25, t_s=26, after_s=27,
                     flags=[], shop=["A"], next_shop=["#"]), **changes)


def run(boards, shop=(), prep=()):
    return list(track(boards, list(snapshots(boards)), shop, prep))


def trace(n=2, **changes):
    return dict(dict(source="film", game=1, round=n, board_key="k"+str(n), t=20*n,
                     reserve=[], changes=[], actions=[]), **changes)


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.first = board(1, cell("A"))
        self.occluded = cell(pos="2,11", evidence=votes())
        self.second = board(2, self.occluded)

    def test_nearby_prior_and_pose_is_only_a_hint(self):
        out = run([self.second, self.first])
        self.assertEqual([v["name"] for v in out[1]["hints"]], ["A"])
        self.assertEqual(out[1]["hints"][0]["distance"], 1)
        self.assertTrue(out[1]["hints"][0]["review"])
        self.assertIsNone(self.occluded["name"])
        self.assertFalse(out[1]["observed"])

    def test_no_future_no_self_reinforcement(self):
        seq = run([self.first, self.second, board(3, self.occluded), board(4, cell("A"))])
        self.assertFalse(seq[2]["hints"])
        self.assertEqual(run([self.first, self.second]), seq[:2])
        self.assertFalse(run([board(1, self.occluded), board(2, cell("A"))])[0]["hints"])

    def test_provenance_gaps_and_obscured_opening(self):
        for r in [board(3, self.occluded), board(2, self.occluded, game=2),
                  board(2, self.occluded, source="other")]:
            self.assertFalse(run([self.first, r])[-1]["hints"])
        stale = dict(self.first, interrupted=True)
        self.assertFalse(run([stale, self.second])[1]["hints"])
        self.assertFalse(run([self.first, dict(self.second, interrupted=True)])[1]["hints"])

    def test_repeated_name_capacity_and_overbooking(self):
        r = board(2, cell("A"), self.occluded)
        self.assertFalse(run([self.first, r])[1]["hints"])
        h = run([self.first, r], [buy()])[1]
        self.assertEqual(h["pool"]["A"], 2)
        self.assertEqual(len(h["hints"]), 1)
        same = board(2, self.occluded, cell(pos="2,9", evidence=votes()))
        self.assertFalse(run([self.first, same])[1]["hints"])
        self.assertEqual(len(run([self.first, same], [buy()])[1]["hints"]), 2)

    def test_interrupted_unknown_item_late_and_duplicate_receipts(self):
        for e in [buy(flags=["capacity_warning"]), buy(name=None), buy(kind_of_card="item"),
                  buy(after_s=46), buy(before_s=19), buy(next_shop=["A"])]:
            self.assertFalse(run([self.second], [e])[0]["hints"] if e["before_s"] != 19 else
                             run([board(1), self.second], [e])[1]["hints"])
        self.assertEqual(run([self.second], [buy(), buy("c")])[0]["pool"]["A"], 2)
        with self.assertRaises(ValueError):
            run([self.second], [buy(), buy()])

    def test_singletons_strong_competitors_and_non_operators(self):
        items = [cell(evidence=votes()[:1]), cell(evidence=votes()*0),
                 cell(evidence=[votes()[0]]*4), cell(evidence=votes()+votes("B")[:1]),
                 cell(evidence=votes(), combat_only=True), cell(evidence=votes(), shield_times=[100]),
                 cell(evidence=votes(), lock={"candidate": "X"}),
                 dict(self.occluded, reason="appearance_check"), dict(self.occluded, reason="late_bar")]
        for item in items:
            self.assertFalse(run([self.first, board(2, item)])[1]["hints"])

    def test_simultaneous_copies_not_sequential_sightings(self):
        s = [dict(t=26, slot="h4", name="A"), dict(t=26.5, slot="h3", name="A")]
        ledger = run([self.first, self.second], prep=[trace(sightings=s)])[1]
        self.assertEqual(ledger["pool"], {"A": 1})
        s.append(dict(t=26.5, slot="2,11", name="A"))
        self.assertEqual(run([self.first, self.second], prep=[trace(sightings=s)])[1]["pool"], {"A": 2})
        removed = [dict(t=29, id="sale", name="A", delta=-1)]
        self.assertFalse(run([self.first, self.second], prep=[trace(sightings=s, changes=removed)])[1]["hints"])

    def test_prep_names_do_not_count_twice_when_moved_or_sold(self):
        reserve = [dict(t=18, slot="h1", name="A"), dict(t=18, slot="h2", name="B")]
        r = run([self.first, self.second], prep=[trace(1, reserve=reserve)])
        self.assertEqual(r[-1]["pool"], {"A": 1, "B": 1})
        self.assertEqual(r[-1]["previous_reserve"], reserve)
        with self.assertRaises(ValueError):
            run([self.first, self.second], prep=[trace(1, reserve=reserve*2)])

    def test_same_time_removal_wins_and_duplicate_poses_are_invalid(self):
        h = dict(t=31, slot="h1", name="A")
        sale = dict(t=31, name="A", delta=-1, id="sold")
        row = trace(sightings=[h], changes=[sale], reserve=[h])
        self.assertFalse(run([self.first, self.second], prep=[row])[-1]["hints"])
        with self.assertRaises(ValueError):
            run([self.first, self.second], prep=[dict(row, sightings=[h, h])])

    def test_a_confirmed_promotion_keeps_one_copy_even_with_an_incomplete_ledger(self):
        merge = dict(t=31, name="A", delta=-2, id="auto", reason="promote")
        sale = dict(t=32, name="A", delta=-1, id="sale", reason="sell")
        self.assertEqual(run([self.second], prep=[trace(changes=[merge])])[0]["pool"], {"A": 1})
        self.assertEqual(run([self.second], prep=[trace(changes=[merge, sale])])[0]["pool"], {})

    def test_corroborate_but_do_not_assert_a_drag(self):
        a = dict(id="m", action="drag", dest="2,11", name="A", t_s=32,
                 proof=dict(name_times=[30, 31], aim_times=[30, 31]))
        last = run([self.first, self.second], prep=[trace(actions=[a])])[-1]
        self.assertFalse(last["hints"][0]["drag"]["changed"])
        later = dict(a, name="X", t_s=34)
        last = run([self.first, self.second], prep=[trace(actions=[a, later])])[-1]
        self.assertNotIn("drag", last["hints"][0])

    def test_reject_stale_jobs_bad_times_and_misaligned_snapshots(self):
        for invalid in [trace(board_key="old"), trace(t=50), trace(source="other"),
                        trace(sightings=[dict(t=55, slot="h3", name="A")])]:
            with self.assertRaises(ValueError):
                run([self.first, self.second], prep=[invalid])
        with self.assertRaises(ValueError):
            run([self.second, self.second])
        with self.assertRaises(ValueError):
            run([board(1, time=float("inf"))])
        with self.assertRaises(ValueError):
            run([self.first, board(2, time=18)])
        with self.assertRaises(ValueError):
            list(track([self.first], []))
        with self.assertRaises(ValueError):
            run([self.second], [buy(source="other")])
