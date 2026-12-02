import Foundation
import Network
import Security

enum LineError: LocalizedError {
    case refused(String)
    case certificateChanged
    case closed
    case timeout

    var errorDescription: String? {
        switch self {
        case .refused(let why): return why
        case .certificateChanged: return "The computer's certificate changed. Pair again if you reinstalled AgentLine there."
        case .closed: return "The connection closed."
        case .timeout: return "The computer didn't answer."
        }
    }
}

/// One connection to the computer: TLS pinned to its certificate, carrying length-prefixed frames.
/// Routes: directly (Wi-Fi or Tailscale), or through your relay (`CLR1 PHONE <line>` first, then the same TLS
/// end to end, so the relay only ever sees encrypted bytes).
final class FrameConnection: @unchecked Sendable {
    let conn: NWConnection
    let fingerprint: Data
    private let queue: DispatchQueue
    private var closed = false
    var onFrame: ((Character, Data) -> Void)?
    var onClose: ((Error?) -> Void)?

    private init(conn: NWConnection, fingerprint: Data, queue: DispatchQueue) {
        self.conn = conn
        self.fingerprint = fingerprint
        self.queue = queue
    }

    /// Connect and finish the TLS handshake. `pin` nil = pairing: accept the certificate and report it.
    static func open(host: String, port: Int, pin: Data?, relayLine: String? = nil,
                     timeout: TimeInterval = 5) async throws -> FrameConnection {
        let queue = DispatchQueue(label: "agentline.line")
        let seen = Box<Data?>(nil)
        let mismatch = Box(false)

        let tls = NWProtocolTLS.Options()
        sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv12)
        sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, trust, complete in
            let ref = sec_trust_copy_ref(trust).takeRetainedValue()
            guard let chain = SecTrustCopyCertificateChain(ref) as? [SecCertificate], let leaf = chain.first else {
                complete(false)
                return
            }
            let fp = Wire.sha256(SecCertificateCopyData(leaf) as Data)
            seen.value = fp
            if let pin, pin != fp {
                mismatch.value = true
                complete(false)
            } else {
                complete(true)
            }
        }, queue)

        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        tcp.enableKeepalive = true
        tcp.keepaliveIdle = 20
        tcp.connectionTimeout = Int(timeout.rounded(.up))
        let params = NWParameters(tls: tls, tcp: tcp)
        if let relayLine {
            RelayFramer.line.value = relayLine
            params.defaultProtocolStack.applicationProtocols.append(
                NWProtocolFramer.Options(definition: RelayFramer.definition))
        }
        guard let nwPort = NWEndpoint.Port(rawValue: UInt16(clamping: port)) else { throw LineError.refused("bad port") }
        let conn = NWConnection(host: NWEndpoint.Host(host), port: nwPort, using: params)

        return try await withCheckedThrowingContinuation { (cont: CheckedContinuation<FrameConnection, Error>) in
            let done = Box(false)
            @Sendable func finish(_ r: Result<FrameConnection, Error>) {   // every caller runs on `queue`
                guard !done.value else { return }
                done.value = true
                conn.stateUpdateHandler = nil
                if case .failure = r { conn.cancel() }
                cont.resume(with: r)
            }
            conn.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    guard let fp = seen.value else { finish(.failure(LineError.closed)); return }
                    let fc = FrameConnection(conn: conn, fingerprint: fp, queue: queue)
                    conn.stateUpdateHandler = { [weak fc] s in
                        if case .failed(let e) = s { fc?.close(e) }
                        if case .cancelled = s { fc?.close(nil) }
                    }
                    finish(.success(fc))
                case .failed(let e):
                    finish(.failure(mismatch.value ? LineError.certificateChanged : e))
                case .waiting(let e):
                    finish(.failure(mismatch.value ? LineError.certificateChanged : e))
                case .cancelled:
                    finish(.failure(LineError.closed))
                default:
                    break
                }
            }
            conn.start(queue: queue)
            queue.asyncAfter(deadline: .now() + timeout + 1) { finish(.failure(LineError.timeout)) }
        }
    }

    // ---------------------------------------------------------------- reading
    /// Deliver every frame to onFrame until the connection closes.
    func startReading() {
        readHeader()
    }

    private func readHeader() {
        conn.receive(minimumIncompleteLength: 5, maximumLength: 5) { [weak self] data, _, complete, error in
            guard let self else { return }
            guard let data, data.count == 5 else { self.close(error ?? LineError.closed); return }
            let b = [UInt8](data)
            let kind = Character(UnicodeScalar(b[0]))
            let n = Int(b[1]) << 24 | Int(b[2]) << 16 | Int(b[3]) << 8 | Int(b[4])
            if n > Wire.maxFrame { self.close(LineError.closed); return }
            if n == 0 { self.onFrame?(kind, Data()); self.readHeader(); return }
            self.conn.receive(minimumIncompleteLength: n, maximumLength: n) { payload, _, _, error in
                guard let payload, payload.count == n else { self.close(error ?? LineError.closed); return }
                self.onFrame?(kind, payload)
                self.readHeader()
            }
        }
    }

    /// Read exactly one frame (pairing), then hand the connection back.
    func readOne(timeout: TimeInterval = 10) async throws -> (Character, Data) {
        try await withCheckedThrowingContinuation { cont in
            let done = Box(false)
            onFrame = { [weak self] kind, data in
                guard !done.value else { return }
                done.value = true
                self?.onFrame = nil
                cont.resume(returning: (kind, data))
            }
            onClose = { e in
                guard !done.value else { return }
                done.value = true
                cont.resume(throwing: e ?? LineError.closed)
            }
            queue.asyncAfter(deadline: .now() + timeout) {
                guard !done.value else { return }
                done.value = true
                cont.resume(throwing: LineError.timeout)
            }
            readHeader()
        }
    }

    // ---------------------------------------------------------------- writing
    func send(_ frame: Data) {
        conn.send(content: frame, completion: .contentProcessed { [weak self] error in
            if let error { self?.close(error) }
        })
    }

    func sendJSON(_ obj: [String: Any]) { send(Wire.json(obj)) }

    func close(_ error: Error? = nil) {
        queue.async { [self] in
            guard !closed else { return }
            closed = true
            conn.cancel()
            onClose?(error)
            onFrame = nil
            onClose = nil
        }
    }
}

