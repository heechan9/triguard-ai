# modules/ml_engine.py
"""
TriGuard AI - ML 예측 엔진
- RandomForest 기반 위험 등급 예측
- 3개 기관 교차 분석 (감염병 ↔ 인력 상관관계)
- 시계열 트렌드 분석
"""

from numbers import Real

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.preprocessing import MinMaxScaler
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline

from modules.risk_engine import GRADE_CAUTION, GRADE_DANGER


# ─────────────────────────────────────────────
# 1. RandomForest 위험 예측 모델
# ─────────────────────────────────────────────

FEATURE_COLS = [
    "입영인원_감소율",
    "병역판정검사_감소율",
    "병역면제율",
    "재신체검사율",
    "입영_차질률",
    "감염병DC",
    "물자Risk",
]

LABEL_COL = "위험등급"
GRADE_ORDER = {"정상": 0, "주의": 1, "위험": 2}
GRADE_REVERSE = {0: "정상", 1: "주의", 2: "위험"}


def _encode_grades(series: pd.Series) -> np.ndarray:
    if series.isna().any() or not series.isin(GRADE_ORDER).all():
        raise ValueError("미확인 등급은 학습에 사용할 수 없습니다.")
    return series.map(GRADE_ORDER).astype(int).to_numpy()


def _features(frame):
    if frame.empty or not frame.columns.is_unique or set(FEATURE_COLS) - set(frame):
        raise ValueError("학습·분류에 필요한 열과 행을 확인하세요.")
    inputs = frame[FEATURE_COLS]
    for col in inputs:
        if not inputs[col].map(lambda v: isinstance(v, Real) and not isinstance(v, bool)).all():
            raise ValueError("모든 지표에 수치가 필요합니다.")
    values = inputs.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any() or (values > 100).any():
        raise ValueError("지표 범위는 0~100입니다.")
    return values


def _simulation(size, seed):
    """Preserve the legacy development distribution and its simplified rule."""
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise ValueError("합성 행 수를 확인하세요.")
    rng = np.random.default_rng(seed)
    x = rng.uniform([0, 0, 0, 0, 0, 10, 15], [80, 60, 40, 30, 20, 80, 65], (size, 7))
    return x, _simulation_grades(x)


def _simulation_grades(x):
    # This simplified label generator omits the population correction in risk_engine.
    personnel = x[:, :5] @ np.array([.30, .25, .20, .10, .15])
    totals = .4 * personnel + .4 * x[:, 5] + .2 * x[:, 6]
    return np.digitize(totals, [GRADE_CAUTION, GRADE_DANGER])


def _classifier(seed):
    return RandomForestClassifier(n_estimators=200, max_depth=6, min_samples_leaf=3,
                                  class_weight="balanced", random_state=seed)


def _counts(y):
    return {name: int(np.count_nonzero(y == i)) for i, name in GRADE_REVERSE.items()}


def grade_metrics(y, predicted, baseline):
    """Paired counts, including misses for any unpredicted grade with support."""
    y, predicted, baseline = map(np.asarray, (y, predicted, baseline))
    if not len(y) or any(v.ndim != 1 or v.shape != y.shape or
                         not np.isin(v, list(GRADE_REVERSE)).all()
                         for v in (y, predicted, baseline)):
        raise ValueError("비교할 등급과 행 수를 확인하세요.")
    support = _counts(y)
    assigned = _counts(predicted)
    hits = _counts(y[y == predicted])
    precision = {g: hits[g] / n if n else None for g, n in assigned.items()}
    recall = {g: hits[g] / n if n else None for g, n in support.items()}
    return {
        "rows": len(y), "support": support, "hits": hits, "recall": recall,
        "assigned": assigned, "precision": precision,
        "accuracy": float(np.mean(y == predicted)),
        "baseline": float(np.mean(y == baseline)),
        "balanced_three": float(np.mean(list(recall.values()))) if all(support.values()) else None,
    }


