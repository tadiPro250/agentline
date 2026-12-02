import Foundation
import Security

/// Pairing lives on this phone only: settings in UserDefaults, the device token in the Keychain.
final class Prefs {
    static let shared = Prefs()
    private let d = UserDefaults.standard

    var host: String? { get { d.string(forKey: "host") } set { d.set(newValue, forKey: "host") } }
    var port: Int {
        get { d.object(forKey: "port") as? Int ?? Wire.defaultPort }
        set { d.set(newValue, forKey: "port") }
    }
    var fingerprint: String? { get { d.string(forKey: "fp") } set { d.set(newValue, forKey: "fp") } }
    var computerName: String? { get { d.string(forKey: "mac") } set { d.set(newValue, forKey: "mac") } }
    var serviceName: String? { get { d.string(forKey: "svc") } set { d.set(newValue, forKey: "svc") } }
    var agentName: String {
        get { d.string(forKey: "agent") ?? "Assistant" }
        set { d.set(newValue, forKey: "agent") }
    }
    var deviceId: String {
        if let id = d.string(forKey: "id") { return id }
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        d.set(id, forKey: "id")
        return id
    }

    // Your relay (optional): how to reach the computer from other networks. The line ID routes; it isn't a secret.
    var relayHost: String? { get { d.string(forKey: "relay_host") } set { d.set(newValue, forKey: "relay_host") } }
    var relayPort: Int {
        get { d.object(forKey: "relay_port") as? Int ?? 443 }
        set { d.set(newValue, forKey: "relay_port") }
    }
    var relayLine: String? { get { d.string(forKey: "relay_line") } set { d.set(newValue, forKey: "relay_line") } }
    var hasRelay: Bool { relayHost != nil && relayLine != nil }

    // The computer's Tailscale address (optional): reachable from any network while Tailscale runs on this phone.
    var tailnetHost: String? { get { d.string(forKey: "tailnet_host") } set { d.set(newValue, forKey: "tailnet_host") } }
    var tailnetPort: Int {
        get { d.object(forKey: "tailnet_port") as? Int ?? Wire.defaultPort }
        set { d.set(newValue, forKey: "tailnet_port") }
    }

    func saveRelay(_ r: Any?) {
        guard let r = r as? [String: Any], let h = r["host"] as? String, !h.isEmpty else {
            relayHost = nil
            relayLine = nil
            return
        }
        relayHost = h
        relayPort = r["port"] as? Int ?? 443
        relayLine = r["line"] as? String
    }

    func saveTailnet(_ t: Any?) {
        guard let t = t as? [String: Any], let h = t["host"] as? String, !h.isEmpty else {
            tailnetHost = nil
            return
        }
        tailnetHost = h
        tailnetPort = t["port"] as? Int ?? Wire.defaultPort
    }

    var token: String? {
        get { Keychain.get("token") }
        set { if let newValue { Keychain.set("token", newValue) } else { Keychain.delete("token") } }
    }

    var paired: Bool { token != nil && fingerprint != nil && host != nil }

    func clearPairing() {
        token = nil
        fingerprint = nil
        computerName = nil
        serviceName = nil
    }
}

enum Keychain {
    private static func query(_ key: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "agentline",
         kSecAttrAccount as String: key]
    }

    static func get(_ key: String) -> String? {
        var q = query(key)
        q[kSecReturnData as String] = true
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func set(_ key: String, _ value: String) {
        delete(key)
        var q = query(key)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly   // works from a push
        SecItemAdd(q as CFDictionary, nil)
    }

    static func delete(_ key: String) {
        SecItemDelete(query(key) as CFDictionary)
    }
}
