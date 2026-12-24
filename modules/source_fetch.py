"""One user-initiated public page request, without login, redirects or link traversal."""
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from modules.source_watch import MAX_BYTES, SOURCES

AGENT = "TriGuardSourceReview"
HEADERS = {"User-Agent": AGENT + "/1.0 (+https://github.com/heechan9/triguard-ai)",
           "Accept-Encoding": "identity"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("출처 주소가 변경되어 자동 이동을 중단했습니다.")


def _read(opener, url, limit, types):
    with opener.open(Request(url, headers=HEADERS), timeout=10) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("정상 응답을 확인하지 못했습니다.")
        if response.headers.get_content_type() not in types or response.headers.get(
                "Content-Encoding", "identity").lower() != "identity":
            raise ValueError("예상한 형식의 문서가 아닙니다.")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("웹 문서 크기가 제한을 넘었습니다.")
        length = response.headers.get("Content-Length")
        if length is not None and str(len(raw)) != length.strip():
            raise ValueError("문서를 온전히 수신하지 못했습니다.")
        return raw


def fetch(source):
    if source not in SOURCES:
        raise ValueError("등록한 공개 출처만 조회할 수 있습니다.")
    url = SOURCES[source]
    opener = build_opener(_NoRedirect())
    try:
        try:
            robots = _read(opener, urljoin(url, "/robots.txt"), 512 * 1024, {"text/plain"})
        except HTTPError as exc:
            exc.close()
            if exc.code not in (404, 410):
                raise
        else:
            rules = RobotFileParser()
            rules.parse(robots.decode("utf-8-sig").splitlines())
            if not rules.can_fetch(AGENT, url):
                raise ValueError("이 출처의 수집 정책에 따라 조회를 중단했습니다.")
        data = _read(opener, url, MAX_BYTES, {"text/html", "application/xhtml+xml"})
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"출처가 HTTP {exc.code}로 응답했습니다. 자동 재시도하지 않습니다.") from exc
    except (OSError, HTTPException, UnicodeError) as exc:
        raise ValueError("공식 사이트에 연결하지 못했습니다. 저장한 HTML도 사용할 수 있습니다.") from exc
    return data, datetime.now(timezone.utc).isoformat()
