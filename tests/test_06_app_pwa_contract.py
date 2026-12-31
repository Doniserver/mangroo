"""Contract tests for briefing_v2 schema, app.html, minimal PWA, and static whitelist."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = APP_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from mangroo.api.server import MangrooService, create_stdlib_server  # noqa: E402


def _get(base: str, path: str) -> tuple[int, str, bytes]:
    req = urllib.request.Request(base + path, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", ""), exc.read()


class TestAppPwaContract(unittest.TestCase):
    def test_briefing_v2_schema_contains_verified_rules(self) -> None:
        schema_path = APP_ROOT / "contracts" / "briefing_v2.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        policy = schema["properties"]["ranking_policy"]["properties"]
        self.assertEqual(policy["edge_flow"]["const"], "old_to_new_superseded_by")
        self.assertEqual(policy["blindspot_mode"]["const"], "cluster_maxsim_2hop")
        self.assertTrue(policy["superseded_masked"]["const"])
        item_props = schema["properties"]["items"]["items"]["properties"]
        self.assertEqual(
            item_props["opposing"]["properties"]["conflict_type"]["enum"],
            ["NONE", "AMENDS", "ATTACK", "UNDERCUT", "OPINION"],
        )
        self.assertIn("provenance_spans", item_props)
        self.assertIn("badges", item_props)
        self.assertIn("match", item_props)

    def test_server_serves_app_and_pwa_files_while_blocking_private_paths(self) -> None:
        service = MangrooService(db_path=Path(tempfile.mkdtemp()) / "pwa.sqlite3")
        server = create_stdlib_server(service, host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            for path, mime_part in (
                ("/app.html", "text/html"),
                ("/manifest.webmanifest", "application/manifest+json"),
                ("/sw.js", "text/javascript"),
                ("/assets/mangroo-icon.svg", "image/svg+xml"),
                ("/assets/qr-pwa.svg", "image/svg+xml"),
            ):
                code, ctype, body = _get(base, path)
                self.assertEqual(code, 200, path)
                self.assertIn(mime_part, ctype, path)
                self.assertTrue(body, path)

            for blocked in ("/.env", "/../.env", "/src/mangroo/config.py", "/runtime/mangroo.sqlite3"):
                code, _ctype, _body = _get(base, blocked)
                self.assertIn(code, (403, 404), blocked)
        finally:
            server.shutdown()
            server.server_close()
            service.close()

    def test_sw_network_first_and_app_persistence_markers(self) -> None:
        sw = (APP_ROOT / "sw.js").read_text(encoding="utf-8")
        self.assertIn("SW_SNAPSHOT_TIMEOUT_MS = 2800", sw)
        self.assertIn("live_snapshot.json", sw)
        self.assertIn("AbortController", sw)
        self.assertIn('cache: "no-store"', sw)

        manifest = json.loads((APP_ROOT / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest["start_url"], "./app.html")
        self.assertEqual(manifest["scope"], "./")

        app_html = (APP_ROOT / "app.html").read_text(encoding="utf-8")
        for token in (
            "mangroo:v1:state",
            "SUPERSEDED_BY",
            "UNDERCUT",
            "ATTACK",
            "AMENDS",
            "OPINION",
            "CAMS",
            "generated_at",
            "./manifest.webmanifest",
            "./sw.js",
            'omni.setAttribute("placeholder", "기사 주소 또는 본문을 붙여 넣으세요")',
            '["vault", "보관함", "folder"]',
        ):
            self.assertIn(token, app_html, token)
        for text in ('["me", "내 계정", "user"]', "./api/me.js", "간편하게 시작하기"):
            self.assertIn(text, app_html)
        # 화면에는 상태를 설명하는 말을 두지 않는다
        for text in ("체험판", "발표 때", "둘러보는 중", "둘러보기만", "혼자 쓰는 중"):
            self.assertNotIn(text, app_html)
        self.assertNotIn("폴더함", app_html)
        self.assertNotIn("뒷소식", app_html)
        # 보관함 폴더는 한 줄 목록과 표지, 두 모양 가운데 고른다
        for text in ("한 줄 목록으로 보기", "표지로 보기"):
            self.assertIn(text, app_html)
        # 새 소식 탭은 위쪽 버튼으로 폴더를 고르고, 제목을 눌러 펼친다
        for text in ("ui13-pick", '"폴더 고르기"', "ui13-row"):
            self.assertIn(text, app_html)
        # 폴더에 담은 기사는 새 화면에서 열고, 뒤로가기로 그 폴더에 돌아온다
        for text in ("openCase(note, folder)", "‹ 뒤로가기", "openFolder(folder)"):
            self.assertIn(text, app_html)
        for old in ("ui12-file", "pref.list", "ui4-list", "이 폴더에 담을 기사", "저장한 답", "이 답 폴더에 저장", "최근 본 글"):
            self.assertNotIn(old, app_html)


if __name__ == "__main__":
    unittest.main()
