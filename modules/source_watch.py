"""Read-only source observations. Never update a score, a CSV or an approved baseline."""
import csv
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import sha256
from io import StringIO
from itertools import combinations
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from lxml import etree, html

ROOT = Path(__file__).resolve().parents[1]
POPULATION = "행정안전부_지역별 연령별 주민등록 인구현황_월간.csv"
SOURCES = {
    "population": "https://jumin.mois.go.kr/ageStatMonth.do",
    "press": "https://www.korea.kr/briefing/pressReleaseList.do",
}
MAX_BYTES = 2 * 1024 * 1024
DEFAULT_TERMS = "인구, 인력, 조달, 공급, 감염병, 의료, 재난, 안전, 한파, 강설, 피해, 복구"
NATIONAL = "0000000000"


def _text(node):
    value = " ".join(node.text_content().split())
    _require(value.isprintable(), "표시할 수 없는 문자가 포함되어 있습니다.")
    return value


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _baseline():
    data = (ROOT / "data" / POPULATION).read_bytes()
    pin = json.loads((ROOT / "docs/SOURCE_BASELINE.json").read_text(encoding="utf-8"))
    digest = sha256(data).hexdigest()
    _require(digest == pin["files"][POPULATION]["sha256"], "보관 인구표의 검토 기준이 달라졌습니다.")
    table = csv.DictReader(StringIO(data.decode("cp949")))
    total, = [name for name in table.fieldnames if name.endswith("_계_총인구수")]
    period = total.split("_")[0]
    old = {}
    for row in table:
        name, code = row["행정구역"].rstrip(")").split("(")
        old[code] = (name.strip(), int(row[total].replace(",", "")),
                     int(row[period + "_남_20~29세"].replace(",", "")))
    return datetime.strptime(period, "%Y년%m월").strftime("%Y-%m"), old, digest


def _month(table):
    headings = [["".join(_text(el).split()) for el in tr.xpath("./th")]
                for tr in table.xpath("./thead/tr")]
    bands = [f"{i}-{i+9}세" for i in range(0, 100, 10)] + ["100세이상"]
    labels = [item for group in "총남여" for item in (group + "인구수", "연령구간인구수", *bands)]
    _require(len(headings) == 3 and len(headings[0]) == 3
             and headings[0][:2] == ["행정기관코드", "행정기관"]
             and headings[1] == ["계", "남", "여"] and headings[2] == labels,
             "월간 인구표의 계·남·여 구분 또는 연령 구간이 달라졌습니다.")
    stamp = headings[0][2]
    _require(re.fullmatch(r"20[0-9]{2}년(?:0?[1-9]|1[0-2])월", stamp), "기준월을 확인하세요.")
    return stamp, datetime.strptime(stamp, "%Y년%m월").strftime("%Y-%m")


