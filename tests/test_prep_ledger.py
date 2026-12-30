from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from vodpipe.io import field_id, jsonl, records
from vodpipe.prep_actions import event
from vodpipe.prep_gym import journal
from vodpipe.prep_inventory import Inventory
from vodpipe.prep_ledger import _delayed, _key, promote, register, replay, stats
from vodpipe.prep_review import build, project, render
from vodpipe.prep_timeline import proposal, timeline


def side(t, slots, names=None):
    times = [t, t+.1]
    return dict(slots=slots, names={s: dict(name=n, times=times) for s, n in (names or {}).items()},
                times=times, shelf=None, layout=None)


def shift():
    q = event("drag", 2., 3., 3.5, name=None, origin=None, dest="5,9",
              proof=dict(name_frames=0, left=[], right=["5,9"], drag_start=2.))
    view = dict(before=side(1.55, {"h1": 2}, {"h1": "A"}), after=side(3.1, {"5,9": 2}),
                compass=dict(selected="右", facing="右", previous=None, landed=None,
                             dest="5,9", conflict=False, agreed=False, arrows=[], prompts=[]), changes={})
    return q, view


def sample(n=1, observed="A", warning=None, move=False):
    q, view = shift()
    base = dict(source="film", game=1, round=n, t=n*10.)
    shot = dict(base, key="board"+str(n), opening_warning=warning,
                cells=[dict(cell="5,9", kind="operator", name=observed, review=False, facing="右")]
                if observed else [])
    row = dict(base, board_key=shot["key"], actions=[q] if move else [], automatic=[],
               sightings=[], start=(n-1)*10.+1., reserve=[])
    row["key"] = _key(row)
    return row, shot, {q["id"]: view} if move else {}, {}


def run(*inputs, bridges=None):
    return list(replay(inputs, {"A": 2, "B": 2}, {}, bridges=bridges))


