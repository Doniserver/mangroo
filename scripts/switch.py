#!/usr/bin/env python3
"""이 맥을 서버로 켜고 끈다. 이 맥에서만 할 수 있고, 웹 화면에는 켜는 기능이 없다.

    python3 scripts/switch.py on       제출한 링크에서 회원가입과 AI 가 된다
    python3 scripts/switch.py off      바로 잠그고 연결을 끊는다
    python3 scripts/switch.py status
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mangroo.accounts import Accounts  # noqa: E402
from mangroo.assistant import load_env  # noqa: E402

PORT = int(os.environ.get("MANGROO_SWITCH_PORT") or 8786)
RUNTIME = Path(os.environ.get("MANGROO_SWITCH_DIR") or ROOT / "runtime-public")
PID = RUNTIME / "server.pid"
# 켜 둔 동안의 상한. 혼자 쓸 때의 .env 값과 따로 둔다
LIMITS = {"MANGROO_USER_DAILY": "4", "MANGROO_AI_DAILY": "120", "MANGROO_AI_PARALLEL": "10"}


class Stop(Exception):
    """켜지 못한 까닭."""


def accounts() -> Accounts:
    return Accounts(RUNTIME, public=True)


def tailscale(*args: str, timeout: float = 30) -> subprocess.CompletedProcess[str]:
    tool = next((t for t in (os.environ.get("MANGROO_TAILSCALE"), shutil.which("tailscale"), "/opt/homebrew/bin/tailscale",
                             "/Applications/Tailscale.app/Contents/MacOS/Tailscale") if t and Path(t).exists()), None)
    if not tool:
        raise Stop("Tailscale 이 아직 없습니다. 설치하고 로그인한 뒤 다시 켜 주세요.")
    try:
        return subprocess.run([tool, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        said = exc.stdout.decode() if isinstance(exc.stdout, bytes) else exc.stdout or ""
        raise Stop("Tailscale 이 답하지 않습니다. " + said.strip()) from exc


def address() -> str:
    try:
        state = json.loads(tailscale("status", "--json").stdout)
        name = state["Self"]["DNSName"].rstrip(".").lower()
    except (ValueError, KeyError, TypeError) as exc:
        raise Stop("Tailscale 에 로그인되어 있지 않습니다.") from exc
    if state.get("BackendState") != "Running" or not name:
        raise Stop("Tailscale 이 꺼져 있습니다. 메뉴 막대에서 켜 주세요.")
    return "https://" + name


def server_pid() -> int:
    """우리가 켠 서버만 찾는다. 번호가 다른 프로그램에 넘어갔으면 건드리지 않는다."""
    try:
        pid = int(PID.read_text())
        command = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    except (OSError, ValueError):
        return 0
    return pid if "serve.py" in command and str(RUNTIME) in command else 0


def ask(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return json.loads(response.read(10_000))
    except (OSError, ValueError):
        return None


def stop_server() -> None:
    pid = server_pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if not server_pid():
                break
            time.sleep(0.1)
    PID.unlink(missing_ok=True)


def turn_on() -> None:
    env = load_env()
    if not env.get("ANTHROPIC_API_KEY"):
        raise Stop(".env 에 Claude API 키가 없습니다.")
    if not accounts().providers():
        raise Stop(".env 에 카카오나 구글 로그인 키가 없습니다. docs/PUBLIC_LINK.md 의 '로그인 키'를 봐 주세요.")
    origin = address()
    stop_server()
    if ask(f"http://127.0.0.1:{PORT}/api/health") is not None:
        raise Stop(f"{PORT}번 자리를 다른 프로그램이 쓰고 있습니다.")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    accounts().gate.unlink(missing_ok=True)   # 다 준비된 뒤에 연다
    with (RUNTIME / "server.log").open("a") as log:
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "scripts" / "serve.py"), "--port", str(PORT), "--db", str(RUNTIME / "m.sqlite3")],
            env={**os.environ, **LIMITS, "MANGROO_PUBLIC": "1", "MANGROO_PUBLIC_ORIGIN": origin}, cwd=ROOT,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    PID.write_text(str(server.pid))
    for _ in range(60):
        if ask(f"http://127.0.0.1:{PORT}/api/gate") is not None:
            break
        time.sleep(0.5)
    else:
        stop_server()
        raise Stop(f"서버가 켜지지 않았습니다. {RUNTIME / 'server.log'} 를 봐 주세요.")
    if shutil.which("caffeinate"):   # 서버가 켜져 있는 동안 맥이 잠들지 않게 한다
        subprocess.Popen(["caffeinate", "-ims", "-w", str(server.pid)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        done = tailscale("funnel", "--bg", str(PORT))
        if done.returncode:
            raise Stop("인터넷에 연결하지 못했습니다. " + (done.stdout + done.stderr).strip())
    except Stop:
        stop_server()
        raise
    accounts().gate.touch()
    print("켜졌습니다. 제출한 링크에서 회원가입과 AI 를 쓸 수 있습니다.")
    print(f"서버 주소: {origin}")
    print(f"한 사람 하루 {LIMITS['MANGROO_USER_DAILY']}번, 모두 합해 {LIMITS['MANGROO_AI_DAILY']}번까지 됩니다.")
    print("맥의 덮개를 닫지 말고, 전원과 인터넷을 연결해 두세요.")


def turn_off() -> None:
    accounts().gate.unlink(missing_ok=True)   # 무엇보다 먼저 잠근다
    stop_server()
    try:
        tailscale("funnel", "--https=443", "off")
    except Stop:
        pass
    print("꺼졌습니다. 링크는 둘러보기만 됩니다.")


def main() -> int:
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if action == "on":
            turn_on()
        elif action == "off":
            turn_off()
        elif action == "status":
            print("켜짐" if server_pid() and accounts().is_open() else "꺼짐 (둘러보기만)")
        else:
            print(__doc__)
            return 2
    except Stop as exc:
        print(f"켜지 못했습니다. {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
