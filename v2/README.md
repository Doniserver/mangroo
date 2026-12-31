# 망루 v2 실행 안내

## 1. 내려받기

```bash
git clone -b maru/zero-base-v2 https://github.com/Doniserver/mangroo.git
cd mangroo
```

## 2. 한 번에 실행

```bash
./v2/run.sh
```

실행 후 브라우저에서 `http://127.0.0.1:8766`을 열면 됩니다.

- 첫 실행 시 `v2/.venv` 생성, 백엔드 패키지 설치, 프론트엔드 빌드를 자동으로 진행합니다.
- 사전 준비: Python 3.11 이상(3.12 또는 3.13 권장), Node.js 20 이상.
- 포트 변경: `PORT=8767 ./v2/run.sh`
- 프론트엔드 다시 빌드: `./v2/run.sh --rebuild`

## 3. 선택 환경 변수

API 키가 없어도 기본 스냅샷과 오프라인 발췌 모드로 바로 실행됩니다. 실시간 모델·공시 조회를 쓰려면 저장소 루트 또는 `v2/`에 `.env`를 두고 아래 키를 설정합니다.

- `GEMINI_API_KEY`
- `OPENDART_API_KEY`
- `EXA_API_KEY`
