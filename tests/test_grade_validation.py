"""Synthetic regression checks. None of these fixtures are field outcomes."""
import csv
import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler

from modules import ml_engine as ml
from scripts.validate_grades import _quota, independent_outcomes, main


def fixture(labels):
    data = {f: np.arange(len(labels), dtype=float) for f in ml.FEATURE_COLS}
    return pd.DataFrame({**data, "지방청": [f"G{i}" for i in range(len(labels))],
                         ml.LABEL_COL: labels})


class GradeChecks(unittest.TestCase):
    def setUp(self):
        self.data = fixture(["정상", "주의"] * 5)

    def test_unseen_grade_is_missing_not_zero(self):
        model, scaler, _, report = ml.train_with_validation(self.data, 0)
        output = ml.predict_risk(model, scaler, self.data)
        self.assertTrue(output["위험_확률"].isna().all())
        self.assertEqual(report["missing"], ["위험"])
        self.assertIsNone(report["mixed"]["balanced_three"])
        self.assertIsNone(report["input_only"]["recall"]["위험"])
        np.testing.assert_allclose(output["정상_확률"] + output["주의_확률"], 100, atol=.11)

    def test_missing_middle_class_does_not_shift_probability_columns(self):
        df = fixture(["정상", "위험"] * 2)
        model, scaler, _, report = ml.train_with_validation(df, 0)
        self.assertEqual(report["folds"], 2)
        output = ml.predict_risk(model, scaler, df)
        self.assertTrue(output["주의_확률"].isna().all())
        self.assertTrue(output["위험_확률"].notna().all())

    def test_singleton_blocks_cv_and_single_class_blocks_training(self):
        df = fixture(["정상", "정상", "주의"])
        _, _, _, mean = ml.train_risk_model(df, 0)
        self.assertIsNone(mean)
        with self.assertRaises(ValueError):
            ml.train_with_validation(df.iloc[:2], 0)

    def test_augmentation_cannot_hide_sparse_input(self):
        for labels in [["정상"] + ["주의"] * 13, ["주의"] * 14]:
            df = fixture(labels)
            _, _, _, report = ml.train_with_validation(df, 300, 42)
            self.assertGreater(report["synthetic"]["정상"], 100)
            self.assertEqual(report["folds"], 0)
            self.assertIsNone(report["fold_mean"])
            self.assertIsNone(report["input_only"])
            self.assertIsNone(report["mixed"])

    def test_smallest_supplied_grade_caps_splits_even_with_augmentation(self):
        _, _, _, report = ml.train_with_validation(fixture(["정상", "주의"] * 2), 300, 42)
        self.assertEqual(report["folds"], 2)
        self.assertEqual(report["input_only"]["rows"], 4)

    def test_singleton_synthetic_grade_blocks_mixed_validation(self):
        # Five rows per supplied grade, with a third grade only in augmentation.
        synthetic = np.array([[79, 59, 39, 29, 19, 79, 64]], dtype=float)
        labels = ml._simulation_grades(synthetic)
        self.assertEqual(labels.tolist(), [2])
        with patch.object(ml, "_simulation", return_value=(synthetic, labels)):
            model, _, _, cv_mean = ml.train_risk_model(self.data, n_simulated=1)
        self.assertEqual(model.classes_.tolist(), [0, 1, 2])
        self.assertIsNone(cv_mean)

    def test_invalid_labels_and_features_are_not_normal_examples(self):
        for k, value in [(ml.LABEL_COL, "unknown"), (ml.LABEL_COL, pd.NA),
                         (ml.FEATURE_COLS[0], np.nan), (ml.FEATURE_COLS[1], np.inf),
                         (ml.FEATURE_COLS[0], True), (ml.FEATURE_COLS[0], -1),
                         ("지방청", " G1 ")]:
            df = self.data.astype(object)
            df.loc[0, k] = value
            with self.subTest(col=k, value=value), self.assertRaises(ValueError):
                ml.train_with_validation(df)
        for column in [ml.LABEL_COL, ml.FEATURE_COLS[0]]:
            with self.assertRaises(ValueError):
                ml.train_with_validation(self.data.drop(columns=column))

    def test_fold_local_preprocessing_and_baseline(self):
        calls = []
        fit = MinMaxScaler.fit

        def traced(instance, x, y=None):
            calls.append(len(x))
            return fit(instance, x, y)

        with patch.object(MinMaxScaler, "fit", traced):
            _, _, _, report = ml.train_with_validation(self.data, 0)
        self.assertEqual(calls, [8] * 5 + [10])
        self.assertEqual(report["input_only"]["baseline"], .5)
        self.assertEqual(report["mixed"]["support"], report["supplied"])

    def test_never_predicting_a_present_grade_is_a_miss(self):
        summary = ml.grade_metrics([0, 1, 2], [0, 1, 1], [1, 1, 1])
        self.assertAlmostEqual(summary["balanced_three"], 2 / 3)
        self.assertEqual(summary["recall"]["위험"], 0)
        self.assertIsNone(summary["precision"]["위험"])
        self.assertEqual(summary["precision"]["주의"], .5)
        self.assertEqual(summary["assigned"]["주의"], 2)

    def test_quota_preserves_labels_and_is_reproducible(self):
        x, y = _quota(8, 123)
        self.assertEqual(np.bincount(y).tolist(), [8, 8, 8])
        np.testing.assert_array_equal(x, _quota(8, 123)[0])
        np.testing.assert_array_equal(y, ml._simulation_grades(x))
        self.assertEqual(len(np.unique(x, axis=0)), 24)
        self.assertFalse(set(map(tuple, x)) & set(map(tuple, _quota(8, 456)[0])))


