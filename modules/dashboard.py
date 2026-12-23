"""Shared Streamlit shell. Only fixed UI text and numeric counts are rendered as HTML."""
from base64 import b64encode
from pathlib import Path

import streamlit as st

UI = Path(__file__).with_name("ui")


def configure():
    logo = "data:image/svg+xml;base64," + b64encode((UI / "brand.svg").read_bytes()).decode("ascii")
    st.set_page_config(page_title="TriGuard AI", page_icon=logo, layout="wide",
                       initial_sidebar_state="auto")
    st.html(UI / "dashboard.css")
    with st.sidebar:
        st.html(f"""
            <div class="tg-brand">
              <img src="{logo}" width="42" height="46" alt="">
              <div>TriGuard <em>AI</em><small>REGIONAL OPERATIONS</small></div>
            </div>
            <div class="tg-nav-label">상황실 메뉴</div>
        """)


def source_note(auto_count):
    text = (f"공개자료 {auto_count}개 파일" if auto_count else "직접 업로드")
    st.html(f'<div class="tg-source"><i></i>{text}</div>')


def sidebar_guide():
    st.html("""
        <div class="tg-guide">
          <b>통합 등급 기준</b>
          <div><i></i>정상<span>35점 미만</span></div>
          <div><i></i>주의<span>35점 이상 60점 미만</span></div>
          <div><i></i>위험<span>60점 이상</span></div>
        </div>
        <p class="tg-aside">등급은 점검 순서를 정할 때 참고하는 지표입니다. 실제 사건 발생 확률과 구분해 주세요.</p>
    """)


def heading(mode, *, auto=False, frame=None):
    titles = {
        "실제 데이터 모드": ("통합 위험 상황판", "인력 · 감염병 · 물자 지표를 종합한 지방청별 점수", "공개 통계" if auto else "직접 업로드"),
        "시뮬레이션 모드": ("권역별 시뮬레이션", "난수 시드를 바꿔 가상 권역별 점수를 비교하세요.", "가상 자료"),
        "점검 우선순위": ("점검 우선순위", "점검 건수와 시간 한도에 따라 각 방식이 무엇을 놓치는지 비교하세요.", "방식 비교"),
    }
    title, subtitle, tag = titles[mode]
    with st.container(horizontal=True, vertical_alignment="center", key="tg_heading"):
        st.html(f"""
          <div class="tg-header">
            <div class="tg-mobile-brand">TriGuard <em>AI</em></div>
            <div class="tg-line"><h1>{title}</h1><span>{tag}</span></div>
            <p>{subtitle}</p>
          </div>
        """)
        if frame is not None:
            st.download_button("결과 CSV 다운로드", frame.to_csv(index=False).encode("utf-8-sig"),
                               "triguard_risk_result.csv", "text/csv", on_click="ignore",
                               icon=":material/download:", type="primary")