class LedgerTests(unittest.TestCase):
    def test_held_out_opening_never_changes_the_current_step(self):
        source = sample(move=True)
        before = deepcopy(source)
        good, = run(source)
        self.assertEqual(source, before)
        wrong, = run(sample(move=True, observed="B"))
        missing, = run(sample(move=True, observed=None))
        self.assertEqual(good["steps"], wrong["steps"])
        self.assertEqual(good["final"], missing["final"])
        self.assertEqual([r["opening"][0]["status"] for r in (good, wrong, missing)],
                         ["match", "conflict", "unverified"])
        step, = good["steps"]
        self.assertTrue(step["applied"])
        self.assertEqual(step["before"]["h1"]["ref"], step["after"]["5,9"]["ref"])
        self.assertNotIn("h1", step["after"])
        self.assertEqual(stats([good])["recovered"], 1)
        self.assertEqual(step["facing"], "右")

    def test_consecutive_verified_opening_seeds_only_the_next_round(self):
        a, b = run(sample(move=True), sample(2))
        self.assertEqual(a["key"], b["previous_key"])
        self.assertEqual(a["final"]["5,9"]["ref"], b["initial"]["5,9"]["ref"])
        a, b = run(sample(move=True, observed="B"), sample(2))
        self.assertEqual(b["initial"]["5,9"]["name"], "B")
        self.assertNotEqual(a["final"]["5,9"]["ref"], b["initial"]["5,9"]["ref"])

    def test_warning_missing_round_and_unverified_prediction_break_custody(self):
        for first, following in ((sample(warning="ambiguous", move=True), sample(2)),
                                 (sample(move=True), sample(3))):
            a, b = run(first, following)
            self.assertIsNone(b["previous_key"])
            self.assertEqual(b["initial"], {})
            if first[1]["opening_warning"]:
                self.assertIsNone(a["opening"])
        a, b = run(sample(observed=None, move=True), sample(2))
        self.assertEqual(b["initial"], {})
        self.assertEqual(b["opening"][0]["status"], "absent")

    def test_no_fallback_to_unconfirmed_cell_or_combat_only_pose(self):
        for patch in (dict(review=True), dict(flags=["soft"]), dict(combat_only=True)):
            first = sample(move=True)
            first[1]["cells"][0].update(patch)
            a, b = run(first, sample(2), bridges=lambda _: self.fail("ineligible bridge"))
            self.assertEqual(a["opening"][0]["status"], "unverified")
            self.assertFalse(b["initial"])

    def test_continuity_must_be_independent_and_precede_the_first_input(self):
        first, second = sample(observed=None, move=True), sample(2)
        q = event("buy", 13.7, 14., 14.4, name="B", kind_of_card="chess", slot=2)
        second[0]["actions"].append(q)
        second[0]["key"] = _key(second[0])
        second[2][q["id"]] = dict(before=side(13.6, {}), after=side(14.2, {"h2": 2}))

        def bridge(candidates):
            card = candidates["5,9"]
            return [dict(slot="5,9", name="A", tier=2, ref=card["ref"], correlation=.94, difference=8,
                         weakest=.87, alternative=.7, before=[8., 8.1], after=[13., 13.1], passed=True)]
        a, b, c = run(first, second, sample(3), bridges=bridge)
        self.assertNotIn("5,9", b["initial"])
        self.assertTrue(b["final"]["5,9"]["continuity"])
        self.assertNotIn("facing", b["final"]["5,9"])
        self.assertNotIn("continuity", c["initial"]["5,9"])
        self.assertEqual(a["final"]["5,9"]["ref"], c["initial"]["5,9"]["ref"])
        for patch in (dict(after=[14., 14.1]), dict(weakest=.1), dict(ref="other")):
            with self.assertRaises(ValueError):
                run(first, second, bridges=lambda v: [dict(bridge(v)[0], **patch)])

    def test_unregistered_boss_camera_keeps_only_hand(self):
        for flipped, mode in ((True, "mirror"), (False, "same"), (None, "unregistered")):
            book = Inventory(1, {}, {})
            book.locate("h1", "B", 1, 1.)
            view = {}
            for i in range(4):
                card = book.locate(f"{i},9", str(i), i+1, 1.)
                card.update(facing="右", facing_basis="release")
                if flipped is not None or i < 3:
                    view[f"{9-i if flipped else i},9"] = i+1
            row = dict(round=14, actions=[dict(id="x", action="buy", t_s=3.)], automatic=[])
            result = register(book, row, {"x": dict(before=side(2., view))})
            self.assertEqual(result["mode"], mode)
            self.assertEqual(set(book.slots), ({"h1"} | set(view) if flipped is not None else {"h1"}))
            if flipped:
                self.assertNotIn("facing", book.slots["9,9"])
                self.assertEqual(book.slots["9,9"]["name"], "0")

    def test_reject_replaced_inputs_and_invalid_cross_round_times(self):
        for update in (dict(key="old"), dict(t=0.), dict(source="other"), dict(round=7)):
            r, s, v, e = sample()
            with self.assertRaises(ValueError):
                run((r, dict(s, **update), v, e))
        row, shot, views, gear = sample(move=True)
        with self.assertRaises(ValueError):
            run((row, shot, {}, gear))
        with self.assertRaises(ValueError):
            run((dict(row, key="changed"), shot, views, gear))
        row["actions"].append(row["actions"][0])
        row["key"] = _key(row)
        with self.assertRaises(ValueError):
            run((row, shot, views, gear))
        two = sample(2)
        two[0]["start"] = 9.
        two[0]["key"] = _key(two[0])
        with self.assertRaises(ValueError):
            run(sample(), two)

    def test_unrelated_equipment_cannot_change_an_operator(self):
        row, shot, views, _ = sample(move=True)
        gear = dict(trace_key=row["key"], source="film", game=1, round=1, items=[])
        for update in (dict(trace_key="old"), dict(items=[dict(id=row["actions"][0]["id"], name="X")])):
            with self.assertRaises(ValueError):
                run((row, shot, views, dict(gear, **update)))

    def test_evidence_cannot_cross_an_automatic_offer(self):
        row, shot, views, gear = sample(move=True)
        row["automatic"] = [event("promote", 3., 3.15, 3.35, automatic=True, name="B",
                                  proof=dict(required=2, source="buy", cause="missing"))]
        row["key"] = _key(row)
        result, = run((row, shot, views, gear))
        move, promotion = result["steps"]
        self.assertFalse(move["evidence"]["after"]["times"])
        self.assertFalse(move["applied"])
        self.assertFalse(promotion["applied"])

    def test_delayed_receipt_must_span_a_unique_collectible_and_no_conflicting_actions(self):
        def attempt(intervening):
            inv = Inventory(1, {"A": 2}, {})
            inv.locate("5,9", "A", 2, 1.)
            inv.locate("h1", "A", 2, 1.)
            q = event("buy", 1.5, 6., 6.3, name="A", flags=["interrupted_view"])
            auto = event("promote", 1.9, 2., 2.5, automatic=True, name="A",
                         proof=dict(required=3, source="buy", cause=q["id"],
                                    before=dict(t=1.85, slots=["5,9", "h1"]),
                                    after=dict(t=2.45, slots=["5,9"])))
            self.assertFalse(promote(inv, auto, {})["applied"])
            res = _delayed(inv, q, {q["id"]: q}, (auto, intervening))
            return inv, res
        for x in (dict(action="sell"), dict(action="reward", name=None), dict(action="reward", name="A")):
            inv, data = attempt([x])
            self.assertIsNone(data)
            self.assertFalse(inv.landings)
        inv, data = attempt([dict(action="reward", name="B")])
        self.assertEqual(data["basis"], "delayed_merge")
        self.assertTrue(inv.slots["5,9"]["elite"])
        self.assertEqual(inv.landings[0]["t"], 6.)
        self.assertNotIn("h1", inv.slots)

    def test_mimic_target_and_receipt_identity_are_checked_exactly_once(self):
        inv = Inventory(1, {"A": 2}, {})
        inv.locate("h1", "A", 2, 1.)
        q = event("equip", 1.5, 2., 2.3, name="拟态物质", target_name="B")
        auto = event("promote", 2.2, 2.5, 2.6, name="A", automatic=True,
                     proof=dict(required=2, cause=q["id"], source="item_drag", before=dict(t=1.7, slots=["h1"])))
        seen = {q["id"]: q}
        self.assertEqual(promote(inv, auto, seen)["basis"], "cause_conflict")
        q["target_name"] = "A"
        self.assertTrue(promote(inv, auto, seen)["applied"])
        inv.observe("h2", "A", 2, 3., 2.8)
        inv.locate("h1", "A", 2, 4.)
        self.assertEqual(promote(inv, dict(auto, id="other"), seen)["basis"], "cause_conflict")
        self.assertEqual(set(inv.slots), {"h1", "h2"})


