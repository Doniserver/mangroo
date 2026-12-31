#!/usr/bin/env python3
"""지금 앱에 모인 폴더와 새 소식을 둘러보기용 자료(fixtures/showcase.json)로 굳힌다. 대화는 전에 담아 둔 것을 지킨다."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mangroo.accounts import Showcase  # noqa: E402
from mangroo.assistant import Assistant  # noqa: E402
from mangroo.config import DEFAULT_DB_PATH  # noqa: E402
from mangroo.updates import Updates  # noqa: E402


def main() -> int:
    runtime, target = Path(DEFAULT_DB_PATH).parent, ROOT / "fixtures" / "showcase.json"
    body = Updates(runtime / "updates.json", Assistant(None, None, runtime)).public()
    before = Showcase(target)
    old = {n["id"]: n for f in before.updates["folders"] for n in f["backup"].get("notes", [])}
    for folder in body["folders"]:
        folder["state"] = folder["error"] = ""
        folder["finds"] = [{**f, "new": True} for f in folder["finds"]]
        for note in folder["backup"].get("notes", []):
            kept = old.get(note["id"])
            if kept:   # 전에 채워 둔 답과 후속 확인은 지킨다
                note["report"]["answers"] = note["report"].get("answers") or kept["report"].get("answers") or []
                note["follow"] = note.get("follow") or kept.get("follow")
    day = time.strftime("%Y-%m-%d", time.localtime(max((f["checked_at"] for f in body["folders"]), default=time.time())))
    data = {"day": day, "updates": body, "chat": before.chat}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"폴더 {len(body['folders'])}개, 새 소식 {sum(len(f['finds']) for f in body['folders'])}개, 대화 {len(data['chat'])}줄")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
