"""RSS 모으기, 중복 거르기, 폴더별 아침 7시 업데이트. 인터넷과 실제 API 는 쓰지 않는다."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mangroo import assistant as ai, missions, news, updates, webfetch  # noqa: E402
from mangroo.api import server
from mangroo.filings import viewer_url  # noqa: E402

BASE = "https://www.hankyung.com/article/"
ARTICLE = {"title": "네이버 두나무 합병 심의 시작", "url": BASE + "2026111083041", "date": "2026-11-10",
           "summary": "심의를 시작했다", "settled": ["심의 시작"], "open": ["승인 여부"]}
BAN = {"url": BASE + "2026123008857", "outlet": "한국경제", "title": "공정위, 네이버·두나무 합병 불허", "date": "2026-12-30T12:00"}
TWIN = {"url": "https://www.mk.co.kr/news/stock/1", "outlet": "매일경제", "title": "공정위 네이버 두나무 결합 불허", "date": "2026-12-30T12:10"}
NOON = time.mktime((2026, 12, 31, 12, 0, 0, 0, 0, -1))
ITEM = {"kind": "새 소식", "about": 1, "title": "지어낸 제목", "change": "공정위가 합병을 막았다", "url": BAN["url"],
        "date": "2020-01-01", "same_urls": [TWIN["url"]]}


def feed(date, link=BASE + "1"):
    return (f"<rss><channel><item><title><![CDATA[제목 &quot;하나&quot;]]></title><link>{link}</link>"
            f"<description>본문</description><pubDate>{date}</pubDate></item></channel></rss>").encode()


class NewsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "news.sqlite3"

    def test_odd_dates_become_korean_time(self):
        for raw in ("Thu,31 Dec 2026 05:00:00 +0900", "Thu, 31 Dec 2026 05:00:00 +09:00", "Wed, 30 Dec 2026 20:00:00 +0000",
                    "2026-12-30T20:00:00Z"):
            self.assertEqual(news.parse_date(raw), "2026-12-31T05:00", raw)
        self.assertEqual(news.parse_date("어제"), "")

    def test_feed_keeps_title_link_date_only(self):
        rows = news.parse_feed(feed("Thu,31 Dec 2026 05:00:00 +0900"), "한국경제")
        self.assertEqual(set(rows[0]), {"url", "outlet", "title", "date"})
        self.assertEqual(news.parse_feed(feed("Thu,31 Dec 2026 05:00:00 +0900", "https://evil.example/1"), "한국경제"), [])

    def test_one_blocked_outlet_does_not_stop_the_rest(self):
        def fetch(url, **_):
            if "mk.co.kr" in url:
                raise OSError("403")
            return feed("Thu, 31 Dec 2026 05:00:00 +0900")
        box = news.News(self.path, fetch)
        self.assertEqual(box.poll(), 1)
        self.assertEqual(box.poll(), 0)

    def test_search_needs_every_word_of_a_phrase(self):
        box = news.News(self.path)
        box.add([BAN, TWIN])
        self.assertEqual(len(box.search(["두나무 합병"])), 1)
        self.assertEqual(len(box.search(["두나무"])), 2)
        self.assertEqual(box.search(["두나무"], since="2026-12-31"), [])
        self.assertEqual(box.search([" "]), [])

    def test_same_story_is_grouped_and_other_story_is_not(self):
        other = {**BAN, "url": BASE + "9", "title": "네이버, 두나무 투자자 손실 분석"}
        groups = news.group([TWIN, BAN, other])
        self.assertEqual([(g["url"], len(g["same"])) for g in groups], [(BAN["url"], 1), (other["url"], 0)])


    def test_picture_title_is_not_the_page_title(self):
        page = "<title>진짜 제목</title><body><svg><title>유튜브</title></svg><title>둘째</title><p>본문</p>".encode()
        self.assertEqual(webfetch.extract(page, "text/html; charset=utf-8")[0], "진짜 제목")


class FinishTest(unittest.TestCase):
    folder = {"articles": [ARTICLE], "finds": []}

    def finish(self, *items, folder=None, read=(), known=None):
        known = known or {r["url"]: r for r in (BAN, TWIN)}
        return missions.finish_update({"items": list(items), "keywords": ["두나무", "x"], "companies": []},
                                      folder or self.folder, known, set(read), "2026-12-31")

    def test_feed_facts_win_over_model_words(self):
        item = self.finish(ITEM)["items"][0]
        self.assertEqual((item["title"], item["date"], item["outlet"]), (BAN["title"], "2026-12-30", "한국경제"))
        self.assertEqual([s["outlet"] for s in item["same"]], ["매일경제"])

    def test_duplicates_and_unknown_links_are_dropped(self):
        twin = {**ITEM, "url": TWIN["url"]}
        self.assertEqual(len(self.finish(ITEM, twin, ITEM)["items"]), 1)
        self.assertEqual(self.finish({**ITEM, "url": "https://made.up/1"})["items"], [])
        shown = {"articles": [ARTICLE], "finds": self.finish(ITEM)["items"]}
        self.assertEqual(self.finish(ITEM, twin, folder=shown)["items"], [])

    def test_changed_needs_a_page_that_was_read(self):
        changed = {**ITEM, "kind": "달라진 내용", "before": "심의 중", "after": "불허"}
        self.assertEqual(self.finish(changed)["items"][0]["kind"], "새 소식")
        self.assertEqual(self.finish(changed, read=[BAN["url"]])["items"][0]["after"], "불허")

    def test_older_than_the_article_is_dropped(self):
        self.assertEqual(self.finish(ITEM, known={BAN["url"]: {**BAN, "date": "2026-11-01"}})["items"], [])

    def test_corrected_filings_with_one_title_both_stay(self):
        rows = {viewer_url(n): {"title": "[기재정정]신규시설투자등", "outlet": "전자공시", "date": d}
                for n, d in (("20261201000001", "2026-12-01"), ("20261228000001", "2026-12-28"))}
        self.assertEqual(len(self.finish(*({**ITEM, "url": u, "same_urls": []} for u in rows), known=rows)["items"]), 2)


class UpdatesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now, self.bodies, self.reply = NOON, [], [ITEM]
        self.box = ai.Assistant(None, None, Path(tmp.name), send=self.send, env=lambda: {"ANTHROPIC_API_KEY": "k"})
        self.box.news.fetch = lambda url, **_: b"<rss/>"
        self.box.news.add([BAN, TWIN])
        self.up = updates.Updates(Path(tmp.name) / "updates.json", self.box, clock=lambda: self.now)

    def send(self, body, env, timeout):
        self.bodies.append(json.loads(json.dumps(body)))
        if self.reply is None:
            raise ai.AssistantError("network")
        return {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t", "name": "save_updates", "input": {
            "items": self.reply, "keywords": ["두나무"], "companies": []}}]}

    def put(self, **extra):
        self.now -= 86400   # 어제 켜 둔 폴더의 오늘 확인
        self.up.put({"id": "f1", "name": "두나무", "auto": True, "articles": [ARTICLE], **extra})
        self.now += 86400
        self.up.check("f1")
        self.assertTrue(self.up.wait())
        return self.up.public()["folders"][0]

    def test_check_finds_news_once_and_hides_what_was_shown(self):
        folder = self.put()
        self.assertEqual([f["title"] for f in folder["finds"]], [BAN["title"]])
        self.assertTrue(folder["finds"][0]["new"])
        self.assertIn(TWIN["title"], self.bodies[0]["messages"][0]["content"])
        self.up.seen("f1")
        self.assertFalse(self.up.public()["folders"][0]["finds"][0]["new"])
        self.assertEqual(len(self.bodies), 1)

    def test_turning_on_waits_for_the_next_seven_oclock(self):
        self.up.put({"id": "f1", "name": "두나무", "auto": True, "articles": [ARTICLE]})
        self.up.tick()
        self.assertTrue(self.up.wait())
        self.assertEqual((self.bodies, self.up.public()["folders"][0]["state"]), ([], ""))
        self.now = updates.seven(self.now) + 86400
        self.assertEqual(self.up.due(), ["f1"])
        self.assertNotIn("/api/updates/check", server.AI_POSTS)   # 화면에서 바로 확인시키는 길은 없다

    def test_nothing_new_means_no_ai_call(self):
        self.put()
        self.now += 86400
        self.up.tick()
        self.assertTrue(self.up.wait())
        self.assertEqual(len(self.bodies), 1)
        self.assertEqual(self.up.public()["folders"][0]["checked_at"], self.now)
        self.now += 8 * 86400   # 일주일에 한 번은 새 제목이 없어도 찾아본다
        self.up.tick()
        self.assertTrue(self.up.wait())
        self.assertEqual(len(self.bodies), 2)

    def test_seven_oclock_and_catch_up(self):
        self.put()
        day = 86400
        self.now = NOON + day - 5.5 * 3600   # 다음 날 6:30
        self.assertEqual(self.up.due(), [])
        self.now += 1800
        self.assertEqual(self.up.due(), ["f1"])
        self.now += 9 * 3600   # 7시에 꺼져 있었어도 나중에 한다
        self.assertEqual(self.up.due(), ["f1"])

    def test_failure_is_told_and_retried_only_three_times(self):
        self.reply = None
        self.assertEqual(self.put()["error"], "network")
        self.assertEqual(self.up.due(), [])
        for _ in range(4):
            self.now += 1900
            self.up.tick()
            self.assertTrue(self.up.wait())
        self.assertEqual(len(self.bodies), 3)

    def test_off_folder_is_left_alone_and_removed_folder_stays_gone(self):
        self.up.put({"id": "f2", "name": "꺼둠", "auto": False, "articles": [ARTICLE]})
        self.assertEqual(self.up.public()["folders"], [])
        self.put()
        self.up.put({"id": "f1", "name": "두나무", "auto": False, "articles": [ARTICLE]})
        self.now += 86400
        self.assertEqual(self.up.due(), [])
        self.assertEqual(len(self.up.public()["folders"][0]["finds"]), 1)
        self.up.remove("f1")
        self.up._change("f1", error="x")
        self.assertEqual(self.up.public()["folders"], [])

    def test_limits(self):
        with self.assertRaisesRegex(ai.AssistantError, "no_articles"):
            self.up.put({"id": "e", "name": "빈 폴더", "auto": True, "articles": []})
        self.up.check = lambda _id: None
        for n in range(updates.MAX_AUTO):
            self.up.put({"id": f"a{n}", "name": "폴더", "auto": True, "articles": [ARTICLE]})
        with self.assertRaisesRegex(ai.AssistantError, "too_many_auto"):
            self.up.put({"id": "z", "name": "폴더", "auto": True, "articles": [ARTICLE]})

    def test_screen_cannot_ask_for_an_update_mission_directly(self):
        self.assertEqual(ai.clean_request({"mode": "update", "question": "안녕"})["mode"], "ask")


if __name__ == "__main__":
    unittest.main()
