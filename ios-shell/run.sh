#!/bin/bash
# 개선판 서버(8771)를 켜고, 켜져 있는 가상 휴대폰에 앱을 만들어 설치한 뒤 연다. 팀원 저장소와는 무관하다.
set -e
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
OUT="${TMPDIR:-/tmp}/mangroo-team-shell"
APP="$OUT/MangrooTeam.app"
rm -rf "$OUT"; mkdir -p "$APP"
xcrun -sdk iphonesimulator swiftc -parse-as-library -target "$(uname -m)-apple-ios17.0-simulator" App.swift -o "$APP/MangrooTeam"
cp Info.plist "$APP/"
cp icon.png "$APP/Icon60x60@3x.png"; sips -z 120 120 icon.png --out "$APP/Icon60x60@2x.png" >/dev/null
codesign -s - --force "$APP" 2>/dev/null
xcrun simctl install booted "$APP"
if ! curl -s -o /dev/null http://127.0.0.1:8771/app.html; then
  (cd "$ROOT" && nohup python3 scripts/serve.py --port 8771 > "$OUT/server.log" 2>&1 &)
  for _ in $(seq 20); do sleep 1; curl -s -o /dev/null http://127.0.0.1:8771/app.html && break; done
fi
xcrun simctl terminate booted com.example.mangroo.team 2>/dev/null || true
xcrun simctl launch booted com.example.mangroo.team
# Mac 의 한/영 전환을 가상 휴대폰에도 맞춘다. 실패해도 앱 실행은 계속한다.
DEVICE="$(xcrun simctl list devices booted | grep -oE '[0-9A-F-]{36}' | head -1)"
sh dev/start_keyboard_sync.sh "$DEVICE" iphonesimulator || true
open -a /Applications/Xcode.app/Contents/Applications/DeviceHub.app 2>/dev/null || true
