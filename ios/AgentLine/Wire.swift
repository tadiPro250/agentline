import CryptoKit
import Foundation

/// Same wire format as agentline/proto.py and the Android app: kind (1 byte) + length (4, big-endian) + payload.
///   J = JSON control message, A = audio (PCM 16-bit LE, mono, 16 kHz, 20 ms = 640 bytes),
///   S = a voice sample (same PCM), F = a file chunk (Android app updates only; ignored here).
enum Wire {
    static let rate = 16_000.0
    static let frameBytes = 640
    static let serviceType = "_agentline._tcp"
    static let defaultPort = 7465
    static let maxFrame = 1 << 20

    static func frame(_ kind: Character, _ payload: Data) -> Data {
        var d = Data([kind.asciiValue!])
        var n = UInt32(payload.count).bigEndian
        d.append(Data(bytes: &n, count: 4))
        d.append(payload)
        return d
    }

    static func json(_ obj: [String: Any]) -> Data {
        frame("J", (try? JSONSerialization.data(withJSONObject: obj)) ?? Data("{}".utf8))
    }

    static func sha256(_ d: Data) -> Data { Data(SHA256.hash(data: d)) }

    static func hex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }

    static func unhex(_ s: String) -> Data? {
        var out = Data()
        var it = s.makeIterator()
        while let a = it.next(), let b = it.next() {
            guard let v = UInt8(String([a, b]), radix: 16) else { return nil }
            out.append(v)
        }
        return out
    }

    /// Proves we know the pairing code *for the certificate we actually see* (a man in the middle sees another).
    static func pairProof(code: String, fingerprint: Data) -> String {
        let mac = HMAC<SHA256>.authenticationCode(for: fingerprint, using: SymmetricKey(data: Data(code.utf8)))
        return hex(Data(mac))
    }

    /// The short form both screens show while pairing ("6CF7 BE0A 7E8A 7C9D").
    static func safety(_ fp: Data) -> String {
        let h = hex(fp).uppercased().prefix(16)
        return stride(from: 0, to: 16, by: 4).map { i in
            String(h[h.index(h.startIndex, offsetBy: i)..<h.index(h.startIndex, offsetBy: i + 4)])
        }.joined(separator: " ")
    }
}
