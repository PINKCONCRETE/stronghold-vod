from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from vodpipe import prep_elite as elite, prep_elite_templates as tpl
from vodpipe.desk_review import Batch
from vodpipe.io import field_id
from vodpipe.prep_actions import event
from vodpipe.prep_gym import journal
from vodpipe.prep_ledger import _key, replay
from vodpipe.prep_review import project
from vodpipe.prep_timeline import timeline


def sample(kind):
    a = np.full((6, 60, 44, 3), 40, np.uint8)
    if kind == "promote":
        a[1:3, 10:55, 8:36] = [100, 220, 230]
        a[3:5, 20:50, 5:39] = [200, 215, 40]
    elif kind == "receipt":
        a[:4, 35:55, 8:36] = [150, 50, 50]
    return a


def templates():
    slots = {"5,9": [2], "h2": [2], "4,10": [3], "h3": [4]}
    examples = []
    for target, kind in [("5,9", "promote"), ("h2", "promote"), ("h3", "receipt")]:
        features = tpl.encode(np.stack([sample(kind if s == target else "") for s in slots]))
        examples.append((kind, target, slots, features))
    return tpl.build(examples*2)


class TemplateTests(unittest.TestCase):
    def test_visual_match_uses_pixels_and_competes_across_regions(self):
        bank = templates()
        for s in ("5,9", "h2"):
            slots = {"5,9": [2], "h2": [2], "h1": [2]}
            features = tpl.encode(np.stack([sample("promote" if k == s else "") for k in slots]))
            top = tpl.rank(bank, slots, features)
            self.assertEqual(top[0]["slot"], s)
            self.assertEqual(tpl.decision(top), "match")
            self.assertAlmostEqual(top[0]["score"], 1., places=4)
        both = tpl.encode(np.stack([sample("promote")]*2))
        self.assertEqual(tpl.decision(tpl.rank(bank, {"h2": [2], "h1": [3]}, both)), "close")
        dark = tpl.encode(np.stack([sample("")]*2))
        self.assertEqual(tpl.decision(tpl.rank(bank, {"h2": [2], "h1": [3]}, dark)), "weak")

    def test_ordinary_hand_receipt_is_a_veto_not_a_second_choice(self):
        bank = templates()
        features = tpl.encode(np.stack([sample("promote"), sample("")]))
        features["foot"][0] = tpl.encode(np.stack([sample("receipt")]))["foot"][0]
        top = tpl.rank(bank, {"h0": [2], "5,9": [2]}, features)
        self.assertEqual(tpl.decision(top), "receipt")
        self.assertEqual(tpl.decision(top[:1]), "few_cells")

    def test_flash_on_one_frame_or_static_bright_floor_is_not_a_promotion(self):
        winner = dict(slot="h1", tier=3, score=.95, receipt_delta=.20)
        for band in ([.50, 0., .50], [.97, .93, .02], [.42, .32, .41]):
            top = [dict(winner, band=band), dict(slot="1,9", tier=3, score=.44)]
            self.assertEqual(tpl.decision(top), "receipt")

    def test_bank_is_bounded_and_numeric(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"effects.npz"
            bank = templates()
            restored = tpl.load(tpl.save(bank, path))
            for k in bank:
                np.testing.assert_array_equal(restored[k], bank[k])
            for x in (np.zeros((2, 3), np.float32), np.full((2, 3), np.nan, np.float32), bank["foot"][:1]):
                np.savez(path, schema=1, **dict(bank, foot=x))
                with self.assertRaises(ValueError):
                    tpl.load(path)
            with self.assertRaises(ValueError):
                tpl.build([])

    def test_cut_or_repeated_time_cannot_supply_six_frames(self):
        a = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), np.uint8)
        shots = [(dt, dt/1000, a) for dt in tpl.OFFSETS]
        for issue, frames in (("short", shots[:5]), ("short", [shots[0]]*6),
                              ("cut", [(0, .01, 255-a)]+shots[1:])):
            with patch.object(tpl, "sparse", return_value=frames):
                self.assertEqual(tpl.burst(None, 0, 1, None, False)[0], issue)