def _validate_folds(x, y, supplied, seed):
    counts = np.bincount(y, minlength=len(GRADE_ORDER))
    # Augmentation must not supply the missing replication in the original cohort.
    input_counts = np.bincount(y[:supplied], minlength=len(GRADE_ORDER))
    present = input_counts[input_counts > 0]
    folds = min(5, int(present.min()), int(counts[counts > 0].min())) if len(present) >= 2 else 0
    result = {
        "supplied": _counts(y[:supplied]), "synthetic": _counts(y[supplied:]),
        "missing": [GRADE_REVERSE[i] for i in np.flatnonzero(counts == 0)],
        "folds": 0, "fold_mean": None, "mixed": None, "input_only": None,
    }
    if folds < 2:
        return result

    predictions, majority = np.empty_like(y), np.empty_like(y)
    scores = []
    for train, test in StratifiedKFold(n_splits=folds).split(x, y):
        # Both the scaler and comparison label are learned only from this training fold.
        predictor = make_pipeline(MinMaxScaler(), _classifier(seed))
        predictor.fit(x[train], y[train])
        predictions[test] = predictor.predict(x[test])
        majority[test] = np.bincount(y[train]).argmax()
        scores.append(np.mean(predictions[test] == y[test]))

    split = slice(supplied)
    result.update(folds=folds, fold_mean=float(np.mean(scores)),
                  mixed=grade_metrics(y, predictions, majority),
                  input_only=grade_metrics(y[split], predictions[split], majority[split]))
    return result


def train_with_validation(result_df: pd.DataFrame, n_simulated: int = 300, seed: int = 42):
    """Fit on supplied rule labels and simulations. Validation uses held-out rows."""
    supplied = _features(result_df)
    if LABEL_COL not in result_df:
        raise ValueError("학습용 규칙 등급이 없습니다.")
    if "지방청" in result_df:
        keys = result_df["지방청"].astype("string").str.strip()
        if keys.isna().any() or keys.eq("").any() or keys.duplicated().any():
            raise ValueError("지방청별 한 행만 허용합니다.")
    labels = _encode_grades(result_df[LABEL_COL])
    synthetic, sim_labels = _simulation(n_simulated, seed)
    x = np.vstack([supplied, synthetic])
    y = np.concatenate([labels, sim_labels])
    if len(np.unique(y)) < 2:
        raise ValueError("두 등급 이상이 있어야 분류할 수 있습니다.")
    report = _validate_folds(x, y, len(labels), seed)
    scaler = MinMaxScaler().fit(x)
    model = _classifier(seed).fit(scaler.transform(x), y)
    importance = pd.DataFrame({"피처": FEATURE_COLS, "중요도": model.feature_importances_})
    return model, scaler, importance.sort_values("중요도", ascending=False, ignore_index=True), report


def train_risk_model(result_df: pd.DataFrame, n_simulated: int = 300, seed: int = 42):
    """Legacy four-item interface.

    The CV mean is None when the supplied data have fewer than two grades
    or a grade occurs only once in the supplied or combined data.
    """
    model, scaler, importance, report = train_with_validation(result_df, n_simulated, seed)
    return model, scaler, importance, report["fold_mean"]


def predict_risk(model, scaler, result_df: pd.DataFrame) -> pd.DataFrame:
    """Class shares conditional on trained grades. An unseen grade has no estimate."""
    x = scaler.transform(_features(result_df))
    predicted = model.predict(x)
    probabilities = model.predict_proba(x)
    out = pd.DataFrame({"지방청": result_df["지방청"].values,
                        "예측등급": [GRADE_REVERSE[p] for p in predicted]})
    positions = {c: i for i, c in enumerate(model.classes_)}
    for c, name in GRADE_REVERSE.items():
        out[f"{name}_확률"] = ((probabilities[:, positions[c]] * 100).round(1)
                             if c in positions else np.nan)
    return out


# ─────────────────────────────────────────────
# 2. 3개 기관 교차 분석
# ─────────────────────────────────────────────

def cross_agency_correlation(
    manpower_df: pd.DataFrame,
    jibang_dc_df: pd.DataFrame = None,
) -> dict:
    """
    인력 Risk ↔ 감염병DC 상관관계 분석 (지방청 단위).
    반환: {
        correlation: float,           # 피어슨 상관계수
        scatter_df: DataFrame,        # 산점도용
        high_risk_combo: list,        # 두 지표 모두 높은 지방청
        insight: str,                 # 자동 인사이트 문장
    }
    """
    if jibang_dc_df is None or jibang_dc_df.empty:
        return {
            "correlation": None,
            "scatter_df": pd.DataFrame(),
            "high_risk_combo": [],
            "insight": "감염병 지방청 데이터 없음 — 교차 분석 불가",
        }

    merged = manpower_df[["지방청", "인력Risk"]].merge(
        jibang_dc_df[["지방청", "감염병DC"]],
        on="지방청",
        how="inner",
    )

    if len(merged) < 3:
        return {
            "correlation": None,
            "scatter_df": merged,
            "high_risk_combo": [],
            "insight": "매핑된 지방청이 부족하여 상관관계 분석 불가",
        }

    corr = merged["인력Risk"].corr(merged["감염병DC"])

    # 두 지표 모두 주의 이상인 지방청
    high_combo = merged[
        (merged["인력Risk"] >= 35) & (merged["감염병DC"] >= 35)
    ]["지방청"].tolist()

    # 자동 인사이트
    if abs(corr) >= 0.7:
        strength = "강한"
    elif abs(corr) >= 0.4:
        strength = "중간 수준의"
    else:
        strength = "약한"

    direction = "양의" if corr >= 0 else "음의"
    insight = (
        f"인력 Risk와 감염병 DC 간 {strength} {direction} 상관관계가 있습니다 "
        f"(r = {corr:.2f}). "
    )
    if high_combo:
        insight += f"양 지표 모두 주의 이상인 권역: {', '.join(high_combo)}."
    else:
        insight += "두 지표 모두 주의 이상인 권역은 없습니다."

    return {
        "correlation": round(corr, 3),
        "scatter_df": merged,
        "high_risk_combo": high_combo,
        "insight": insight,
    }


