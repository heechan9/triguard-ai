# app.py
"""
TriGuard AI - 지역별 병력운용 Risk Score 분석 및 조기경보 시스템
2026 병무청·방위사업청·질병관리청 합동 공공데이터·AI 활용 경진대회 출품작
"""

import os
import streamlit as st
import pandas as pd

from modules.dashboard import configure, heading, sidebar_guide, source_note
from modules.korea_map import render_map, source_periods
from modules.review_panel import regional_panel, review_panel
from modules.preprocess import (
    load_csv,
    load_csv_from_upload,
    parse_byungmu_exam,
    parse_byungmu_enlist,
    parse_byungmu_exempt,
    parse_influenza,
    parse_ari,
    parse_infectious_disease_regional,
    parse_infectious_disease_national,
    parse_dapa_domestic,
    parse_dapa_foreign,
    parse_strategic_goods,
    parse_population,
    parse_dapa_bidders,
    aggregate_disease_by_jibang,
)
from modules.ml_engine import (
    train_with_validation,
    predict_risk,
    cross_agency_correlation,
    manpower_disease_trend,
    detect_anomaly_regions,
    forecast_manpower,
)
from modules.risk_engine import (
    calc_manpower_risk,
    calc_disease_dc,
    calc_material_risk,
    calc_integrated_risk,
    generate_simulation_data,
    validate_weights,
    WEIGHTS_MANPOWER,
    WEIGHTS_DISEASE,
    WEIGHTS_MATERIAL,
    WEIGHTS_INTEGRATED,
)
from modules.visualize import (
    render_kpi_cards,
    render_result_table,
    render_bar_chart,
    render_manpower_detail,
    render_disease_components,
    render_material_components,
    render_response_guide,
    render_warnings,
    render_ml_prediction,
    render_feature_importance,
    render_cross_agency_scatter,
    render_manpower_trend,
    render_anomaly_table,
)

# ─────────────────────────────────────────────
# 데이터 파일 경로 매핑
# ─────────────────────────────────────────────

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

DATA_FILES = {
    "exam":       "병무청_병역판정검사 현황_20251231.csv",
    "enlist":     "병무청_현역병 지방청별 입영현황_20241231.csv",
    "exempt":     "병무청_병역면제자 관리현황_20241231.csv",
    "regional":   "질병관리청_지역별 감염병 발생현황(질병별 연도별 월별 기간별)통계_지역별.csv",
    "national":   "질병관리청_질병별 감염병 발생현황 (연도별 월별 기간별) 통계.csv",
    "flu":        "질병관리청_법정감염병 표본감시_통계_인플루엔자.csv",
    "ari":        "질병관리청_법정감염병 표본감시_통계_급성호흡기감염증.csv",
    "dapa_dom":   "방위사업청_국내조달 계약정보_20251231.csv",
    "dapa_for":   "방위사업청_국외조달 계약정보_20251231.csv",
    "dapa_bidders": "방위사업청 국내조달 입찰참여업체정보_20251231.csv",
    "strategic":  "무역안보관리원_전략물자 품목키워드 및 개정정보_20260522.csv",
    "population": "행정안전부_지역별 연령별 주민등록 인구현황_월간.csv",
}


def get_data_path(key: str):
    filename = DATA_FILES.get(key)
    if not filename:
        return None
    ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
    for base in [DATA_DIR, ROOT_DIR]:
        path = os.path.join(base, filename)
        if os.path.exists(path):
            return path
    return None


def load_auto(key: str):
    path = get_data_path(key)
    if path:
        try:
            return load_csv(path)
        except Exception:
            return None
    return None


# ─────────────────────────────────────────────
# 페이지 설정
# ─────────────────────────────────────────────

configure()

# ─────────────────────────────────────────────
# 자동 로드 여부 확인
# ─────────────────────────────────────────────

data_dir_exists = os.path.isdir(DATA_DIR)
auto_files_found = {k: get_data_path(k) for k in DATA_FILES}
auto_count = sum(1 for v in auto_files_found.values() if v)

# ─────────────────────────────────────────────
# 사이드바
# ─────────────────────────────────────────────