final class Box<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var v: T
    init(_ v: T) { self.v = v }
    var value: T {
        get { lock.lock(); defer { lock.unlock() }; return v }
        set { lock.lock(); v = newValue; lock.unlock() }
    }
}

/// Speaks the relay's one-line handshake below TLS: "CLR1 PHONE <line>\n", then waits for "OK\n".
final class RelayFramer: NWProtocolFramerImplementation {
    static let label = "AgentLineRelay"
    static let definition = NWProtocolFramer.Definition(implementation: RelayFramer.self)
    static let line = Box("")                       // only one relayed connection is ever being opened at a time

    required init(framer: NWProtocolFramer.Instance) {}

    func start(framer: NWProtocolFramer.Instance) -> NWProtocolFramer.StartResult {
        framer.writeOutput(data: Data("CLR1 PHONE \(RelayFramer.line.value)\n".utf8))
        return .willMarkReady
    }

    func handleInput(framer: NWProtocolFramer.Instance) -> Int {
        var reply: String?
        let parsed = framer.parseInput(minimumIncompleteLength: 3, maximumLength: 3) { buf, _ in
            guard let buf, buf.count >= 3 else { return 0 }
            reply = String(decoding: buf.prefix(3), as: UTF8.self)
            return 3
        }
        guard parsed, let reply else { return 3 }
        if reply == "OK\n" {
            framer.passThroughOutput()
            framer.passThroughInput()
            framer.markReady()
        } else {
            framer.markFailed(error: .posix(.ECONNREFUSED))
        }
        return 0
    }

    func handleOutput(framer: NWProtocolFramer.Instance, message: NWProtocolFramer.Message, messageLength: Int,
                      isComplete: Bool) {
        try? framer.writeOutputNoCopy(length: messageLength)
    }

    func wakeup(framer: NWProtocolFramer.Instance) {}
    func stop(framer: NWProtocolFramer.Instance) -> Bool { true }
    func cleanup(framer: NWProtocolFramer.Instance) {}
}
