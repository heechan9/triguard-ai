"""Synthetic checks for the eight offline diagnostics."""
import copy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from scripts import quality_lab as lab
from scripts.quality_metrics import (burden, change, combined, feedback_summary, gage_rr,
                                     paired_interval, rank_with_minimum, read_study, selection)


class Ranking(unittest.TestCase):
    def test_minimum_respects_scores_for_reserved_and_remaining_places(self):
        ids = np.arange(1, 7)
        scores = np.array([.31, .32, .35, .92, .65, .87])
        # The two highest masked scores belong to IDs 3 and 2, regardless of row order.
        for rows in (np.arange(6), np.array([5, 2, 0, 1, 4, 3])):
            for minimum, expected in ((0, [4, 6, 5, 3]), (2, [4, 6, 3, 2])):
                pos = rank_with_minimum(ids[rows], scores[rows], ids[rows] <= 3, 4, minimum)
                self.assertEqual(ids[rows][pos].tolist(), expected)

    def test_minimum_is_not_a_cap_or_extra_budget(self):
        ids = np.array([6, 2, 5, 1, 3, 4])
        for masked, expected in (([], [1, 2, 3, 4]), ([6], [1, 2, 3, 6]),
                                 ([5, 6], [1, 2, 5, 6]), ([1, 2, 3], [1, 2, 3, 4]),
                                 (ids, [1, 2, 3, 4])):
            for arr in (ids, ids[::-1]):
                pos = rank_with_minimum(arr, np.full(6, .7), np.isin(arr, masked), 4, 2)
                self.assertEqual(arr[pos].tolist(), expected)
        for k, minimum in ((0, 0), (True, 0), (7, 0), (4, 5), (4, -1), (4, False)):
            with self.assertRaises(ValueError):
                rank_with_minimum(ids, np.zeros(6), ids > 2, k, minimum)
        for bad in ([True], [0] * 6):
            with self.assertRaises(ValueError):
                rank_with_minimum(ids, np.zeros(6), bad, 4, 2)

    def test_boundary_tie_and_permutation(self):
        for i in ([0, 1, 2], [2, 0, 1]):
            s = selection(np.array([1, 2, 3])[i], np.array([.91, .8, .8])[i],
                          np.array([True, False, True])[i], 2)
            self.assertEqual(s, dict(ids=[1, 2], hits=[1], tied=True, low=1, high=2))

    def test_complete_tie_is_not_evidence(self):
        ids = np.arange(1, 2001)
        for order in (ids, ids[::-1]):
            result = selection(order, np.full(2000, .2), order > 1990, 10)
            self.assertEqual(result["ids"], list(range(1, 11)))
            self.assertEqual((result["low"], result["high"], result["hits"]), (0, 10, []))
            # Moving the positives to the first ten IDs is a different cohort.
            other = selection(order, np.full(2000, .2), order <= 10, 10)
            self.assertEqual(other["hits"], list(range(1, 11)))

    def test_invalid_budget_scores_and_ids(self):
        for k in (0, 4, True, 1.5):
            with self.assertRaises(ValueError):
                selection([1, 2], [0, 1], [True, False], k)
        for score in (np.nan, np.inf, -1., 1.1):
            with self.assertRaises(ValueError):
                selection([1, 2], [0, score], [True, False], 1)
        with self.assertRaises(ValueError):
            selection([1, 1], [0, 1], [True, False], 1)

    def test_same_total_different_cases(self):
        left = dict(ids=[1, 3], hits=[1])
        right = dict(ids=[2, 3], hits=[2])
        self.assertEqual(change(left, right), dict(retained=1, gained=[2], lost=[1]))
        with self.assertRaises(ValueError):
            change(left, dict(ids=[1, 2], hits=[]))

    def test_base_rates_and_missing_denominators(self):
        a = burden([False, False], [False, False])
        self.assertIsNone(combined([a])["recall"])
        self.assertIsNone(combined([a])["precision"])
        b = burden([True, True, False], [True, False, True])
        self.assertEqual(combined([a, b])["false_per_1000"], 200)
        self.assertEqual(combined([b])["missed"], 1)

    def test_pair_by_seed(self):
        a, b = {1: 9, 2: 18}, {2: 21, 1: 12}
        s = paired_interval(a, b)
        self.assertEqual((s["mean"], s["low"], s["high"]), (3, 3, 3))
        with self.assertRaises(ValueError):
            paired_interval(a, {1: 9, 3: 18})


