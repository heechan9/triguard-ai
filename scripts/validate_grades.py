"""Local evaluation only. Run as python -m scripts.validate_grades from the repository root."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import MinMaxScaler

from modules.ml_engine import (
    LABEL_COL, _classifier, _counts, _encode_grades, _features,
    _simulation, grade_metrics,
)

SNAPSHOT = Path(__file__).resolve().parents[1] / "web/data/risk_snapshot.json"


def _quota(per_class, seed):
    """Rejection sample within the original ranges. Never relabel a record."""
    generator = np.random.default_rng(seed)
    remaining = [per_class] * 3
    chunks = []
    for _ in range(50):
        x, y = _simulation(20_000, generator)
        for label, needed in enumerate(remaining):
            take = np.flatnonzero(y == label)[:needed]
            if take.size:
                chunks.append((x[take], y[take]))
                remaining[label] -= len(take)
        if not any(remaining):
            return tuple(np.concatenate(values) for values in zip(*chunks))
    raise ValueError("등급별 표본이 부족합니다. 부족한 행은 복제하지 않습니다.")


def compare_samples(seed=42):
    """Use identical holdouts for both training populations. No saved model."""
    snapshot = pd.DataFrame(json.loads(SNAPSHOT.read_text(encoding="utf-8"))["regions"])
    development, natural, stress = np.random.SeedSequence(seed).spawn(3)
    tests = {
        "simulated_original_mix": _simulation(10_000, natural),
        "simulated_equal_mix": _quota(100, stress),
        "archived_rule_only": (_features(snapshot), _encode_grades(snapshot[LABEL_COL])),
    }
    original = _simulation(300, seed)
    majority = np.bincount(original[1]).argmax()  # freeze the same reference for both arms
    results = {}
    # The same estimator, training size and test cases isolate the sampling change.
    for name, (x, y) in [("original", original),
                          ("equal_quota", _quota(100, development))]:
        learner = make_pipeline(MinMaxScaler(), _classifier(seed)).fit(x, y)
        results[name] = {"training": _counts(y)}
        for group, (features, labels) in tests.items():
            results[name][group] = grade_metrics(
                labels, learner.predict(features), np.full_like(labels, majority))
    return results


def _instant(raw):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", raw):
        raise ValueError("시각은 초 단위 UTC로 입력하세요.")
    return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ")


def _index(path, columns):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if reader.fieldnames != columns:
            raise ValueError("평가 파일의 열과 순서를 확인하세요.")
        records = {}
        for row in reader:
            if None in row or any(not v or not v.strip() or v.strip() != v for v in row.values()):
                raise ValueError("누락, 공백 또는 초과 열을 확인하세요.")
            if row["id"] in records:
                raise ValueError("평가 식별자가 중복되었습니다.")
            records[row["id"]] = row
        if not records:
            raise ValueError("빈 평가표입니다.")
        return records


def independent_outcomes(folder):
    """Check a complete, declared future cohort. No fitting and no inferred outcomes."""
    train = _index(folder / "train.csv", ["id", "available_at", "grade", "group_id", "model_sha256"])
    forecasts = _index(folder / "predictions.csv", ["id", "issued_at", "grade", "group_id", "model_sha256"])
    labels = _index(folder / "outcomes.csv", ["id", "observed_at", "confirmed_at", "grade", "source"])
    if train.keys() & forecasts.keys() or forecasts.keys() != labels.keys():
        raise ValueError("학습 ID 중복 또는 추적 대상 누락·추가가 있습니다.")
    versions = {r["model_sha256"] for rows in (train, forecasts) for r in rows.values()}
    if len(versions) != 1 or not re.fullmatch("[0-9a-f]{64}", next(iter(versions))):
        raise ValueError("학습과 예측에 동일한 모델 SHA-256이 필요합니다.")
    training_groups = {r["group_id"] for r in train.values()}
    evaluation_groups = {r["group_id"] for r in forecasts.values()}
    if training_groups & evaluation_groups:
        raise ValueError("독립 검증 대상 그룹이 학습 자료에 포함되어 있습니다.")
    last_training = max(_instant(r["available_at"]) for r in train.values())
    for key, forecast in forecasts.items():
        outcome = labels[key]
        if outcome["source"] != "independently_adjudicated":
            raise ValueError("독립 판정 출처가 확인되지 않았습니다.")
        if not (last_training < _instant(forecast["issued_at"]) <
                _instant(outcome["observed_at"]) <= _instant(outcome["confirmed_at"])):
            raise ValueError("학습·발행·관측·확정 시각의 순서를 확인하세요.")

    def encode(records, keys):
        return _encode_grades(pd.Series([records[k]["grade"] for k in keys]))

    fitted = encode(train, train)
    truth = encode(labels, forecasts)
    pred = encode(forecasts, forecasts)
    if not set(pred).issubset(set(fitted)):
        raise ValueError("학습하지 않은 등급이 예측에 포함되어 있습니다.")
    baseline = np.full_like(truth, np.bincount(fitted).argmax())
    return {"status": "declared_future_cohort", "training": _counts(fitted),
            "training_groups": len(training_groups), "evaluation_groups": len(evaluation_groups),
            "declared_model_sha256": next(iter(versions)),
            "metrics": grade_metrics(truth, pred, baseline)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outcomes", type=Path, help="Local folder with three de-identified CSV files")
    parser.add_argument("--seed", type=int, default=42, help="Simulation seed, default 42")
    args = parser.parse_args()
    if args.outcomes is not None:
        result = {"independent": independent_outcomes(args.outcomes)}
    else:
        result = {"independent": {"status": "no_outcomes"}, "seed": args.seed,
                  "rule_benchmark": compare_samples(args.seed)}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
