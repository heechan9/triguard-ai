"""Run the actual Streamlit scripts, including uploads, without a browser or network."""
from io import BytesIO
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from modules.review_panel import SAMPLE
from modules.review_queue import Options, compare, evidence_bytes, parse_upload

ROOT = Path(__file__).resolve().parents[2]


def widget(collection, label):
    return next(item for item in collection if item.label == label)


def panel():
    return AppTest.from_string("from modules.review_panel import review_panel\nreview_panel()",
                               default_timeout=30).run()


class ReviewPanel(unittest.TestCase):
    def check(self, app):
        self.assertFalse([e.message for e in app.exception])
        self.assertFalse([e.value for e in app.error])

    def test_settings_budget_and_delay(self):
        app = panel()
        self.check(app)
        self.assertEqual(app.dataframe[0].value["포착"].tolist()[:2], [9, 12])
        widget(app.selectbox, "확인할 방식").set_value("reserve").run()
        self.assertEqual(app.dataframe[1].value["대상ID"].tolist()[:2], ["R11", "R12"])
        widget(app.number_input, "별도 배정 자리").set_value(4).run()
        self.check(app)
        self.assertEqual(app.dataframe[0].value.iloc[1]["공통 순증"], "비교 보류")
        widget(app.number_input, "회차당 한도(분)").set_value(14).run()
        self.assertEqual(app.dataframe[0].value.iloc[1]["공통 순증"], "+6건")
        app.slider[0].set_value(3).run()
        self.check(app)
        self.assertEqual(widget(app.metric, "미확인").value, "2건")
        self.assertEqual(widget(app.metric, "결과 확정 회차").value, "2 / 3")
        self.assertEqual(len(app.dataframe), 3)
        self.assertEqual(app.dataframe[1].value["확인결과"].tolist()[:2], ["미확인"]*2)

    def test_actual_upload_replay_and_bad_replacement(self):
        raw = SAMPLE.read_bytes()
        study = parse_upload(BytesIO(raw))
        opts = Options(10, 2, 12, 4)
        evidence = evidence_bytes(study, opts, compare(study, opts))
        app = panel()
        app.radio[0].set_value("내 CSV").run()
        self.assertFalse(app.dataframe)
        app.file_uploader(key="review_upload").upload("history.csv", raw, "text/csv").run()
        self.check(app)
        self.assertEqual(app.dataframe[0].value.iloc[1]["공통 순증"], "+3건")
        app.file_uploader(key="review_prior").upload("prior.json", evidence, "application/json").run()
        self.assertTrue(any("일치합니다" in x.value for x in app.success))
        app.slider[0].set_value(3).run()
        self.assertFalse(app.success)
        self.assertTrue(any("기록이 다릅니다" in x.value for x in app.warning))
        app.file_uploader(key="review_upload").set_value(("bad.csv", b"bad,cols\n", "text/csv")).run()
        self.assertFalse(app.exception)
        self.assertTrue(app.error)
        self.assertFalse(app.dataframe)
        self.assertEqual([x.label for x in app.download_button], ["예제 CSV 받기"])

    def test_original_dashboard_and_simulation(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
        self.check(app)
        self.assertEqual([tab.label for tab in app.tabs],
                         ["지도", "분석 결과", "상세 정보", "맞춤 대응 가이드", "점검 명단"])
        self.assertEqual(widget(app.metric, "전체 권역").value, "14개")
        expected = app.dataframe[1].value.sort_values(["통합Risk", "지방청"], ascending=[False, True])
        self.assertEqual(app.dataframe[-1].value["지방청"].tolist(), expected["지방청"].tolist()[:3])
        previous = expected.to_csv(index=False).encode("utf-8-sig")
        app.sidebar.radio[0].set_value("시뮬레이션 모드").run()
        self.check(app)
        widget(app.number_input, "이번 점검 건수").set_value(5).run()
        self.assertEqual(len(app.dataframe[-1].value), 5)
        app.sidebar.radio[0].set_value("점검 우선순위").run()
        widget(app.radio, "자료 선택").set_value("내 CSV").run()
        app.file_uploader(key="review_upload").upload("regions.csv", previous, "text/csv").run()
        self.check(app)
        self.assertNotIn("포착", app.dataframe[0].value)
        self.assertNotIn("결측 자리 확보", app.dataframe[0].value["방식"].tolist())
        self.assertEqual(app.dataframe[1].value["대상ID"].tolist(), expected["지방청"].tolist()[:10])
        app.sidebar.radio[0].set_value("실제 데이터 모드").run()
        app.sidebar.toggle[0].set_value(False).run()
        app.file_uploader(key="exam").upload("invalid.csv", b'PK\x03\x04data', "text/csv").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("바이너리" in item.value for item in app.error))
        self.assertFalse(app.dataframe)


if __name__ == "__main__":
    unittest.main()
