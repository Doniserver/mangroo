"""에이전트가 쓰는 전자공시(OpenDART) 조회. 회사 이름과 기간으로 찾고, 원문 글자를 읽는다.

키는 요청 주소에 들어가므로 오류를 밖으로 넘길 때 주소를 담지 않는다.
"""

from __future__ import annotations

import io
import json
import re
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable
from xml.etree import ElementTree

from mangroo.collectors.dart import DART_VIEWER_URL, extract_document_text
from mangroo.collectors.http_gate import reject_zip_bomb

API = "https://opendart.fss.or.kr/api/"
CORP_TTL = 30 * 24 * 3600
MAX_PAGES = 5
MAX_BYTES = 30 * 1024 * 1024
RCEPT_RE = re.compile(r"\d{14}")
# 공시에는 'SK'가 'SK' 또는 '에스케이'로 적힌다. 같은 이름으로 본다.
_ALIASES = (("에스케이", "SK"), ("엘지", "LG"), ("케이티", "KT"), ("씨제이", "CJ"), ("지에스", "GS"),
            ("엘에스", "LS"), ("에이치디", "HD"), ("포스코", "POSCO"))


class FilingError(Exception):
    """에이전트에게 그대로 알려 줄 수 있는 짧은 이유."""


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read(MAX_BYTES)


def normalize(name: str) -> str:
    text = re.sub(r"\(주\)|㈜|주식회사|\s", "", name).upper()
    for korean, latin in _ALIASES:
        text = text.replace(korean, latin)
    return text


class Filings:
    def __init__(self, key: str, cache: Path, download: Callable[[str], bytes] = _download) -> None:
        self.key, self.cache, self.download = key, cache, download

    def _get(self, path: str, **params: Any) -> bytes:
        try:
            return self.download(API + path + "?" + urllib.parse.urlencode({"crtfc_key": self.key, **params}))
        except Exception:
            raise FilingError("전자공시에 연결하지 못했다") from None  # 주소에 키가 있어 원래 오류를 잇지 않는다

    def _corps(self) -> list[list[str]]:
        """[코드, 이름, 종목코드] 목록. 하루에도 거의 바뀌지 않아 한 달 동안 둔다."""
        try:
            if time.time() - self.cache.stat().st_mtime < CORP_TTL:
                return json.loads(self.cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        blob = self._get("corpCode.xml")
        try:
            reject_zip_bomb(blob)
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                root = ElementTree.fromstring(archive.read(archive.namelist()[0]))
        except Exception:
            raise FilingError("회사 목록을 받지 못했다") from None
        rows = [[(node.findtext(tag) or "").strip() for tag in ("corp_code", "corp_name", "stock_code")]
                for node in root.iter("list")]
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        temp = self.cache.with_suffix(".tmp")
        temp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.cache)
        return rows

    def find_company(self, name: str) -> tuple[list[str] | None, list[str]]:
        """(찾은 회사, 비슷한 이름들). 같은 이름이면 상장사를 먼저 고른다."""
        want = normalize(name)
        if not want:
            return None, []
        rows = self._corps()
        exact = [r for r in rows if normalize(r[1]) == want or r[2] == want]
        if exact:
            return max(exact, key=lambda r: bool(r[2])), []
        near = [r for r in rows if want in normalize(r[1])]
        near.sort(key=lambda r: (not r[2], len(r[1])))
        return None, [r[1] for r in near[:6]]

    def search(self, company: str, start: str, end: str, keyword: str = "") -> tuple[str, list[dict[str, str]]]:
        """(회사 이름, 공시 목록). 날짜는 YYYYMMDD. 최신이 앞이다."""
        found, near = self.find_company(company)
        if found is None:
            hint = " 비슷한 이름: " + ", ".join(near) if near else ""
            raise FilingError("그 이름의 회사가 없다." + hint)
        rows: list[dict[str, str]] = []
        for page in range(1, MAX_PAGES + 1):
            try:
                data = json.loads(self._get("list.json", corp_code=found[0], bgn_de=start, end_de=end,
                                            last_reprt_at="N", page_count=100, page_no=page))
            except ValueError:
                raise FilingError("전자공시 응답을 읽지 못했다") from None
            if data.get("status") == "013":  # 자료 없음
                break
            if data.get("status") != "000":
                raise FilingError("전자공시가 요청을 받지 않았다 (" + str(data.get("status"))[:5] + ")")
            for item in data.get("list") or []:
                if RCEPT_RE.fullmatch(str(item.get("rcept_no"))):
                    rows.append({"rcept_no": item["rcept_no"], "date": str(item.get("rcept_dt")),
                                 "title": " ".join(str(item.get("report_nm")).split())})
            if page >= int(data.get("total_page") or 1):
                break
        words = [w for w in re.split(r"[\s,]+", keyword) if w]
        if words:
            rows = [r for r in rows if any(w in r["title"].replace(" ", "") for w in words)]
        return found[1], rows

    def read(self, rcept_no: str) -> str:
        blob = self._get("document.xml", rcept_no=rcept_no)
        try:
            return extract_document_text(blob)
        except Exception:
            raise FilingError("공시 원문을 읽지 못했다") from None


def viewer_url(rcept_no: str) -> str:
    return DART_VIEWER_URL.format(rcept_no=rcept_no)
