"""언론사 5곳의 RSS 를 모은다. 제목, 주소, 날짜만 남기고 본문과 요약은 저장하지 않는다. AI 는 쓰지 않는다."""

from __future__ import annotations

import datetime as dt
import email.utils
import re
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from xml.etree import ElementTree

from mangroo.collectors.rss import _children_by_name, _field_text, _link_of, _local, _to_plain
from mangroo.security import safe_fetch_bytes

FEEDS = (
    ("한국경제", "hankyung.com", ("https://www.hankyung.com/feed/economy", "https://www.hankyung.com/feed/finance",
                              "https://www.hankyung.com/feed/it", "https://www.hankyung.com/feed/realestate",
                              "https://www.hankyung.com/feed/society", "https://www.hankyung.com/feed/all-news")),
    ("매일경제", "mk.co.kr", ("https://www.mk.co.kr/rss/30100041/", "https://www.mk.co.kr/rss/50100032/",
                          "https://www.mk.co.kr/rss/50200011/", "https://www.mk.co.kr/rss/50300009/",
                          "https://www.mk.co.kr/rss/30000001/")),
    ("아시아경제", "asiae.co.kr", ("https://view.asiae.co.kr/rss/all.htm", "https://view.asiae.co.kr/rss/economy.htm",
                              "https://view.asiae.co.kr/rss/industry-IT.htm", "https://view.asiae.co.kr/rss/stock.htm",
                              "https://view.asiae.co.kr/rss/realestate.htm")),
    ("조선비즈", "biz.chosun.com", ("https://biz.chosun.com/arc/outboundfeeds/rss/?outputType=xml",
                                "https://biz.chosun.com/arc/outboundfeeds/rss/category/industry/?outputType=xml",
                                "https://biz.chosun.com/arc/outboundfeeds/rss/category/it-science/?outputType=xml",
                                "https://biz.chosun.com/arc/outboundfeeds/rss/category/policy/?outputType=xml")),
    ("파이낸셜뉴스", "fnnews.com", ("https://www.fnnews.com/rss/r20/fn_realnews_all.xml",
                              "https://www.fnnews.com/rss/r20/fn_realnews_economy.xml",
                              "https://www.fnnews.com/rss/r20/fn_realnews_industry.xml",
                              "https://www.fnnews.com/rss/r20/fn_realnews_it.xml",
                              "https://www.fnnews.com/rss/r20/fn_realnews_realestate.xml")),
)
KEEP_DAYS = 30
SAME_TITLE = 0.5
KST = dt.timezone(dt.timedelta(hours=9))


