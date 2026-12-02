import Foundation

enum ConnState { case unpaired, connecting, online, offline }
enum CallPhase { case none, incoming, dialing, active, ended }

struct Caption: Identifiable, Hashable {
    let id = UUID()
    let who: String        // "agent" or "you"
    let text: String
}

struct TaskItem: Identifiable, Hashable {
    let id = UUID()
    let jobId: String?
    let project: String
    let text: String
    let title: String
    let state: String
    let started: Date
    /// What to show: the short title the job was given, else the request itself.
    var label: String {
        let t = title.replacingOccurrences(of: "☎", with: "").trimmingCharacters(in: .whitespaces)
        return t.isEmpty ? text : t
    }
}

struct CallLogItem: Identifiable, Hashable {
    let id = UUID()
    let dir: String
    let subtitle: String
    let at: Date
    let secs: Int
    let answered: Bool
    let reason: String?
    let transcript: [Caption]
    let caller: String
}

struct Note: Identifiable, Hashable {
    let id: String
    let title: String
    let body: String
    let source: String
    let at: Date
}

struct VoiceOption: Identifiable, Hashable {
    var id: String { name }
    let name: String
    let locale: String
    let quality: String
}

struct PrInfo: Hashable {
    var enabled = false
    var queued = 0
    var items: [String] = []
    var running = false
    var rule = ""
}

struct ServerState {
    var away = false
    var computer = ""
    var tasks: [TaskItem] = []
    var prs = PrInfo()
    var calls: [CallLogItem] = []
    var notes: [Note] = []
    var voiceCurrent = ""
    var voiceAuto = true
    var voiceHint = ""
    var voices: [VoiceOption] = []
    var assistant = true
    var loaded = false

    static func parse(_ m: [String: Any]) -> ServerState {
        func arr(_ v: Any?) -> [[String: Any]] { v as? [[String: Any]] ?? [] }
        func str(_ o: [String: Any], _ k: String) -> String {
            if let s = o[k] as? String { return s }
            return ""
        }
        func date(_ o: [String: Any], _ k: String) -> Date {
            Date(timeIntervalSince1970: (o[k] as? Double) ?? Double(o[k] as? Int ?? 0))
        }
        func caps(_ v: Any?) -> [Caption] { arr(v).map { Caption(who: str($0, "who"), text: str($0, "text")) } }

        var s = ServerState()
        s.away = m["away"] as? Bool ?? false
        s.computer = m["mac"] as? String ?? ""
        s.tasks = arr(m["tasks"]).map {
            TaskItem(jobId: $0["id"] as? String, project: str($0, "project"), text: str($0, "text"),
                     title: str($0, "title"), state: str($0, "state"), started: date($0, "started"))
        }
        if let p = m["prs"] as? [String: Any] {
            s.prs = PrInfo(enabled: p["enabled"] as? Bool ?? false, queued: p["queued"] as? Int ?? 0,
                           items: arr(p["items"]).map { str($0, "title") },
                           running: p["batch_running"] as? Bool ?? false, rule: str(p, "rule"))
        }
        s.calls = arr(m["calls"]).map {
            CallLogItem(dir: str($0, "dir"), subtitle: str($0, "subtitle"), at: date($0, "at"),
                        secs: $0["secs"] as? Int ?? 0, answered: $0["answered"] as? Bool ?? false,
                        reason: $0["reason"] as? String, transcript: caps($0["transcript"]), caller: str($0, "caller"))
        }
        s.notes = arr(m["notes"]).map {
            Note(id: str($0, "id"), title: str($0, "title"), body: str($0, "body"), source: str($0, "source"),
                 at: date($0, "at"))
        }
        if let v = m["voice"] as? [String: Any] {
            s.voiceCurrent = str(v, "current")
            s.voiceAuto = v["auto"] as? Bool ?? true
            s.voiceHint = v["hint"] as? String ?? ""
            s.voices = arr(v["options"]).map {
                VoiceOption(name: str($0, "name"), locale: str($0, "locale"), quality: str($0, "quality"))
            }
        }
        s.assistant = m["assistant"] as? Bool ?? true
        s.loaded = true
        return s
    }
}

struct CallUI {
    var id: String?
    var phase: CallPhase = .none
    var subtitle = ""
    var caller = ""
    var connectedAt: Date?
    var status = ""            // speaking | listening | thinking
    var captions: [Caption] = []
    var muted = false
    var speaker = false
    var endReason: String?
    var callKitUUID: UUID?
}

/// A computer found on the local network.
struct FoundComputer: Identifiable, Hashable {
    var id: String { name }
    let name: String
    let host: String
    let port: Int
}
