import unittest
from copy import deepcopy

from vodpipe.prep_actions import event
from vodpipe.prep_roll import analyze, credit_context, resolve
from vodpipe.prep_timeline import proposal


def example(mixed=False, same=False):
    q = dict(id="f", action="refresh", t_s=5.6, before_s=5., after_s=5.6,
             flags=["unknown_payment"], intent="g.refresh", payment="unknown")
    row = dict(shop_key="shop", start=2., t=8., actions=[q], automatic=[])
    frames = []
    for i in range(-8, 16):
        status = "oooo"
        amount = 6
        if mixed:
            if i in (2, 3, 4):
                status = "ooco"
            if 5 <= i <= 7 or same and i > 7:
                status = "ooso"
            if i > 4:
                amount = 3
        if i >= 8 and not same:
            amount -= 1
        frames.append(dict(t=round(5+i*.05, 3), cards=status, gold=amount, free=0,
                           frozen=False, layout="standard"))
    scores = []
    for i in range(4):
        v = .93 if same else .13
        scores.append(dict(slot=i, art=v, detail=v, title=v, symbol=v, matches=2))
    data = dict(id="f", shop_key="shop", frames=frames, count=4,
                before=[4.9, 4.95, 5.], after=[5.6, 5.65, 5.7], comparisons=scores)
    if mixed:
        labels = [dict(t=t, name="X", kind="chess", price=3) for t in (4.75, 4.8, 4.9)]
        data["purchase"] = dict(labels=labels, slot=2, view={"evidence": True})
    return row, q, data


class ShopChanges(unittest.TestCase):
    def test_purchase_then_refresh_needs_two_payments(self):
        row, q, data = example(mixed=True)
        raw = deepcopy(q)
        result, extra = resolve(row, {"f": data})
        roll = result["f"]
        (buy, view), = extra
        self.assertEqual(view, data["purchase"]["view"])
        self.assertEqual(roll["buy"], buy["id"])
        self.assertEqual(buy["proof"]["debit"]["paid"], 3)
        self.assertEqual((roll["debit"]["before"], roll["debit"]["after"]), (3, 2))
        self.assertEqual(proposal(dict(q, roll=roll), None)["observed"]["payment"], "paid")
        self.assertEqual(proposal(dict(buy, additional="before_roll"), None)["intent"], {"t": "g.buy", "slot": 2})
        self.assertEqual(q, raw)
        data["purchase"]["labels"][0]["price"] = 4
        state, added = analyze(row, q, data)
        self.assertIsNone(added)
        self.assertEqual(state["status"], "uncertain")

    def test_sold_only_is_not_a_reroll(self):
        row, q, data = example(mixed=True, same=True)
        state, buy = analyze(row, q, data)
        self.assertEqual(state["status"], "purchase_only")
        self.assertEqual(buy["name"], "X")
        self.assertIsNone(proposal(dict(q, roll=state), None))
        row["actions"].append(event("buy", 5.1, 5.2, 5.25, name="X", slot=2, proof={}))
        self.assertIsNone(analyze(row, q, data)[1])

    def test_unchanged_art_and_direct_toggle(self):
        row, q, data = example(same=True)
        self.assertEqual(analyze(row, q, data)[0]["status"], "same")
        for f in data["frames"]:
            f["frozen"] = f["t"] >= 5.2
        state = analyze(row, q, data)[0]
        self.assertEqual(state["status"], "freeze")
        guess = proposal(dict(q, roll=state), None)
        self.assertEqual(guess["intent"]["t"], "g.freeze")
        self.assertEqual(guess["observed"]["action"], "freeze")
        self.assertNotIn("payment", guess["observed"])
        row["actions"].append(event("freeze", 5., 5.3, 5.4, proof={}))
        self.assertEqual(analyze(row, q, data)[0]["status"], "same")

    def test_free_credit_is_not_always_decremented(self):
        row, q, data = example()
        for f in data["frames"]:
            f.update(free=1, gold=3)
        state = analyze(row, q, data)[0]
        self.assertEqual(state["status"], "credit_visible")
        self.assertEqual(proposal(dict(q, roll=state), None)["observed"]["payment"], "unknown")
        for f in data["frames"]:
            if f["t"] >= 5.3:
                f["free"] = 0
        self.assertEqual(analyze(row, q, data)[0]["payment"], "free")
        for f in data["frames"]:
            if f["t"] >= 5.3:
                f["gold"] = 2
        self.assertEqual(analyze(row, q, data)[0]["status"], "uncertain")

    def test_credit_explanation_uses_only_distinct_prior_members_and_preserves_unknown_payment(self):
        row, q, data = example()
        for f in data["frames"]:
            f.update(free=1, gold=3)
        state = analyze(row, q, data)[0]
        slots = {"h1": dict(name="A", ref="1"), "0,9": dict(name="B", ref="2")}
        ledger = dict(initial={}, steps=[dict(t_s=4.5, after=slots)], miracle_names=["A", "B"])
        enriched = credit_context(state, ledger)
        self.assertEqual(len(enriched["possible_grant"]["members"]), 2)
        self.assertEqual(proposal(dict(q, roll=enriched), None)["observed"]["payment"], "unknown")
        self.assertNotIn("possible_grant", state)
        ledger["steps"][0]["effective_s"] = 5.2
        self.assertEqual(credit_context(state, ledger), state)
        ledger["steps"] = []
        self.assertEqual(credit_context(state, ledger), state)
        ledger["initial"] = slots
        slots["0,9"]["name"] = "A"
        self.assertEqual(credit_context(state, ledger), state)

    def test_item_effect_and_invalid_joins(self):
        row, q, data = example()
        row["actions"].append(event("item_drag", 5., 5.3, 5.4, name="人事部记录", proof=dict(name_frames=5)))
        state = analyze(row, q, data)[0]
        self.assertEqual(state["status"], "item")
        self.assertIsNone(proposal(dict(q, roll=state), None))
        with self.assertRaises(ValueError):
            resolve(row, {"other": data})
        with self.assertRaises(ValueError):
            analyze(row, q, dict(data, shop_key="stale"))
        with self.assertRaises(ValueError):
            analyze(row, q, dict(data, before=[5.6]))
        with self.assertRaises(ValueError):
            analyze(row, q, dict(data, frames=data["frames"]*2))