class Replay(unittest.TestCase):
    def test_feedback_never_fits_hidden_pending_or_unchecked_values(self):
        # Day 0 + 4 is not ready on day 4. Each day starts with one masked measurement.
        days = np.repeat(lab.DAYS, 12)
        x = np.zeros((len(days), 7))
        mask = np.arange(len(days)) % 12 == 0
        x[mask, 5] = 999
        y = np.zeros(len(days), int)
        y[10:] = 2
        initial = (np.full((2, 7), 3.), np.array([1, 2]))
        expected = np.zeros((12, 7))
        expected[0, 5] = 3.

        def score_visible(model, features):
            # Check the actual predict input, independently of the stored input digest.
            np.testing.assert_array_equal(features, expected)
            return features[:, 5] / 3., None

        with patch.object(lab, "score", side_effect=score_visible) as predict, \
                patch.object(lab, "fit") as fit, patch.object(lab, "model_hash", return_value="model"):
            path = lab.checked_path(42, initial, object(), x, y, days, 4, mask=mask)
            self.assertEqual(fit.call_count, 3)
            self.assertEqual([r["pending"] for r in path], [0, 10, 10, 10, 10])
            self.assertEqual(path[2]["training_ids"], list(range(10)))
            train, target, _ = fit.call_args_list[0].args
            self.assertEqual(target.tolist(), [1, 2] + [0] * 10)
            self.assertEqual(train[2, 5], 3.)
            self.assertTrue((x[mask, 5] == 999).all())
            # Change hidden measurements, all unreviewed outcomes and the final two
            # cohorts (including pending outcomes). They cannot influence any fit.
            x[mask, 5] = -55
            y[(np.arange(len(days)) % 12 >= 10) | (days >= 12)] = 1
            other = lab.checked_path(42, initial, object(), x, y, days, 4, mask=mask)
            self.assertEqual(predict.call_count, 2 * len(lab.DAYS))
            for before, after in zip(path, other):
                for key in ("train", "inputs", "output", "training_ids"):
                    self.assertEqual(before[key], after[key])
                self.assertEqual(before["selected"]["ids"], after["selected"]["ids"])

    def test_feedback_summary_uses_paired_ids_and_observed_support(self):
        mask = [1, 2, 3, 4]
        outcomes = [1, 2, 5]

        def record(ids):
            return dict(selected=dict(ids=ids, hits=sorted(set(ids) & set(outcomes))),
                        masked_selected=sorted(set(ids) & set(mask)),
                        counts=burden(np.isin(range(10), ids), np.isin(range(10), outcomes)))

        old, new = record([5, 6]), record([1, 2])
        # The all-label path shares ID 2 with the checked path. The median shares none.
        w = dict(masked_positives=[1, 2], delay_7=record([2, 6]),
                 checked=dict(median=old, minimum_two=new, delay_7=new))
        runs = [dict(seed=s, windows=[w]) for s in (1, 2)]
        summary = feedback_summary(runs)
        lag = summary["delay_7"]
        self.assertEqual((lag["retained"], lag["gained"], lag["lost"]), (2, 2, 0))
        totals = summary["minimum_two"]
        self.assertEqual((totals["gained"], totals["lost"], totals["retained"]), (4, 2, 0))
        self.assertEqual(totals["vs_median"]["observed_loss_pp"], 100.)
        self.assertFalse(totals["vs_median"]["within_two_pp"])
        mask.append(5)
        w.update(masked_positives=outcomes, checked=dict(median=record([5, 6]), minimum_two=new))
        pair = feedback_summary(runs)["minimum_two"]["vs_median"]
        self.assertIsNone(pair["within_two_pp"])
        self.assertIsNone(pair["observed_loss_pp"])
        with self.assertRaisesRegex(ValueError, "disjoint"):
            lab.study(seeds=(42, 43), fresh=(43, 44))

    def test_time_edges(self):
        self.assertFalse(lab.admitted([0], 2, 2)[0])
        self.assertTrue(lab.admitted([0], 3, 2)[0])
        self.assertEqual(lab.admitted(lab.DAYS, 16, 14).tolist(), [True] + [False] * 4)
        self.assertFalse(lab.admitted(lab.DAYS, 0, 0).any())
        with self.assertRaises(ValueError):
            lab.admitted([1], 2, -1)

    def test_digest_content_order_and_model(self):
        x, y = lab._simulation(300, 42)
        self.assertNotEqual(lab.digest(x, y), lab.digest(x[::-1], y[::-1]))
        model = lab.fit(x, y, 42)
        with self.assertRaises(ValueError):
            lab.score(model, x)
        old = lab.model_hash(model)
        model.steps[1][1].estimators_[0].tree_.threshold[0] += 1
        self.assertNotEqual(old, lab.model_hash(model))
        old = lab.model_hash(model)
        model.steps[0][1].min_[0] += 1
        self.assertNotEqual(old, lab.model_hash(model))

    def test_lock_rejects_omission_or_tampering(self):
        source = {"runs": [{"model":"a", "output":"b"}], "scope":"synthetic_only"}
        lab.check_lock(source, copy.deepcopy(source))
        for item in (dict(source, runs=[]), dict(source, scope="other"), {}):
            with self.assertRaises(ValueError):
                lab.check_lock(source, item)

    def test_window_protocol(self):
        run = lab.one_seed(42)
        self.assertEqual(run["candidate"]["positives"], 7)
        for i, row in enumerate(run["windows"]):
            self.assertEqual(row["argmax"]["flagged"], row["matched"]["counts"]["flagged"])
            self.assertEqual(len(row["argmax_ids"]), row["argmax"]["flagged"])
            self.assertEqual(set(row["checked"]), {"delay_2", "delay_7", "delay_14", "median", "minimum_two"})
            for name, record in row["checked"].items():
                lag = int(name[6:]) if name.startswith("delay_") else 7
                expected = sorted(k for w in run["windows"] if w["day"] + lag < row["day"]
                                  for k in w["checked"][name]["selected"]["ids"])
                self.assertEqual(record["training_ids"], expected)
                self.assertEqual(record["pending"], 10*i - len(expected))
                picked = set(record["selected"]["ids"])
                self.assertEqual(len(picked), 10)
                self.assertTrue(all(i*2000 <= k < (i+1)*2000 for k in picked))
                self.assertEqual(set(record["selected"]["hits"]), picked.intersection(row["positives"]))
                if not expected:
                    self.assertEqual(record["model"], run["quota_model"])
                    if name != "minimum_two":
                        baseline = row["missing" if name == "median" else "fixed"]
                        self.assertEqual(record["selected"]["ids"], baseline["selected"]["ids"])
                if name in ("minimum_two", "median"):
                    masked = picked.intersection(row["masked_ids"])
                    self.assertEqual(set(record["masked_selected"]), masked)
                    if name == "minimum_two":
                        self.assertGreaterEqual(len(masked), min(2, row["masked_rows"]))
                        self.assertEqual(record["inputs"], row["checked"]["median"]["inputs"])
            for lag in lab.DELAYS:
                w = row["delay_" + str(lag)]
                self.assertEqual(w["available"], 2000 * sum(d + lag < row["day"] for d in lab.DAYS))
                self.assertEqual(w["pending"] + w["available"], 2000 * i)
                if not w["available"]:
                    self.assertEqual(w["model"], run["quota_model"])
                    self.assertEqual(w["selected"], row["fixed"]["selected"])
            for key in ("fixed", "noise", "missing", "k5", "k20"):
                w = row[key]
                self.assertEqual(w["counts"]["flagged"], {"k5": 5, "k20": 20}.get(key, 10))
                self.assertTrue(all(i*2000 <= k < (i+1)*2000 for k in w["selected"]["ids"]))
                self.assertLessEqual(w["selected"]["low"], w["counts"]["tp"])
                self.assertGreaterEqual(w["selected"]["high"], w["counts"]["tp"])


