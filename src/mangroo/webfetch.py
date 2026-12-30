"""사용자가 준 주소를 안전하게 읽어 본문 글자만 남긴다.

연결하는 순간에 주소를 풀어 확인한 IP 로만 접속한다(확인 뒤 DNS 가 바뀌는 우회 차단).
"""

from __future__ import annotations

import http.client
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from mangroo.security import (
    SSRFBlockedError,
    _assert_global_ip,
    _SafeRedirectHandler,
    sanitize_untrusted_text,
    validate_url,
)

PAGE_TIMEOUT_SEC = 8.0
PAGE_MAX_BYTES = 3 * 1024 * 1024
TEXT_MAX_CHARS = 20_000
_PORTS = (80, 443)


def connect_checked(host: str, port: int, timeout: float) -> socket.socket:
    if port not in _PORTS:
        raise SSRFBlockedError(f"Blocked port {port}")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"DNS resolution failed for host '{host}'") from exc
    if not infos:
        raise SSRFBlockedError(f"No IP addresses resolved for host '{host}'")
    for info in infos:  # 하나라도 내부 주소면 접속하지 않는다.
        _assert_global_ip(info[4][0], host)
    error: OSError | None = None
    for family, kind, proto, _name, address in infos:
        sock = socket.socket(family, kind, proto)
        sock.settimeout(timeout)
        try:
            sock.connect(address)
            return sock
        except OSError as exc:
            sock.close()
            error = exc
    raise error or OSError("connect failed")


class _Connection(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = connect_checked(self.host, self.port, self.timeout)


class _SecureConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        sock = connect_checked(self.host, self.port, self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


class _Handler(urllib.request.HTTPHandler):
    def http_open(self, req):  # type: ignore[override]
        return self.do_open(_Connection, req)


class _SecureHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):  # type: ignore[override]
        return self.do_open(_SecureConnection, req)


def fetch_page(url: str) -> tuple[bytes, str]:
    """(본문 바이트, Content-Type). 웹페이지와 일반 글만 받는다."""
    safe = validate_url(url, resolve_dns=False)
    # 환경의 프록시를 쓰면 IP 확인을 건너뛰게 되므로 끈다.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _Handler(), _SecureHandler(), _SafeRedirectHandler(resolve_dns=False)
    )
    request = urllib.request.Request(safe, headers={"User-Agent": "MANGROO/1.0", "Accept": "text/html,text/plain"})
    deadline = time.monotonic() + PAGE_TIMEOUT_SEC * 2
    with opener.open(request, timeout=PAGE_TIMEOUT_SEC) as response:
        content_type = response.headers.get("Content-Type") or ""
        kind = content_type.split(";", 1)[0].strip().lower()
        if kind and kind not in ("text/html", "text/plain", "application/xhtml+xml"):
            raise ValueError("unsupported content type")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = response.read1(16384)
            if not chunk:
                break
            total += len(chunk)
            if total > PAGE_MAX_BYTES or time.monotonic() > deadline:
                raise ValueError("page too large or too slow")
            chunks.append(chunk)
    return b"".join(chunks), content_type


_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form", "select", "button"}
_BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol", "dd", "dt"}
_MAIN = {"main", "article"}
# 내용과 상관없이 볼 때마다 달라지는 줄
_NOISE_RE = re.compile(r"^(조회\s*수?|방문자\s*수?|오늘\s*방문|hits?|views?)\s*[:：]?\s*[\d,]+\s*(회|명)?$", re.IGNORECASE)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title, self.parts, self.main = "", [], []
        self.links, self.main_links = [], []
        self._href, self._label = "", []
        self._skip = self._main = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs) -> None:
        if tag in _SKIP:
            self._skip += 1
        elif tag in _MAIN:
            self._main += 1
        elif tag == "title" and not self._skip and not self.title:   # 그림(svg) 안의 title 은 제목이 아니다
            self._in_title = True
        if tag == "a" and not self._skip:
            self._href, self._label = dict(attrs).get("href") or "", []
        if tag in _BLOCK:
            self._add("\n")

    def handle_endtag(self, tag) -> None:
        if tag == "a" and self._href:
            found = (" ".join("".join(self._label).split())[:100], self._href)
            self.links.append(found)
            if self._main:
                self.main_links.append(found)
            self._href = ""
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _MAIN:
            self._main = max(0, self._main - 1)
        elif tag == "title":
            self._in_title = False
        if tag in _BLOCK:
            self._add("\n")

    def handle_data(self, data) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            if self._href:
                self._label.append(data)
            self._add(data)

    def _add(self, data: str) -> None:
        self.parts.append(data)
        if self._main:
            self.main.append(data)


def _decode(body: bytes, content_type: str) -> str:
    found = re.search(r"charset=[\"']?([\w-]+)", content_type) or re.search(
        r"charset=[\"']?\s*([\w-]+)", body[:4096].decode("ascii", "ignore")
    )
    names = [found.group(1)] if found else []
    for name in [*names, "utf-8", "cp949"]:
        if name.lower() in ("euc-kr", "ks_c_5601-1987"):
            name = "cp949"
        try:
            return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", "replace")


def clean_lines(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.split("\n"))
    kept = "\n".join(line for line in lines if line and not _NOISE_RE.match(line))
    return sanitize_untrusted_text(kept)[:TEXT_MAX_CHARS]


def extract(body: bytes, content_type: str) -> tuple[str, str]:
    """(제목, 본문). 메뉴·광고 스크립트·바닥글은 버린다."""
    text = _decode(body, content_type)
    if content_type.split(";", 1)[0].strip().lower() == "text/plain":
        return "", clean_lines(text)
    parser = _Text()
    parser.feed(text)
    parser.close()
    main = clean_lines("".join(parser.main))
    title = " ".join(sanitize_untrusted_text(parser.title).split())[:200]
    return title, main if len(main) >= 200 else clean_lines("".join(parser.parts))


def extract_links(body: bytes, content_type: str, base_url: str) -> list[tuple[str, str]]:
    """본문에 있는 (이름, 주소). 메뉴·바닥글 링크와 같은 페이지 안 이동은 뺀다."""
    if content_type.split(";", 1)[0].strip().lower() == "text/plain":
        return []
    parser = _Text()
    parser.feed(_decode(body, content_type))
    parser.close()
    found: dict[str, str] = {}
    for label, href in parser.main_links or parser.links:
        url = urllib.parse.urldefrag(urllib.parse.urljoin(base_url, href.strip()))[0]
        if label and url.lower().startswith(("http://", "https://")) and len(url) <= 2000 and url != base_url:
            found.setdefault(url, sanitize_untrusted_text(label))
    return [(label, url) for url, label in found.items()]
