import Foundation
import Observation
import UIKit

/// Owns the private line to the computer: connection, reconnection, and every call. The screens read its state.
@MainActor
@Observable
final class LineStore {
    static let shared = LineStore()

    var conn: ConnState = .unpaired
    var server = ServerState()
    var call = CallUI()
    var level: Float = 0
    var via: String?                    // "wifi", "tailnet" or "relay"
    var agent = Prefs.shared.agentName
    var computer = Prefs.shared.computerName ?? ""
    var computerOS = ""
    var toast: String?
    var previewing: String??            // .some(nil) = the automatic voice is being previewed
    var safetyToCheck: String?          // just paired: compare this with the computer's screen

    private let prefs = Prefs.shared
    @ObservationIgnored private var line: FrameConnection?
    @ObservationIgnored private var loop: Task<Void, Never>?
    @ObservationIgnored private var kick = false
    @ObservationIgnored private var lastPong = Date()
    @ObservationIgnored private var onlineSince: Date?
    @ObservationIgnored private var audio: AudioIO?
    @ObservationIgnored private var pingTimer: Timer?
    @ObservationIgnored private var pendingAnswer: String?    // answered on the lock screen before the line was up
    @ObservationIgnored var callKitAudioReady = false

    private init() {
        conn = prefs.paired ? .connecting : .unpaired
    }

    /// Who's on the line: the agent that placed this call, else the one that answers on the computer.
    var caller: String { call.caller.isEmpty ? agent : call.caller }

    // ================================================================ connection
    func start() {
        if loop == nil {
            loop = Task { await connectLoop() }
        }
        if pingTimer == nil {
            pingTimer = Timer.scheduledTimer(withTimeInterval: 25, repeats: true) { _ in
                MainActor.assumeIsolated { LineStore.shared.ping() }
            }
        }
    }

    /// Reconnect now (app came to the foreground, network changed, a push arrived).
    func reconnect(force: Bool = false) {
        if force { line?.close() }
        kick = true
    }

    private func connectLoop() async {
        var failures = 0
        while !Task.isCancelled {
            if !prefs.paired {
                conn = .unpaired
                await nap(3)
                continue
            }
            conn = .connecting
            do {
                let (fc, route) = try await openBestRoute()
                via = route
                await run(fc)
            } catch {
                failures += 1
                if case LineError.certificateChanged = error { show(error.localizedDescription) }
            }
            via = nil
            line = nil
            if [.active, .incoming, .dialing].contains(call.phase) { endLocally("connection lost") }
            if let since = onlineSince, Date().timeIntervalSince(since) > 5 { failures = 0 }
            onlineSince = nil
            if prefs.paired { conn = .offline }
            if failures >= 2 && failures % 2 == 0 { await rediscover() }
            await nap([1, 2, 4, 8, 15][min(failures, 4)])
        }
    }