class OutcomeChecks(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.train = [["id", "available_at", "grade"],
                      ["a", "2024-01-01T00:00:00Z", "정상"],
                      ["b", "2024-01-01T00:00:00Z", "주의"]]
        self.pred = [["id", "issued_at", "grade"],
                     ["c", "2025-01-01T00:00:00Z", "정상"],
                     ["d", "2025-01-01T00:00:00Z", "주의"]]
        for rows in [self.train, self.pred]:
            rows[0].extend(["group_id", "model_sha256"])
            for row in rows[1:]:
                row.extend(["group-" + row[0], "a" * 64])
        self.labels = [["id", "observed_at", "confirmed_at", "grade", "source"],
                       ["d", "2025-02-01T00:00:00Z", "2025-03-01T00:00:00Z",
                        "위험", "independently_adjudicated"],
                       ["c", "2025-02-01T00:00:00Z", "2025-03-01T00:00:00Z",
                        "정상", "independently_adjudicated"]]

    def evaluate(self):
        for name, rows in [("train", self.train), ("predictions", self.pred), ("outcomes", self.labels)]:
            with (self.root / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows(rows)
        return independent_outcomes(self.root)

    def test_order_independent_and_unseen_outcomes_remain_misses(self):
        scores = self.evaluate()["metrics"]
        self.assertEqual(scores["accuracy"], .5)
        self.assertEqual(scores["recall"]["위험"], 0)
        self.assertIsNone(scores["recall"]["주의"])
        self.assertNotIn("observed_at", str(scores))

    def test_outcomes_cli_does_not_train_or_compare_simulated_models(self):
        self.evaluate()
        with patch.object(sys, "argv", ["validate_grades", "--outcomes", str(self.root)]), \
                patch("scripts.validate_grades.compare_samples") as compare, \
                patch("sys.stdout", new_callable=io.StringIO) as stdout:
            main()
            compare.assert_not_called()
            result = json.loads(stdout.getvalue())
            self.assertEqual(list(result), ["independent"])
            self.assertEqual(result["independent"]["metrics"]["recall"]["위험"], 0.0)

    def test_reject_incomplete_tracking_and_duplicate_ids(self):
        self.labels.append(self.labels[-1])
        with self.assertRaises(ValueError):
            self.evaluate()
        self.labels = self.labels[:2]
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_reject_group_reuse_even_when_case_ids_differ(self):
        self.pred[1][3] = self.train[1][3]
        with self.assertRaisesRegex(ValueError, "그룹"):
            self.evaluate()

    def test_reject_mixed_or_malformed_model_identifiers(self):
        self.pred[1][4] = "b" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.evaluate()
        for row in self.train[1:] + self.pred[1:]:
            row[4] = "unverified"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.evaluate()

    def test_no_overlap_future_inputs_or_self_labels(self):
        for rows, col, bad in [
            (self.train, 0, "c"), (self.train, 1, self.pred[1][1]),
            (self.pred, 1, self.labels[1][1]), (self.pred, 2, "위험"),
            (self.labels, 2, self.pred[1][1]), (self.labels, 4, "rule"),
            (self.labels, 3, ""), (self.labels, 3, "other"),
        ]:
            old = rows[1][col]
            rows[1][col] = bad
            with self.subTest(col=col, bad=bad), self.assertRaises(ValueError):
                self.evaluate()
            rows[1][col] = old
