"""Streamlit review of bounded public-page observations. No background polling."""
import csv
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
import json

import pandas as pd
import streamlit as st
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from modules.source_fetch import fetch
from modules.source_watch import DEFAULT_TERMS, MAX_BYTES, SOURCES, inspect_page, keyword_stats

LABELS = {"population": "월간 인구표", "press": "보도자료"}
KST = timezone(timedelta(hours=9))


@st.cache_data(ttl=900, max_entries=2, show_spinner=False)
def _live(source):
    # Cache only the verified public fields. Never share an upload or keyword search.
    data, stamp = fetch(source)
    return inspect_page(source, data, fetched_at=stamp)


def _csv(rows):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
            return "'" + value
        return value

    buf = StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(rows[0])
    for row in rows:
        writer.writerow([safe(v) for v in row.values()])
    return buf.getvalue().encode("utf-8-sig")


def _excel(report):
    sheets = {"점검표": report["rows"]}
    if "keywords" in report:
        stats = report["keywords"]
        sheets["검색 결과"] = stats["matches"]
        sheets["키워드"] = [{"단어": t, "제목 수": stats["counts"].get(t, 0)} for t in stats["terms"]]
        sheets["동시 등장"] = stats["pairs"]
    sheets["조회 근거"] = [{"항목": k, "값": v} for k, v in report.items() if k not in ("rows", "keywords")]
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        sheet = wb.create_sheet(name)
        if not rows:
            sheet.append(["해당 항목 없음"])
            continue
        sheet.append(list(rows[0]))
        for row in rows:
            sheet.append(list(row.values()))
            for cell in sheet[sheet.max_row]:
                # Treat even text beginning with "=" as a literal string.
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        for cell in sheet[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="14344A")
            sheet.column_dimensions[get_column_letter(cell.column)].width = (
                58 if cell.value in ("제목", "원문", "값") else 21)
        sheet.auto_filter.ref = sheet.dimensions
        sheet.freeze_panes = "B2"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _population_table(report):
    month, baseline = report["month"], report["baseline_month"]
    country, *regions = report["rows"]
    st.subheader(f"전국 인구   ·   {month}")
    st.caption(f"보관표 {baseline} 대비 • 차이는 웹 수치에서 보관 수치를 뺀 값입니다.")
    if month <= baseline:
        st.info("웹 표가 보관표와 같거나 이전 기준월입니다. 최신 자료 여부를 확인하세요.")
    a, b, c = st.columns(3)
    a.metric("총인구", f"{country['웹 인구']:,}명", f"{country['인구 차이']:+,}명", delta_color="off")
    b.metric("남성 20대", f"{country['웹 남성 20대']:,}명",
             f"{country['남성 20대 차이']:+,}명", delta_color="off")
    c.metric("시도 수", f"{report['region_count']}개")
    pending = [row for row in regions if row["상태"] != "비교 가능"]
    if pending:
        st.warning(f"지역 대조 {len(pending)}건 보류 · 코드와 명칭이 모두 같은 지역만 차이를 계산했어요.")
        st.dataframe(pd.DataFrame(pending)[["코드", "보관 지역", "웹 지역", "상태"]], hide_index=True)
    st.markdown("#### 시도별 인구 차이")
    matched = [row for row in regions if row["상태"] == "비교 가능"]
    if matched:
        table = pd.DataFrame(matched).rename(columns={"웹 지역": "시도"})
        st.dataframe(table[["시도", "인구 차이", "남성 20대 차이", "보관 인구", "웹 인구",
                            "보관 남성 20대", "웹 남성 20대"]], hide_index=True, height=336)
    st.caption("전국 합계와 연령·성별 구성 검사를 통과했습니다. 보류한 지역을 임의로 합치거나 나누지 않습니다.")


