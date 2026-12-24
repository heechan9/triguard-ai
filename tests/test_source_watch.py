"""Offline public source checks. All web responses here are synthetic."""
import contextlib
from email.message import Message
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from modules.source_fetch import _NoRedirect, fetch
from modules.source_watch import MAX_BYTES, SOURCES, inspect_page, keyword_stats
from scripts import source_watch


def population():
    bands = [f"{i}-{i+9}세" for i in range(0, 100, 10)] + ["100세 이상"]
    labels = [k for g in "총남여" for k in [g + "인구수", "연령구간인구수"] + bands]
    headers = [["행정기관코드", "행정기관", "2026년 11월"], ["계", "남", "여"], labels]
    head = "".join("<tr>" + "".join(f"<th>{x}</th>" for x in row) + "</tr>" for row in headers)

    def area(code, name, scale):
        cells = f"<td>{code}</td><td>{name}</td>"
        for group, multiplier in zip("계남여", [3, 1, 2]):
            for n in [66, 66, *range(1, 12)]:
                cells += f'<td title="2026년 11월 / {group}">{n*multiplier*scale:,}</td>'
        return "<tr>" + cells + "</tr>"

    rows = (area("0000000000", "전국", 10) + area("1100000000", "서울특별시", 6)
            + area("1200000000", "가상시", 4))
    return ('<select name="sltUndefType"><option value="" selected>전체</option></select>'
            f'<table id="contextTable"><thead>{head}</thead><tbody>{rows}</tbody></table>')


def news(title="안전", key="123456789"):
    return (f'<li><a href="/briefing/pressReleaseView.do?newsId={key}&amp;pageIndex=1">'
            f'<span class="text"><strong>{title}</strong><span class="lead">본문 예시</span>'
            '<span class="source"><span>2026.12.24</span><span>공보실</span></span></span></a></li>')


def press(*items):
    return ('<div class="list_type x"><ul>' + "".join(items) + "</ul></div>").encode()


