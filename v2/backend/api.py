import hashlib
import json
import time
import uuid
from typing import Annotated

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .hydrate import ROOT, Rejected, hydrate, validate
from .research import deduplicate, mirror, research
from .synthesize import db, report, synthesize, upgrade_snapshot
from .viz import VIZ_VERSION, visualize

app = FastAPI(title="망루")
app.add_middleware(CORSMiddleware, allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
                   allow_methods=["POST","GET"], allow_headers=["Content-Type"])


class Input(BaseModel):
    input: Annotated[str, Field(min_length=1, max_length=30000)]


class Storm(BaseModel):
    topic: Annotated[str, Field(min_length=1, max_length=180)]
    id: str = ""
    sources: list[dict] = []


class Feedback(BaseModel):
    id: str = ""
    claim: str = ""
    undo: str = ""
    request_id: str = ""


def event(name, payload):
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def cached(key):
    with db() as conn:
        row = conn.execute("SELECT result FROM v2_1 WHERE id=?", (key,)).fetchone()
        if row:
            data = json.loads(row[0])
            if data.get("viz") and data.get("viz_version")!=VIZ_VERSION:
                data = upgrade_snapshot(data)
                conn.execute("UPDATE v2_1 SET result=? WHERE id=? AND result=?", (json.dumps(data,ensure_ascii=False),key,row[0]))
            return data


def stream(value):
    key = hashlib.sha256(("v2_1:"+value).encode()).hexdigest()
    previous = cached(key)
    result = previous if previous and previous.get("viz") else None
    yield event("stage", {"stage":"저장한 분석 열기" if result else "원문 읽기", "input":value})
    if result:
        article, sources, trace = result["article"], result["sources"], result["trace"]
        with db() as conn:
            conn.execute("UPDATE v2_1 SET viewed=? WHERE id=?", (time.time(),key))
    else:
        try:
            if value.lower().startswith(("https://","http://")):
                validate(value)
                if mirror(value):
                    raise Rejected("mirror", "수집·전재 사이트 대신 원 언론사의 기사 주소를 입력해 주세요.")
            article = hydrate(value)
        except Rejected as e:
            yield event("error", {"code":e.code, "message":str(e)})
            return
        sources, trace = research(article)
        sources, removed, _ = deduplicate(sources)
        if not sources or sources[0]["kind"] != "article":
            yield event("error", {"code":"mirror", "message":"원문 주소를 확인해 주세요."})
            return
        trace.append(f"중복·미러 제외 {len(removed)}건")
        trace.insert(0, article["via"])
    yield event("sources", dict(article=article, sources=sources, trace=trace, stage="주장과 근거 대조"))
    if not result:
        result = dict(id=key, input=value, article=article, sources=sources, trace=trace, viz_version=VIZ_VERSION, **synthesize(sources))
        result["viz"] = visualize(result, removed)
        trace.append(result["model"])
        with db() as conn:
            conn.execute("INSERT OR REPLACE INTO v2_1 VALUES(?,?,?)", (key,json.dumps(result,ensure_ascii=False),time.time()))
    yield event("summary", {"summary":result["summary"], "stage":"요약 정리"})
    yield event("analysis", {k:result[k] for k in ("claims","timeline","counter_perspective","wiki_cards","model","viz")})
    yield event("done", result)


@app.post("/api/v2/analyze/stream")
def analyze(body: Input):
    if not body.input.strip():
        raise HTTPException(422, "기사 주소나 본문을 입력해 주세요.")
    return StreamingResponse(stream(body.input.strip()), media_type="text/event-stream",
                             headers={"Cache-Control":"no-store", "X-Accel-Buffering":"no"})


@app.get("/api/v2/history")
def history():
    with db() as conn:
        return [dict(id=k, input=v, title=t) for k,v,t in conn.execute(
            """SELECT id,json_extract(result,'$.input'),json_extract(result,'$.article.title')
            FROM v2_1 ORDER BY viewed DESC LIMIT 30""")]


@app.post("/api/v2/feedback")
def feedback(body: Feedback):
    with db() as conn:
        if body.undo:
            if not conn.execute("DELETE FROM feedback WHERE id=? AND created>=?", (body.undo,time.time()-5)).rowcount:
                raise HTTPException(409, "취소 가능한 시간이 지났습니다.")
            return {"undone":True}
        if not body.claim or not body.id:
            raise HTTPException(422, "판정할 문장이 없습니다.")
        key = body.request_id or uuid.uuid4().hex
        conn.execute("INSERT OR IGNORE INTO feedback VALUES(?,?,?,?)", (key,body.id,body.claim,time.time()))
        return {"id":key}


@app.post("/api/v2/storm")
def storm(body: Storm):
    result = cached(body.id) if body.id else None
    try:
        return report(body.topic.strip(), result["sources"] if result else body.sources)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "조사 주제와 관련 출처를 확인해 주세요.") from None
    except Exception:
        raise HTTPException(503, "심층 조사를 완료하지 못했습니다. 모델 한도와 연결을 확인해 주세요.") from None


dist = ROOT / "v2/web/dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8766)
