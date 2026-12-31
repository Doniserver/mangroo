"""여러 사람이 여는 링크: 둘러보기 잠금과 카카오, 네이버, 구글 로그인.

평소에는 누구나 준비된 화면만 둘러본다. scripts/gate.py open 으로 풀면 로그인한 사람만 AI 를 쓴다.
비밀번호와 이메일은 받지 않는다. 서비스가 준 회원 번호는 해시로만, 로그인 표시(쿠키)도 해시로만 저장한다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any, Callable, Mapping

from mangroo.assistant import load_env

SESSION, STATE = "mangroo_session", "mangroo_state"
SESSION_SEC, STATE_SEC = 7 * 86400, 600
PROVIDERS: dict[str, dict[str, Any]] = {
    "kakao": {"key": "KAKAO", "auth": "https://kauth.kakao.com/oauth/authorize", "token": "https://kauth.kakao.com/oauth/token",
              "me": "https://kapi.kakao.com/v2/user/me", "extra": {}},
    "naver": {"key": "NAVER_LOGIN", "auth": "https://nid.naver.com/oauth2.0/authorize", "token": "https://nid.naver.com/oauth2.0/token",
              "me": "https://openapi.naver.com/v1/nid/me", "extra": {}},
    "google": {"key": "GOOGLE", "auth": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
               "me": "https://openidconnect.googleapis.com/v1/userinfo", "extra": {"scope": "openid profile"}},
}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, provider TEXT NOT NULL, subject TEXT NOT NULL UNIQUE, name TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires REAL NOT NULL);
"""


class LoginError(ValueError):
    """로그인을 끝내지 못했다."""


def call_json(url: str, form: dict[str, str] | None = None, bearer: str = "") -> dict[str, Any]:
    headers = {"Accept": "application/json", **({"Authorization": "Bearer " + bearer} if bearer else {})}
    body = urllib.parse.urlencode(form).encode() if form is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=10) as response:
        data = json.loads(response.read(200_000))
    if not isinstance(data, dict):
        raise ValueError("unexpected")
    return data


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def read_profile(provider: str, data: dict[str, Any]) -> tuple[str, str]:
    """서비스마다 다른 응답에서 회원 번호와 부를 이름만 꺼낸다."""
    if provider == "kakao":
        profile = (data.get("kakao_account") or {}).get("profile") or data.get("properties") or {}
        subject, name = data.get("id"), profile.get("nickname")
    elif provider == "naver":
        data = data.get("response") or {}
        subject, name = data.get("id"), data.get("nickname") or data.get("name")
    else:
        subject, name = data.get("sub"), data.get("name")
    if not subject:
        raise LoginError("no_id")
    return str(subject), " ".join(str(name or "").split())[:20] or "회원"


