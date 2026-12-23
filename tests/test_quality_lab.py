"""Synthetic checks for the eight offline diagnostics."""
import copy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from scripts import quality_lab as lab
from scripts.quality_metrics import (burden, change, combined, gage_rr,
                                     paired_interval, read_study, selection)


class Ranking(unittest.TestCase):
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
