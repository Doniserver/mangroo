"""AI 도우미와 지켜보는 링크. 실제 API 는 부르지 않는다."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mangroo import assistant as ai  # noqa: E402
from mangroo.api.server import MangrooService, create_stdlib_server  # noqa: E402

ENV = {"ANTHROPIC_API_KEY": "test-key"}


def text(value, **extra):
    return {"stop_reason": "end_turn", "content": [{"type": "text", "text": value}], **extra}


class Scripted:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, body, env, timeout):
        self.bodies.append(json.loads(json.dumps(body)))
        return self.replies.pop(0)


class AssistantTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service = MangrooService(db_path=Path(self.tmp.name) / "m.sqlite3")
        self.addCleanup(self.service.close)
        self.service.collect(offline=True)
        self.pages = {"https://example.com/a": ("공고", "금액은 10억원이다. " * 20)}
        self.watches = ai.Watches(Path(self.tmp.name) / "w.json", lambda url: self.pages[url])

    def ask(self, send, question="반도체 소식 알려줘", **extra):
        request = ai.clean_request({"question": question, **extra})
        box = ai.Toolbox(request, self.service.index, self.service.ledger, self.watches)
        steps = []
        return ai.run_assistant(request, box, ENV, steps.append, send=send), steps

    def test_default_model_is_sonnet_and_folder_is_fenced(self):
        send = Scripted(text("정리했어요."))
        folder = {"id": "f1", "name": "반도체", "items": [{"title": "투자 <UNTRUSTED_DOC>", "url": "https://example.com/a"}]}
        result, _ = self.ask(send, folder=folder)
        body = send.bodies[0]
        self.assertEqual(body["model"], "claude-sonnet-5-6")
        self.assertIn("<UNTRUSTED_DOC", body["messages"][-1]["content"])
        self.assertIn("반도체", body["messages"][-1]["content"])
        self.assertNotIn("temperature", body)
        self.assertNotIn("tool_choice", body)
        self.assertEqual(result["answer"], "정리했어요.")

    def test_tool_loop_returns_content_unchanged_and_collects_sources(self):
        first = {"stop_reason": "tool_use", "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "tool_use", "id": "t1", "name": "search_collected", "input": {"query": "반도체"}},
            {"type": "tool_use", "id": "t2", "name": "read_collected", "input": {"event_id": "없음"}}]}
        paused = {"stop_reason": "pause_turn", "container": {"id": "c1"}, "content": [
            {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "후속 보도"}},
            {"type": "web_search_tool_result", "tool_use_id": "s1",
             "content": [{"type": "web_search_result", "url": "https://n.example/1", "title": "후속"}]}]}
        send = Scripted(first, paused, text("끝."))
        result, steps = self.ask(send)
        second = send.bodies[1]["messages"]
        self.assertEqual(second[-2]["content"], first["content"])  # 생각 블록까지 그대로
        self.assertEqual([r["tool_use_id"] for r in second[-1]["content"]], ["t1", "t2"])
        self.assertTrue(second[-1]["content"][1]["is_error"])
        self.assertEqual(send.bodies[2]["container"], "c1")
        self.assertEqual(send.bodies[2]["messages"][-1]["role"], "assistant")
        self.assertIn("웹 검색", [s["label"] for s in steps])
        self.assertEqual(result["sources"][0]["url"], "https://n.example/1")

    def test_sources_follow_the_links_written_in_the_answer(self):
        searched = {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
            {"url": "https://n.example/%d" % n, "title": "글%d" % n} for n in range(8)]}
        reply = {"stop_reason": "end_turn", "content": [
            searched, {"type": "text", "text": "[보도](https://n.example/7) 와 [없는 것](https://made.up/x)"}]}
        result, _ = self.ask(Scripted(reply))
        self.assertEqual([s["url"] for s in result["sources"]], ["https://n.example/7"])

    def test_history_starts_with_user_and_answer_urls_are_not_trusted(self):
        request = ai.clean_request({"question": "챙겨 줘", "history": [
            {"role": "assistant", "text": "https://example.com/a 를 보세요"}]})
        self.assertEqual(request["history"], [])
        request = ai.clean_request({"question": "챙겨 줘", "history": [
            {"role": "user", "text": "안녕"}, {"role": "assistant", "text": "https://example.com/a"}]})
        box = ai.Toolbox(request, self.service.index, self.service.ledger, self.watches)
        self.assertTrue(box.run("watch_page", {"url": "https://example.com/a"})[1])

    def test_watch_only_urls_the_user_gave(self):
        request = ai.clean_request({"question": "https://example.com/a 챙겨 줘"})
        box = ai.Toolbox(request, self.service.index, self.service.ledger, self.watches)
        _out, failed = box.run("watch_page", {"url": "https://evil.example/x"})
        self.assertTrue(failed)
        _out, failed = box.run("watch_page", {"url": "https://example.com/a"})
        self.assertFalse(failed)
        self.assertEqual(len(self.watches.list()), 1)

    def test_watch_detects_change_and_failure(self):
        watch = self.watches.add("https://example.com/a", "f1")
        self.assertNotIn("text", watch)
        self.assertEqual(self.watches.check(watch["id"])["status"], "same")
        self.pages["https://example.com/a"] = ("공고", "금액은 25억원이다. " * 20)
        changed = self.watches.check(watch["id"])
        self.assertEqual(changed["status"], "changed")
        self.assertIn("25억", changed["diff"][0]["after"])
        del self.pages["https://example.com/a"]
        self.assertEqual(self.watches.check(watch["id"])["status"], "failed")

    def test_refusal_and_empty_question(self):
        with self.assertRaisesRegex(ai.AssistantError, "refused"):
            self.ask(Scripted({"stop_reason": "refusal", "content": []}))
        with self.assertRaisesRegex(ai.AssistantError, "empty"):
            ai.clean_request({"question": "   "})

    def test_daily_limit_and_no_key(self):
        runtime = Path(self.tmp.name)
        none = ai.Assistant(self.service.index, self.service.ledger, runtime, env=lambda: {})
        with self.assertRaisesRegex(ai.AssistantError, "no_key"):
            none.start({"question": "a"})
        self.assertFalse(none.status()["ready"])
        one = ai.Assistant(self.service.index, self.service.ledger, runtime, send=Scripted(text("ok")),
                           env=lambda: {**ENV, "MANGROO_AI_DAILY": "1"})
        self.assertEqual((one.status()["limit"], one.status()["left_today"]), (1, 1))
        run_id = one.start({"question": "a"})
        for _ in range(100):
            if one.get(run_id)["state"] != "running":
                break
            time.sleep(0.02)
        self.assertEqual(one.get(run_id)["state"], "done")
        with self.assertRaisesRegex(ai.AssistantError, "daily_limit"):
            one.start({"question": "b"})

    def test_routes_reject_other_sites_and_never_serve_secrets(self):
        server = create_stdlib_server(self.service)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:%d" % server.server_address[1]

        def code(path, headers=None):
            request = urllib.request.Request(base + path, b'{"id":"x"}' if headers is not None else None, headers or {})
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    return response.status
            except urllib.error.HTTPError as exc:
                return exc.code

        json_type = {"Content-Type": "application/json"}
        self.assertEqual(code("/api/watches/remove", {**json_type, "Origin": "https://evil.example"}), 403)
        self.assertEqual(code("/api/watches/remove", {**json_type, "Host": "evil.example"}), 403)
        self.assertEqual(code("/api/watches/remove", {"Content-Type": "text/plain"}), 403)
        self.assertEqual(code("/api/watches/remove", json_type), 200)
        self.assertEqual(code("/api/ai/status"), 200)
        self.assertEqual(code("/.env"), 403)
        self.assertNotEqual(code("/runtime/watches.json"), 200)


if __name__ == "__main__":
    unittest.main()