    /// Wait up to `secs`, or until something asks for a reconnect.
    private func nap(_ secs: Double) async {
        let until = Date().addingTimeInterval(secs)
        kick = false
        while Date() < until && !kick && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 250_000_000)
        }
        kick = false
    }

    /// Same network first (fast, never leaves the LAN); then the computer's Tailscale address (any network, no
    /// server); then your relay. Every route ends in the same pinned TLS to the computer.
    private func openBestRoute() async throws -> (FrameConnection, String) {
        guard let fpHex = prefs.fingerprint, let fp = Wire.unhex(fpHex), let host = prefs.host else {
            throw LineError.closed
        }
        var first: Error?
        do { return (try await FrameConnection.open(host: host, port: prefs.port, pin: fp, timeout: 2.5), "wifi") }
        catch { first = error }
        if case LineError.certificateChanged = first! { throw first! }
        if let t = prefs.tailnetHost {
            if let fc = try? await FrameConnection.open(host: t, port: prefs.tailnetPort, pin: fp, timeout: 4) {
                return (fc, "tailnet")
            }
        }
        if prefs.hasRelay, let rh = prefs.relayHost, let rl = prefs.relayLine {
            if let fc = try? await FrameConnection.open(host: rh, port: prefs.relayPort, pin: fp, relayLine: rl,
                                                        timeout: 8) {
                return (fc, "relay")
            }
        }
        throw first ?? LineError.closed
    }

    /// Run one connection until it closes.
    private func run(_ fc: FrameConnection) async {
        line = fc
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            let finished = Box(false)
            fc.onClose = { _ in
                guard !finished.value else { return }
                finished.value = true
                done.resume()
            }
            fc.onFrame = { [weak self] kind, data in
                switch kind {
                case "A":
                    AudioOut.shared.audio?.play(data)       // straight to the speaker, off the main thread
                case "S":
                    DispatchQueue.main.async { MainActor.assumeIsolated { self?.playSample(data) } }
                case "J":
                    guard let m = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
                    DispatchQueue.main.async { MainActor.assumeIsolated { self?.handle(m) } }
                default:
                    break                        // "F": Android app updates; not for iPhone
                }
            }
            var hello: [String: Any] = ["t": "hello", "id": prefs.deviceId, "token": prefs.token ?? "",
                                        "platform": "ios", "device": UIDevice.current.model]
            if let push = CallCenter.shared.pushInfo { hello["push"] = push }
            fc.sendJSON(hello)
            lastPong = Date()
            fc.startReading()
        }
    }

    private func ping() {
        guard conn == .online, let line else { return }
        if Date().timeIntervalSince(lastPong) > 70 { line.close(); return }
        line.sendJSON(["t": "ping"])
    }

    func send(_ m: [String: Any]) { line?.sendJSON(m) }

    /// The computer's address changed (new DHCP lease): find it again by its Bonjour name.
    private func rediscover() async {
        guard let name = prefs.serviceName else { return }
        let d = Discovery()
        let found = Box<FoundComputer?>(nil)
        d.onChange = { list in found.value = list.first { $0.name == name } ?? found.value }
        d.start()
        for _ in 0..<16 where found.value == nil { try? await Task.sleep(nanoseconds: 250_000_000) }
        d.stop()
        if let f = found.value { prefs.host = f.host; prefs.port = f.port }
    }

    // ================================================================ pairing
    /// One-time pairing. Returns the safety code to compare with the computer's screen.
    func pair(host: String, port: Int, code: String, serviceName: String?) async throws -> String {
        let fc = try await FrameConnection.open(host: host, port: port, pin: nil, timeout: 8)
        defer { fc.close() }
        let fp = fc.fingerprint
        fc.sendJSON(["t": "pair", "proof": Wire.pairProof(code: code, fingerprint: fp), "device": UIDevice.current.model,
                     "id": prefs.deviceId, "platform": "ios"])
        let (_, payload) = try await fc.readOne()
        guard let m = (try? JSONSerialization.jsonObject(with: payload)) as? [String: Any] else {
            throw LineError.refused("Unexpected answer from the computer.")
        }
        guard m["t"] as? String == "paired", let token = m["token"] as? String else {
            throw LineError.refused(m["why"] as? String ?? "Pairing refused.")
        }
        prefs.host = host
        prefs.port = port
        prefs.fingerprint = Wire.hex(fp)
        prefs.token = token
        prefs.computerName = m["mac"] as? String ?? host
        prefs.serviceName = serviceName ?? prefs.computerName
        prefs.saveRelay(m["relay"])
        prefs.saveTailnet(m["tailnet"])
        if let a = m["agent"] as? String, !a.isEmpty { prefs.agentName = a; agent = a }
        computer = prefs.computerName ?? ""
        conn = .connecting
        reconnect()
        return Wire.safety(fp)
    }

    func unpair() {
        prefs.clearPairing()
        line?.close()
        server = ServerState()
        conn = .unpaired
    }

    // ================================================================ messages from the computer
    private func handle(_ m: [String: Any]) {
        let t = m["t"] as? String ?? ""
        switch t {
        case "ping":
            send(["t": "pong"])
            lastPong = Date()
        case "pong":
            lastPong = Date()
        case "welcome":
            if let c = m["mac"] as? String { prefs.computerName = c; computer = c }
            if let a = m["agent"] as? String, !a.isEmpty { prefs.agentName = a; agent = a }
            computerOS = m["os"] as? String ?? ""
            if m.keys.contains("relay") { prefs.saveRelay(m["relay"]) }
            if m.keys.contains("tailnet") { prefs.saveTailnet(m["tailnet"]) }
            onlineSince = Date()
            conn = .online
            send(["t": "state_req"])
        case "denied":
            prefs.clearPairing()
            conn = .unpaired
            show("The computer no longer recognises this phone. Pair again.")
            line?.close()
        case "state":
            server = ServerState.parse(m)
            if let a = m["agent"] as? String, !a.isEmpty, a != agent { prefs.agentName = a; agent = a }
        case "ring":
            onRing(id: m["call"] as? String ?? "", subtitle: m["subtitle"] as? String ?? "",
                   caller: m["caller"] as? String ?? "")
        case "connected":
            onConnected(id: m["call"] as? String ?? "")
        case "caption":
            call.captions.append(Caption(who: m["who"] as? String ?? "", text: m["text"] as? String ?? ""))
            if call.captions.count > 400 { call.captions.removeFirst(call.captions.count - 400) }
        case "phase":
            call.status = m["phase"] as? String ?? ""
        case "ended":
            if m["call"] as? String == call.id || call.id == nil {
                endLocally(m["reason"] as? String ?? "ended")
            }
        case "toast":
            show(m["text"] as? String ?? "")
        case "saved":
            show("Saved: " + (m["title"] as? String ?? ""))
        case "sample":
            if !(m["ok"] as? Bool ?? false) {
                if previewing != nil { show("Couldn't play that voice") }
                previewing = nil
            }
        case "busy":
            endLocally("line busy")
            show("\(agent) is on another call")
        default:
            break
        }
    }

    func show(_ text: String) {
        guard !text.isEmpty else { return }
        toast = text
        let shown = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) {
            MainActor.assumeIsolated { if LineStore.shared.toast == shown { LineStore.shared.toast = nil } }
        }
    }

    // ================================================================ calls
    private func onRing(id: String, subtitle: String, caller: String) {
        VoicePreview.stop()
        previewing = nil
        if [.active, .dialing].contains(call.phase) {
            send(["t": "decline", "call": id])
            return
        }
        let uuid = CallCenter.shared.uuid(forCall: id)
        call = CallUI(id: id, phase: .incoming, subtitle: subtitle, caller: caller, callKitUUID: uuid)
        if pendingAnswer == id {                       // answered on the lock screen while we were connecting
            pendingAnswer = nil
            answer()
            return
        }
        if uuid == nil {
            CallCenter.shared.reportIncoming(callId: id, caller: caller.isEmpty ? agent : caller, subtitle: subtitle)
            call.callKitUUID = CallCenter.shared.uuid(forCall: id)
        }
        if call.callKitUUID == nil { Haptics.ring() }
    }

    func answer() {
        guard call.phase == .incoming, let id = call.id else { return }
        call.status = "connecting"
        send(["t": "answer", "call": id])
    }

    /// Answered from the system call screen (CallKit), maybe before the line is even up.
    func answerFromSystem(callId: String) {
        if call.id == callId && call.phase == .incoming { answer() } else { pendingAnswer = callId; reconnect() }
    }

    func decline() {
        if call.phase == .incoming, let id = call.id { send(["t": "decline", "call": id]) }
        CallCenter.shared.end(callId: call.id, reason: .declinedElsewhere, local: true)
        call = CallUI()
    }

    func dial() {
        VoicePreview.stop()
        previewing = nil
        guard conn == .online else { show("Not connected to your computer"); return }
        guard call.phase == .none else { return }
        call = CallUI(phase: .dialing, subtitle: "Calling \(agent)", status: "connecting")
        send(["t": "dial"])
    }

    private func onConnected(id: String) {
        let wasDialing = call.phase == .dialing
        call.id = id
        call.phase = .active
        call.connectedAt = Date()
        if wasDialing { call.subtitle = "You called \(agent)" }
        CallCenter.shared.connected(callId: id)
        if call.callKitUUID == nil || callKitAudioReady { startAudio() }
        UIApplication.shared.isIdleTimerDisabled = true
    }

    /// The system activated the call's audio (CallKit): start sending and playing sound.
    func systemAudioReady() {
        callKitAudioReady = true
        if call.phase == .active { startAudio() }
    }

    private func startAudio() {
        guard audio == nil else { return }
        let a = AudioIO()
        a.onFrame = { [weak self] pcm in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.line?.send(Wire.frame("A", pcm)) } }
        }
        a.onLevel = { [weak self] v in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.level = v } }
        }
        do {
            try a.start(speaker: call.speaker, activateSession: call.callKitUUID == nil)
            a.muted = call.muted
            audio = a
            AudioOut.shared.audio = a
        } catch {
            show("Couldn't open the microphone. Allow it in Settings → AgentLine.")
        }
    }

    func hangup() {
        if let id = call.id { send(["t": "hangup", "call": id]) }
        endLocally("you hung up")
    }

    func doneTalking() {
        if let id = call.id { send(["t": "done", "call": id]) }
    }

    func setMuted(_ on: Bool) {
        call.muted = on
        audio?.muted = on
    }

    func setSpeaker(_ on: Bool) {
        call.speaker = on
        audio?.route(speaker: on)
    }

    func endLocally(_ reason: String) {
        guard call.phase != .none else { return }
        let managed = call.callKitUUID != nil
        AudioOut.shared.audio = nil
        audio?.stop(deactivateSession: !managed)
        audio = nil
        callKitAudioReady = false
        level = 0
        UIApplication.shared.isIdleTimerDisabled = false
        CallCenter.shared.end(callId: call.id, reason: reason == "no answer" ? .unanswered : .remoteEnded,
                              local: reason == "you hung up")
        call.phase = .ended
        call.endReason = reason
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) {
            MainActor.assumeIsolated {
                if LineStore.shared.call.phase == .ended { LineStore.shared.call = CallUI() }
            }
        }
    }

    // ================================================================ settings and the rest
    func setAway(_ on: Bool) {
        server.away = on
        send(["t": "away", "on": on])
    }

    func setVoice(_ name: String?) { send(["t": "set_voice", "voice": name ?? NSNull()]) }

    /// Hear a voice before (or after) choosing it. Tapping the same voice again stops it.
    func previewVoice(_ name: String?) {
        let current = previewing
        VoicePreview.stop()
        previewing = nil
        if let current, current == name { return }
        guard conn == .online else { show("Not connected to your computer"); return }
        previewing = .some(name)
        send(["t": "voice_sample", "voice": name ?? NSNull()])
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) {
            MainActor.assumeIsolated {
                if LineStore.shared.previewing == .some(name) {
                    LineStore.shared.previewing = nil
                    LineStore.shared.show("Your computer didn't send a sample. Update AgentLine there and try again.")
                }
            }
        }
    }

    private func playSample(_ pcm: Data) {
        guard previewing != nil else { return }
        VoicePreview.play(pcm) {
            MainActor.assumeIsolated { LineStore.shared.previewing = nil }
        }
    }

    func setPrs(_ on: Bool) {
        server.prs.enabled = on
        send(["t": "set_prs", "on": on])
    }

    func reviewPrs() { send(["t": "review_prs"]) }

    func deleteNote(_ id: String) {
        server.notes.removeAll { $0.id == id }
        send(["t": "delete_note", "id": id])
    }

    func refresh() { send(["t": "state_req"]) }

    /// A new push token (iPhone: ring while the app is closed): tell the computer.
    func pushTokenChanged() {
        if let push = CallCenter.shared.pushInfo { send(["t": "push", "push": push]) }
    }
}

/// Audio frames from the computer arrive on the network queue and go straight to the speaker (no main-thread hop).
final class AudioOut: @unchecked Sendable {
    static let shared = AudioOut()
    private let lock = NSLock()
    private var _audio: AudioIO?
    var audio: AudioIO? {
        get { lock.lock(); defer { lock.unlock() }; return _audio }
        set { lock.lock(); _audio = newValue; lock.unlock() }
    }
}

enum Haptics {
    static func ring() {
        let g = UINotificationFeedbackGenerator()
        g.notificationOccurred(.warning)
    }
}