def _population(doc):
    tables = doc.xpath('//table[@id="contextTable"]')
    selected = doc.xpath('//select[@name="sltUndefType"]/option[@selected]')
    _require(len(tables) == 1 and len(selected) == 1 and selected[0].get("value") == ""
             and _text(selected[0]) == "전체", "등록 구분이 전체인 행안부 월간 인구표가 필요합니다.")
    stamp, month = _month(tables[0])
    rows = tables[0].xpath("./tbody/tr")
    _require(2 <= len(rows) <= 32, "전국과 시도 단위의 표만 지원합니다.")
    names, values = {}, {}
    for tr in rows:
        cells = tr.xpath("./td")
        _require(len(cells) == 41 and not tr.xpath("./th"), "월간 인구표 열 수가 맞지 않습니다.")
        code, name = map(_text, cells[:2])
        _require(re.fullmatch(r"[0-9]{2}0{8}", code) and re.fullmatch(r"[가-힣]{2,24}", name)
                 and (code == NATIONAL) == (name == "전국"), "시도 코드와 명칭을 확인하세요.")
        _require(code not in names and name not in names.values(), "시도 코드 또는 명칭이 중복됩니다.")
        nums = []
        for i, cell in enumerate(cells[2:]):
            group = "계남여"[i // 13]
            _require("".join(cell.get("title", "").split()) == stamp + "/" + group,
                     "기준월 또는 성별이 다른 수치가 섞였습니다.")
            number = _text(cell)
            _require(re.fullmatch(r"(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2})", number),
                     "빈칸 또는 잘못된 인구수가 있습니다.")
            nums.append(int(number.replace(",", "")))
        _require(nums[0] > 0 and all(nums[j] == nums[j+1] == sum(nums[j+2:j+13])
                                    for j in (0, 13, 26))
                 and all(nums[j] == nums[j+13] + nums[j+26] for j in range(13)),
                 "연령 또는 성별 인구 합계가 맞지 않습니다.")
        names[code], values[code] = name, nums
    sums = [sum(column) for column in zip(*(v for k, v in values.items() if k != NATIONAL))]
    _require(values.get(NATIONAL) == sums, "전국 인구와 시도 합계가 맞지 않습니다.")
    base_month, old, digest = _baseline()
    changes = []
    for code in sorted(values.keys() | old.keys()):
        prior, now = old.get(code), values.get(code)
        status = ("웹에만 있음" if prior is None else "보관표에만 있음" if now is None
                  else "명칭 변경" if prior[0] != names[code] else "비교 가능")
        same = status == "비교 가능"
        changes.append({
            "코드": code, "보관 지역": prior[0] if prior else None, "웹 지역": names.get(code),
            "상태": status, "보관 인구": prior[1] if prior else None, "웹 인구": now[0] if now else None,
            "인구 차이": now[0] - prior[1] if same else None,
            "보관 남성 20대": prior[2] if prior else None, "웹 남성 20대": now[17] if now else None,
            "남성 20대 차이": now[17] - prior[2] if same else None,
        })
    return dict(month=month, baseline_month=base_month, baseline_sha256=digest,
                region_count=len(values)-1, unmatched=sum(r["상태"] != "비교 가능" for r in changes),
                rows=changes)


def _press(doc):
    items = doc.xpath('//div[contains(concat(" ", normalize-space(@class), " "), " list_type ")]/ul/li')
    _require(0 < len(items) <= 100, "정책브리핑 첫 페이지 목록을 확인할 수 없습니다.")
    seen = {}
    for item in items:
        links = item.xpath("./a[@href]")
        _require(len(links) == 1, "보도자료 링크를 확인할 수 없습니다.")
        link = links[0]
        target = urlsplit(urljoin(SOURCES["press"], link.get("href")))
        ids = parse_qs(target.query, keep_blank_values=True, max_num_fields=32).get("newsId", [])
        _require(target.scheme == "https" and target.netloc == "www.korea.kr"
                 and target.path == "/briefing/pressReleaseView.do" and len(ids) == 1
                 and re.fullmatch("[0-9]{9}", ids[0]), "허용한 보도자료 주소 형식과 다릅니다.")
        titles = link.xpath('./span[@class="text"]/strong')
        meta = link.xpath('./span[@class="text"]/span[@class="source"]/span')
        _require(len(titles) == 1 and len(meta) == 2, "제목·날짜·기관 구조가 달라졌습니다.")
        title, day, agency = _text(titles[0]), _text(meta[0]), _text(meta[1])
        _require(0 < len(title) <= 300 and 0 < len(agency) <= 60
                 and re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}", day), "보도자료 표시 항목을 확인하세요.")
        try:
            day = date.fromisoformat(day.replace(".", "-")).isoformat()
        except ValueError as exc:
            raise ValueError("보도자료 발표일을 확인하세요.") from exc
        key = ids[0]
        row = {"발표일": day, "기관": agency, "제목": title,
               "원문": f"https://www.korea.kr/briefing/pressReleaseView.do?newsId={key}"}
        _require(key not in seen or row == seen[key], "같은 보도자료 ID의 내용이 서로 다릅니다.")
        seen[key] = row
    return dict(rows=list(seen.values()), duplicates=len(items)-len(seen))


def keyword_stats(rows, terms=DEFAULT_TERMS):
    """One title counts once per term. Include all unique titles in the denominator."""
    words = list(dict.fromkeys(w.strip().casefold() for w in terms.split(",") if w.strip()))
    _require(1 <= len(words) <= 16 and all(re.fullmatch(r"[\w가-힣][\w가-힣 -]{0,19}", w) for w in words),
             "키워드는 쉼표로 구분해 1~16개, 각 20자 이내로 입력하세요.")
    matched, counts, pairs = [], Counter(), Counter()
    for row in rows:
        hits = [w for w in words if w in row["제목"].casefold()]
        if hits:
            matched.append({**row, "키워드": ", ".join(hits)})
            counts.update(hits)
            pairs.update(combinations(hits, 2))
    together = [{"단어 A": a, "단어 B": b, "동시 등장": n, "전체 제목 비율(%)": round(100*n/len(rows), 2)}
                for (a, b), n in pairs.most_common()]
    return dict(terms=words, matches=matched, counts=dict(counts.most_common()), pairs=together)


def inspect_page(source, data, *, fetched_at=None, terms=DEFAULT_TERMS):
    _require(source in SOURCES, "지원하지 않는 출처입니다.")
    _require(isinstance(data, bytes) and 0 < len(data) <= MAX_BYTES and b"\x00" not in data,
             "2 MiB 이하 UTF-8 HTML 한 개가 필요합니다.")
    try:
        data.decode("utf-8-sig")
        parser = html.HTMLParser(encoding="utf-8", no_network=True, remove_comments=True)
        doc = html.fromstring(data, parser=parser)
    except (UnicodeError, etree.ParserError, etree.XMLSyntaxError) as exc:
        raise ValueError("UTF-8 HTML을 읽지 못했습니다.") from exc
    etree.strip_elements(doc, "script", "style", "template", with_tail=False)
    if source == "population":
        result = _population(doc)
    else:
        result = _press(doc)
        result["keywords"] = keyword_stats(result["rows"], terms)
    return dict(schema="triguard.web-review.v1", source=source, reference_url=SOURCES[source],
                fetched_at=fetched_at, inspected_at=datetime.now(timezone.utc).isoformat(),
                input_sha256=sha256(data).hexdigest(), byte_count=len(data), **result)
