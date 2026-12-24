"""Presentation for the Streamlit fixed-capacity review tool."""
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

from modules.review_queue import (
    METHODS, Options, compare, csv_bytes, decision_sheet, evidence_bytes, export_decisions,
    matches_evidence, parse_upload, regional_template,
)

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "review_queue.csv"


def regional_panel(frame, *, simulation=False):
    st.subheader("이번에 확인할 권역")
    st.caption("가상 점수로 만든 연습용 명단입니다." if simulation else
               "현재 통합 점수의 내림차순입니다. 동점이면 지방청 이름순으로 정렬합니다.")
    if frame.empty or frame["지방청"].duplicated().any():
        st.warning("권역별로 점수가 한 건씩 있는지 확인하세요.")
        return
    data = frame.sort_values(["통합Risk", "지방청"], ascending=[False, True])
    try:
        template = regional_template(data[["지방청", "통합Risk"]].itertuples(index=False, name=None))
    except ValueError:
        st.warning("지방청 이름에 점검 양식에서 지원하지 않는 문자가 있습니다.")
        return
    k = st.number_input("이번 점검 건수", 1, len(data), min(3, len(data)))
    selected = data[["지방청", "통합Risk", "위험등급"]].head(k).copy()
    selected.insert(0, "순위", range(1, k+1))
    st.dataframe(selected, hide_index=True, width="stretch")
    left, right = st.columns(2)
    prefix = "simulation" if simulation else "regional"
    left.download_button("선정 명단 CSV", csv_bytes([selected.columns, *selected.values.tolist()]),
                         f"{prefix}-selected.csv", "text/csv", on_click="ignore")
    right.download_button("전체 권역 점검 양식 CSV", template, f"{prefix}-queue.csv",
                          "text/csv", on_click="ignore")
    st.caption("여러 회차를 비교하려면 전체 양식에 회차와 결측 여부, 별도로 확인한 결과를 기록한 뒤 "
               "왼쪽의 ‘점검 우선순위’에서 여세요. 기존 위험등급은 사후 결과로 쓰지 않습니다.")


def _settings(study):
    smallest = min(map(len, study.groups.values()))
    last = max(study.groups)
    end = max([last, *(arrival for arrival, _ in study.feedback.values())])
    with st.container(key="tg_settings"):
        st.markdown("#### 회차별 점검 조건")
        left, mid, right = st.columns(3)
        k = left.number_input("회차당 점검 건수", 1, smallest, min(10, smallest),
                              help="가장 작은 회차의 행 수까지 선택할 수 있습니다.")
        seats = mid.number_input("별도 배정 자리", 1, k, min(k, 2),
                                 help="점검 건수에 포함됩니다. 결측·무작위·미점검 우선 방식에 각각 적용합니다.")
        minutes = right.number_input("회차당 한도(분)", 1, 999999, min(999999, k+2),
                                     disabled=not study.masks_known)
        if end > last:
            cutoff = st.slider("결과 수신 기준 회차", last, end, end,
                               help="마지막 점검 이후의 대기 기간만 바꿉니다. 선정 명단은 변하지 않습니다.")
        else:
            cutoff = last
        with st.expander("점검 시간과 무작위 추출 설정"):
            st.caption("시간은 가정값입니다. 같은 자료와 시드에서는 같은 대상을 추출합니다.")
            left, mid, right = st.columns(3)
            normal = left.number_input("관측 한 건(분)", 1, 9999, 1, disabled=not study.masks_known)
            missing = mid.number_input("결측 한 건(분)", 1, 9999, 2, disabled=not study.masks_known)
            seed = right.number_input("무작위 시드", 0, 999999, 42)
    return Options(k, seats, minutes, cutoff, seed, normal, missing)


def _comparison_chart(study, result):
    """Chart only aggregate counts. No IDs or free text enter the HTML."""
    by_hits = bool(result["support"])
    total = result["support"] if by_hits else len({r.key for group in study.groups.values() for r in group})
    title = "확정 회차의 양성 포착" if by_hits else "한 번 이상 점검한 대상"
    legend = "포착 / 양성" if by_hits else "선정 ID / 전체 ID"
    description = ("미확인 회차를 제외했습니다. 시간 초과 회차는 포함합니다." if by_hits else
                   "확정된 양성이 없어 전체 회차의 고유 ID 수를 표시합니다.")
    rows = []
    for key, summary in result["summary"].items():
        count = summary["hits" if by_hits else "unique"]
        rows.append(f'<div class="tg-series"><span>{METHODS[key]}</span>'
                    f'<i><em style="width:{100*count/total:.3f}%"></em></i>'
                    f'<div><b>{count:,}</b> / {total:,}</div></div>')
    st.html(f'<div class="tg-comparison"><div><b>{title}</b><span>{legend}</span></div>'
            f'{"".join(rows)}<p>{description}</p></div>')