with st.sidebar:
    mode = st.radio("실행 모드", ["실제 데이터 모드", "시뮬레이션 모드", "점검 우선순위", "웹 자료 점검"], index=0,
                    label_visibility="collapsed", width="stretch", key="tg_nav")

    if mode == "실제 데이터 모드":
        if auto_count > 0:
            use_auto = st.toggle("자동 로드 사용", value=True)
        else:
            st.info("data/ 폴더에 CSV가 없습니다. 직접 업로드하세요.")
            use_auto = False

        source_box = st.empty()
        with source_box:
            source_note(auto_count if use_auto else 0, [])
        if not use_auto or auto_count == 0:
            st.caption("병역판정검사 파일이 필요합니다. 파일당 최대 10 MiB입니다.")
            st.subheader("병무청")
            f_exam   = st.file_uploader("병역판정검사_현황.csv",   type="csv", max_upload_size=10, key="exam")
            f_enlist = st.file_uploader("현역병_입영현황.csv",     type="csv", max_upload_size=10, key="enlist")
            f_exempt = st.file_uploader("병역면제자_관리현황.csv", type="csv", max_upload_size=10, key="exempt")
            st.subheader("질병관리청")
            f_regional = st.file_uploader("지역별_감염병_발생현황.csv",  type="csv", max_upload_size=10, key="regional")
            f_national = st.file_uploader("질병별_감염병_발생현황.csv",  type="csv", max_upload_size=10, key="national")
            f_flu      = st.file_uploader("인플루엔자_표본감시.csv",     type="csv", max_upload_size=10, key="flu")
            f_ari      = st.file_uploader("급성호흡기감염증.csv",        type="csv", max_upload_size=10, key="ari")
            st.subheader("방위사업청")
            f_dapa_dom     = st.file_uploader("국내조달_계약정보.csv",            type="csv", max_upload_size=10, key="dapa_dom")
            f_dapa_for     = st.file_uploader("국외조달_계약정보.csv",            type="csv", max_upload_size=10, key="dapa_for")
            f_dapa_bidders = st.file_uploader("국내조달_입찰참여업체정보.csv",    type="csv", max_upload_size=10, key="dapa_bidders")
            f_strategic    = st.file_uploader("전략물자_품목키워드.csv",           type="csv", max_upload_size=10, key="strategic")
            st.subheader("행정안전부")
            f_population   = st.file_uploader("행정안전부_연령별_주민등록_인구현황.csv", type="csv", max_upload_size=10, key="population")
        else:
            f_exam = f_enlist = f_exempt = None
            f_regional = f_national = f_flu = f_ari = None
            f_dapa_dom = f_dapa_for = f_dapa_bidders = f_strategic = None
            f_population = None

    if mode == "웹 자료 점검":
        st.caption("검토용 조회입니다. 보관 CSV와 지도 점수는 그대로 유지합니다.")
    elif mode != "점검 우선순위":
        sidebar_guide()
    else:
        st.caption("이전에 받은 결과 CSV 또는 점검 양식을 불러와 회차별 점검 방식을 비교하세요.")

if mode == "웹 자료 점검":
    from modules.source_panel import source_panel

    heading(mode)
    source_panel()
    st.stop()

if mode == "점검 우선순위":
    heading(mode)
    review_panel()
    st.stop()

# ─────────────────────────────────────────────
# 가중치 검증
# ─────────────────────────────────────────────

for name, weights in [
    ("인력 Risk", WEIGHTS_MANPOWER),
    ("감염병 DC", WEIGHTS_DISEASE),
    ("물자 Risk", WEIGHTS_MATERIAL),
    ("통합 Risk", WEIGHTS_INTEGRATED),
]:
    for w in validate_weights(weights, name):
        st.warning(w)

# ─────────────────────────────────────────────
# 시뮬레이션 모드
# ─────────────────────────────────────────────

if mode == "시뮬레이션 모드":
    heading(mode)
    seed = st.slider("시뮬레이션 시드", 0, 100, 42)
    result_df = generate_simulation_data(seed=seed)
    render_kpi_cards(result_df)
    render_map(result_df, simulation=True)
    with st.container(key="tg_chart"):
        render_result_table(result_df)
        render_bar_chart(result_df, "통합Risk", "")
    with st.container(key="tg_queue"):
        regional_panel(result_df, simulation=True)
    st.markdown("---")
    render_response_guide(result_df)
    st.stop()

# ─────────────────────────────────────────────
# 실제 데이터 로드
# ─────────────────────────────────────────────

@st.cache_data(show_spinner=False)
def _cached_load_csv(path: str, modified_ns: int) -> pd.DataFrame:
    return load_csv(path)


def _load_raw(key, uploaded_file):
    if use_auto and auto_files_found.get(key):
        path = auto_files_found[key]
        return _cached_load_csv(path, os.stat(path).st_mtime_ns)
    if uploaded_file is not None:
        # Apply the bounded reader before allocating a second copy. Never cache user files.
        try:
            return load_csv_from_upload(uploaded_file)
        except ValueError as exc:
            st.error(f"CSV 입력 오류 ({key}) · {exc}")
            st.stop()
    return None


