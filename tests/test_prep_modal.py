import unittest
from copy import deepcopy
from unittest.mock import patch

import numpy as np

from vodpipe import prep_bonus, prep_modal
from vodpipe.prep_actions import event


def scene():
    left = event("reward_window", 1., 2., 2., flags=["selection_unseen", "offer_not_cleared"],
                 name=None, slot=None, options=list("ABC"), kind_of_card="chess",
                 reason="reprise_extra", parent="p", proof=dict(frames=4, covers=[], cleared=None))
    right = event("reward", 5., 5.5, 5.65, name="B", slot=1, options=list("ABC"), kind_of_card="chess",
                  reason="unbound_chess_offer", proof=dict(frames=4, covers=[5.5], cleared=5.65))
    row = dict(actions=[left, right], automatic=[])
    samples = [dict(mode="open", t=t, reward=list("ABC")) for t in (1.8, 1.9, 2., 5., 5.1, 5.2)]
    samples[3:3] = [dict(mode="other", t=i/10) for i in range(21, 50)]
    return row, samples


def frames(cap, a, offsets, lower, upper):
    empty = np.zeros((720, 1280, 3), np.uint8)
    active = empty.copy()
    active[19:53, 1137:1171] = prep_modal._cross()[:, :, None]
    for dt in offsets:
        yield dt, a+dt/1000, active if 0 < dt < 3000 else empty


class MapReturnTests(unittest.TestCase):
    @patch("vodpipe.prep_modal.sparse", frames)
    def test_single_selection_after_return_requires_a_verified_close_button(self):
        row, samples = scene()
        a, b = row["actions"]
        self.assertNotIn(b["id"], prep_bonus.links(row))
        evidence = prep_modal.collect(row, samples, lambda: None)
        association = prep_bonus.links(row, evidence)
        self.assertEqual(association[a["id"]], association[b["id"]])
        self.assertEqual(association[b["id"]]["pick"], b["id"])
        self.assertEqual(association[b["id"]]["parent"], "p")
        self.assertNotIn("parent", b)
        for key, idx in (("controls", 4), ("hidden", 10)):
            other = deepcopy(evidence)
            other[b["id"]][key].pop(idx)
            with self.assertRaises(ValueError):
                prep_bonus.links(row, other)
        for i, score in ((0, .85), (3, .42), (-1, .81)):
            other = deepcopy(evidence)
            other[b["id"]]["controls"][i]["score"] = score
            with self.assertRaises(ValueError):
                prep_bonus.links(row, other)
        row["actions"].append(event("sell", 3., 3., 3.2))
        with self.assertRaises(ValueError):
            prep_bonus.links(row, evidence)

    def test_click_conflict_reordered_cards_and_mixed_gaps_stop_before_video(self):
        for which in ("action", "other", "order", "click", "missing", "name"):
            row, samples = scene()
            a, b = row["actions"]
            if which == "action":
                row["actions"].append(event("ready", 2.1, 2.2, 2.3))
            if which == "other":
                samples[10]["mode"] = "open"
            if which == "order":
                b["options"] = list("CBA")
            if which == "click":
                a["proof"]["covers"] = [1.9]
            if which == "missing":
                samples[-2]["reward"] = ["A", None, "C"]
            if which == "name":
                b["name"] = "A"
            self.assertFalse(prep_modal.collect(row, samples, lambda: self.fail(which)))