class Observations:
    def __init__(self, *, name="A", slot="5,9", rank=2, weak=False):
        self.name, self.slot, self.rank, self.weak = name, slot, rank, weak
        self.calls = []

    def read(self, row, start, end):
        self.calls.append((start, end))
        times = [round(start+v/1000, 4) for v in tpl.OFFSETS if start+v/1000 < end]
        top, votes, issue = [], [], "short"
        if len(times) == 6:
            issue = None
            top = [dict(slot=self.slot, tier=self.rank, score=.2 if self.weak else .78),
                   dict(slot="2,11", tier=2, score=.12)]
            if self.slot.startswith("h"):
                top[0].update(receipt_delta=.38, band=[.65, .5, .35])
            if not self.weak:
                votes = [dict(t=t, top=self.name, passed=bool(self.name), gap=.15, score=.78)
                         for t in times[-3:]]
        return dict(bank="a"*64, start=start, issue=issue, times=times, top=top, votes=votes)


def side(t, names):
    times = [t, round(t+.1, 3)]
    return dict(slots={s: 2 for s in names}, times=times, shelf=None, layout=None,
                names={s: dict(name=n, times=times) for s, n in names.items() if n})


def example(required=2, offer=3.5, incoming="A", *, action=True):
    buy = event("buy", 2.7, 3., 3.4, name=incoming, kind_of_card="chess", slot=2)
    auto = event("promote", 3., 3.5, 4.9, name="A", automatic=True,
                 proof=dict(cause=buy["id"], required=required, source="buy",
                            offer_s=offer, before=dict(t=2.6, slots=["5,9"])))
    base = dict(source="movie", game=1, round=1, t=10.)
    shot = dict(base, key="board", opening_warning=None, cells=[])
    row = dict(base, start=1., board_key="board", actions=[buy], automatic=[auto] if action else [],
               reserve=[], sightings=[dict(name="A", tier=2, slot="5,9", start=4.3, t=4.6)])
    row["key"] = _key(row)
    view = dict(before=side(2.5, {"5,9": "A"}), after=side(3.1, {"5,9": None, "h1": None}))
    return row, shot, {buy["id"]: view}, {}


def scan(data, reader):
    return next(replay([data], {"A": 2, "B": 2}, {}, elite=reader))


def exported(row, ledger):
    ctx = {k: row[k] for k in ("source", "game", "round", "t", "board_key")}
    ctx.update(warning=None, previous=[], buys=[], hints=[], reserve=[], changes=[])
    page = project([row], [dict(ctx, key=field_id(ctx))], list(journal([row])), ledgers=[ledger])
    return list(timeline(page))