if not use_auto:
    uploaded_any = any([f_exam, f_enlist, f_exempt, f_regional, f_national,
                        f_flu, f_ari, f_dapa_dom, f_dapa_for, f_dapa_bidders, f_strategic,
                        f_population])
    if not uploaded_any:
        st.info("사이드바에서 CSV 파일을 업로드하거나 시뮬레이션 모드를 선택하세요.")
        st.stop()

# ─────────────────────────────────────────────
# 데이터 파싱
# ─────────────────────────────────────────────

all_warnings = []
exam_df = enlist_df = exempt_df = None

raw = _load_raw("exam", f_exam)
if raw is not None:
    try:
        exam_df = parse_byungmu_exam(raw)
    except Exception as e:
        st.error(f"병역판정검사 로드 오류: {e}")

raw = _load_raw("enlist", f_enlist)
if raw is not None:
    try:
        enlist_df = parse_byungmu_enlist(raw)
    except Exception as e:
        st.error(f"입영현황 로드 오류: {e}")

raw = _load_raw("exempt", f_exempt)
if raw is not None:
    try:
        exempt_df = parse_byungmu_exempt(raw)
    except Exception as e:
        st.error(f"병역면제 로드 오류: {e}")

regional_inc_df = jibang_disease_df = None
national_weighted = 0.0
flu_df = ari_series = None

raw = _load_raw("regional", f_regional)
if raw is not None:
    try:
        regional_inc_df = parse_infectious_disease_regional(raw)
        jibang_disease_df = aggregate_disease_by_jibang(regional_inc_df)
    except Exception as e:
        st.error(f"지역별 감염병 로드 오류: {e}")

raw = _load_raw("national", f_national)
if raw is not None:
    try:
        national_weighted = parse_infectious_disease_national(raw)
    except Exception as e:
        st.error(f"질병별 감염병 로드 오류: {e}")

raw = _load_raw("flu", f_flu)
if raw is not None:
    try:
        flu_df = parse_influenza(raw)
    except Exception as e:
        st.error(f"인플루엔자 로드 오류: {e}")

raw = _load_raw("ari", f_ari)
if raw is not None:
    try:
        ari_series = parse_ari(raw)
    except Exception as e:
        st.error(f"급성호흡기 로드 오류: {e}")

domestic_info = {"총건수": 1, "총금액": 0, "수의계약건수": 0, "수의계약금액": 0, "업체별건수": pd.Series(dtype=float)}
foreign_info  = {"국외총건수": 0}
strategic_info = {"전략물자품목수": 0}

raw = _load_raw("dapa_dom", f_dapa_dom)
if raw is not None:
    try:
        domestic_info = parse_dapa_domestic(raw)
    except Exception as e:
        st.error(f"국내조달 로드 오류: {e}")

raw = _load_raw("dapa_for", f_dapa_for)
if raw is not None:
    try:
        foreign_info = parse_dapa_foreign(raw)
    except Exception as e:
        st.error(f"국외조달 로드 오류: {e}")

raw = _load_raw("dapa_bidders", f_dapa_bidders)
bidders_info = None
if raw is not None:
    try:
        bidders_info = parse_dapa_bidders(raw)
    except Exception as e:
        st.error(f"입찰참여업체 로드 오류: {e}")

raw = _load_raw("strategic", f_strategic)
if raw is not None:
    try:
        strategic_info = parse_strategic_goods(raw)
    except Exception as e:
        st.error(f"전략물자 로드 오류: {e}")

population_df = None
population_raw = _load_raw("population", f_population)
if population_raw is not None:
    try:
        population_df = parse_population(population_raw)
    except Exception as e:
        st.error(f"인구 데이터 로드 오류: {e}")

# ─────────────────────────────────────────────
# Risk Score 계산
# ─────────────────────────────────────────────

if exam_df is None:
    st.warning("병역판정검사 데이터가 없어 인력 Risk 계산이 불가합니다. 시뮬레이션 모드를 사용하세요.")
    st.stop()

periods = source_periods(exam_df, population_raw if population_df is not None and not population_df.empty else None)
with source_box:
    source_note(auto_count if use_auto else 0, periods)

with st.spinner("인력 Risk 계산 중..."):
    try:
        manpower_df, mp_warnings = calc_manpower_risk(exam_df, enlist_df, exempt_df, population_df)
        all_warnings.extend(mp_warnings)
    except Exception as e:
        st.error(f"인력 Risk 계산 실패 · {e}")
        st.stop()

with st.spinner("감염병 DC 계산 중..."):
    try:
        dc_score, regional_scored, jibang_dc_df, dc_components, dc_warnings = calc_disease_dc(
            regional_inc_df, national_weighted, flu_df, ari_series, jibang_disease_df
        )
        all_warnings.extend(dc_warnings)
    except Exception as e:
        st.error(f"감염병 DC 계산 실패: {e}")
        st.stop()