def context(r, warning=None):
    body = {k: r[k] for k in ("source", "game", "round", "t", "board_key")}
    body.update(warning=warning, previous=[], buys=[], hints=[], reserve=[], changes=[])
    return dict(body, key=field_id(body))


class TimelineTests(unittest.TestCase):
    def setUp(self):
        data = sample(move=True)
        self.row = data[0]
        self.rows = [self.row]
        self.context = [context(self.row)]
        self.ledger = run(data)
        self.raw = list(journal(self.rows))

    def project(self, records):
        return project(self.rows, self.context, self.raw, ledgers=records)

    def test_missing_server_values_and_local_evidence_stay_separate(self):
        raw = deepcopy(self.rows)
        self.assertFalse(self.raw)
        result = self.project(self.ledger)
        row, = timeline(result)
        self.assertEqual(self.rows, raw)
        self.assertFalse(row["reviewed"])
        self.assertIsNone(row["original_intent"])
        self.assertEqual(row["action"], "drag")
        self.assertEqual(row["kind"], "player_candidate")
        self.assertEqual(row["proposal"]["intent"], dict(t="g.move"))
        self.assertEqual(row["proposal"]["missing"], ["uid", "to", "dir"])
        self.assertEqual(row["proposal"]["observed"]["screen_facing"], "右")
        self.assertIn("ref", row["track"])
        self.assertNotIn("ref", row["proposal"]["observed"])
        self.assertIn(["本轮开战", self.row["t"]], row["evidence"])
        self.assertNotIn("/*LEDGER*/", render(result))
        self.assertNotIn("/*LEDGER*/", render(self.project([])))

    def test_unapplied_motion_and_unordered_pair_cannot_become_player_input(self):
        q = event("move", 1., 2., 3., dest="h0", origin="h1")
        q["projection"] = next(journal([dict(self.row, actions=[q])]))
        self.assertIsNone(proposal(q, dict(action="move", applied=False, basis="unchanged")))
        self.assertIsNone(proposal(q, dict(action="drag", applied=True, verb="pair")))

    def test_automatic_result_has_no_gym_input_and_links_to_source_and_landing(self):
        row, shot, views, gear = sample()
        buy = event("buy", 2.7, 3., 3.6, name="A", kind_of_card="chess", slot=2)
        auto = event("promote", 3., 3.5, 4.2, name="A", automatic=True,
                     proof=dict(cause=buy["id"], required=2, source="buy", before=dict(t=2.6, slots=["5,9"])))
        row.update(actions=[buy], automatic=[auto], sightings=[dict(name="A", tier=2, slot="5,9", start=4., t=4.5)])
        row["key"] = _key(row)
        views[buy["id"]] = dict(before=side(2.5, {"5,9": 2}, {"5,9": "A"}),
                                after=side(3.1, {"5,9": 2, "h1": 2}))
        ledger = run((row, shot, views, gear))
        data = project([row], [context(row)], list(journal([row])), ledgers=ledger)
        order, result = timeline(data)
        self.assertEqual(order["proposal"]["intent"], {"t": "g.buy", "slot": 2})
        self.assertEqual(result["kind"], "automatic")
        self.assertIsNone(result["proposal"])
        self.assertEqual(result["cause"], order["id"])
        self.assertEqual(result["track"]["landing"]["t"], 4.5)
        self.assertIn(["精锐落点", 4.5], result["evidence"])

    def test_equipment_row_and_consumption_are_distinct_even_for_same_raw_action(self):
        q = event("item_drag", 2.7, 3., 3.6, name="X")
        step = dict(action="item_drag", applied=True, basis="shelf_swap", origin="t1", dest="t2", name="X")
        reorder = proposal(q, step)
        self.assertEqual(reorder["intent"], dict(t="g.move", to=dict(area="temp", idx=2)))
        self.assertEqual(reorder["missing"], ["uid"])
        use = proposal(q, dict(step, basis="consumed", target="A"))
        self.assertEqual(use["intent"], dict(t="g.equip"))
        self.assertEqual(use["missing"], ["itemUid", "targetUid"])
        self.assertEqual(use["observed"]["target_name"], "A")
        self.assertEqual(q["action"], "item_drag")

    def test_resigned_malformed_views_and_instance_collisions_fail_closed(self):
        for mode in ("time", "pointer", "count", "instance", "gear", "prior", "landing"):
            with self.subTest(mode=mode):
                ledger = deepcopy(self.ledger[0])
                step = ledger["steps"][0]
                if mode == "time":
                    step["evidence"]["before"]["times"] = [3.1, 3.2]
                elif mode == "pointer":
                    step["evidence"]["press"] = dict(times=[1.8, 1.9], hits=[dict(t=1.8)])
                elif mode == "count":
                    ledger["steps"].clear()
                elif mode == "instance":
                    step["before"]["h4"] = dict(step["before"]["h1"])
                elif mode == "gear":
                    ledger["items_key"] = "orphan"
                elif mode == "prior":
                    ledger["previous_key"] = "missing"
                else:
                    ledger["landings"] = [dict(promotion=step["id"], name="A")]
                ledger["key"] = _key(ledger)
                with self.assertRaises(ValueError):
                    self.project([ledger])

    def test_hash_ancestry_and_warning_reset(self):
        for warning in (None, "occluded"):
            first, last = sample(move=True, warning=warning), sample(2)
            rows = [first[0], last[0]]
            contexts = [context(rows[0], warning), context(rows[1])]
            ledgers = run(first, last)
            args = rows, contexts, list(journal(rows))
            self.assertEqual(len(project(*args, ledgers=ledgers)["rounds"]), 2)
            with self.assertRaises(ValueError):
                project(*args, ledgers=ledgers[:1])
            ledgers[-1]["previous_key"] = ledgers[0]["key"] if warning else None
            ledgers[-1]["key"] = _key(ledgers[-1])
            with self.assertRaises(ValueError):
                project(*args, ledgers=ledgers)

    def test_per_game_and_batch_exports_cannot_replace_the_original_journal_or_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for batch in (False, True):
                dest = root if batch else root/"prep"/"game-1"
                suffix = "-1" if batch else ""
                jsonl(dest/"prep_trace.jsonl", self.rows)
                jsonl(dest/"prep_intents.jsonl", self.raw)
                jsonl(dest/"board_context.jsonl", self.context)
                jsonl(dest/f"prep_ledger{suffix}.jsonl", self.ledger)
                raw = build(root, 1, batch=batch)
                baseline = raw.read_bytes()
                with self.assertRaises(ValueError):
                    build(root, 1, batch=batch, timeline=True)
                new = build(root, 1, batch=batch, ledger=True, timeline=True)
                self.assertEqual(new.name, "ledger-game-1.html" if batch else "ledger.html")
                self.assertEqual(raw.read_bytes(), baseline)
                output = dest/f"prep_timeline{suffix}.jsonl"
                self.assertNotIn(str(root), output.read_text(encoding="utf8"))
                self.assertEqual(records(output), list(timeline(self.project(self.ledger))))
                self.assertEqual(records(dest/"prep_intents.jsonl"), self.raw)
