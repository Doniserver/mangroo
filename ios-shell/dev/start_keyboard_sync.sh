#!/bin/sh
# Xcode 실행(▶) 전에 불린다. 시뮬레이터일 때만 도우미를 만들어 켠다. 실패해도 앱 실행은 막지 않는다.
DEVICE="$1"
PLATFORM="$2"
[ "$PLATFORM" = "iphonesimulator" ] && [ -n "$DEVICE" ] || exit 0
SOURCE="$(cd "$(dirname "$0")" && pwd)/keyboard_sync.swift"
BINARY="${TMPDIR:-/tmp}/mangroo-keyboard-sync"
if [ ! -x "$BINARY" ] || [ "$SOURCE" -nt "$BINARY" ]; then
    # Xcode 가 넘긴 iOS 용 설정을 지우고 Mac 용으로 만든다.
    env -i PATH=/usr/bin:/bin HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" /usr/bin/xcrun --sdk macosx swiftc "$SOURCE" -o "$BINARY" || exit 0
fi
pkill -f "mangroo-keyboard-sync $DEVICE" 2>/dev/null # 같은 기기에 두 번 켜지 않는다
nohup "$BINARY" "$DEVICE" >/dev/null 2>&1 &
exit 0