with st.spinner("물자 Risk 계산 중..."):
    try:
        mat_score, mat_components, mat_warnings = calc_material_risk(
            domestic_info, foreign_info, strategic_info, bidders_info
        )
        all_warnings.extend(mat_warnings)
    except Exception as e:
        st.error(f"물자 Risk 계산 실패: {e}")
        st.stop()

with st.spinner("통합 Risk Score 계산 중..."):
    try:
        result_df, int_warnings = calc_integrated_risk(manpower_df, dc_score, mat_score, jibang_dc_df)
        all_warnings.extend(int_warnings)
    except Exception as e:
        st.error(f"통합 Risk 계산 실패: {e}")
        st.stop()

render_warnings(all_warnings)

# ─────────────────────────────────────────────
# 메인 대시보드
# ─────────────────────────────────────────────

heading(mode, auto=use_auto, frame=result_df)
render_kpi_cards(result_df)

tab1, tab2, tab3, tab4, review_tab = st.tabs(["지도", "분석 결과", "상세 정보", "맞춤 대응 가이드", "점검 명단"])

with tab1:
    render_map(result_df, exam=exam_df, periods=periods, public_files=auto_count if use_auto else 0)

with tab2:
    top3 = result_df.sort_values(["통합Risk", "지방청"], ascending=[False, True]).head(3)[
        ["지방청", "통합Risk", "인력Risk", "감염병DC", "물자Risk", "위험등급"]
    ]
    st.markdown("#### 우선 점검 권역")
    st.dataframe(top3.reset_index(drop=True), width="stretch", hide_index=True)
    st.caption("통합 점수가 높은 순서입니다. 동점이면 지방청 이름순으로 정렬합니다.")

    col_left, col_right = st.columns([1.6, 1], gap="medium")

    with col_left, st.container(key="tg_real"):
        st.markdown("#### 권역별 점수")
        render_result_table(result_df)
    
    with col_right, st.container(key="tg_chart"):
        st.markdown("#### 통합 점수 분포")
        render_bar_chart(result_df, "통합Risk", "")
    
    st.markdown("---")
    
    # AI 분석 결과 (축약)
    st.markdown("#### AI 분석 결과")
    
    with st.spinner("ML 모델 분석 중..."):
        try:
            model, scaler, _, validation = train_with_validation(result_df)
            pred_df = predict_risk(model, scaler, result_df)
            cross_data = cross_agency_correlation(manpower_df, jibang_dc_df)
            anomaly_df = detect_anomaly_regions(result_df)
            ml_ok = True
        except Exception as e:
            st.error(f"AI 분석 실패: {e}")
            ml_ok = False
    
    if ml_ok:
        render_ml_prediction(pred_df, validation)
        correlation = cross_data.get("correlation")
        if pd.notna(correlation):
            st.metric("인력-감염병 상관계수", f"{correlation:.2f}")

        # 이상 권역 표시
        st.caption("주요 위험 지표")
        col_anom1, col_anom2 = st.columns(2)
        with col_anom1:
            if "이상권역" in anomaly_df.columns:
                anomaly_regions = anomaly_df[anomaly_df["이상권역"]]["지방청"].tolist()
                if anomaly_regions:
                    st.warning(f"이상 탐지: {', '.join(anomaly_regions)}")
                else:
                    st.info("정상 범위 내 모든 권역")
        
        with col_anom2:
            high_risk = result_df[result_df["위험등급"] == "위험"]["지방청"].tolist()
            if high_risk:
                st.error(f"고위험군: {', '.join(high_risk)}")
    
with review_tab, st.container(key="tg_queue"):
    regional_panel(result_df)

with tab3:
    st.markdown("#### 상세 위험 요인 분석")
    
    sub_col1, sub_col2 = st.columns(2)
    
    with sub_col1:
        st.markdown("#### 인력 현황")
        render_manpower_detail(manpower_df)
    
    with sub_col2:
        st.markdown("#### 감염병 현황")
        render_disease_components(dc_components, dc_score)
    
    st.markdown("---")
    st.markdown("#### 물자 Risk (전국)")
    st.caption("방위사업청 데이터는 지역 단위 없음 → 전국 단일값 적용")
    render_material_components(mat_components, mat_score)

with tab4:
    st.markdown("#### 지역별 맞춤 대응 가이드")
    render_response_guide(result_df)

# ─────────────────────────────────────────────
# 푸터
# ─────────────────────────────────────────────

st.divider()
st.caption(
    "TriGuard AI | 2026 병무청·방위사업청·질병관리청 합동 공공데이터·AI 활용 경진대회 출품작 | "
    "데이터 출처: 병무청, 질병관리청, 방위사업청, 행정안전부, 무역안보관리원"
)
