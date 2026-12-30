// 개선판 웹앱(app.html)을 주소창 없이 앱처럼 여는 껍데기. 화면과 기능은 모두 웹 쪽에 있다.
import UIKit
import WebKit

let home = URL(string: "http://127.0.0.1:8771/app.html")!
let paper = UIColor(red: 0xF4 / 255, green: 0xF1 / 255, blue: 0xEA / 255, alpha: 1)

final class Web: UIViewController, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let web = WKWebView()
    var saved: URL?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = paper
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        web.isOpaque = false
        web.backgroundColor = paper
        web.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(web)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            web.topAnchor.constraint(equalTo: safe.topAnchor), web.bottomAnchor.constraint(equalTo: safe.bottomAnchor),
            web.leadingAnchor.constraint(equalTo: safe.leadingAnchor), web.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
        ])
        #if targetEnvironment(simulator)
        MacKeyboard.start(web)
        #endif
        load()
    }

    func load() { web.load(URLRequest(url: home, cachePolicy: .reloadIgnoringLocalCacheData)) }

    // 원문 같은 바깥 주소는 Safari 로, 파일 저장은 공유 창으로.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        if action.shouldPerformDownload { return decisionHandler(.download) }
        if let url = action.request.url, ["http", "https"].contains(url.scheme), url.host != home.host,
           action.targetFrame?.isMainFrame ?? true {
            UIApplication.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, ["http", "https"].contains(url.scheme) { UIApplication.shared.open(url) }
        return nil
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping @MainActor (URL?) -> Void) {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent((suggestedFilename as NSString).lastPathComponent)
        try? FileManager.default.removeItem(at: file)
        saved = file
        completionHandler(file)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let saved else { return }
        let share = UIActivityViewController(activityItems: [saved], applicationActivities: nil)
        share.popoverPresentationController?.sourceView = view
        present(share, animated: true)
    }

    // 이것이 없으면 확인창이 늘 "취소"가 된다.
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (Bool) -> Void) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "취소", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "확인", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor () -> Void) {
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "확인", style: .default) { _ in completionHandler() })
        present(alert, animated: true)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        let alert = UIAlertController(title: "서버에 연결하지 못했어요",
                                      message: "Mac에서 ios-shell/run.sh 를 실행한 뒤 다시 눌러 주세요.", preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "다시 시도", style: .default) { [weak self] _ in self?.load() })
        present(alert, animated: true)
    }
}

#if targetEnvironment(simulator)
// 시뮬레이터 전용: Mac 의 한/영 상태를 켜져 있는 앱의 키보드에 바로 맞춘다.
// dev/keyboard_sync.swift 가 Mac 상태("ko"/"en")를 파일에 적어 두면 여기서 읽는다.
// iOS 는 실행 중인 앱의 키보드 언어를 바깥에서 바꿔 주지 않아, 글 입력 화면(WKContentView)의 선택을 직접 정한다.
@MainActor
enum MacKeyboard {
    static var language = ""

    // 화면 키보드의 🌐 단추와 같은 내부 전환. 자판 배열까지 함께 바뀐다. 시뮬레이터 전용이라 심사 대상 빌드에는 없다.
    static func select(_ language: String) {
        func shared(_ type: String, _ name: String) -> NSObject? {
            guard let cls = NSClassFromString(type) as? NSObject.Type, cls.responds(to: NSSelectorFromString(name)) else { return nil }
            return cls.perform(NSSelectorFromString(name))?.takeUnretainedValue() as? NSObject
        }
        guard let controller = shared("UIKeyboardInputModeController", "sharedInputModeController"),
              let modes = controller.value(forKey: "activeInputModes") as? [UITextInputMode],
              let mode = modes.first(where: { $0.primaryLanguage?.hasPrefix(language) == true }) else { return }
        let set = NSSelectorFromString("setCurrentInputMode:")
        if controller.responds(to: set) { controller.perform(set, with: mode) }
        guard let keyboard = shared("UIKeyboardImpl", "activeInstance") else { return }
        let apply = NSSelectorFromString("setKeyboardInputMode:userInitiated:")
        if keyboard.responds(to: apply) {
            typealias Apply = @convention(c) (AnyObject, Selector, AnyObject, Bool) -> Void
            unsafeBitCast(keyboard.method(for: apply), to: Apply.self)(keyboard, apply, mode, true)
        }
        let refresh = NSSelectorFromString("updateHardwareKeyboardLayout:")
        if keyboard.responds(to: refresh) {
            typealias Refresh = @convention(c) (AnyObject, Selector, Bool) -> Void
            unsafeBitCast(keyboard.method(for: refresh), to: Refresh.self)(keyboard, refresh, true)
        }
    }