def _overview(study, opts, result):
    total = len(study.groups)
    assessed = len(result["assessed"])
    pending = sum(result["pending"].values())
    with st.container(key="tg_review_stats"):
        a, b, c, d = st.columns(4)
    a.metric("방식별 점검", f"{total * opts.k:,}건")
    b.metric("결과 확정 회차", f"{assessed} / {total}")
    c.metric("미확인", f"{pending:,}건")
    d.metric("확정 회차의 양성", "보류" if not assessed else f"{result['support']:,}건")
    if pending:
        st.info("결과가 모두 도착한 회차만 포착·누락을 집계합니다. 미확인 건은 음성으로 처리하지 않습니다.")
    if not study.masks_known:
        st.info("결측 여부가 없어 결측 자리 배정과 시간 비교는 보류합니다. 점수순·무작위·미점검 우선 명단을 확인할 수 있습니다.")

    rows = []
    for key, s in result["summary"].items():
        row = {"방식": METHODS[key], "고유 대상": s["unique"]}
        if assessed:
            row.update({"포착": s["hits"], "누락": s["missed"], "새 포착": s["gained"], "추가 누락": s["lost"]})
        if study.masks_known:
            over = s["over"]
            row.update({"시간 초과": len(over), "최초 초과": f"{over[0]}회" if over else "없음",
                        "공통 회차": s["common"], "공통 순증": f"{s['net']:+d}건" if s["common"] else "비교 보류"})
        rows.append(row)
    st.subheader("방식별 점검 결과")
    cfg = {}
    if result["support"]:
        cfg["포착"] = st.column_config.ProgressColumn("포착", min_value=0, max_value=result["support"], format="%d")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config=cfg)
    st.caption("고유 대상은 한 번 이상 선정된 ID 수입니다. 새 포착과 추가 누락은 점수순과 비교합니다. "
               "공통 순증은 두 방식 모두 한도를 지킨 확정 회차만 계산합니다.")
    if study.masks_known:
        st.caption("시간 한도는 초과 여부만 판정합니다. 한도를 바꿔도 명단은 유지되며, "
                   "공통 회차가 다른 두 방식의 순증은 직접 비교할 수 없습니다.")
    if opts.k == min(map(len, study.groups.values())):
        st.caption("전부 선택되는 회차에서는 방식별 포착 차이가 없습니다.")
    with st.expander("네 가지 선정 방식과 해석"):
        st.markdown(
            f"- **점수순**은 점수가 높은 {opts.k}건을 뽑습니다. 동점이면 대상ID의 문자순을 따릅니다.\n"
            f"- **결측 자리 확보**는 결측 그룹에 {opts.seats}자리를 배정합니다. 한 그룹이 부족하면 다른 그룹에서 채웁니다.\n"
            f"- **무작위 점검**은 상위 {opts.k-opts.seats}건을 고정한 뒤 나머지에서 {opts.seats}건을 중복 없이 추출합니다.\n"
            "- **미점검 우선**은 같은 상위 건을 유지하고 이전 회차에 이 방식이 선택한 적 없는 ID를 먼저 채웁니다. "
            "남는 자리는 점수순으로 채웁니다."
        )
        st.caption("미점검은 이 모의 배정의 이력으로 판단합니다. 실제 점검 완료를 의미하지 않습니다. "
                   "무작위 표본에서 양성이 0건이어도 나머지 대상의 위험을 배제할 수 없습니다.")


