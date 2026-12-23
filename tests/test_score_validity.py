"""Only synthetic scalars and placeholder rows are needed for the grade checks."""
import unittest

import numpy as np
import pandas as pd

from modules.risk_engine import (
    calc_disease_dc, calc_integrated_risk, clip_score, grade,
    generate_simulation_data,
)


class ScoreValidityTests(unittest.TestCase):
    def test_unknown_scores_never_become_normal(self):
        for value in (None, float("nan"), np.float32("inf"), -np.inf,
                      pd.NA, True, np.bool_(False), "0", [0], 1j):
            for fn in (clip_score, grade):
                with self.subTest(fn=fn.__name__, value=value):
                    with self.assertRaises(ValueError):
                        fn(value)

    def test_thresholds_and_clipping_unchanged(self):
        self.assertEqual(clip_score(-1), 0)
        self.assertEqual(clip_score(101), 100)
        for x, expected in [(0, "정상"), (34.99, "정상"), (np.int64(35), "주의"),
                            (59.99, "주의"), (np.float32(60), "위험"), (100, "위험")]:
            self.assertEqual(grade(clip_score(x)), expected)

    def test_invalid_component_stops_aggregation(self):
        for x in (None, np.nan, np.inf, -np.inf, False):
            for i in range(3):
                with self.subTest(value=x, position=i):
                    args = [20., 20., 20.]
                    args[i] = x
                    df = pd.DataFrame({"지방청": ["A"], "인력Risk": [args[0]]})
                    with self.assertRaises(ValueError):
                        calc_integrated_risk(df, args[1], args[2])

    def test_supplied_missing_score_is_not_a_missing_join(self):
        df = pd.DataFrame({"지방청": ["A"], "인력Risk": [20.]})
        scores = pd.DataFrame({"지방청": ["A"], "감염병DC": [np.nan]})
        with self.assertRaises(ValueError):
            calc_integrated_risk(df, 20., 20., scores)
        scores = pd.DataFrame({"지방청": ["B"], "감염병DC": [50.]})
        out, warnings = calc_integrated_risk(df, 20., 20., scores)
        self.assertEqual(out["통합Risk"].tolist(), [20.])
        self.assertTrue(warnings)

    def test_invalid_weighted_input_is_not_zero(self):
        for x in [None, np.nan, np.inf]:
            with self.assertRaises(ValueError):
                calc_disease_dc(None, x, None, None)
        self.assertTrue(np.isfinite(calc_disease_dc(None, 0., None, None)[0]))

    def test_region_lookup_must_not_duplicate_or_match_empty_keys(self):
        for keys in (["A", "A"], [None], ["  "], ["A", " A "]):
            with self.subTest(keys=keys):
                people = pd.DataFrame({"지방청": [keys[0]], "인력Risk": [20.]})
                lookup = pd.DataFrame({"지방청": keys, "감염병DC": [30.] * len(keys)})
                with self.assertRaises(ValueError):
                    calc_integrated_risk(people, 20., 20., lookup)
        people = pd.DataFrame({"지방청": ["A", "A", "B"], "인력Risk": [20.] * 3})
        lookup = pd.DataFrame({"지방청": ["A"], "감염병DC": [30.]})
        out, warnings = calc_integrated_risk(people, 20., 20., lookup)
        self.assertEqual(out["통합Risk"].tolist(), [24., 24., 20.])
        self.assertEqual(len(warnings), 1)
        self.assertIn("B", warnings[0])

    def test_validate_observed_values_in_categorical_and_nullable_columns(self):
        people = pd.DataFrame({"지방청": ["A"], "인력Risk": [20.]})
        for column in (pd.Categorical([None], categories=[20.]),
                       pd.Series([pd.NA], dtype="Float64")):
            lookup = pd.DataFrame({"지방청": ["A"], "감염병DC": column})
            with self.assertRaises(ValueError):
                calc_integrated_risk(people, 20., 20., lookup)
        # A category never present in the data must not affect a valid result.
        people["인력Risk"] = pd.Categorical([20.], categories=[20., "unused"])
        out, _ = calc_integrated_risk(people, 20., 20.)
        self.assertEqual(out["통합Risk"].tolist(), [20.])

    def test_finite_example_scores_still_work(self):
        data = generate_simulation_data(seed=42)
        self.assertFalse(data.empty)
        self.assertTrue(data["위험등급"].isin(["정상", "주의", "위험"]).all())