def outlet_of(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return next((name for name, domain, _ in FEEDS if host == domain or host.endswith("." + domain)), "")


def parse_date(raw: str) -> str:
    """한국 시각 'YYYY-MM-DDTHH:MM'. 매체마다 조금씩 틀린 표기를 받아 준다. 모르면 빈 글자."""
    text = re.sub(r"^([A-Za-z]{3}),(?=\d)", r"\1, ", raw.strip())   # 'Thu,31 Dec'
    text = re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", text) if "," in text else text   # '+09:00'
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            when = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return ""
    when = when if when.tzinfo else when.replace(tzinfo=KST)
    return when.astimezone(KST).strftime("%Y-%m-%dT%H:%M")


def parse_feed(payload: bytes, outlet: str) -> list[dict[str, str]]:
    rows = []
    for node in ElementTree.fromstring(payload).iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        found = _children_by_name(node)
        title, url = _to_plain(_field_text(found, ("title",)))[:200], _link_of(node, found)
        date = parse_date(_field_text(found, ("pubDate", "published", "updated", "date")))
        if title and date and outlet_of(url) == outlet and re.match(r"https?://[^\s<>\"]+$", url):
            rows.append({"url": url, "outlet": outlet, "title": title, "date": date})
    return rows


# ---- 중복 거르기: 같은 주소, 거의 같은 제목 ----

def _grams(title: str) -> set[str]:
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", title)
    text = re.sub(r"[^0-9A-Za-z가-힣]", "", text).lower() or re.sub(r"\W", "", title).lower()
    return {text[i:i + 2] for i in range(len(text) - 1)} or {text}


def same_story(one: dict[str, Any], two: dict[str, Any]) -> bool:
    """이틀 안에 나온, 제목이 거의 같은 기사. 날짜가 멀면 '심의 시작'과 '심의 결과'처럼 다른 소식일 수 있다."""
    if abs(_day(one["date"]) - _day(two["date"])) > 2:
        return False
    a, b = _grams(one["title"]), _grams(two["title"])
    return 2 * len(a & b) / (len(a) + len(b)) >= SAME_TITLE


def group(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """거의 같은 제목을 한 묶음으로. 먼저 나온 기사가 대표이고 나머지는 same 에 둔다."""
    groups: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["date"]):
        for head in groups:
            if same_story(row, head):
                head["same"].append(row)
                break
        else:
            groups.append({**row, "same": []})
    return groups


def _day(date: str) -> int:
    try:
        return dt.date.fromisoformat(date[:10]).toordinal()
    except ValueError:
        return 0


class News:
    def __init__(self, path: Path, fetch: Callable[..., bytes] = safe_fetch_bytes) -> None:
        self.path, self.fetch = path, fetch
        self.lock = threading.Lock()
        self.polled_at = 0.0

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS news (url TEXT PRIMARY KEY, outlet TEXT, title TEXT, date TEXT, seen REAL)")
        return db

    def _one(self, job: tuple[str, str]) -> list[dict[str, str]]:
        outlet, url = job
        try:   # 앱 이름을 그대로 밝힌다
            return parse_feed(self.fetch(url, timeout=12, headers={"User-Agent": "MANGROO/1.0"}), outlet)
        except Exception as exc:   # 한 곳이 막혀도 나머지는 모은다
            print(f"[rss] {outlet} {type(exc).__name__}", file=sys.stderr)
            return []

    def poll(self) -> int:
        """새로 들어온 기사 수."""
        jobs = [(outlet, url) for outlet, _domain, urls in FEEDS for url in urls]
        with ThreadPoolExecutor(8) as pool:
            rows = [row for part in pool.map(self._one, jobs) for row in part]
        self.polled_at = time.time()
        return self.add(rows)

    def add(self, rows: list[dict[str, str]]) -> int:
        with self.lock:
            db = self._open()
            try:
                before = db.total_changes
                db.executemany("INSERT OR IGNORE INTO news VALUES (?,?,?,?,?)",
                               [(r["url"], r["outlet"], r["title"], r["date"], time.time()) for r in rows])
                added = db.total_changes - before
                db.execute("DELETE FROM news WHERE seen < ?", (time.time() - KEEP_DAYS * 86400,))
                db.commit()
                return added
            finally:
                db.close()

    def search(self, words: list[str], since: str = "", seen_after: float = 0.0, limit: int = 60) -> list[dict[str, str]]:
        """낱말 묶음 가운데 하나라도 맞는 기사. 한 묶음 안의 띄어 쓴 말은 제목에 모두 있어야 한다."""
        wants = [[p.lower() for p in re.split(r"[\s·,/]+", w) if len(p) > 1] for w in words]
        wants = [w for w in wants if w]
        if not wants:
            return []
        with self.lock:
            db = self._open()
            try:
                rows = db.execute("SELECT url, outlet, title, date FROM news WHERE date >= ? AND seen > ? ORDER BY date DESC",
                                  (since, seen_after)).fetchall()
            finally:
                db.close()
        hits = [dict(zip(("url", "outlet", "title", "date"), r)) for r in rows
                if any(all(p in r[2].lower() for p in want) for want in wants)]
        return hits[:limit]