def _drill_down(study, opts, result):
    by_case, by_time, repeated = st.tabs(["대상별 명단", "회차별 시간", "3회 연속 누락"])
    with by_case:
        left, mid, right = st.columns(3)
        method = left.selectbox("확인할 방식", list(result["summary"]), format_func=METHODS.get)
        steps = list(study.groups)
        step = mid.selectbox("점검 회차", steps, index=len(steps)-1)
        show = right.selectbox("대상 범위", ["선정 명단", "미선정", "미선정 중 확인된 양성", "전체"])
        table = pd.DataFrame(decision_sheet(study, opts, result, method, step))
        selected = table["선정 순번"].notna()
        if show == "선정 명단":
            table = table[selected].sort_values("선정 순번")
        elif show == "미선정":
            table = table[~selected]
        elif show == "미선정 중 확인된 양성":
            table = table[~selected & table["확인결과"].eq("양성")]
        table["선정 순번"] = table["선정 순번"].astype("Int64")
        if table.empty:
            st.info("해당 조건에 맞는 대상이 없습니다. 다른 범위나 회차를 선택하세요.")
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption("CSV에는 위 필터와 관계없이 선택한 방식의 모든 회차와 미선정 행도 포함됩니다. "
                   "수신 기준 이후의 결과는 미확인으로 내보냅니다.")
        left, right = st.columns(2)
        left.download_button("전체 판정 CSV", export_decisions(study, opts, result, method),
                             f"review-{method}.csv", "text/csv", on_click="ignore")
        evidence = evidence_bytes(study, opts, result)
        right.download_button("비교 조건과 결과 JSON", evidence,
                              "review-summary.json", "application/json", on_click="ignore")
        st.caption("JSON에는 원본 파일의 SHA-256, 시간 가정과 시드, 집계, 연속 누락된 대상ID가 들어갑니다.")
        with st.expander("저장한 비교 결과 다시 확인"):
            st.caption("입력 파일의 바이트와 설정, 모든 방식의 선정 순서와 집계를 대조합니다. "
                       "이전 JSON을 편집하지 말고 그대로 넣어 주세요. 출처의 진위는 별도로 확인하세요.")
            prior = st.file_uploader("이전 비교 결과 JSON", type=["json"], max_upload_size=4, key="review_prior")
            if prior is not None:
                if matches_evidence(prior, evidence):
                    st.success("현재 결과가 저장한 비교 기록과 일치합니다.")
                else:
                    st.warning("비교 기록이 다릅니다. 입력 CSV와 점검 설정, 결과 수신 기준을 확인하세요.")
    with by_time:
        if not study.masks_known:
            st.info("시간을 계산하려면 결측 열을 채워 주세요.")
        else:
            st.caption("각 회차에 따로 한도를 적용합니다. 다른 회차의 여유 시간으로 초과분을 상쇄하지 않습니다.")
            records = []
            for (name, t), item in result["detail"].items():
                records.append({"회차": t, "방식": METHODS[name], "소요(분)": item["minutes"],
                                "한도 초과(분)": max(0, item["minutes"] - opts.minutes),
                                "미확인": result["pending"][t],
                                "포착": str(item["hits"]) if item["hits"] is not None else "보류",
                                "공통 비교": "포함" if item["comparable"] else "제외"})
            st.dataframe(pd.DataFrame(records).sort_values("회차", kind="stable"), width="stretch", hide_index=True)
    with repeated:
        records = []
        for key, item in result["summary"].items():
            group = item["repeated"]
            if group is None:
                st.info("마지막 세 회차가 연속되고 모든 결과가 도착해야 연속 누락을 비교할 수 있습니다.")
                return
            records.append({"방식": METHODS[key], "세 번 모두 양성인 ID": group["positives"],
                            "세 번 모두 누락": len(group["missed"]),
                            "누락 ID": ", ".join(group["missed"][:20]) or "없음"})
        st.caption("마지막 세 회차에 모두 등장하고 모두 양성이었던 ID만 비교합니다. "
                   "한 번도 선정되지 않은 ID를 한 건씩 셉니다. 표에는 20건까지, JSON에는 전체를 담습니다.")
        st.dataframe(records, width="stretch", hide_index=True)


def review_panel():
    sample = b"\xef\xbb\xbf" + SAMPLE.read_bytes().removeprefix(b"\xef\xbb\xbf")
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        source = st.radio("자료 선택", ["합성 예제", "내 CSV"], horizontal=True, label_visibility="collapsed")
        st.download_button("예제 CSV 받기", sample, "review-example.csv", "text/csv", on_click="ignore",
                           icon=":material/download:")
    if source == "합성 예제":
        st.caption("가상 대상 16개를 세 번 검토합니다. 기준을 4회에서 3회로 바꾸면 두 건의 결과가 대기 상태가 됩니다.")
        upload = BytesIO(sample)
    else:
        st.warning("업로드 파일은 앱이 실행되는 서버에서 처리합니다. 익명 ID를 쓰고 민감한 자료는 로컬에서만 분석하세요.")
        with st.expander("CSV 작성 방법", expanded=True):
            st.code("회차,대상ID,점수,결측,확인결과,결과수신회차\n1,R01,91.5,0,1,2\n1,R02,77,1,,", language="text")
            st.write("회차는 양의 정수, 점수는 점검 전에 고정한 0~100 값입니다. 결측은 일부 지표가 빠졌으면 1, "
                     "모두 관측했으면 0입니다. 확인결과는 별도로 확인한 양성 1 또는 음성 0입니다. 결과 대기 중에는 마지막 두 칸을 비우세요.")
            st.caption("UTF-8·CP949 · 4 MiB · 최대 20,000행과 500회차. 같은 회차에 대상ID는 한 번만 씁니다. "
                       "결측 여부를 모르면 열 전체를 비워 두세요. 기존 ‘결과 CSV 다운로드’ 파일도 읽을 수 있습니다.")
        upload = st.file_uploader("점검 양식 또는 TriGuard 결과 CSV", type=["csv"], max_upload_size=4, key="review_upload")
        if upload is None:
            return
    try:
        study = parse_upload(upload)
        if study.regional:
            st.caption("지역 결과표에서 지방청과 통합Risk만 읽었습니다. 위험등급을 정답으로 바꾸지 않습니다.")
        with st.container(key="tg_lab"):
            inputs, chart = st.columns([1.06, 1])
            with inputs:
                opts = _settings(study)
            result = compare(study, opts)
            with chart:
                _comparison_chart(study, result)
    except ValueError as exc:
        st.error(str(exc))
        return
    _overview(study, opts, result)
    with st.container(key="tg_results"):
        _drill_down(study, opts, result)
