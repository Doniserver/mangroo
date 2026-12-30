// 개발용: Mac 의 한/영 상태를 파일에 적어, 시뮬레이터에서 켜져 있는 앱이 따라가게 한다. 배포 앱에는 들어가지 않는다.
// ios-shell/run.sh 로 켜면 함께 켜지고, 켜진 시뮬레이터가 없어지면 스스로 꺼진다.
import Carbon
import Foundation

func macLanguage() -> String {
    guard let source = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
          let pointer = TISGetInputSourceProperty(source, kTISPropertyInputSourceLanguages),
          let languages = Unmanaged<CFArray>.fromOpaque(pointer).takeUnretainedValue() as? [String]
    else { return "en_US" }
    return languages.first == "ko" ? "ko_KR" : "en_US"
}

/// 명령이 실패하면 nil
func simctl(_ arguments: [String]) -> String? {
    let task = Process()
    let pipe = Pipe()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/xcrun")
    task.arguments = ["simctl"] + arguments
    task.standardOutput = pipe
    task.standardError = FileHandle.nullDevice
    guard (try? task.run()) != nil else { return nil }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    return task.terminationStatus == 0 ? String(decoding: data, as: UTF8.self) : nil
}

// 인자로 받은 시뮬레이터 하나만 맞춘다. 다른 기기는 건드리지 않는다.
guard CommandLine.arguments.count > 1 else {
    print("사용법: keyboard_sync <시뮬레이터 id>")
    exit(2)
}
let device = CommandLine.arguments[1]
var rounds = 0
var missing = 0

Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
    if rounds % 60 == 0 { // 6초마다 기기가 켜져 있는지 본다
        let booted = simctl(["list", "devices", "booted"])?.contains(device) == true
        missing = booted ? 0 : missing + 1
        if missing > 30 { exit(0) } // 3분 넘게 꺼져 있으면 끝낸다
    }
    rounds += 1
    // 켜져 있는 앱은 이 파일을 보고 바로 바꾼다(App.swift 의 MacKeyboard). 도우미가 살아 있다는 표시로 매번 새로 쓴다.
    if missing == 0 {
        try? String(macLanguage().prefix(2)).write(toFile: "/tmp/mangroo-mac-language", atomically: true, encoding: .utf8)
    }
}
RunLoop.main.run()