class Measurements(unittest.TestCase):
    def rows(self, f):
        return [(str(i), str(j), str(k), f(i, j, k))
                for i, j, k in product(range(2), repeat=3)]

    def test_operator_only(self):
        result = gage_rr(self.rows(lambda i, j, k: 1 + 2*j))
        self.assertEqual(result["percent_study_variation"], 100.)
        self.assertEqual(result["variance"]["operator"], 2.)

    def test_constant_part_and_offset(self):
        self.assertIsNone(gage_rr(self.rows(lambda *_: 1))["percent_study_variation"])
        self.assertEqual(gage_rr(self.rows(lambda i, j, k: i))["grr_variance"], 0)
        a = gage_rr(self.rows(lambda i,j,k: i*8+j*2+k))
        b = gage_rr(self.rows(lambda i,j,k: 10**10+i*8+j*2+k))
        self.assertEqual(a, b)
        self.assertEqual(a["raw"]["repeatability"], .5)
        self.assertLess(a["raw"]["interaction"], 0)
        self.assertEqual(a["variance"]["interaction"], 0)

    def test_interaction_is_retained(self):
        s = gage_rr(self.rows(lambda i, j, k: int(i == j)))
        self.assertEqual(s["variance"]["interaction"], 1)
        self.assertEqual(s["raw"]["part"], -.5)
        self.assertEqual(s["grr_variance"], 1)

    def test_duplicate_invalid_and_missing(self):
        rows = self.rows(lambda i, j, k: i + j + k)
        for invalid in (rows[:-1], rows + [rows[0]], self.rows(lambda *_: np.inf), []):
            with self.assertRaises(ValueError):
                gage_rr(invalid)

    def test_sample_and_headers(self):
        self.assertEqual(read_study(lab.SAMPLE)["parts"], 10)
        with TemporaryDirectory() as d:
            path = Path(d) / "broken.csv"
            path.write_text("part,trial,operator,value\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_study(path)


if __name__ == "__main__":
    unittest.main()
