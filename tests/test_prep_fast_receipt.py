from unittest import TestCase

from vodpipe.prep_receipt_slots import _samples, gain


class FastReceiptTests(TestCase):
    def test_dense_short_interval_keeps_the_three_distinct_real_frames(self):
        span = 3.707, 3.9, 4.1, 4.26
        samples = _samples(span)
        self.assertEqual(samples, sorted(set(samples)))
        self.assertTrue(all(3707 < t < 3900 or 4100 < t < 4260 for t in samples))
        # The panel already covers the reserve from 3.833 through 4.033.
        times = {round(round(x*30/1000)/30, 3) for x in samples}
        pre = sorted(t for t in times if span[0] <= t < 3.833)
        post = sorted(t for t in times if span[2] < t <= span[3])
        self.assertEqual(pre, [3.733, 3.767, 3.8])
        self.assertGreaterEqual(len(post), 3)
        v = dict(before=dict(times=pre, slots={"h0": 1}),
                 after=dict(times=post, slots={"h0": 1, "h9": 2}))
        self.assertEqual(gain(dict(kind="chess"), v, span), "h9")
        v["before"]["times"] = pre[:2]
        self.assertIsNone(gain(dict(kind="chess"), v, span))

    def test_sparse_side_stays_sparse(self):
        left = _samples((1., 1.5, 2., 2.16))
        both = _samples((1., 1.5, 2., 2.5))
        self.assertEqual([t for t in left if t < 1500], [t for t in both if t < 1500])
        self.assertLess(len(both), len(left))
