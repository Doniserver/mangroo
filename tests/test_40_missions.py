"""구분하기와 후속 확인 임무, 전자공시 도구. 실제 API 는 부르지 않는다."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mangroo import assistant as ai, missions  # noqa: E402
from mangroo.filings import FilingError, Filings, normalize  # noqa: E402

URL = "https://news.example/articles/1"
PAGE = ('<html><head><title>공장에 1조 투자 - 예시일보</title><meta property="og:site_name" content="예시일보">'
        '<meta property="article:published_time" content="2023-12-20T09:00:00+09:00"></head><body><article><p>'
        + "회사가 공장에 1조원을 투자한다고 밝혔다. " * 20 + "</p></article></body></html>").encode()
SORTED = {"is_article": True, "what": "요약", "issue": "", "next": "내년에 정해요", "settled": ["이사회 결정"], "open": ["2025년 완공"], "missing": "",
          "other_view": "다른 시각", "questions": ["2025년에 완공됐나?", "금액이 바뀌었나?", "가동했나?"]}
OLD, NEW = "20231220800236", "20261228800439"


def zipped(name, text):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(name, text)
    return out.getvalue()


class FakeDart:
    def __init__(self):
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        if "corpCode" in url:
            row = "<list><corp_code>%s</corp_code><corp_name>%s</corp_name><stock_code>%s</stock_code></list>"
            return zipped("CORPCODE.xml", "<result>" + row % ("00000001", "예시전자", " ") + row % ("00000002", "예시전자", "123456")
                          + row % ("00000003", "에스케이온", " ") + "</result>")
        if "list.json" in url:
            return json.dumps({"status": "000", "total_page": 1, "list": [
                {"rcept_no": NEW, "rcept_dt": NEW[:8], "report_nm": "[기재정정]신규시설투자등"},
                {"rcept_no": OLD, "rcept_dt": OLD[:8], "report_nm": "신규시설투자등"},
                {"rcept_no": OLD, "rcept_dt": OLD[:8], "report_nm": "분기보고서"}]}).encode()
        return zipped("a.xml", "<doc><p>투자금액 9364억원</p></doc>")


def call(*blocks):
    return {"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "t%d" % n, "name": name, "input": given} for n, (name, given) in enumerate(blocks)]}


class MissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dart = FakeDart()
        self.filings = Filings("secret-key", Path(tmp.name) / "corps.json", self.dart)

    def run_mission(self, payload, *replies, page=PAGE):
        replies, bodies, steps = list(replies), [], []

        def send(body, env, timeout):
            bodies.append(json.loads(json.dumps(body)))
            return replies.pop(0)

        def read(url):
            if page is None:
                raise ValueError("blocked")
            return page, "text/html; charset=utf-8"

        request = ai.clean_request(payload)
        self.box = ai.Toolbox(request, None, None, None, self.filings)
        result = ai.run_assistant(request, self.box, {"ANTHROPIC_API_KEY": "k"}, steps.append, send=send, read=read)
        return result.get("report"), bodies, steps

    def sort(self, *replies, **extra):
        return self.run_mission({"mode": "sort", "url": URL}, *replies, **extra)

    def follow(self, *replies):
        case = {"title": "공장 투자", "url": URL, "date": "2023-12-20", "questions": SORTED["questions"][:2]}
        return self.run_mission({"mode": "follow", "case": case}, *replies)

    def test_sort_uses_page_facts_and_model_chooses_tools(self):
        report, bodies, steps = self.sort(call(("search_filings", {"company": "예시전자", "why": "조건 확인"})),
                                          call(("save_sorted", {**SORTED, "date": "2020-01-01"})))
        self.assertEqual((report["title"], report["outlet"], report["date"]), ("공장에 1조 투자", "예시일보", "2023-12-20"))
        self.assertEqual([s["note"] for s in steps], ["예시일보", "조건 확인"])
        self.assertNotIn("tool_choice", bodies[0])
        self.assertIn("<UNTRUSTED_DOC", bodies[0]["messages"][0]["content"])

    def test_sort_never_reaches_filings_after_the_article(self):
        self.sort(call(("search_filings", {"company": "예시전자", "end": "2026-12-31", "why": ""})), call(("save_sorted", SORTED)))
        self.assertIn("end_de=20231220", self.dart.urls[-1])
        self.assertIn("corp_code=00000002", self.dart.urls[-1])  # 같은 이름이면 상장사
        self.assertTrue(self.box.run("read_filing", {"rcept_no": NEW})[1])
        self.assertFalse(self.box.run("read_filing", {"rcept_no": OLD})[1])

    def test_sort_without_a_known_date_does_not_open_filings(self):
        self.sort(call(("save_sorted", SORTED)), page=None)
        self.assertTrue(self.box.run("search_filings", {"company": "예시전자"})[1])
        self.assertTrue(self.box.run("read_filing", {"rcept_no": OLD})[1])

    def test_follow_starts_at_the_article_and_needs_a_seen_source(self):
        good = "https://dart.fss.or.kr/dsaf001/main.do?rcept_no=" + NEW
        row = {"answer": "바뀌었어요", "then": "1조원", "now": "9364억원", "source": "전자공시", "status": "변경"}
        report, _bodies, _steps = self.follow(
            call(("search_filings", {"company": "예시전자", "start": "2020-01-01", "why": ""}), ("read_filing", {"rcept_no": NEW, "why": ""})),
            call(("save_followup", {"results": [{**row, "number": 1, "url": good}, {**row, "number": 2, "url": "https://made.up/x"}]})))
        self.assertTrue(any("bgn_de=20231220" in u for u in self.dart.urls))
        self.assertEqual([r["status"] for r in report["results"]], ["변경", "확인 필요"])
        self.assertEqual([r["url"] for r in report["results"]], [good, ""])

    def test_missing_answers_become_no_news(self):
        report, _bodies, _steps = self.follow(call(("save_followup", {"results": [{"number": 1, "status": "소식 없음"}]})))
        self.assertEqual([r["status"] for r in report["results"]], ["소식 없음", "소식 없음"])

    def test_plain_text_or_empty_result_is_asked_again(self):
        report, bodies, _steps = self.sort({"stop_reason": "end_turn", "content": [{"type": "text", "text": "정리"}]},
                                           call(("save_sorted", {"what": ""})), call(("save_sorted", SORTED)))
        self.assertEqual(report["kind"], "sort")
        self.assertIn("save_sorted", bodies[1]["messages"][-1]["content"])
        self.assertTrue(bodies[2]["messages"][-1]["content"][0]["is_error"])

    def test_unreadable_page_and_bad_requests(self):
        report, _bodies, _steps = self.sort(call(("save_sorted", {**SORTED, "is_article": False})), page=None)
        self.assertEqual(report["kind"], "unreadable")
        with self.assertRaisesRegex(ai.AssistantError, "bad_url"):
            ai.clean_request({"mode": "sort", "url": "javascript:alert(1)"})
        with self.assertRaisesRegex(ai.AssistantError, "empty"):
            ai.clean_request({"mode": "follow", "case": {"questions": []}})

    def test_summary_is_split_and_empty_parts_are_left_out(self):
        report, _bodies, _steps = self.sort(call(("save_sorted", SORTED)))
        self.assertEqual([p["title"] for p in report["parts"]], ["무슨 일인가요", "앞으로 어떻게 되나요"])
        self.assertEqual(report["summary"], "요약 내년에 정해요")

    def test_answers_keep_only_other_articles_that_were_read(self):
        read, unread = "https://news.example.com/a", "https://news.example.com/b"
        fetched = lambda url: {"type": "web_fetch_tool_result", "content": {"type": "web_fetch_result", "url": url}}
        searched = {"type": "web_search_tool_result", "content": [{"url": read, "title": "진짜 제목 < 경제 < 기사본문 - 예시"}, {"url": unread, "title": "안 읽은 기사"}]}
        row = {"answer": "답이에요", "title": "모델이 쓴 제목", "outlet": "예시", "date": "2023-11-01"}
        final = call(("save_answers", {"results": [{**row, "number": 1, "url": read}, {**row, "number": 2, "url": unread},
                                                   {**row, "number": 3, "url": URL}, {**row, "number": 9, "url": read}, "x"]}))
        final["content"] = [searched, fetched(read), fetched(URL)] + final["content"]
        case = {"title": "공장 투자", "url": URL, "date": "2023-12-20", "questions": SORTED["questions"]}
        report, bodies, _steps = self.run_mission({"mode": "answer", "case": case}, final)
        self.assertEqual([(r["question"], r["url"], r["title"]) for r in report["results"]], [(SORTED["questions"][0], read, "진짜 제목")])
        self.assertIn("궁금한 질문", bodies[0]["messages"][0]["content"])
        report, _bodies, _steps = self.run_mission({"mode": "answer", "case": case}, call(("save_answers", {"results": []})))
        self.assertEqual(report["results"], [])

    def test_quotes_are_shown_only_when_the_article_has_them(self):
        real = "회사가 공장에 1조원을 투자한다고 밝혔다."
        report, _bodies, _steps = self.sort(call(("save_sorted", {
            **SORTED, "settled": [{"text": "투자 발표", "quote": real}, {"text": "지어낸 근거", "quote": "회사가 공장을 닫는다고 밝혔다."}],
            "open": [{"text": "", "quote": real}, {"text": "근거 없음", "quote": ""}]})))
        self.assertEqual(report["settled"], ["투자 발표", "지어낸 근거"])
        self.assertEqual(report["quotes"], {"settled": [real, ""], "open": [""]})
        find = missions.find_quote
        self.assertEqual(find('장관은 "연내  마무리"라고 했다', "앞.\n장관은 “연내 마무리”라고 했다. 뒤."), "장관은 “연내 마무리”라고 했다")
        self.assertLessEqual(len(find("가나다라 " * 80, "가나다라 " * 90)), missions.QUOTE_CHARS + 1)

    def test_pasted_body_is_sorted_without_an_address(self):
        body = "입력 2025.1.7 10:00\n\n" + "회사가 공장에 1조원을 투자한다고 밝혔다. " * 12
        report, bodies, steps = self.run_mission({"mode": "sort", "text": body}, call(("save_sorted", {**SORTED, "title": "공장 투자", "outlet": ""})))
        self.assertRegex(report["url"], r"^text:[0-9a-f]{12}$")
        self.assertEqual((report["title"], report["outlet"], report["date"]), ("공장 투자", "", "2025-01-07"))
        self.assertIn("붙여 넣었다", bodies[0]["messages"][0]["content"])
        self.assertEqual(steps[0]["note"], "붙여 넣은 본문")
        # 폴더에 담고 매일 확인할 때도 그대로 쓸 수 있다
        self.assertEqual(missions.clean_folder({"articles": [report]})["articles"][0]["url"], report["url"])
        self.assertEqual(missions.clean_source("text:<script>"), "")
        _report, bodies, _steps = self.run_mission({"mode": "follow", "case": report}, call(("save_followup", {"results": []})),
                                                   call(("save_followup", {"results": [{"number": 1, "status": "소식 없음"}]})))
        self.assertNotIn("text:", bodies[0]["messages"][0]["content"])
        with self.assertRaisesRegex(ai.AssistantError, "too_short"):
            ai.clean_request({"mode": "sort", "text": "짧은 글"})

    def test_filing_errors_do_not_reveal_the_key(self):
        def broken(url):
            raise OSError(url)
        with self.assertRaises(FilingError) as caught:
            Filings("secret-key", Path("/nonexistent/x.json"), broken).search("예시전자", "20230101", "20231231")
        self.assertNotIn("secret-key", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_names_keywords_and_dates(self):
        self.assertEqual(normalize("SK온(주)"), normalize("에스케이온"))
        self.assertEqual(self.filings.search("SK온", "20230101", "20261231")[0], "에스케이온")
        self.assertEqual(len(self.filings.search("예시전자", "20230101", "20261231", "시설투자")[1]), 2)
        find = lambda html="", text="", url="https://a.b/c": missions.article_date(html, text, url, "2026-12-31")
        self.assertEqual(find('"datePublished": "2024-03-05T01:00"'), "2024-03-05")
        self.assertEqual(find(text="입력 2025.1.7 10:00"), "2025-01-07")
        self.assertEqual(find(url="https://a.b/news/202512301810394059"), "2025-12-30")
        self.assertEqual(find(url="https://a.b/20270101"), "")


if __name__ == "__main__":
    unittest.main()
