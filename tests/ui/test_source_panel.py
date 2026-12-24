"""Exercise Streamlit controls and exported spreadsheet cells without live requests."""
import csv
from io import BytesIO, StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from modules.source_panel import _csv, _excel
from modules.source_watch import inspect_page

SAMPLE = """<div class="list_type"><ul><li>
<a href="/briefing/pressReleaseView.do?newsId=123456789">
<span class="text"><strong>=안전 한파</strong>
<span class="source"><span>2026.12.24</span><span>@기관</span></span></span>
</a></li></ul></div>""".encode()


class SourcePanel(unittest.TestCase):
    @patch("modules.source_panel._live", side_effect=AssertionError("offline"))
    def test_change_terms_and_replace_upload_in_app(self, live):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "app.py"),
                                default_timeout=90).run()
        app.radio(key="tg_nav").set_value("웹 자료 점검").run()
        self.assertFalse(app.metric)
        app.radio(key="watch_target").set_value("press").run()
        app.radio(key="watch_mode").set_value("저장 HTML 열기").run()
        app.file_uploader[0].upload("sample.html", SAMPLE, "text/html").run()
        self.assertFalse(app.exception)
        self.assertEqual([m.value for m in app.metric], ["1건", "1건", "0건"])
        self.assertEqual(app.dataframe[1].value.iloc[0]["동시 등장"], 1)
        self.assertEqual(len(app.download_button), 3)
        app.text_input[0].set_value("물자").run()
        self.assertEqual(app.metric[1].value, "0건")
        self.assertEqual(app.dataframe[-1].value.iloc[0]["제목"], "=안전 한파")
        app.file_uploader[0].set_value(("bad.html", b"<div/>", "text/html")).run()
        self.assertTrue(app.error)
        self.assertFalse(app.exception)
        self.assertFalse(app.dataframe)
        self.assertFalse(app.download_button)
        live.assert_not_called()

    @patch("modules.source_panel._live")
    def test_explicit_refresh_error_clears_previous_output(self, live):
        live.side_effect = [inspect_page("press", SAMPLE, fetched_at="2026-12-24T01:03:00+00:00"),
                            ValueError("HTTP 503")]
        app = AppTest.from_string("from modules.source_panel import source_panel\nsource_panel()",
                                  default_timeout=30).run()
        app.radio(key="watch_target").set_value("press").run()
        live.assert_not_called()
        app.button[0].click().run()
        self.assertTrue(any("10:03:00 KST" in c.value for c in app.caption))
        self.assertEqual(len(app.download_button), 3)
        app.button[0].click().run()
        self.assertIn("HTTP 503", app.error[0].value)
        self.assertFalse(app.exception)
        self.assertFalse(app.download_button)
        self.assertFalse(app.metric)
        self.assertEqual(live.call_count, 2)

    def test_literal_cells_in_exports(self):
        report = inspect_page("press", SAMPLE)
        rows = list(csv.reader(StringIO(_csv(report["rows"]).decode("utf-8-sig"))))
        self.assertEqual(rows[1][1:3], ["'@기관", "'=안전 한파"])
        book = load_workbook(BytesIO(_excel(report)))
        self.assertEqual(book.sheetnames, ["점검표", "검색 결과", "키워드", "동시 등장", "조회 근거"])
        self.assertEqual(book["점검표"]["C2"].value, "=안전 한파")
        self.assertFalse(any(c.data_type == "f" for sheet in book for row in sheet for c in row))


if __name__ == "__main__":
    unittest.main()
