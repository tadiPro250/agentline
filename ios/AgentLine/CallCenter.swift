import AVFoundation
import CallKit
import Foundation
import PushKit

/// The iPhone's own call screen (CallKit) and ringing while the app is closed (VoIP push, PushKit).
///
/// iOS suspends apps in the background, so the line to the computer can't stay open the way it does on Android.
/// Instead, when your agent calls, the computer sends a VoIP push straight to Apple (with your own push key; see
/// ios/README.md). iOS wakes this app, we show the incoming call right away, connect to the computer while it rings,
/// and the call goes on over the usual line. Without a push key, calls still ring whenever the app is open.
final class CallCenter: NSObject, CXProviderDelegate, PKPushRegistryDelegate, @unchecked Sendable {
    static let shared = CallCenter()

    #if targetEnvironment(simulator)
    let available = false                          // CallKit and VoIP pushes don't work in the Simulator
    #else
    let available = true
    #endif

    private var provider: CXProvider?
    private let controller = CXCallController()
    private var registry: PKPushRegistry?
    private var uuids: [String: UUID] = [:]        // call id (from the computer) -> CallKit call
    private var pushToken: String?

    func setUp() {
        guard available, provider == nil else { return }
        let config = CXProviderConfiguration()
        config.supportsVideo = false
        config.maximumCallsPerCallGroup = 1
        config.maximumCallGroups = 1
        config.supportedHandleTypes = [.generic]
        config.includesCallsInRecents = false
        let p = CXProvider(configuration: config)
        p.setDelegate(self, queue: .main)
        provider = p
        let r = PKPushRegistry(queue: .main)
        r.delegate = self
        r.desiredPushTypes = [.voIP]
        registry = r
    }

    /// What the computer needs to ring this phone through Apple: sent in "hello".
    var pushInfo: [String: Any]? {
        guard let pushToken, let bundle = Bundle.main.bundleIdentifier else { return nil }
        return ["token": pushToken, "topic": bundle + ".voip", "env": CallCenter.apsEnvironment]
    }

    /// "sandbox" for apps you run from Xcode (development signing), "production" for TestFlight / App Store.
    static var apsEnvironment: String {
        guard let url = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision"),
              let data = try? Data(contentsOf: url) else { return "production" }
        let text = String(decoding: data, as: UTF8.self)
        if let r = text.range(of: "<key>aps-environment</key>") {
            let tail = text[r.upperBound...].prefix(80)
            return tail.contains("production") ? "production" : "sandbox"
        }
        return "sandbox"
    }

    func uuid(forCall id: String) -> UUID? { uuids[id] }

    // ---------------------------------------------------------------- reporting calls to iOS
    func reportIncoming(callId: String, caller: String, subtitle: String) {
        guard available, let provider, uuids[callId] == nil else { return }
        let uuid = UUID()
        uuids[callId] = uuid
        let update = CXCallUpdate()
        update.remoteHandle = CXHandle(type: .generic, value: caller)
        update.localizedCallerName = caller
        update.hasVideo = false
        update.supportsHolding = false
        update.supportsGrouping = false
        update.supportsUngrouping = false
        update.supportsDTMF = false
        AudioIO.configureSession()
        provider.reportNewIncomingCall(with: uuid, update: update) { [weak self] error in
            if error != nil { self?.uuids[callId] = nil }       // Do Not Disturb, blocked, or a call already ringing
        }
    }

    func connected(callId: String) {
        guard let uuid = uuids[callId] else { return }
        provider?.reportOutgoingCall(with: uuid, connectedAt: Date())
    }

    /// The call ended. `local` = we ended it here, so ask iOS to end it; otherwise report the remote end.
    func end(callId: String?, reason: CXCallEndedReason, local: Bool) {
        guard let callId, let uuid = uuids.removeValue(forKey: callId) else { return }
        if local {
            controller.request(CXTransaction(action: CXEndCallAction(call: uuid))) { _ in }
        } else {
            provider?.reportCall(with: uuid, endedAt: Date(), reason: reason)
        }
    }

    private func callId(for uuid: UUID) -> String? { uuids.first { $0.value == uuid }?.key }

    // ---------------------------------------------------------------- CXProviderDelegate
    func providerDidReset(_ provider: CXProvider) {
        uuids.removeAll()
        MainActor.assumeIsolated { LineStore.shared.endLocally("ended") }
    }

    func provider(_ provider: CXProvider, perform action: CXAnswerCallAction) {
        if let id = callId(for: action.callUUID) {
            AudioIO.configureSession()
            MainActor.assumeIsolated { LineStore.shared.answerFromSystem(callId: id) }
        }
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXEndCallAction) {
        if let id = callId(for: action.callUUID) {
            uuids[id] = nil
            MainActor.assumeIsolated {
                let s = LineStore.shared
                if s.call.id == id {
                    if s.call.phase == .incoming { s.decline() } else if s.call.phase == .active { s.hangup() }
                } else {
                    s.send(["t": "decline", "call": id])              // declined before the line was up
                }
            }
        }
        action.fulfill()
    }

    func provider(_ provider: CXProvider, perform action: CXSetMutedCallAction) {
        MainActor.assumeIsolated { LineStore.shared.setMuted(action.isMuted) }
        action.fulfill()
    }

    func provider(_ provider: CXProvider, didActivate audioSession: AVAudioSession) {
        MainActor.assumeIsolated { LineStore.shared.systemAudioReady() }
    }

    func provider(_ provider: CXProvider, didDeactivate audioSession: AVAudioSession) {
        MainActor.assumeIsolated { LineStore.shared.callKitAudioReady = false }
    }

    // ---------------------------------------------------------------- PushKit
    func pushRegistry(_ registry: PKPushRegistry, didUpdate credentials: PKPushCredentials, for type: PKPushType) {
        pushToken = Wire.hex(credentials.token)
        MainActor.assumeIsolated { LineStore.shared.pushTokenChanged() }
    }

    func pushRegistry(_ registry: PKPushRegistry, didInvalidatePushTokenFor type: PKPushType) {
        pushToken = nil
    }

    /// iOS requires every VoIP push to show a call at once, so we report it before doing anything else.
    func pushRegistry(_ registry: PKPushRegistry, didReceiveIncomingPushWith payload: PKPushPayload,
                      for type: PKPushType, completion: @escaping () -> Void) {
        let p = payload.dictionaryPayload
        let id = p["call"] as? String ?? UUID().uuidString
        let caller = p["caller"] as? String ?? Prefs.shared.agentName
        reportIncoming(callId: id, caller: caller, subtitle: p["subtitle"] as? String ?? "")
        MainActor.assumeIsolated {
            let s = LineStore.shared
            s.start()
            s.reconnect()
        }
        // woken but the computer never got through (no route, or it gave up): stop ringing
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in
            MainActor.assumeIsolated {
                if LineStore.shared.call.id != id { self?.end(callId: id, reason: .failed, local: false) }
            }
        }
        completion()
    }
}
