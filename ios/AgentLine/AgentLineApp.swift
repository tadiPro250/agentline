import SwiftUI

@main
struct AgentLineApp: App {
    @Environment(\.scenePhase) private var scenePhase

    init() {
        CallCenter.shared.setUp()
        LineStore.shared.start()
        #if DEBUG
        DebugHooks.install()
        #endif
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .onOpenURL { url in Task { await AgentLineApp.handle(url) } }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { LineStore.shared.reconnect() }
        }
    }

    /// agentline://pair?host=…&port=…&code=…   (a QR code or link from `agentline pair`)
    /// agentline://call                         (start a call, e.g. from a Shortcut)
    @MainActor static func handle(_ url: URL) async {
        guard url.scheme == "agentline" else { return }
        let q = Dictionary(uniqueKeysWithValues: (URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? [])
            .map { ($0.name, $0.value ?? "") })
        let store = LineStore.shared
        switch url.host {
        case "pair":
            guard let host = q["host"], let code = q["code"] else { return }
            do {
                store.safetyToCheck = try await store.pair(host: host, port: Int(q["port"] ?? "") ?? Wire.defaultPort,
                                                           code: code, serviceName: q["name"])
            } catch {
                store.show(error.localizedDescription)
            }
        case "call":
            for _ in 0..<40 where store.conn != .online { try? await Task.sleep(nanoseconds: 250_000_000) }
            store.dial()
        #if DEBUG
        case "answer": store.answer()                   // for automated tests in the Simulator
        case "hangup": store.hangup()
        #endif
        default:
            break
        }
    }
}

#if DEBUG
/// Test hooks for the Simulator (debug builds only):
///   xcrun simctl launch <device> <bundle id> -agentlineURL "agentline://pair?host=…&port=…&code=…"
///   xcrun simctl spawn <device> notifyutil -p io.github.agentline.debug.answer      (also: hangup, call, done)
enum DebugHooks {
    static func install() {
        if let s = UserDefaults.standard.string(forKey: "agentlineURL"), let url = URL(string: s) {
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                await AgentLineApp.handle(url)
            }
        }
        let center = CFNotificationCenterGetDarwinNotifyCenter()
        for name in ["answer", "hangup", "call", "done", "decline", "speaker"] {
            CFNotificationCenterAddObserver(center, nil, { _, _, name, _, _ in
                let n = (name?.rawValue as String? ?? "").components(separatedBy: ".").last ?? ""
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        let s = LineStore.shared
                        switch n {
                        case "answer": s.answer()
                        case "hangup": s.hangup()
                        case "call": s.dial()
                        case "done": s.doneTalking()
                        case "decline": s.decline()
                        case "speaker": s.setSpeaker(!s.call.speaker)
                        default: break
                        }
                    }
                }
            }, "io.github.agentline.debug.\(name)" as CFString, nil, .deliverImmediately)
        }
    }
}
#endif
