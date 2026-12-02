import Foundation
import Network

/// Finds AgentLine computers on the local network (Bonjour, _agentline._tcp) and resolves each to an IPv4 address.
final class Discovery: @unchecked Sendable {
    private var browser: NWBrowser?
    private let queue = DispatchQueue(label: "agentline.discovery")
    private var found: [String: FoundComputer] = [:]
    var onChange: (([FoundComputer]) -> Void)?

    func start() {
        stop()
        let b = NWBrowser(for: .bonjour(type: Wire.serviceType, domain: "local."), using: .tcp)
        b.browseResultsChangedHandler = { [weak self] results, _ in
            for r in results {
                if case .service(let name, _, _, _) = r.endpoint, self?.found[name] == nil {
                    self?.resolve(name: name, endpoint: r.endpoint)
                }
            }
        }
        b.start(queue: queue)
        browser = b
    }

    func stop() {
        browser?.cancel()
        browser = nil
    }

    /// Open (and drop) a plain TCP connection to learn the service's address; the line itself uses it later.
    private func resolve(name: String, endpoint: NWEndpoint) {
        let params = NWParameters.tcp
        (params.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options)?.version = .v4
        let c = NWConnection(to: endpoint, using: params)
        c.stateUpdateHandler = { [weak self] state in
            guard let self else { return }
            switch state {
            case .ready:
                if case .hostPort(let host, let port) = c.currentPath?.remoteEndpoint {
                    var h = "\(host)"
                    if let pct = h.firstIndex(of: "%") { h = String(h[..<pct]) }
                    self.found[name] = FoundComputer(name: name, host: h, port: Int(port.rawValue))
                    let list = self.found.values.sorted { $0.name < $1.name }
                    DispatchQueue.main.async { self.onChange?(list) }
                }
                c.cancel()
            case .failed, .waiting:
                c.cancel()
            default:
                break
            }
        }
        c.start(queue: queue)
        queue.asyncAfter(deadline: .now() + 6) { c.cancel() }
    }
}
