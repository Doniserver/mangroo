# MANGROO

공시·입찰·고시 1차 출처의 달라진 사실(Δ)과 정정·반대 근거를 추적하는 개인 리서치 앱입니다. `index.html`은 과제 소개 페이지(동결)이고, `app.html`이 맥 발표(`LIVE`)와 청중 QR 최소 PWA(`SNAPSHOT`)를 겸하는 단일 실앱입니다.

로컬에서는 페이지와 10종 API가 같은 주소라서 브라우저 교차 출처(CORS) 설정이 필요 없습니다. Pages에서는 API가 없으므로 스냅샷(`assets/live_snapshot.json`)과 오프라인 폴백으로 내려앉습니다.

## 실행

저장소 루트에서:

```bash
python3 scripts/serve.py
```

브라우저에서 `http://127.0.0.1:8765/app.html` 을 엽니다. 원장 데이터베이스가 비어 있으면 포함된 오프라인 스냅샷을 먼저 넣습니다.

수집만 돌릴 때:

```bash
python3 scripts/run_collect.py --offline
```

AI Studio(AIS) 전수 검수·고도화 영속 팩을 최신 코드 기준으로 다시 뽑을 때:

```bash
python3 scripts/export_ais_pack.py
```

## 검사

```bash
python3 -m unittest discover -s tests -v
python3 scripts/doctor_repo.py
python3 scripts/validate_sources.py
```

기본 런타임은 Python 3 표준 라이브러리로 동작하며, 선택형 프론티어 오픈소스는 승인 설치 시 자동 활성화됩니다. 비밀키는 `.env`에만 두고, `.env.example`만 저장소에 둡니다.

## AI 도우미 (개선판)

기사 주소를 넣으면 AI 에이전트가 **확정된 내용과 아직 확정 안 된 내용**을 나누고 확인할 질문 3개를 건넨다. 고른 질문을 폴더에 저장해 두고
나중에 **"그래서 어떻게 됐어?"** 를 누르면, 기사 뒤에 나온 공시와 소식을 찾아 그때와 지금을 비교한다.
어떤 도구(전자공시, 웹 검색, 웹 페이지 읽기)를 어떤 순서로 쓸지는 모델이 정한다. 코드는 `src/mangroo/missions.py`, `assistant.py`, `filings.py`.
전자공시를 쓰려면 `.env` 의 `OPENDART_API_KEY=` 에 키를 넣는다. 없으면 웹에서만 찾는다.

1. `.env` 파일의 `ANTHROPIC_API_KEY=` 뒤에 Claude API 키를 붙여 넣고 저장한다. 서버를 다시 켤 필요는 없다.
2. `python3 scripts/serve.py` 로 켠 뒤 `app.html` 의 "홈" 탭에 기사 주소를 넣는다. 자유로운 질문은 "AI 도우미"에서 한다.

- 모델은 `MANGROO_CLAUDE_MODEL`(기본 `claude-sonnet-5-6`), 하루 질문 수는 `MANGROO_AI_DAILY`(기본 50)로 바꾼다.
- API 는 사용한 만큼 요금이 나온다. 웹 검색은 검색 요금이 따로 붙는다.
- 밖에 공개할 때는 `MANGROO_ALLOWED_HOSTS` 에 접속 주소를 적어야 질문이 처리된다. 접속한 사람 모두가 같은 키와 지켜보기 목록을 쓴다.
