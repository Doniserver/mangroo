"""공개 링크: 둘러보기 잠금, 로그인, 사람마다 나눈 자료. 진짜 로그인 서비스와 AI 는 부르지 않는다."""

from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mangroo import accounts as acc  # noqa: E402
from mangroo.api.server import MangrooService, create_stdlib_server  # noqa: E402

KEYS = {name + part: "test-" + name.lower() for name in ("KAKAO", "NAVER_LOGIN", "GOOGLE") for part in ("_CLIENT_ID", "_CLIENT_SECRET")}
PROFILE = {"kakao": lambda c: {"id": int(c), "kakao_account": {"profile": {"nickname": "카카오 " + c}}},
           "naver": lambda c: {"response": {"id": c, "nickname": "네이버 " + c}}, "google": lambda c: {"sub": c, "name": "</script>" + c}}
FOLDER = {"id": "f1", "name": "반도체", "auto": True, "articles": [{"title": "기사", "url": "https://www.hankyung.com/article/1", "date": "2026-12-01"}],
          "backup": {"items": [], "notes": []}}
SHOW = {"day": "2026-12-31", "chat": [{"role": "user", "text": "준비된 질문"}], "updates": {"folders": [{"id": "s1", "name": "준비된 폴더"}], "outlets": [], "hour": 7}}


class PublicLinkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"MANGROO_OPEN": ""})
        patch.start()
        self.addCleanup(patch.stop)
        self.service = MangrooService(db_path=self.dir / "m.sqlite3")
        self.addCleanup(self.service.close)
        (self.dir / "show.json").write_text(json.dumps(SHOW), encoding="utf-8")
        self.calls = []

        def call(url, form=None, bearer=""):
            self.calls.append((url, form))
            if form is not None:
                return {"access_token": form["code"]}
            return next(PROFILE[n](bearer) for n, p in acc.PROVIDERS.items() if p["me"] == url)

        self.accounts = acc.Accounts(self.dir, public=True, call=call, env=lambda: KEYS)
        self.server = create_stdlib_server(self.service, accounts=self.accounts, showcase=acc.Showcase(self.dir / "show.json"))
        self.port = self.server.server_address[1]
        self.accounts.origin = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def go(self, path, body=None, cookie="", **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
        conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, {**headers, "Cookie": cookie})
        res = conn.getresponse()
        return res.status, res.read().decode(), res

    def me(self, cookie=""):
        return json.loads(self.go("/api/me.js", cookie=cookie)[1].removeprefix("window.mangrooMe=").removesuffix(";"))

    def login(self, provider="kakao", code="1"):
        _s, _b, res = self.go("/auth/" + provider)
        state = urllib.parse.parse_qs(urllib.parse.urlparse(res.getheader("Location")).query)["state"][0]
        kept = res.getheader("Set-Cookie").split(";")[0]
        status, _b, res = self.go(f"/auth/{provider}/callback?code={code}&state={state}", cookie=kept)
        self.assertEqual((status, res.getheader("Location")), (302, "/app.html?login=ok"))
        found = [v.split(";")[0] for k, v in res.getheaders() if k == "Set-Cookie" and v.startswith(acc.SESSION)]
        return found[0]

    def test_locked_link_only_shows_prepared_screens(self):
        me = self.me()
        self.assertEqual((me["public"], me["open"], me["user"], me["providers"], me["chat"]), (True, False, None, [], SHOW["chat"]))
        self.assertEqual(json.loads(self.go("/api/updates")[1]), SHOW["updates"])
        self.assertEqual(json.loads(self.go("/api/ai/status")[1]), {"ready": False, "limit": 0, "left_today": 0})
        for path in ("/api/ai/ask", "/api/watches", "/api/updates/folder", "/api/updates/seen", "/api/updates/remove", "/api/account/delete",
                     "/api/collect", "/api/feedback", "/api/xray", "/api/simulate/amendment"):
            status, body, _r = self.go(path, {"question": "안녕", "folder": FOLDER})
            self.assertEqual((status, json.loads(body)), (403, {"error": "locked"}), path)
        self.assertEqual(self.go("/auth/kakao")[2].getheader("Location"), "/app.html?login=closed")
        self.assertEqual(self.go("/")[2].getheader("Location"), "/app.html")
        self.assertFalse((self.dir / "updates.json").exists())
        self.assertFalse((self.dir / "ai_usage.json").exists())
        self.assertEqual(self.calls, [])

    def test_opening_still_needs_login_for_ai(self):
        self.accounts.gate.touch()
        self.assertEqual(self.me()["providers"], ["kakao", "naver", "google"])
        self.assertEqual(json.loads(self.go("/api/ai/ask", {"question": "안녕"})[1]), {"error": "login"})

    def test_each_service_signs_in_and_data_is_kept_apart(self):
        self.accounts.gate.touch()
        one, two = self.login("kakao", "11"), self.login("naver", "11")
        self.assertEqual([self.me(c)["user"]["name"] for c in (one, two)], ["카카오 11", "네이버 11"])
        self.assertNotIn("</script>", self.go("/api/me.js", cookie=self.login("google", "9"))[1])
        self.assertEqual(self.go("/api/updates/folder", {"folder": FOLDER}, one)[0], 200)
        self.assertEqual([f["id"] for f in json.loads(self.go("/api/updates", cookie=one)[1])["folders"]], ["f1"])
        self.assertEqual(json.loads(self.go("/api/updates", cookie=two)[1])["folders"], [])
        self.go("/api/updates/remove", {"id": "f1"}, two)   # 남의 폴더는 번호를 알아도 못 지운다
        self.go("/api/updates/folder", {"folder": {**FOLDER, "name": "내 것"}}, two)
        self.assertEqual(json.loads(self.go("/api/updates", cookie=one)[1])["folders"][0]["name"], "반도체")
        self.assertEqual(self.me(self.login("kakao", "11"))["user"]["id"], self.me(one)["user"]["id"])

    def test_closing_again_turns_everyone_into_a_visitor(self):
        self.accounts.gate.touch()
        cookie = self.login()
        self.accounts.gate.unlink()
        self.assertIsNone(self.me(cookie)["user"])
        self.assertEqual(json.loads(self.go("/api/ai/ask", {"question": "안녕"}, cookie)[1]), {"error": "locked"})
        self.assertFalse(self.server.updates.allowed())

    def test_login_from_another_browser_or_site_is_refused(self):
        self.accounts.gate.touch()
        _s, _b, res = self.go("/auth/kakao")
        state = urllib.parse.parse_qs(urllib.parse.urlparse(res.getheader("Location")).query)["state"][0]
        for cookie in ("", acc.STATE + "=other"):
            self.assertEqual(self.go(f"/auth/kakao/callback?code=1&state={state}", cookie=cookie)[2].getheader("Location"), "/app.html?login=failed")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.go("/api/account/delete", {}, self.login(), Origin="https://evil.example")[0], 403)

    def test_logout_and_leaving(self):
        self.accounts.gate.touch()
        cookie = self.login()
        self.go("/api/updates/folder", {"folder": FOLDER}, cookie)
        raw = b"".join(p.read_bytes() for p in self.dir.glob("accounts.sqlite3*"))
        self.assertNotIn(cookie.split("=")[1].encode(), raw)
        self.assertEqual(self.go("/api/account/logout", {}, cookie)[0], 200)
        self.assertIsNone(self.me(cookie)["user"])
        cookie = self.login()
        self.assertEqual(len(json.loads(self.go("/api/updates", cookie=cookie)[1])["folders"]), 1)
        self.go("/api/account/delete", {}, cookie)
        self.assertIsNone(self.me(cookie)["user"])
        self.assertEqual(json.loads((self.dir / "updates.json").read_text(encoding="utf-8")), {})

    def test_one_person_cannot_use_up_everyones_ai(self):
        from mangroo import assistant as ai
        box = ai.Assistant(self.service.index, self.service.ledger, self.dir, env=lambda: {"ANTHROPIC_API_KEY": "test", "MANGROO_USER_DAILY": "1"},
                           send=lambda *_a, **_k: {"content": [{"type": "text", "text": "답"}], "stop_reason": "end_turn"})
        run = box.start({"question": "a"}, "u1")
        while box.get(run)["state"] == "running":
            time.sleep(0.01)
        with self.assertRaisesRegex(ai.AssistantError, "daily_limit"):
            box.start({"question": "b"}, "u1")
        self.assertEqual((box.status("u1")["left_today"], box.status("u2")["left_today"], box.status()["left_today"]), (0, 1, 49))

    def test_app_on_my_own_computer_needs_no_login(self):
        mine = acc.Accounts(self.dir)
        self.assertTrue(mine.is_open())
        self.assertIsNone(mine.user({"Cookie": acc.SESSION + "=x"}))
        with self.assertRaises(acc.LoginError):
            mine.begin("kakao")

    def test_serving_outside_without_public_mode_is_refused(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import serve
        with mock.patch.dict(os.environ, {"MANGROO_PUBLIC": ""}), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            serve.main(["--host", "0.0.0.0", "--db", str(self.dir / "x.sqlite3")])


if __name__ == "__main__":
    unittest.main()
