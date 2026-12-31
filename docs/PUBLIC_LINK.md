# 공개 링크: 평소에는 둘러보기, 발표 때만 회원가입과 AI

| 상태 | 볼 수 있는 것 | 회원가입 | AI |
|---|---|---|---|
| 잠김 (평소) | 미리 정리해 둔 기사, 새 소식, 보관함, AI 답 | 안 됨 | 안 됨 |
| 열림 (발표) | 위와 같음. 로그인하면 내 폴더가 따로 생김 | 카카오, 네이버, 구글 | 로그인한 사람만. 한 사람 하루 4번, 모두 합해 120번. 한꺼번에 10개씩 하고 나머지는 차례를 기다림 |

잠금은 서버가 지킨다. 잠긴 동안에는 AI 를 부르지 않고 아침 7시 확인도 쉰다.

## 제출 링크

`app/index.html` 은 서버가 없어도 되는 둘러보기 화면이다. 깃허브 페이지에서 `https://doniserver.github.io/mangroo/app/` 로 열린다.
화면(`app.html`)이나 준비된 자료(`fixtures/showcase.json`)를 바꾸면 다시 만든다.

```bash
python3 scripts/make_site.py app --server https://내맥.ts.net
```

`--server` 를 주면 링크를 열 때 그 서버가 열려 있는지 묻고, 열려 있으면 그리로 옮겨 간다. 꺼져 있으면 둘러보기 화면이 그대로 나온다.

## 이 맥에서 켜고 끄기

```bash
python3 scripts/switch.py on
python3 scripts/switch.py off
python3 scripts/switch.py status
```

`on` 은 공개용 서버를 따로 켜고(자료는 `runtime-public/`), Tailscale Funnel 로 인터넷에 연결한 뒤 잠금을 푼다.
`off` 는 먼저 잠그고 서버와 연결을 끈다. 켜고 끄는 기능은 이 맥에만 있고 웹 화면에는 없다.
켜 둔 동안에는 전원과 인터넷을 연결하고 덮개를 닫지 않는다.

## 로그인 키

각 개발자 사이트에서 앱을 만들고 아래 주소를 돌아올 주소로 등록한 뒤, 키를 `.env` 나 서버 설정에 넣는다.

| 서비스 | 만드는 곳 | 돌아올 주소 |
|---|---|---|
| 카카오 | developers.kakao.com (카카오 로그인 켜기, 닉네임 동의) | `https://내주소/auth/kakao/callback` |
| 네이버 | developers.naver.com (네이버 로그인, 별명) | `https://내주소/auth/naver/callback` |
| 구글 | console.cloud.google.com (OAuth 클라이언트, 웹) | `https://내주소/auth/google/callback` |

받는 것은 이름(별명)과 회원 번호뿐이고 회원 번호는 해시로만 저장한다. 탈퇴하면 계정과 서버에 둔 폴더를 지운다.

## 둘러보기 자료 바꾸기

`python3 scripts/make_showcase.py` 가 지금 내 앱에 모인 폴더와 새 소식을 `fixtures/showcase.json` 에 담는다. 이 파일은 공개된다.
