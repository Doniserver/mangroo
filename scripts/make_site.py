#!/usr/bin/env python3
"""깃허브 페이지에 올릴 둘러보기 화면을 만든다. 서버와 AI 연결은 들어가지 않는다.

    python3 scripts/make_site.py app
    python3 scripts/make_site.py app --server https://내맥.ts.net

--server 를 주면 화면을 열 때 그 서버가 열려 있는지 물어보고, 열려 있으면 그리로 옮겨 간다.
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mangroo.accounts import Accounts, Showcase, me_script  # noqa: E402

JOIN = """<script>
// 이 링크의 서버가 켜져 있고 잠금이 풀려 있으면 그리로 옮겨 간다. 답이 없으면 둘러보기 화면을 그대로 쓴다.
(function () {
  "use strict";
  const server = __SERVER__, ctrl = new AbortController();
  setTimeout(() => ctrl.abort(), 6000);
  fetch(server + "/api/gate", { cache: "no-store", signal: ctrl.signal }).then((r) => r.json())
    .then((gate) => { if (gate.open === true) window.top.location.replace(server + "/app.html"); }).catch(() => {});
})();
</script>
"""
MOCK = """<script>
// 서버가 없는 둘러보기 화면. 준비된 자료만 돌려주고 나머지는 모두 막는다.
(function () {
  "use strict";
  const DATA = __DATA__, real = window.fetch.bind(window);
  const reply = (body, status) => new Response(JSON.stringify(body), { status: status || 200, headers: { "Content-Type": "application/json" } });
  window.fetch = async (input, opts) => {
    const url = new URL(typeof input === "string" ? input : input.url || String(input), location.href);
    if (url.pathname.endsWith("/live_snapshot.json")) return reply({}, 404);
    const at = url.pathname.indexOf("/api/");
    if (at < 0) return real(input, opts);
    const path = url.pathname.slice(at), post = ((opts && opts.method) || "GET").toUpperCase() !== "GET";
    if (post) return reply({ error: "locked" }, 403);
    if (path === "/api/updates") return reply(DATA);
    if (path === "/api/watches") return reply({ watches: [] });
    if (path === "/api/ai/status") return reply({ ready: false, limit: 0, left_today: 0 });
    return reply({ error: "not_found" }, 404);
  };
})();
</script>
"""
# 하나라도 있으면 만들지 않는다
SECRET = re.compile(r"/User[s]/|sk-ant-|gho_|ghp_|github_pat_|BEGIN [A-Z ]*PRIVATE KEY|[\w.+-]+@(?:gmail|naver|daum|kakao|snu)\.[a-z.]+", re.I)


def build(server: str = "") -> str:
    if server and not re.fullmatch(r"https://[a-z0-9.-]+|http://127\.0\.0\.1:\d+", server):
        raise SystemExit("서버 주소는 https://이름 형식으로 주세요.")
    showcase = Showcase(ROOT / "fixtures" / "showcase.json")
    if not showcase.updates["folders"]:
        raise SystemExit("fixtures/showcase.json 이 비어 있습니다.")
    html = (ROOT / "app.html").read_text(encoding="utf-8")

    def swap(old: str, new: str) -> None:
        nonlocal html
        if html.count(old) != 1:
            raise SystemExit(f"화면이 바뀌어 맞지 않습니다: {old[:60]}")
        html = html.replace(old, new)

    # 열쇠 파일을 읽지 않고, 잠긴 상태로 고정한다
    me = me_script(Accounts(ROOT / "runtime" / "none", public=True, env=dict), showcase, None)
    data = json.dumps(showcase.updates, ensure_ascii=False).replace("<", "\\u003c")
    swap('<script src="./api/me.js"></script>', "<script>" + me + "</script>")
    swap('navigator.serviceWorker.register("./sw.js").catch(() => {});', "")
    swap('<link rel="manifest" href="./manifest.webmanifest">', '<meta name="robots" content="noindex">')
    swap('src="./assets/qr-pwa.svg"', "")
    html = re.sub(r'<script src="\./assets/vendor/[^"]+"></script>\n?', "", html)
    join = JOIN.replace("__SERVER__", json.dumps(server)) if server else ""
    swap("</head>", join + MOCK.replace("__DATA__", data) + "</head>")
    if found := SECRET.search(html):
        raise SystemExit(f"올리면 안 되는 내용이 있습니다: {found.group()[:12]}…")
    return html


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--server", default="")
    args = ap.parse_args()
    out, html = args.out, build(args.server.rstrip("/"))
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    shutil.copy(ROOT / "assets" / "mangroo-icon.svg", out / "assets")
    print(f"완료: {out / 'index.html'} ({len(html):,}자)")


if __name__ == "__main__":
    main()
