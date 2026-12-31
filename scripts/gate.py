#!/usr/bin/env python3
"""공개 링크의 회원가입과 AI 를 발표 때만 푼다. 서버를 다시 켤 필요가 없다.

python3 scripts/gate.py open      회원가입과 AI 허용
python3 scripts/gate.py close     둘러보기만 (평소)
python3 scripts/gate.py status
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mangroo.accounts import Accounts  # noqa: E402
from mangroo.config import DEFAULT_DB_PATH  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("open", "close", "status"))
    ap.add_argument("--db", default=str(DEFAULT_DB_PATH), help="serve.py 에 준 것과 같은 파일")
    args = ap.parse_args(argv)
    accounts = Accounts(Path(args.db).parent, public=True)
    if args.action == "open":
        accounts.gate.parent.mkdir(parents=True, exist_ok=True)
        accounts.gate.touch()
    elif args.action == "close":
        accounts.gate.unlink(missing_ok=True)
    print("회원가입과 AI: " + ("열림" if accounts.is_open() else "잠김 (둘러보기만)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