    // 영어 자판이 "자동"이면 직전의 두벌식 배열이 그대로 남는다. iOS 가 배열을 물을 때 언어에 맞춰 답한다.
    static func fixLayouts() {
        guard let cls = NSClassFromString("UIKeyboardInputModeController"),
              let original = class_getInstanceMethod(cls, NSSelectorFromString("hardwareLayoutToUseForInputMode:")) else { return }
        let answer: @convention(block) (AnyObject, AnyObject?) -> NSString = { _, _ in
            MainActor.assumeIsolated { language == "ko" ? "2SetHangul" : "US" }
        }
        method_setImplementation(original, imp_implementationWithBlock(answer))
    }

    static func shownLanguage() -> String? {
        guard let cls = NSClassFromString("UIKeyboardInputModeController") as? NSObject.Type,
              let controller = cls.perform(NSSelectorFromString("sharedInputModeController"))?.takeUnretainedValue() as? NSObject,
              let mode = controller.value(forKey: "currentInputMode") as? UITextInputMode else { return nil }
        return mode.primaryLanguage
    }

    // iOS 의 'Caps Lock 으로 한/영 뒤집기'를 끈다. 맥의 Caps Lock 이 기기에도 전달되면 한글 상태에서 영문이 찍힌다.
    static func disableCapsLockSwitch() {
        let off: @convention(block) (AnyObject) -> ObjCBool = { _ in false }
        for type in ["UIKeyboardImpl", "_UIKeyboardStateManager"] {
            for name in ["isCapsLockSwitchEnabled", "isCapsLockASCIIToggle"] {
                if let cls = NSClassFromString(type), let method = class_getInstanceMethod(cls, NSSelectorFromString(name)) {
                    method_setImplementation(method, imp_implementationWithBlock(off))
                }
            }
        }
    }

    // 진단용: 어떤 상태에서 키가 들어오는지만 남긴다. 누른 글자는 남기지 않는다.
    static func logKeys() {
        guard let method = class_getInstanceMethod(UIApplication.self, #selector(UIApplication.sendEvent(_:))) else { return }
        typealias Send = @convention(c) (AnyObject, Selector, UIEvent) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: Send.self)
        let logged: @convention(block) (AnyObject, UIEvent) -> Void = { app, event in
            MainActor.assumeIsolated {
                if let presses = (event as? UIPressesEvent)?.allPresses {
                    for press in presses where press.phase == .began {
                        guard let key = press.key else { continue }
                        NSLog("MGKBD caps=%d alphaShift=%d want=%@ shown=%@", key.keyCode == .keyboardCapsLock ? 1 : 0,
                              key.modifierFlags.contains(.alphaShift) ? 1 : 0, language, shownLanguage() ?? "-")
                    }
                }
            }
            original(app, #selector(UIApplication.sendEvent(_:)), event)
        }
        method_setImplementation(method, imp_implementationWithBlock(logged))
    }

    static func start(_ web: WKWebView) {
        guard let content = NSClassFromString("WKContentView"),
              let original = class_getInstanceMethod(content, #selector(getter: UIResponder.textInputMode)) else { return }
        let chosen: @convention(block) (UIResponder) -> UITextInputMode? = { _ in
            MainActor.assumeIsolated {
                UITextInputMode.activeInputModes.first { $0.primaryLanguage?.hasPrefix(language) == true }
            }
        }
        fixLayouts()
        disableCapsLockSwitch()
        logKeys()
        class_replaceMethod(content, #selector(getter: UIResponder.textInputMode),
                            imp_implementationWithBlock(chosen), method_getTypeEncoding(original))
        Timer.scheduledTimer(withTimeInterval: 0.15, repeats: true) { _ in
            MainActor.assumeIsolated {
                // 도우미가 꺼져 있으면(3초 넘게 갱신 없음) iOS 의 키보드 선택을 그대로 둔다.
                let file = "/tmp/mangroo-mac-language"
                guard let written = (try? FileManager.default.attributesOfItem(atPath: file))?[.modificationDate] as? Date,
                      written.timeIntervalSinceNow > -3,
                      let now = try? String(contentsOfFile: file, encoding: .utf8), !now.isEmpty else { return }
                // Caps Lock 이 기기에도 전달되면 iOS 가 한 번 더 뒤집는다. 맥 상태와 다르면 다시 맞춘다.
                let current = web.scrollView.subviews.compactMap { $0.isFirstResponder ? $0.textInputMode : nil }.first
                let shown = shownLanguage()
                guard now != language || (current != nil && shown.map { !$0.hasPrefix(now) } == true) else { return }
                language = now
                select(now)
            }
        }
    }
}
#endif

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: nil, sessionRole: session.role)
        config.delegateClass = SceneDelegate.self
        return config
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        window = UIWindow(windowScene: scene)
        window?.overrideUserInterfaceStyle = .light
        window?.rootViewController = Web()
        window?.makeKeyAndVisible()
    }
}
