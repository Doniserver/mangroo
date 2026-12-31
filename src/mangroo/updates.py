"""폴더별 아침 7시 업데이트.

제목 모으기(RSS)와 새 공시 확인은 AI 없이 한다. 새로 볼 것이 있을 때만 에이전트를 한 번 부른다.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from mangroo import missions
from mangroo.assistant import Assistant, AssistantError, Toolbox, filing_day
from mangroo.filings import FilingError, viewer_url
from mangroo.news import FEEDS, group

HOUR = 7
POLL_SECONDS = 3 * 3600
FRESH_SECONDS = 600
WEEK = 7 * 86400
MAX_AUTO = 5       # 자동 업데이트를 켤 수 있는 폴더 수(비용 보호)
MAX_FINDS = 40
MAX_TRIES = 3
BACKUP_CHARS = 300_000
PUBLIC = ("id", "name", "auto", "finds", "checked_at", "error", "backup")


def seven(now: float) -> float:
    """오늘 아침 7시."""
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, HOUR, 0, 0, 0, 0, -1))


class Updates:
    def __init__(self, path: Path, assistant: Assistant, clock: Callable[[], float] = time.time) -> None:
        self.path, self.assistant, self.news, self.clock = path, assistant, assistant.news, clock
        self.lock = threading.RLock()
        self.wake = threading.Condition(self.lock)
        self.queue: list[str] = []
        self.current, self.run_id = "", ""
        self.worker: threading.Thread | None = None
        self.allowed: Callable[[], bool] = lambda: True   # 공개 링크를 잠근 동안에는 자동 확인도 쉰다

    # 공개 링크에서는 폴더 번호 앞에 주인을 붙여 사람마다 나눈다. 혼자 쓸 때는 주인이 없다
    @staticmethod
    def _key(owner: str, folder_id: str) -> str:
        return owner + "/" + folder_id if owner else folder_id

    # ---- 저장 ----

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _change(self, folder_id: str, **values: Any) -> None:
        with self.lock:
            rows = self._load()
            if folder_id in rows:   # 확인하는 동안 지운 폴더를 되살리지 않는다
                rows[folder_id].update(values)
                self._save(rows)

    def _save(self, rows: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)

    def public(self, owner: str = "") -> dict[str, Any]:
        with self.lock:
            folders = []
            for row in self._load().values():
                if not row["id"].startswith(self._key(owner, "")):
                    continue
                view = {k: row[k] for k in PUBLIC}
                view["id"] = row["id"][len(self._key(owner, "")):]
                view["state"] = "running" if row["id"] == self.current else "waiting" if row["id"] in self.queue else ""
                run = self.assistant.get(self.run_id) if view["state"] == "running" else None
                view["steps"] = list(run["steps"]) if run else row.get("steps", []) if not view["state"] else []
                folders.append(view)
            return {"folders": folders, "outlets": [name for name, _domain, _urls in FEEDS], "hour": HOUR}

    def put(self, payload: Any, owner: str = "") -> None:
        """화면의 폴더를 받아 둔다. 자동 업데이트를 켜면 다가오는 아침 7시부터 확인한다."""
        folder = missions.clean_folder(payload)
        if not folder["id"] or not folder["name"]:
            raise AssistantError("bad_folder")
        folder["id"] = self._key(owner, folder["id"])
        backup = payload.get("backup") if isinstance(payload.get("backup"), dict) else {}
        if len(json.dumps(backup, ensure_ascii=False)) > BACKUP_CHARS:
            backup = {}
        with self.lock:
            rows = self._load()
            old = rows.get(folder["id"])
            if old is None and not folder["auto"]:
                return
            if folder["auto"] and not (old and old["auto"]):
                if sum(r["auto"] for r in rows.values()) >= MAX_AUTO:
                    raise AssistantError("too_many_auto")
                if not folder["articles"]:
                    raise AssistantError("no_articles")
            row = old or {"finds": [], "keywords": [], "companies": [], "checked_at": 0, "cursor": 0, "ai_at": 0,
                          "error": "", "tries": 0, "tried_at": 0}
            if old and {a["url"] for a in old["articles"]} != {a["url"] for a in folder["articles"]}:
                row["ai_at"] = 0   # 새로 담은 기사는 다음 확인 때 처음부터 찾아본다
            if folder["auto"] and not (old and old["auto"]):
                row["since"] = self.clock()
            rows[folder["id"]] = {**row, **folder, "backup": backup}
            self._save(rows)

    def remove(self, folder_id: str, owner: str = "") -> None:
        with self.lock:
            rows = self._load()
            rows.pop(self._key(owner, folder_id), None)
            self._save(rows)

    def forget(self, owner: str) -> None:
        with self.lock:
            self._save({k: v for k, v in self._load().items() if not k.startswith(owner + "/")})

    def seen(self, folder_id: str, owner: str = "") -> None:
        folder_id = self._key(owner, folder_id)
        with self.lock:
            row = self._load().get(folder_id)
            if row:
                self._change(folder_id, finds=[{**f, "new": False} for f in row["finds"]])

    # ---- 확인 ----

    def check(self, folder_id: str) -> None:
        with self.lock:
            row = self._load().get(folder_id)
            if row is None or not row["articles"]:
                raise AssistantError("not_found" if row is None else "no_articles")
            if folder_id != self.current and folder_id not in self.queue:
                self.queue.append(folder_id)
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._work, daemon=True)
                self.worker.start()

    def _work(self) -> None:
        while True:
            with self.lock:
                self.run_id = self.current = ""
                self.wake.notify_all()
                if not self.queue:
                    self.worker = None
                    return
                self.current = folder_id = self.queue.pop(0)
            try:
                self._check(folder_id)
            except Exception as exc:
                code = str(exc) if isinstance(exc, AssistantError) else "api_error"
                print(f"[updates] {type(exc).__name__}: {code}", file=sys.stderr)
                row = self._load().get(folder_id) or {"tries": 0}
                self._change(folder_id, error=code, tries=row["tries"] + 1, tried_at=self.clock())

    def wait(self, timeout: float = 30) -> bool:
        with self.lock:
            return self.wake.wait_for(lambda: self.worker is None, timeout)

    def _new_filings(self, row: dict[str, Any], start: str) -> list[dict[str, str]]:
        filings, found = self.assistant.filings(), []
        shown = {f["url"] for f in row["finds"]}
        for company in row["companies"] if filings else []:
            try:
                name, rows = filings.search(company, start.replace("-", ""), time.strftime("%Y%m%d", time.localtime(self.clock())))
            except FilingError:
                continue
            found += [{"url": viewer_url(r["rcept_no"]), "title": r["title"], "outlet": "전자공시 " + name,
                       "date": filing_day(r["date"]), "rcept_no": r["rcept_no"]} for r in rows[:20]]
        return [f for f in found if f["url"] not in shown and f["rcept_no"] not in row.get("rcepts", [])]

    def _check(self, folder_id: str) -> None:
        row = self._load().get(folder_id)
        if row is None:
            return
        if self.clock() - self.news.polled_at > FRESH_SECONDS:
            self.news.poll()
        now = self.clock()
        since = min((a["date"] for a in row["articles"] if a["date"]), default="")
        full = not row["ai_at"] or now - row["ai_at"] > WEEK   # 처음과 일주일에 한 번은 새 제목이 없어도 찾아본다
        used = {x["url"] for x in [*row["articles"], *row["finds"]]} | {s["url"] for f in row["finds"] for s in f["same"]}
        rows = self.news.search(row["keywords"] or [row["name"]], since, 0 if full else row["cursor"])
        rows = [r for r in rows if r["url"] not in used]
        day = time.strftime("%Y-%m-%d", time.localtime(row["checked_at"])) if row["checked_at"] else ""
        filings = self._new_filings(row, max(since, day) or time.strftime("%Y-%m-%d", time.localtime(now - WEEK)))
        done = {"checked_at": now, "cursor": now, "error": "", "tries": 0}
        if not (full or rows or filings):
            self._change(folder_id, **done)
            return
        request = {"mode": "update", "question": "", "history": [], "folder": None, "news": group(rows)[-30:],
                   "case": {"date": since}, "watched": {**row, "checked_day": day},
                   "filings": [f"- {f['date']} {f['outlet']} 접수번호={f['rcept_no']} {f['title']}" for f in filings]}

        def prepare(toolbox: Toolbox) -> None:
            toolbox.seen.update({r["url"]: r for r in [*rows, *filings]})

        ended, outcome = threading.Event(), {}

        def finish(run: dict[str, Any]) -> None:
            outcome.update(run)
            ended.set()

        for _ in range(60):
            try:
                self.run_id = self.assistant.begin(request, prepare, finish)
                break
            except AssistantError as exc:   # 사용자가 다른 일을 시켰으면 기다린다
                if str(exc) != "busy":
                    raise
                time.sleep(5)
        else:
            raise AssistantError("busy")
        ended.wait()
        if outcome["state"] != "done":
            raise AssistantError(outcome["error"] or "api_error")
        report = outcome["result"]["report"]
        with self.lock:
            fresh = self._load().get(folder_id)
            if fresh is None:
                return
            finds = [{**item, "new": True, "found_at": now} for item in report["items"]] + fresh["finds"]
            finds.sort(key=lambda f: f["date"], reverse=True)
            self._change(folder_id, **done, ai_at=now, finds=finds[:MAX_FINDS], keywords=report["keywords"] or fresh["keywords"],
                         companies=report["companies"] or fresh["companies"], steps=outcome["steps"],
                         rcepts=[*fresh.get("rcepts", []), *(f["rcept_no"] for f in filings)][-200:])

    # ---- 시간표 ----

    def due(self) -> list[str]:
        """오늘 아침 7시 확인이 아직인 폴더. 그때 컴퓨터가 꺼져 있었으면 켠 뒤에 나온다."""
        now = self.clock()
        start = seven(now)
        if now < start:
            return []
        ready = []
        for row in self._load().values():
            tries = row["tries"] if row["tried_at"] >= start else 0
            if row["auto"] and row["articles"] and row.get("since", 0) < start and row["checked_at"] < start and tries < MAX_TRIES \
                    and now - row["tried_at"] > 1800 * bool(tries):
                ready.append(row["id"])
        return ready

    def tick(self) -> None:
        if not self.allowed():
            return
        if self.clock() - self.news.polled_at > POLL_SECONDS and any(r["auto"] for r in self._load().values()):
            self.news.poll()
        for folder_id in self.due():
            self.check(folder_id)

    def start(self) -> None:
        def loop() -> None:
            while True:
                try:
                    self.tick()
                except Exception as exc:
                    print(f"[updates] {type(exc).__name__}", file=sys.stderr)
                time.sleep(30)
        threading.Thread(target=loop, daemon=True).start()