def _press_table(report):
    stats = report["keywords"]
    a, b, c = st.columns(3)
    a.metric("고유 제목", f"{len(report['rows'])}건")
    b.metric("키워드 일치", f"{len(stats['matches'])}건")
    c.metric("중복 제외", f"{report['duplicates']}건")
    st.caption("첫 페이지 제목에 단어가 포함되면 한 번만 셉니다. 동시 등장 비율의 분모는 고유 제목 전체입니다.")
    if stats["counts"]:
        left, right = st.columns(2)
        left.markdown("#### 단어별 제목 수")
        left.dataframe([{"단어": k, "제목 수": n} for k, n in stats["counts"].items()], hide_index=True)
        right.markdown("#### 함께 나온 단어")
        if stats["pairs"]:
            right.dataframe(stats["pairs"], hide_index=True)
        else:
            right.caption("키워드 두 개가 함께 나온 제목이 없습니다.")
    else:
        st.info("일치하는 제목이 없어 전체 목록을 표시합니다.")
    show_all = st.checkbox("전체 제목 보기", value=not stats["matches"])
    shown = report["rows"] if show_all or not stats["matches"] else stats["matches"]
    st.dataframe(shown, hide_index=True, column_order=["발표일", "기관", "제목", "원문"],
                 column_config={"원문": st.column_config.LinkColumn(display_text="원문 열기"),
                                "제목": st.column_config.TextColumn(width="large")})
    st.caption("기사 본문을 수집하지 않습니다. 키워드 횟수는 위험도와 연결되지 않습니다.")


def source_panel():
    with st.container(border=True):
        source = st.radio("조회 대상", list(SOURCES), format_func=LABELS.get,
                          horizontal=True, key="watch_target")
        method = st.radio("자료 가져오기", ["공식 사이트 조회", "저장 HTML 열기"],
                          horizontal=True, key="watch_mode")
        title = "행정안전부 주민등록 인구통계" if source == "population" else "대한민국 정책브리핑"
        st.caption(f"[{title}]({SOURCES[source]})  ·  "
                   + ("전국 월간 · 등록 구분 전체 · 성별 10세 단위" if source == "population"
                      else "보도자료 첫 페이지 · 제목, 발표일, 기관, 원문 링크"))
        try:
            if method == "공식 사이트 조회":
                key = "watch_" + source
                if st.button("공식 자료 조회", type="primary", icon=":material/travel_explore:"):
                    st.session_state.pop(key, None)
                    with st.spinner("출처와 표 구조를 확인하고 있습니다."):
                        st.session_state[key] = _live(source)
                st.caption("버튼을 눌러 조회합니다. 공개 조회 결과는 15분간 재사용하며 자동으로 갱신하지 않습니다.")
                report = st.session_state.get(key)
                if report is None:
                    return
            else:
                upload = st.file_uploader("공식 페이지를 HTML로 저장해 선택하세요.", type=["html", "htm"],
                                          max_upload_size=2, key=f"watch_file_{source}")
                if upload is None:
                    return
                upload.seek(0)
                report = inspect_page(source, upload.read(MAX_BYTES + 1))
                st.caption("저장 HTML은 이 앱의 서버에서 분석합니다. 원출처와 수집 시각은 확인할 수 없습니다.")
            if source == "press":
                words = st.text_input("제목 키워드", DEFAULT_TERMS, max_chars=340,
                                      help="쉼표로 구분한 최대 16개 단어를 입력하세요.")
                report = dict(report, keywords=keyword_stats(report["rows"], words))
        except (ValueError, OSError) as exc:
            st.error(f"조회 보류 · {exc}")
            return
    stamp = report["fetched_at"] or report["inspected_at"]
    kst = datetime.fromisoformat(stamp).astimezone(KST)
    label = "공식 페이지 수신" if report["fetched_at"] else "저장 HTML 분석"
    st.caption(f"{label}   ·   {kst:%Y-%m-%d %H:%M:%S} KST   ·   보관 자료와 지도 점수 유지")
    if source == "population":
        _population_table(report)
    else:
        _press_table(report)
    st.markdown("#### 점검 결과 저장")
    path = f"triguard_{source}_{kst:%Y%m%d_%H%M%S}"
    with st.container(horizontal=True):
        st.download_button("전체 표 CSV", _csv(report["rows"]), path + ".csv", "text/csv", on_click="ignore")
        st.download_button("분석 Excel", _excel(report), path + ".xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
        st.download_button("근거 JSON", json.dumps(report, ensure_ascii=False, indent=2).encode(),
                           path + ".json", "application/json", on_click="ignore")
    with st.expander("입력 파일 확인"):
        st.code(f"HTML SHA-256  {report['input_sha256']}\n{report['byte_count']:,} bytes", language=None)