def manpower_disease_trend(
    exam_df: pd.DataFrame,
    regional_dc_series: pd.Series = None,
) -> pd.DataFrame:
    """
    연도별 인력(처분인원 전국합) + 감염병 트렌드 비교.
    exam_df: 병역판정검사 (연도, 지방청, 처분인원)
    regional_dc_series: 연도별 감염병 수치 Series (index=연도) — 없으면 생략
    반환: DataFrame [연도, 전국처분인원, 감염병지수(있으면)]
    """
    if exam_df.empty or "연도" not in exam_df.columns:
        return pd.DataFrame()

    trend = (
        exam_df.groupby("연도")["처분인원"].sum()
        .reset_index()
        .rename(columns={"처분인원": "전국처분인원"})
    )

    if regional_dc_series is not None and len(regional_dc_series) > 0:
        dc_df = regional_dc_series.reset_index()
        dc_df.columns = ["연도", "감염병지수"]
        trend = trend.merge(dc_df, on="연도", how="left")

    trend = trend.sort_values("연도").reset_index(drop=True)
    return trend


# ─────────────────────────────────────────────
# 3. 시계열 트렌드 & 이상 탐지
# ─────────────────────────────────────────────

def detect_anomaly_regions(result_df: pd.DataFrame, threshold_z: float = 1.5) -> pd.DataFrame:
    """
    통합Risk 기준 Z-score로 이상 권역 탐지.
    반환: DataFrame [지방청, 통합Risk, Z점수, 이상여부]
    """
    if "통합Risk" not in result_df.columns or len(result_df) < 3:
        return result_df.copy()

    scores = result_df["통합Risk"].values.astype(float)
    mean, std = scores.mean(), scores.std()

    out = result_df[["지방청", "통합Risk"]].copy()
    out["Z점수"] = ((scores - mean) / (std + 1e-9)).round(2)
    out["이상권역"] = out["Z점수"].abs() >= threshold_z
    return out.sort_values("Z점수", ascending=False).reset_index(drop=True)


def forecast_manpower(exam_df: pd.DataFrame, forecast_years: int = 3) -> pd.DataFrame:
    """
    전국 처분인원 단순 선형 추세 예측 (향후 N년).
    반환: DataFrame [연도, 전국처분인원, 구분(실측/예측)]
    """
    if exam_df.empty or "연도" not in exam_df.columns or "처분인원" not in exam_df.columns:
        return pd.DataFrame()

    trend = (
        exam_df.groupby("연도")["처분인원"]
        .sum()
        .reset_index()
        .sort_values("연도")
    )

    if len(trend) < 2:
        return trend.assign(구분="실측")

    X = trend["연도"].values.reshape(-1, 1)
    y = trend["전국처분인원"].values if "전국처분인원" in trend.columns else trend["처분인원"].values

    reg = RandomForestRegressor(n_estimators=100, random_state=42)
    reg.fit(X, y)

    last_year = int(trend["연도"].max())
    future_years = np.array(range(last_year + 1, last_year + forecast_years + 1)).reshape(-1, 1)
    future_preds = reg.predict(future_years)

    actual = trend.rename(columns={"처분인원": "전국처분인원"}).assign(구분="실측")
    forecast = pd.DataFrame({
        "연도": future_years.flatten(),
        "전국처분인원": future_preds.round(0),
        "구분": "예측",
    })

    return pd.concat([actual, forecast], ignore_index=True)