class Population(unittest.TestCase):
    def test_join_by_code_and_name_only(self):
        raw = population().encode()
        report = inspect_page("population", raw)
        self.assertEqual(report["input_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(report["month"], "2026-11")
        self.assertEqual(report["region_count"], 2)
        rows = {r["코드"]: r for r in report["rows"]}
        self.assertEqual(rows["0000000000"]["웹 인구"], 1980)
        self.assertEqual(rows["1100000000"]["웹 남성 20대"], 18)
        self.assertEqual(rows["1100000000"]["인구 차이"], 1188 - rows["1100000000"]["보관 인구"])
        self.assertEqual(rows["1200000000"]["상태"], "웹에만 있음")
        self.assertEqual(rows["2600000000"]["상태"], "보관표에만 있음")
        for key in ("1200000000", "2600000000"):
            self.assertIsNone(rows[key]["인구 차이"])
            self.assertIsNone(rows[key]["남성 20대 차이"])
        renamed = population().replace("서울특별시", "가상특별시")
        entry = inspect_page("population", renamed.encode())["rows"][1]
        self.assertEqual(entry["상태"], "명칭 변경")
        self.assertIsNone(entry["인구 차이"])

    def test_incomplete_switches_and_bad_arithmetic(self):
        for old, new in [("전체", "거주자"), ("11월", "13월"), ("20-29세", "21-30세"),
                         (" / 남", " / 여"), ("1100000000", "1101000000"),
                         ("1200000000", "1100000000"), ("가상시", "서울특별시"),
                         (">1,980<", ">19,80<"), (">1,980<", ">0<"), (">1,980<", "><")]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                inspect_page("population", population().replace(old, new, 1).encode())

    def test_valid_rows_with_wrong_national_total(self):
        doc = population()
        doc = doc[:doc.rindex("<tr>")] + "</tbody></table>"
        with self.assertRaisesRegex(ValueError, "전국 인구"):
            inspect_page("population", doc.encode())


class Press(unittest.TestCase):
    def test_unique_item_pairs_and_no_body(self):
        item = news("안전 <b>한파</b> 안전<script>본문</script>")
        report = inspect_page("press", press(item, item, news("기타", "987654321")),
                              terms="안전, 한파, 안전, 본문")
        self.assertIsNone(report["fetched_at"])
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(len(report["rows"]), 2)
        self.assertTrue(report["rows"][0]["원문"].endswith("?newsId=123456789"))
        self.assertNotIn("본문", str(report["rows"]))
        stat = report["keywords"]
        self.assertEqual(stat["counts"], {"안전": 1, "한파": 1})
        self.assertEqual(stat["pairs"][0]["전체 제목 비율(%)"], 50)
        self.assertEqual(len(stat["matches"]), 1)
        self.assertFalse(keyword_stats(report["rows"], "공급")["matches"])

    def test_invalid_documents(self):
        for raw in (b"", b"\xff", b" ", b"\0", b"x"*(MAX_BYTES+1), press(),
                    press(news(), news("다른 제목")), press(news("")), press(news("글&#1;")),
                    press(news().replace("12.24", "02.30")), press(news(key="123")),
                    press(news(key="123456789&amp;newsId=123456789")),
                    press(news().replace("/briefing/", "https://other.invalid/briefing/"))):
            with self.assertRaises(ValueError):
                inspect_page("press", raw)

    def test_keyword_limit_and_case(self):
        rows = [{"제목": "AI ai AI"}]
        self.assertEqual(keyword_stats(rows, "ai,AI")["counts"], {"ai": 1})
        for terms in (" , ", ".*", "a"*21, ",".join(str(i) for i in range(17))):
            with self.assertRaises(ValueError):
                keyword_stats(rows, terms)


def response(data, robot=False, mime=None):
    f = io.BytesIO(data)
    f.headers = Message()
    f.headers["Content-Type"] = mime or ("text/plain" if robot else "text/html")
    f.status = 200
    f.geturl = lambda: "https://www.korea.kr/robots.txt" if robot else SOURCES["press"]
    return f


class Requests(unittest.TestCase):
    @patch("modules.source_fetch.build_opener")
    def test_fixed_origin_and_robots_first(self, factory):
        opener = factory.return_value
        raw = press(news())
        opener.open.side_effect = [response(b"User-agent: *\nAllow: /", robot=True), response(raw)]
        data, stamp = fetch("press")
        self.assertEqual(data, raw)
        self.assertTrue(stamp.endswith("+00:00"))
        self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list],
                         ["https://www.korea.kr/robots.txt", SOURCES["press"]])
        with self.assertRaises(ValueError):
            fetch("https://other.invalid")
        factory.assert_called_once()
        with self.assertRaises(ValueError):
            _NoRedirect().redirect_request()

    @patch("modules.source_fetch.build_opener")
    def test_fail_closed_and_no_retry(self, factory):
        opener = factory.return_value
        for result in [response(b"User-agent: *\nDisallow: /briefing/", robot=True),
                       HTTPError("", 403, "Forbidden", {}, None),
                       HTTPError("", 503, "Busy", {}, None), TimeoutError()]:
            opener.open.reset_mock()
            opener.open.side_effect = [result]
            with self.assertRaises(ValueError):
                fetch("press")
            opener.open.assert_called_once()

    @patch("modules.source_fetch.build_opener")
    def test_absent_robots_and_invalid_replies(self, factory):
        truncated = response(b"x")
        truncated.headers["Content-Length"] = "2"
        for reply in [response(b"x", mime="application/json"), response(b"x"*(MAX_BYTES+1)),
                      truncated, response(b"x", robot=True, mime="text/html")]:
            factory.return_value.open.side_effect = [HTTPError("", 404, "Missing", {}, None), reply]
            with self.assertRaises(ValueError):
                fetch("press")


class Command(unittest.TestCase):
    @patch("scripts.source_watch.fetch", side_effect=AssertionError("offline"))
    def test_new_file_only(self, _):
        with tempfile.TemporaryDirectory() as root:
            p, out = Path(root, "sample.html"), Path(root, "report.json")
            p.write_bytes(press(news()))
            argv = ["source_watch", "press", "--html", str(p), "--out", str(out)]
            with patch("sys.argv", argv), contextlib.redirect_stdout(io.StringIO()):
                source_watch.main()
                result = out.read_bytes()
                self.assertIsNone(json.loads(result)["fetched_at"])
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    source_watch.main()
                self.assertEqual(out.read_bytes(), result)
                out.unlink()
                p.write_bytes(b"<p>no data</p>")
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    source_watch.main()
                self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
