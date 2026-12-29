import json
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from v2.backend import api, hydrate, research, synthesize


class TestNews(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.enterContext(patch.object(synthesize, "RUNTIME", Path(work.name)))
        self.client = TestClient(api.app)

    def test_context(self):
        context = "기상 맑음 기상도 청신호 적신호 흐림 껑충 제자리 11개 10대 반도체 철강"
        self.assertEqual(research.entities(context), ["반도체", "철강"])
        self.assertFalse(research.related("반도체", "대기의 날씨와 강수량", context))
        self.assertTrue(research.related("반도체", "전기 전도성이 있는 소자", context))

    def test_count(self):
        for t in ("11개 업종", "10대 산업"):
            self.assertEqual(synthesize.classify(t), "noise")
        self.assertEqual(synthesize.classify("11개 업종 중 반도체만 맑음으로 예보했다"), "forecast")
        self.assertEqual(synthesize.classify("성능 평가 6위"), "benchmark")

    def test_domain(self):
        self.assertEqual(hydrate.domain("https://m.www.yna.co.kr/x"), "yna.co.kr")
        self.assertEqual(hydrate.tier("https://www.yna.co.kr/x"), "T3")
        self.assertEqual(hydrate.tier("https://opendart.fss.or.kr/"), "T1")
        self.assertEqual(hydrate.tier("https://huggingface.co/"), "T2")

    def test_blocked(self):
        with patch("socket.getaddrinfo") as lookup:
            text = self.client.post("/api/v2/analyze/stream", json={"input":"https://n.news.naver.com/a"}).text
            self.assertIn("naver_paste_guide", text)
            self.assertRaises(hydrate.Rejected, hydrate.hydrate, "https://namu.wiki./a")
            lookup.assert_not_called()
            lookup.return_value = [(0,0,0,"",("127.0.0.1",80))]
            self.assertRaises(hydrate.Rejected, hydrate.hydrate, "https://example.com")

    def test_backoff(self):
        ok = Mock(status_code=200)
        ok.json.return_value = {"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}
        with patch.dict(hydrate.KEYS, GEMINI_API_KEY="test"), patch("time.sleep") as wait, \
                patch("requests.post", side_effect=[Mock(status_code=503),ok]):
            self.assertEqual(synthesize.gemini("test"), "ok")
            wait.assert_called_once_with(1)
        with synthesize.db() as conn:
            self.assertEqual(conn.execute("SELECT calls FROM usage").fetchone()[0], 2)

    def test_no_independent_source(self):
        text = "성능 평가 6위"
        article = hydrate.hydrate(text)
        claim = synthesize.checked_claim(dict(text=text, verdict="사실", evidence_indices=[1,4], quotes=[text,text]), [article])
        self.assertEqual(claim["verdict"], "불확실")
        self.assertFalse(claim["evidence_indices"])

    def test_sse_cache(self):
        with patch.object(api, "research", side_effect=lambda a:([a],[])) as search, patch.dict(hydrate.KEYS, GEMINI_API_KEY=None):
            for _ in range(2):
                r = self.client.post("/api/v2/analyze/stream",json={"input":"성능 평가 6위"})
                self.assertEqual([line[7:] for line in r.text.splitlines() if line.startswith("event:")],
                                 ["stage","sources","summary","analysis","done"])
            search.assert_called_once()
        self.assertEqual(len(self.client.get("/api/v2/history").json()),1)

    def test_group_title_and_block_mirror(self):
        headline = "내년 산업 기상도, 반도체만 맑음…철강·석화 4년째 흐림"
        rows = [hydrate.source("https://www.yna.co.kr/x",headline+" | 연합뉴스","원문"),
                hydrate.source("https://fnnews.com/y",headline+" - 파이낸셜뉴스","전재",kind="cross"),
                hydrate.source("https://collector.com.tr/z","다른 제목","수집",kind="cross"),
                hydrate.source("https://example.org/u","가격 하락과 철강 생산량","독립",kind="cross")]
        kept,removed,mapping = research.deduplicate(rows)
        self.assertEqual(kept,[rows[0],rows[3]])
        self.assertEqual(removed,["fnnews.com","collector.com.tr"])
        self.assertEqual(mapping,{1:1,2:1,4:2})

    def test_claims_and_visual_metadata(self):
        original = hydrate.source("https://www.yna.co.kr/a","반도체 전망 | 연합뉴스",
                                  "박초롱 기자 = 한국반도체산업협회는 수요 증가에 따른 반도체 수출 증가를 전망했다. 철강은 4년째 부진하다.","2026-12-28")
        copy = dict(original,url="https://fnnews.com/b",domain="fnnews.com",title="반도체 전망 - 파이낸셜뉴스")
        external = hydrate.source("https://example.org/x","반도체 설비투자 증가","반도체 수출 수요가 늘었다.","2026-12-27","cross")
        claims = [dict(text=t,nuance=["동일한 비교 기준입니다.","같은 설문을 비교하세요."],
                       verdict="불확실",category="forecast",evidence_indices=[]) for t in ("반도체 수출 29% 전망","철강은 4년째 부진")]
        synthesize.distinct_claims(claims,[original])
        self.assertEqual(len({line for c in claims for line in c["nuance"]}),4)
        data = dict(sources=[original,copy,external],claims=claims,summary={"easy":["비교 [3]"]},
                    trace=[],counter_perspective=None,wiki_cards=[])
        upgraded = synthesize.upgrade_snapshot(data)
        self.assertEqual(upgraded["summary"]["easy"],["비교 [2]"])
        viz = upgraded["viz"]
        self.assertEqual(set(viz),{"warning_poster","source_audit","swimlane","relation_sankey","breakdown_pl","keyword_basket"})
        self.assertEqual(sum(b["count"] for b in viz["warning_poster"]["bands"]),2)
        self.assertEqual(viz["source_audit"]["kpi"],dict(total=3,independent=1,deduped=1,verified_ratio=0))
        self.assertEqual(viz["source_audit"]["rows"][0]["reporter_or_org"],"박초롱")
        self.assertEqual(len(viz["swimlane"]["lanes"]),4)
        self.assertEqual(sum(t["count"] for t in viz["swimlane"]["trend"]),2)
        self.assertTrue(viz["breakdown_pl"]["waterfall"])
        self.assertTrue(viz["keyword_basket"])
        self.assertTrue(viz["relation_sankey"]["links"])
        levels = {n["name"]:["요인","분야","관계자"].index(n["group"]) for n in viz["relation_sankey"]["nodes"]}
        for link in viz["relation_sankey"]["links"]:
            self.assertEqual(levels[link["target"]]-levels[link["source"]],1)
        flow = viz["relation_sankey"]
        self.assertEqual(sum(link["value"] for link in flow["links"]),2)
        self.assertEqual(flow["evidence"][0]["actor"],"한국반도체산업협회")
        self.assertEqual(flow["evidence"][0]["sector"],"반도체")
        self.assertEqual(flow["evidence"][0]["kind"],"영향 서술")
        self.assertIn(flow["evidence"][0]["excerpt"],original["text"])
        self.assertNotIn("example.org",levels)

    def test_disclosure_context_and_stale_viz(self):
        article = hydrate.source("https://yna.co.kr/a","반도체 전망","주요 업종 보고서에 따르면 한국전자는 수출 확대를 전망했다.")
        response = Mock()
        response.json.return_value = {"status":"000","list":[
            dict(corp_name=name,report_nm="주요 사업보고서",rcept_dt="20261228",rcept_no=str(i))
            for i,name in enumerate(["피노","신보2023제15차유동화전문유한회사","한국전자"])]}
        with patch.dict(hydrate.KEYS,OPENDART_API_KEY="test"),patch("requests.get",return_value=response):
            rows = research.dart(article)
        self.assertEqual([r["issuer"] for r in rows],["한국전자"])
        unrelated = hydrate.source("https://dart.fss.or.kr/b","피노 임원ㆍ주요주주특정증권등소유상황보고서","피노",kind="dart")
        data = dict(id="old",input="반도체",article=article,sources=[article,unrelated,*rows],claims=[],
                    summary={"easy":["원문 [1] 관련 [3]"]},trace=["전자공시 2건"],counter_perspective=None,
                    wiki_cards=[],viz={"source_audit":{"deduped_outlets":["fnnews.com"]}})
        with synthesize.db() as conn:
            conn.execute("INSERT INTO v2_1 VALUES(?,?,?)",("old",json.dumps(data),0))
        upgraded = api.cached("old")
        self.assertEqual(upgraded["viz_version"],api.VIZ_VERSION)
        self.assertEqual(api.cached("old"),upgraded)
        self.assertEqual(api.history()[0]["input"],"반도체")
        self.assertEqual(upgraded["sources"],[article,*rows])
        self.assertEqual(upgraded["summary"]["easy"],["원문 [1] 관련 [2]"])
        self.assertEqual(upgraded["viz"]["source_audit"]["kpi"]["total"],3)
        self.assertNotIn("피노",json.dumps(upgraded,ensure_ascii=False))

    def test_distinct_forecast_bands_and_language(self):
        claims=[dict(category="forecast",verdict="불확실",evidence_indices=[],text=t,nuance=lines)
                for t,lines in [("반도체만 2년 연속 호황 전망",["반도체만의 연도별 전망을 살펴보세요."]),
                                ("내년 반도체 수출 6천700억달러 전망",["물량과 단가를 구분하세요.","출하량과 가격을 나누세요."])]]
        article=hydrate.hydrate("반도체 수출 전망")
        result=synthesize.upgrade_snapshot(dict(sources=[article],claims=claims,summary={},trace=[],counter_perspective=None,wiki_cards=[]))
        poster=result["viz"]["warning_poster"]
        self.assertEqual(poster["total_claims"],2)
        self.assertEqual([b["count"] for b in poster["claim_bands"]],[0,2,0,0])
        self.assertNotIn("반도체만의",str(result["claims"]))
        self.assertIn("확정 실적",result["claims"][1]["nuance"][0])
        self.assertIn("출하량",result["claims"][1]["nuance"][1])

    def test_storm_timeout_and_offline_fallback(self):
        rows = [hydrate.hydrate("반도체 수출 전망")]
        body = {"topic":"반도체 수출","sources":rows}
        with patch.dict(hydrate.KEYS,GEMINI_API_KEY="test"), \
                patch.object(synthesize.subprocess,"run",side_effect=subprocess.TimeoutExpired("storm",34)) as runner, \
                patch.object(synthesize,"gemini",side_effect=RuntimeError("quota")):
            first = self.client.post("/api/v2/storm",json=body)
            second = self.client.post("/api/v2/storm",json=body)
        self.assertEqual(first.status_code,200)
        self.assertEqual(first.json(),second.json())
        self.assertEqual(first.json()["mode"],"extractive")
        self.assertIn("[1]",first.json()["markdown"])
        self.assertLess(runner.call_args.kwargs["timeout"],35)
        runner.assert_called_once()

    def test_last_call_reserved_for_fallback(self):
        with patch.object(synthesize,"DAILY_LLM_CALL_CAP",2):
            synthesize.reserve(hold="report")
            synthesize.reserve()
            self.assertRaises(RuntimeError,synthesize.reserve)
            synthesize.reserve(redeem="report")
            self.assertRaises(RuntimeError,synthesize.reserve)
            with synthesize.db() as conn:
                self.assertEqual(conn.execute("SELECT calls FROM usage").fetchone()[0],2)
                self.assertEqual(conn.execute("SELECT count(*) FROM fallback_slots").fetchone()[0],0)

    def test_grouped_report_citations(self):
        rows = [hydrate.hydrate("첫째"),hydrate.hydrate("둘째")]
        intro = "\n".join(synthesize.PERSONAS)
        for citation,mode in [("[1, 2] [99](https://example.org)","multi_perspective_gemini"),
                              ("[1] [2, 3]","extractive"),("[0, 2]","extractive")]:
            with patch.object(synthesize,"gemini",return_value=intro+"\n"+citation):
                self.assertEqual(synthesize.perspective_report("주제",rows,"slot")["mode"],mode)

    def test_sector_and_investment_spelling(self):
        article = hydrate.hydrate("한국반도체산업협회는 설비 투자를 전망했다. 한국자동차모빌리티산업협회는 설비투자를 발표했다.")
        data = api.visualize(dict(sources=[article],claims=[],wiki_cards=[]),[])
        evidence = data["relation_sankey"]["evidence"]
        self.assertEqual([e["sector"] for e in evidence],["반도체","자동차"])
        self.assertEqual({e["cause"] for e in evidence},{"설비투자"})

    def test_storm_error_multiple_perspectives_and_concurrent_storage(self):
        rows = [hydrate.hydrate("기사 내용")]
        markdown = "\n".join(f"## {p}\n기사 내용 [1]" for p in synthesize.PERSONAS)
        with synthesize.db():
            pass
        with patch.dict(hydrate.KEYS,GEMINI_API_KEY="test"),patch.object(synthesize,"bounded_storm",side_effect=RuntimeError()), \
                patch.object(synthesize,"gemini",return_value=markdown), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _:synthesize.report("기사",rows),range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(results[0]["mode"],"multi_perspective_gemini")
        with synthesize.db() as conn:
            persisted = conn.execute("SELECT result FROM reports").fetchall()
        self.assertEqual([json.loads(row[0]) for row in persisted],results[:1])