class QueueTests(unittest.TestCase):
    def test_existing_elite_and_duplicate_instances_are_not_ingredients(self):
        base = scan(example(), Observations())["steps"][1]
        for issue in ("elite", "duplicate", "same_slot", "survivor", "no_receipt"):
            step = deepcopy(base)
            earlier, gain = step["sources"]
            if issue == "elite":
                step["before"][earlier["slot"]]["elite"] = True
            elif issue == "duplicate":
                gain["ref"] = earlier["ref"]
            elif issue == "same_slot":
                gain["slot"] = earlier["slot"]
            elif issue == "survivor":
                step["ref"] = gain["ref"]
            else:
                del gain["cause"]
            self.assertEqual(elite.check(step, step["elite_visual"]), "copies")
            self.assertFalse(elite.can_place(step, step["elite_visual"]))

    def test_timing_probes_only_corroborate_a_prior_placement(self):
        class Retry:
            def read(self, row, start, end):
                return Observations(weak=start not in (3.3, 3.4)).read(row, start, end)

        data = example()
        ledger = scan(data, Retry())
        self.assertEqual(ledger["landings"], scan(data, None)["landings"])
        shown = exported(data[0], ledger)[1]
        v = shown["track"]["elite_visual"]
        self.assertEqual(v["status"], "confirmed")
        self.assertEqual(v["support"], [3.3, 3.4])
        self.assertIn(["精锐动效 · 6", 4.], shown["evidence"])
        step, landing = ledger["steps"][1], ledger["landings"][0]
        self.assertFalse(elite.support(step, v, None))
        self.assertFalse(elite.support(step, dict(v, offsets=v["offsets"][:1]), landing))
        conflict = Observations(slot="h3").read(data[0], 3.6, 8.)
        self.assertFalse(elite.support(step, dict(v, offsets=v["offsets"]+[conflict]), landing))
        for field in ("bank", "offsets", "support"):
            bad = deepcopy(ledger)
            visual = bad["steps"][1]["elite_visual"]
            if field == "bank":
                visual["offsets"][0]["bank"] = "b"*64
            else:
                visual[field].pop()
            bad["key"] = _key(bad)
            with self.assertRaises(ValueError):
                exported(data[0], bad)

    def test_missing_receipt_or_copy_has_no_probe_and_no_imaginary_promotion(self):
        for data in (example(3), example(incoming="B"), example(action=False)):
            reader = Observations()
            ledger = scan(data, reader)
            self.assertFalse(reader.calls)
            self.assertFalse(ledger["landings"])
            self.assertFalse(any(v.get("elite") for v in ledger["final"].values()))

    def test_same_instance_can_land_early_but_never_during_the_trigger(self):
        data = example(offer=5.5)
        plain = scan(data, None)
        reader = Observations()
        ledger = scan(data, reader)
        self.assertEqual(reader.calls, [(3.5, 10.)])
        self.assertEqual(ledger["final"], plain["final"])
        self.assertEqual(ledger["steps"][1]["after"], plain["steps"][1]["after"])
        self.assertNotIn("5,9", ledger["steps"][1]["after"])
        self.assertEqual(plain["landings"][0]["t"], 4.6)
        self.assertEqual(ledger["landings"][0]["t"], 4.2)
        self.assertEqual(ledger["landings"][0]["basis"], "temporal_pose")
        order, result = exported(data[0], ledger)
        self.assertEqual(result["kind"], "automatic")
        self.assertIsNone(result["proposal"])
        self.assertFalse(result["reviewed"])
        self.assertEqual(result["cause"], order["id"])
        self.assertEqual(result["track"]["elite_visual"]["status"], "confirmed")
        self.assertIn(["精锐动效 · 6", 4.2], result["evidence"])
        self.assertTrue(Batch.evidence(result, result["track"]))

    def test_visual_does_not_replace_conflicting_or_missing_pose(self):
        for reader, reason in [(Observations(name="B"), "identity"), (Observations(rank=3), "tier"),
                               (Observations(slot="3,10"), "occupied"), (Observations(weak=True), "close"),
                               (Observations(name=None, slot="h4"), "conflict"), (Observations(name=None), "confirmed")]:
            data = example()
            ledger = scan(data, reader)
            self.assertEqual(ledger["landings"], scan(data, None)["landings"])
            self.assertEqual(exported(data[0], ledger)[1]["track"]["elite_visual"]["status"], reason)

    def test_anchor_is_bounded_by_previous_click_and_next_drag_or_token(self):
        row = example(offer=3.2)[0]
        events = row["actions"]+row["automatic"]+[dict(t_s=5., proof=dict(drag_start=3.95))]
        self.assertEqual(elite.interval(row, events, 1, []), (3.2, 3.95))
        tokens = [dict(start=3.1, end=3.3), dict(start=3.8, end=4.)]
        self.assertEqual(elite.interval(row, events, 1, tokens), (3.5, 3.8))

    def test_resigned_stale_evidence_fails_review(self):
        data = example()
        original = scan(data, Observations())
        for change in ("times", "votes", "status", "bank", "winner", "missing", "score", "passed", "receipt"):
            forged = deepcopy(original)
            step = forged["steps"][1]
            visual = step["elite_visual"]
            if change == "times":
                visual["times"][2] = visual["times"][1]
            elif change == "votes":
                visual["votes"][1]["t"] = 2.
            elif change == "score":
                visual["votes"][0]["score"] = .35
            elif change == "passed":
                visual["votes"][0]["passed"] = 1
            elif change == "receipt":
                step["sources"][-1]["cause"] = "unrelated"
            elif change == "winner":
                visual["top"][0]["slot"] = "3,10"
            elif change == "missing":
                del step["elite_visual"]
            else:
                visual[change] = "wrong"
            forged["key"] = _key(forged)
            with self.assertRaises(ValueError):
                exported(data[0], forged)