class Accounts:
    def __init__(self, runtime: Path, origin: str = "", public: bool = False, call: Callable[..., dict[str, Any]] = call_json,
                 env: Callable[[], dict[str, str]] = load_env) -> None:
        self.runtime, self.origin, self.public, self.call, self.env = runtime, origin.rstrip("/"), public, call, env
        self.path, self.lock = runtime / "accounts.sqlite3", threading.Lock()

    @classmethod
    def from_env(cls, runtime: Path, port: int, environ: Mapping[str, str] = os.environ) -> "Accounts":
        origin = (environ.get("MANGROO_PUBLIC_ORIGIN") or f"http://127.0.0.1:{port}").strip().lower()
        return cls(runtime, origin, environ.get("MANGROO_PUBLIC") == "1")

    # ---- 잠금 ----

    @property
    def gate(self) -> Path:
        return self.runtime / "open"

    def is_open(self) -> bool:
        """발표 때만 푼다. 셸이 없는 서버에서는 MANGROO_OPEN=1 로 푼다."""
        return not self.public or os.environ.get("MANGROO_OPEN") == "1" or self.gate.exists()

    # ---- 저장 ----

    def _run(self, *steps: tuple[str, tuple[Any, ...]]) -> list[tuple[Any, ...]]:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=10)
            try:
                db.executescript(_SCHEMA)
                with db:
                    rows: list[tuple[Any, ...]] = []
                    for sql, values in steps:
                        rows = db.execute(sql, values).fetchall()
                return rows
            finally:
                db.close()

    # ---- 로그인 ----

    def providers(self) -> list[str]:
        """키를 넣어 둔 서비스만 로그인할 수 있다."""
        env = self.env()
        return [name for name, p in PROVIDERS.items() if env.get(p["key"] + "_CLIENT_ID")]

    def _back(self, provider: str) -> str:
        return f"{self.origin}/auth/{provider}/callback"

    def begin(self, provider: str) -> tuple[str, str]:
        """로그인 화면 주소와, 돌아왔을 때 같은 사람인지 확인할 표시."""
        if not (self.public and self.is_open()) or provider not in self.providers():
            raise LoginError("closed")
        p, state = PROVIDERS[provider], secrets.token_urlsafe(24)
        query = {"response_type": "code", "client_id": self.env()[p["key"] + "_CLIENT_ID"], "redirect_uri": self._back(provider),
                 "state": state, **p["extra"]}
        return p["auth"] + "?" + urllib.parse.urlencode(query), state

    def finish(self, provider: str, code: str, state: str, kept: str) -> str:
        """서비스에서 돌아온 사람을 확인하고 로그인 표시를 만든다."""
        if not (self.public and self.is_open()) or provider not in self.providers():
            raise LoginError("closed")
        if not code or not state or not hmac.compare_digest(state.encode(), kept.encode()):
            raise LoginError("bad_state")
        p, env = PROVIDERS[provider], self.env()
        form = {"grant_type": "authorization_code", "client_id": env[p["key"] + "_CLIENT_ID"], "redirect_uri": self._back(provider),
                "code": code, "state": state}
        if env.get(p["key"] + "_CLIENT_SECRET"):
            form["client_secret"] = env[p["key"] + "_CLIENT_SECRET"]
        try:
            token = self.call(p["token"], form=form).get("access_token")
            if not token:
                raise LoginError("no_token")
            subject, name = read_profile(provider, self.call(p["me"], bearer=str(token)))
        except (OSError, ValueError, AttributeError) as exc:   # LoginError 도 ValueError 다
            raise LoginError("provider") from exc
        now, key, session = time.time(), _hash(provider + ":" + subject), secrets.token_urlsafe(32)
        user_id = self._run(
            ("INSERT INTO users VALUES(?,?,?,?,?) ON CONFLICT(subject) DO UPDATE SET name=excluded.name", (secrets.token_hex(8), provider, key, name, now)),
            ("SELECT id FROM users WHERE subject=?", (key,)))[0][0]
        self._run(("DELETE FROM sessions WHERE expires<?", (now,)),
                  ("INSERT INTO sessions VALUES(?,?,?)", (_hash(session), user_id, now + SESSION_SEC)))
        return session

    def cookie(self, name: str, value: str, age: int) -> str:
        return f"{name}={value}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax" + ("; Secure" if self.origin.startswith("https://") else "")

    @staticmethod
    def read_cookie(headers: Any, name: str) -> str:
        try:
            found = SimpleCookie(headers.get("Cookie") or "").get(name)
        except CookieError:
            return ""
        return found.value if found else ""

    def user(self, headers: Any) -> dict[str, str] | None:
        """지금 로그인한 사람. 잠그면 로그인해 둔 사람도 둘러보기로 돌아간다."""
        token = self.read_cookie(headers, SESSION)
        if not self.public or not token or not self.is_open():
            return None
        rows = self._run(("SELECT u.id,u.provider,u.name FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
                          (_hash(token), time.time())))
        return dict(zip(("id", "provider", "name"), rows[0])) if rows else None

    def logout(self, headers: Any) -> None:
        self._run(("DELETE FROM sessions WHERE token=?", (_hash(self.read_cookie(headers, SESSION)),)))

    def delete(self, user_id: str) -> None:
        self._run(("DELETE FROM sessions WHERE user_id=?", (user_id,)), ("DELETE FROM users WHERE id=?", (user_id,)))


class Showcase:
    """둘러보는 사람에게 보여 줄, 미리 정리해 둔 폴더와 새 소식과 대화."""

    def __init__(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.updates = data.get("updates") or {"folders": [], "outlets": [], "hour": 7}
        self.chat = data.get("chat") or []
        self.day = data.get("day") or ""


def me_script(accounts: Accounts, showcase: Showcase, user: dict[str, str] | None) -> str:
    """화면이 그려지기 전에 누가 보고 있는지 알려 준다."""
    me: dict[str, Any] = {"public": accounts.public, "open": accounts.is_open(), "user": user,
                          "providers": accounts.providers() if accounts.public and accounts.is_open() else []}
    if accounts.public and not user:
        me.update(chat=showcase.chat, day=showcase.day)
    raw = json.dumps(me, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return "window.mangrooMe=" + raw + ";"
