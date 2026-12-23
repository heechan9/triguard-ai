"""Counterexamples for the synthetic missing-measurement allocation study."""
import unittest
from unittest.mock import patch

import numpy as np

from scripts import missing_review as mr


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.ids = np.arange(100)
        self.scores = np.linspace(0., 1., 100)
        self.keys = self.scores[::-1]
        self.mask = self.ids < 20

    def test_capacity_and_backfill(self):
        for count, target in ((0, 0), (1, 1), (20, 4), (99, 9), (100, 10)):
            chosen = mr.allocate(self.ids, self.scores, self.ids < count, 4)
            self.assertEqual(len(set(chosen)), 10)
            self.assertEqual((chosen < count).sum(), target)

    def test_adaptive_at_ten_percent_and_random_control(self):
        for count, expected in ((9, 2), (10, 4), (11, 4)):
            orders = mr.choose(self.ids, self.scores, self.ids < count, self.keys)
            self.assertEqual((orders["adaptive"] < count).sum(), expected)
            np.testing.assert_array_equal(orders["reserve"][4:], orders["random_four"][4:])
            np.testing.assert_array_equal(orders["random_four"][:4], [0, 1, 2, 3])
            self.assertTrue(all(len(set(order)) == mr.K for order in orders.values()))

    def test_mask_and_ties_follow_ids(self):
        for ids in (self.ids, self.ids[::-1]):
            pos = mr.allocate(ids, np.full(100, .7), ids < 20, 4)
            self.assertEqual(ids[pos].tolist(), [0, 1, 2, 3, 20, 21, 22, 23, 24, 25])

    def test_reject_malformed_inputs(self):
        for bad in (True, -1, 11, 1.5):
            with self.assertRaises(ValueError):
                mr.allocate(self.ids, self.scores, self.mask, bad)
        for mask in (self.ids, self.mask[1:]):
            with self.assertRaises(ValueError):
                mr.allocate(self.ids, self.scores, mask, 4)
        for pos in (np.arange(-1, 9), np.arange(9), np.zeros(10, int), np.arange(91, 101)):
            with self.assertRaises(ValueError):
                mr.evaluate(self.ids, self.mask, self.mask, {"median":pos})

    def test_hidden_values_are_redacted_before_scoring(self):
        x = np.full((100, 7), 10.)
        x[self.mask, 5] = np.nan
        with patch.object(mr, "score", return_value=(self.scores, None)) as spy:
            mr.visible_scores(None, x, self.mask, 31.)
            scored = spy.call_args.args[1]
            np.testing.assert_array_equal(scored[:, 5], np.where(self.mask, 31., 10.))
            self.assertTrue(np.isnan(x[self.mask, 5]).all())
            x[0, 5] = 99.
            with self.assertRaises(ValueError):
                mr.visible_scores(None, x, self.mask, 31.)
            x[0, 5] = np.nan
            x[-1, 6] = np.inf
            with self.assertRaises(ValueError):
                mr.visible_scores(None, x, self.mask, 31.)
            spy.assert_called_once()

    def test_tradeoffs_and_conditional_random_expectation(self):
        choices = mr.choose(self.ids, self.scores, self.mask, self.keys)
        choices["complete"] = choices["median"]
        truth = np.isin(self.ids, [18, 19, 90, 99])
        w = mr.evaluate(self.ids, self.mask, truth, choices)
        runs = [{"seed":s, "panels":{"case":{"windows":[w]}}} for s in (3, 4)]
        result = mr.summarize(runs, "case")
        self.assertEqual(result["reserve"]["gained"], 4)
        self.assertEqual(result["reserve"]["lost"], 2)
        self.assertAlmostEqual(result["random_expected_tp"], 2.8)
        self.assertFalse(result["reserve"]["vs_median"]["within_two_pp"])
        with self.assertRaises(ValueError):
            mr.summarize([runs[0], runs[0]], "case")

    def test_empty_observed_denominator(self):
        missing = np.ones(100, bool)
        choices = mr.choose(self.ids, self.scores, missing, self.keys)
        choices["complete"] = choices["median"]
        w = mr.evaluate(self.ids, missing, self.mask, choices)
        runs = [{"seed":s, "panels":{"case":{"windows":[w]}}} for s in (3, 4)]
        result = mr.summarize(runs, "case")
        self.assertIsNone(result["reserve"]["vs_median"]["within_two_pp"])

    def test_groups_do_not_overlap_and_budget_is_fixed(self):
        seeds = mr.SEEDS + mr.FRESH + mr.FOLLOWUP
        self.assertEqual(len(set(seeds)), 60)
        run = mr.run_seed(42, stress=True)
        self.assertEqual(len(run["panels"]), 5)
        for panel in run["panels"].values():
            self.assertEqual(len(panel["windows"]), 5)
            for window in panel["windows"]:
                self.assertEqual(set(window["policies"]), set(mr.POLICIES))
                for p in window["policies"].values():
                    self.assertEqual(p["counts"]["flagged"], 10)
                    self.assertEqual(p["counts"]["rows"], 2000)
                    self.assertEqual(set(p["selected"]["hits"]),
                                     set(p["selected"]["ids"]) & set(window["positives"]))


if __name__ == "__main__":
    unittest.main()
