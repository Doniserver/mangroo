"""제출 링크: 둘러보기 파일, 서버 확인, 차례 기다리기, 이 맥에서 켜고 끄기. 밖으로 연결하지 않는다."""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import make_site  # noqa: E402
from mangroo import accounts as acc, assistant as ai  # noqa: E402
from mangroo.api.server import MangrooService, create_stdlib_server  # noqa: E402

FAKE = """#!/bin/sh
echo "$@" >> "$0.log"
if [ "$1" = status ]; then echo '{"BackendState": "Running", "Self": {"DNSName": "my-mac.example.ts.net."}}'; fi
if [ "$1" = funnel ] && [ -e "$0.fail" ]; then echo "funnel off"; exit 1; fi
"""


class SubmissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def get(self, port, path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", path)
        res = conn.getresponse()
        return res.status, res.read(), res.headers

    def test_site_is_browse_only(self):
        html = make_site.build()
        self.assertIn('"public": true, "open": false, "user": null', html)
        for text in ("serviceWorker.register(\"./sw.js\")", "./api/me.js", "/api/gate", "/User" + "s/", "sk-ant-", "체험판"):
            self.assertNotIn(text, html)
        joined = make_site.build("https://my-mac.example.ts.net")
        # 준비된 자료만 돌려주는 가짜 fetch 보다 먼저 물어봐야 진짜 서버에 닿는다
        self.assertLess(joined.index("/api/gate"), joined.index("window.fetch = async"))
        for bad in ("http://my-mac.example.ts.net", 'https://a"b', "javascript:1"):
            with self.assertRaises(SystemExit):
                make_site.build(bad)

    def test_committed_site_matches_app(self):
        page = (ROOT / "app" / "index.html").read_text(encoding="utf-8")
        server = page.split("const server = ", 1)[1].split(",", 1)[0].strip('"') if "const server = " in page else ""
        self.assertEqual(page, make_site.build(server), "python3 scripts/make_site.py app 를 다시 실행하세요")

    def test_gate_answer_and_private_files(self):
        service = MangrooService(db_path=self.dir / "m.sqlite3")
        self.addCleanup(service.close)
        accounts = acc.Accounts(self.dir, public=True, env=dict)
        server = create_stdlib_server(service, accounts=accounts)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        for is_open in (False, True):
            accounts.gate.touch() if is_open else None
            status, body, headers = self.get(port, "/api/gate")
            self.assertEqual((status, json.loads(body), headers["Access-Control-Allow-Origin"]), (200, {"open": is_open}, "*"))
        for path in ("/.env", "/runtime/updates.json", "/runtime-public/accounts.sqlite3", "/src/mangroo/accounts.py", "/.git/config",
                     "/assets/../.env", "/assets/%2e%2e/.env", "/assets/..%2f.env", "//.env", "/fixtures/showcase.json", "/scripts/switch.py"):
            self.assertIn(self.get(port, path)[0], (403, 404), path)

    def test_people_wait_in_line(self):
        going, most, let_go = [0], [0], threading.Event()
        lock = threading.Lock()

        def send(body, env, left):
            with lock:
                going[0] += 1
                most[0] = max(most[0], going[0])
            let_go.wait(10)
            with lock:
                going[0] -= 1
            return {"content": [{"type": "text", "text": "답"}], "stop_reason": "end_turn"}

        service = MangrooService(db_path=self.dir / "m.sqlite3")
        self.addCleanup(service.close)
        env = {"ANTHROPIC_API_KEY": "test", "MANGROO_AI_PARALLEL": "3", "MANGROO_USER_DAILY": "4"}
        box = ai.Assistant(service.index, service.ledger, self.dir, send=send, env=lambda: env)
        runs = [box.start({"question": "안녕", "history": []}, f"user{n}") for n in range(8)]
        box.start({"question": "둘째", "history": []}, "user0")
        with self.assertRaisesRegex(ai.AssistantError, "busy"):
            box.start({"question": "셋째", "history": []}, "user0")
        with self.assertRaisesRegex(ai.AssistantError, "busy"):   # 혼자 쓸 때는 예전처럼 두 개까지
            box.start({"question": "안녕", "history": []})
        until = time.time() + 5
        while going[0] < 3 and time.time() < until:
            time.sleep(0.01)
        self.assertTrue(any(s["label"] == "차례 기다리기" for r in runs for s in box.get(r)["steps"]))
        let_go.set()
        until = time.time() + 10
        while any(r["state"] == "running" for r in box.runs.values()) and time.time() < until:
            time.sleep(0.02)
        self.assertEqual({box.get(r)["state"] for r in runs}, {"done"})
        self.assertEqual(most[0], 3)

    def switch(self, action, **env):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "switch.py"), action], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "MANGROO_SWITCH_DIR": str(self.dir / "run"), "MANGROO_SWITCH_PORT": str(self.port),
                                   "MANGROO_TAILSCALE": str(self.tool), "ANTHROPIC_API_KEY": "test", "KAKAO_CLIENT_ID": "test", **env})

    def test_switch_on_and_off(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.tool = self.dir / "tailscale"
        self.tool.write_text(FAKE)
        self.tool.chmod(0o755)
        self.addCleanup(lambda: self.switch("off"))
        fail = self.dir / "tailscale.fail"
        fail.touch()
        failed = self.switch("on")
        self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
        self.assertFalse((self.dir / "run" / "open").exists())   # 연결하지 못하면 열지 않는다
        fail.unlink()
        done = self.switch("on")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(self.get(self.port, "/api/gate")[1]), {"open": True})
        self.assertIn(b"kakao", self.get(self.port, "/api/me.js")[1])
        where = self.get(self.port, "/auth/kakao")[2]["Location"]
        self.assertIn("my-mac.example.ts.net%2Fauth%2Fkakao%2Fcallback", where)
        self.assertIn("켜짐", self.switch("status").stdout)
        self.assertEqual(self.switch("off").returncode, 0)
        self.assertFalse((self.dir / "run" / "open").exists())
        with self.assertRaises(OSError):
            self.get(self.port, "/api/gate")
        self.assertIn("꺼짐", self.switch("status").stdout)
        self.assertIn("funnel --https=443 off", (self.dir / "tailscale.log").read_text())


if __name__ == "__main__":
    unittest.main()
