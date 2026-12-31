#!/usr/bin/env python3
"""Load the offline snapshot when the ledger is empty, then serve the page and API on one origin."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = APP_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from mangroo.accounts import Accounts  # noqa: E402
from mangroo.api.server import MangrooService, create_stdlib_server, is_loopback_host  # noqa: E402
from mangroo.config import DEFAULT_DB_PATH  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Serve MANGROO index.html and /api from the same origin")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(DEFAULT_DB_PATH))
    args = ap.parse_args(argv)

    accounts = Accounts.from_env(Path(args.db).parent, args.port)
    if not accounts.public and not is_loopback_host(args.host):
        ap.error("밖에서 열리게 하려면 MANGROO_PUBLIC=1 을 함께 주세요. 없으면 누구나 내 폴더와 AI 를 쓰게 됩니다.")

    service = MangrooService(db_path=Path(args.db))
    try:
        if service.health()["event_count"] == 0:
            service.collect(offline=True)
        snap_script = APP_ROOT / "scripts" / "export_snapshot.py"
        if not accounts.public:   # 공개 링크는 저장소 파일을 바꾸지 않는다
            subprocess.run(
                [sys.executable, str(snap_script), "--db", args.db],
                check=True,
                cwd=APP_ROOT,
            )
        server = create_stdlib_server(service, host=args.host, port=args.port, accounts=accounts)
        host, port = server.server_address[:2]
        health = service.health()
        print("MANGROO  ·  stdlib")
        print(f"app   http://{host}:{port}/app.html")
        print(f"brief http://{host}:{port}/")
        print(f"events {health['event_count']}  ·  journal {health['journal_mode']}")
        print("snapshot assets/live_snapshot.json")
        print("Ctrl+C 로 중지")
        server.updates.start()
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[serve] stopped")
    finally:
        service.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
