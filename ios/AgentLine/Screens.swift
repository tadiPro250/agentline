import SwiftUI

struct RootView: View {
    @State private var store = LineStore.shared
    @State private var tab = UserDefaults.standard.string(forKey: "agentlineTab") ?? "home"

    var body: some View {
        ZStack(alignment: .top) {
            Palette.bg.ignoresSafeArea()
            if store.conn == .unpaired {
                PairView(store: store)
            } else {
                TabView(selection: $tab) {
                    HomeView(store: store).tabItem { Label("Home", systemImage: "house.fill") }.tag("home")
                    SavedView(store: store).tabItem { Label("Saved", systemImage: "bookmark.fill") }.tag("saved")
                    CallsView(store: store).tabItem { Label("Calls", systemImage: "phone.fill") }.tag("calls")
                    SettingsView(store: store).tabItem { Label("Settings", systemImage: "gearshape.fill") }
                        .tag("settings")
                }
                .tint(Palette.accent)
            }
            if let t = store.toast {
                Text(t).font(.subheadline).foregroundStyle(Palette.text)
                    .padding(.horizontal, 16).padding(.vertical, 10)
                    .background(Palette.surfaceHi, in: Capsule())
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.spring(duration: 0.3), value: store.toast)
        .alert("Check the safety code", isPresented: Binding(get: { store.safetyToCheck != nil },
                                                             set: { if !$0 { store.safetyToCheck = nil } })) {
            Button("They match") { store.safetyToCheck = nil }
            Button("They don't match", role: .destructive) { store.safetyToCheck = nil; store.unpair() }
        } message: {
            Text("\(store.safetyToCheck ?? "")\n\nagentline pair showed a safety code on your computer. If it isn't "
                 + "the same, someone may be in the middle: unpair.")
        }
        .fullScreenCover(isPresented: .constant(store.call.phase != .none)) {
            CallView(store: store)
        }
        .preferredColorScheme(.dark)
    }
}

// ================================================================ Home
struct HomeView: View {
    let store: LineStore

    private var greeting: String {
        let h = Calendar.current.component(.hour, from: Date())
        return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                HStack {
                    Text(greeting).font(.largeTitle.weight(.bold)).foregroundStyle(Palette.text)
                    Spacer()
                    StatusPill(store: store)
                }
                .padding(.top, 8)

                Card {
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(spacing: 14) {
                            Orb(size: 40)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Call \(store.agent)").font(.title2.weight(.bold)).foregroundStyle(Palette.text)
                                Text(store.conn == .online ? "Ready on your computer" : "Your computer is offline")
                                    .font(.subheadline)
                                    .foregroundStyle(store.conn == .online ? Palette.green : Palette.muted)
                            }
                        }
                        Text("Ask anything, the way you'd ask a person: look something up, save it for later, or get "
                             + "something done on your computer.")
                            .font(.subheadline).foregroundStyle(Palette.muted)
                        Button { store.dial() } label: {
                            Label("Call", systemImage: "phone.fill").font(.headline)
                                .frame(maxWidth: .infinity).padding(.vertical, 14)
                                .background(store.conn == .online ? Palette.green : Palette.surfaceHi,
                                            in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                                .foregroundStyle(store.conn == .online ? .white : Palette.faint)
                        }
                        .disabled(store.conn != .online)
                    }
                }

                SectionTitle(text: "Try saying")
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        ForEach(["“What's the weather tomorrow? Keep it for me.”", "“Find a good ramen place nearby.”",
                                 "“Fix the failing test in my app.”"], id: \.self) { s in
                            Text(s).font(.footnote).foregroundStyle(Palette.text)
                                .padding(.horizontal, 12).padding(.vertical, 9)
                                .background(Palette.surface, in: Capsule())
                                .overlay(Capsule().stroke(Palette.line))
                        }
                    }
                }

                Card {
                    Toggle(isOn: Binding(get: { store.server.away }, set: { store.setAway($0) })) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Away mode").font(.headline).foregroundStyle(Palette.text)
                            Text("\(store.agent) only calls when you ask it to.").font(.footnote)
                                .foregroundStyle(Palette.muted)
                        }
                    }
                    .tint(Palette.accent)
                    .disabled(store.conn != .online)
                }

                SectionTitle(text: "On your computer")
                if store.server.tasks.isEmpty {
                    Card {
                        Text("Jobs you hand off on a call show up here while \(store.agent) works on them, and it "
                             + "calls you when they're done.")
                            .font(.subheadline).foregroundStyle(Palette.muted)
                    }
                } else {
                    ForEach(store.server.tasks) { t in
                        Card {
                            HStack {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(t.label).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text)
                                    Text([t.project, t.started.shortTime].filter { !$0.isEmpty }
                                        .joined(separator: " · "))
                                        .font(.caption).foregroundStyle(Palette.muted)
                                }
                                Spacer()
                                Text(t.state).font(.caption.weight(.semibold))
                                    .foregroundStyle(t.state == "done" ? Palette.green
                                                     : t.state == "failed" ? Palette.red : Palette.amber)
                            }
                        }
                    }
                }
            }
            .padding(.horizontal, 16).padding(.bottom, 24)
        }
        .background(Palette.bg)
        .refreshable { store.refresh() }
    }
}

// ================================================================ Saved
struct SavedView: View {
    let store: LineStore

    var body: some View {
        NavigationStack {
            List {
                if store.server.notes.isEmpty {
                    Text("Nothing saved yet. On a call, try: “look that up and keep it for me”.")
                        .foregroundStyle(Palette.muted).listRowBackground(Palette.surface)
                }
                ForEach(store.server.notes) { n in
                    NavigationLink(value: n) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(n.title).font(.headline).foregroundStyle(Palette.text)
                            Text(n.at.shortTime).font(.caption).foregroundStyle(Palette.muted)
                        }
                    }
                    .listRowBackground(Palette.surface)
                }
                .onDelete { idx in idx.map { store.server.notes[$0].id }.forEach(store.deleteNote) }
            }
            .scrollContentBackground(.hidden)
            .background(Palette.bg)
            .navigationTitle("Saved")
            .navigationDestination(for: Note.self) { NoteView(note: $0) }
            .refreshable { store.refresh() }
        }
    }
}

struct NoteView: View {
    let note: Note
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text(note.at.shortTime).font(.caption).foregroundStyle(Palette.muted)
                Text((try? AttributedString(markdown: note.body,
                                            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
                     ?? AttributedString(note.body))
                    .font(.body).foregroundStyle(Palette.text).textSelection(.enabled)
            }
            .padding(16).frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Palette.bg)
        .navigationTitle(note.title)
        .toolbar { ShareLink(item: "# \(note.title)\n\n\(note.body)") }
    }
}

// ================================================================ Calls
struct CallsView: View {
    let store: LineStore

    var body: some View {
        NavigationStack {
            List {
                if store.server.calls.isEmpty {
                    Text("No calls yet.").foregroundStyle(Palette.muted).listRowBackground(Palette.surface)
                }
                ForEach(store.server.calls) { c in
                    NavigationLink(value: c) {
                        HStack(spacing: 12) {
                            Image(systemName: c.dir == "in" ? "phone.arrow.up.right.fill" : "phone.arrow.down.left.fill")
                                .foregroundStyle(c.answered ? Palette.accent : Palette.red)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(c.subtitle.isEmpty ? (c.caller.isEmpty ? store.agent : c.caller) : c.subtitle)
                                    .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text).lineLimit(1)
                                Text(c.at.shortTime + (c.answered ? " · \(c.secs / 60):\(String(format: "%02d", c.secs % 60))"
                                                                  : " · \(c.reason ?? "missed")"))
                                    .font(.caption).foregroundStyle(Palette.muted)
                            }
                        }
                    }
                    .listRowBackground(Palette.surface)
                }
            }
            .scrollContentBackground(.hidden)
            .background(Palette.bg)
            .navigationTitle("Calls")
            .navigationDestination(for: CallLogItem.self) { c in
                ScrollView {
                    VStack(spacing: 8) {
                        ForEach(c.transcript) { Bubble(caption: $0, agent: c.caller.isEmpty ? store.agent : c.caller) }
                    }.padding(16)
                }
                .background(Palette.bg)
                .navigationTitle(c.at.shortTime)
            }
            .refreshable { store.refresh() }
        }
    }
}

struct Bubble: View {
    let caption: Caption
    let agent: String
    var body: some View {
        let you = caption.who == "you"
        HStack {
            if you { Spacer(minLength: 40) }
            VStack(alignment: .leading, spacing: 3) {
                Text(you ? "You" : agent).font(.caption2.weight(.semibold))
                    .foregroundStyle(you ? Palette.green : Palette.accentHi)
                Text(caption.text).font(.subheadline).foregroundStyle(Palette.text)
            }
            .padding(12)
            .background(you ? Palette.youBubble : Palette.agentBubble,
                        in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            if !you { Spacer(minLength: 40) }
        }
    }
}

// ================================================================ Settings
struct SettingsView: View {
    let store: LineStore
    @State private var confirmUnpair = false

    var body: some View {
        NavigationStack {
            List {
                Section("Your computer") {
                    row("Name", store.computer.isEmpty ? "—" : store.computer)
                    if !store.computerOS.isEmpty { row("System", store.computerOS) }
                    row("Status", store.conn == .online ? "Online" + (store.via == "tailnet" ? " · over Tailscale"
                                                                      : store.via == "relay" ? " · through your relay"
                                                                      : " · same network")
                        : store.conn == .connecting ? "Connecting…" : "Offline")
                    row("Answers your calls", store.agent)
                }
                Section {
                    voiceRow(nil, title: "Automatic", detail: "The most natural voice installed")
                    ForEach(store.server.voices) { v in
                        voiceRow(v.name, title: v.name, detail: "\(v.locale) · \(v.quality)")
                    }
                } header: {
                    Text("Voice")
                } footer: {
                    Text("Tap the speaker to hear a voice. Voices come from your computer."
                         + (store.server.voices.contains { $0.quality != "standard" } || store.server.voiceHint.isEmpty
                            ? "" : "\n\n" + store.server.voiceHint))
                }
                Section {
                    Toggle("Pull request reviews", isOn: Binding(get: { store.server.prs.enabled },
                                                                 set: { store.setPrs($0) }))
                        .tint(Palette.accent)
                    if store.server.prs.enabled {
                        Button("Review waiting pull requests now (\(store.server.prs.queued))") { store.reviewPrs() }
                    }
                } footer: {
                    Text("Optional: your agent batch-reviews pull requests that wait on you (needs gh on the computer).")
                }
                Section("Reaching your computer") {
                    row("Same Wi-Fi", Prefs.shared.host.map { "\($0):\(Prefs.shared.port)" } ?? "—")
                    row("Tailscale", Prefs.shared.tailnetHost ?? "not set up")
                    row("Your relay", Prefs.shared.relayHost ?? "not set up")
                    row("Rings when the app is closed", CallCenter.shared.pushInfo != nil ? "ready (Apple push)"
                        : CallCenter.shared.available ? "no push token yet" : "not in the Simulator")
                }
                Section {
                    Button("Unpair this phone", role: .destructive) { confirmUnpair = true }
                }
            }
            .scrollContentBackground(.hidden)
            .background(Palette.bg)
            .navigationTitle("Settings")
            .confirmationDialog("Unpair from \(store.computer)?", isPresented: $confirmUnpair) {
                Button("Unpair", role: .destructive) { store.unpair() }
            }
        }
    }

    private func row(_ k: String, _ v: String) -> some View {
        HStack {
            Text(k).foregroundStyle(Palette.text)
            Spacer()
            Text(v).foregroundStyle(Palette.muted).multilineTextAlignment(.trailing)
        }
        .listRowBackground(Palette.surface)
    }

    private func voiceRow(_ name: String?, title: String, detail: String) -> some View {
        let chosen = name == nil ? store.server.voiceAuto : (!store.server.voiceAuto && store.server.voiceCurrent == name)
        let playing = store.previewing == .some(name)
        return HStack {
            Button { store.setVoice(name) } label: {
                HStack {
                    Image(systemName: chosen ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(chosen ? Palette.accent : Palette.faint)
                    VStack(alignment: .leading) {
                        Text(title).foregroundStyle(Palette.text)
                        Text(detail).font(.caption).foregroundStyle(Palette.muted)
                    }
                }
            }
            .buttonStyle(.plain)
            Spacer()
            Button { store.previewVoice(name) } label: {
                Image(systemName: playing ? "stop.circle.fill" : "speaker.wave.2.circle")
                    .font(.title2).foregroundStyle(Palette.accent)
            }
            .buttonStyle(.plain)
        }
        .listRowBackground(Palette.surface)
    }
}

// ================================================================ Pairing
struct PairView: View {
    let store: LineStore
    @State private var found: [FoundComputer] = []
    @State private var discovery = Discovery()
    @State private var host = ""
    @State private var port = "\(Wire.defaultPort)"
    @State private var code = ""
    @State private var chosen: FoundComputer?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 14) {
                    Orb(size: 44)
                    VStack(alignment: .leading) {
                        Text("AgentLine").font(.largeTitle.weight(.bold)).foregroundStyle(Palette.text)
                        Text("A private line to your AI agent").foregroundStyle(Palette.muted)
                    }
                }
                .padding(.top, 24)

                Card {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("1. On your computer, run").foregroundStyle(Palette.text)
                        Text("agentline pair").font(.body.monospaced()).foregroundStyle(Palette.accentHi)
                        Text("It shows a code and the computer's address. Keep the phone on the same Wi-Fi.")
                            .font(.footnote).foregroundStyle(Palette.muted)
                    }
                }

                SectionTitle(text: "2. Pick your computer")
                if found.isEmpty {
                    Text("Looking on this network… (or type the address below)")
                        .font(.footnote).foregroundStyle(Palette.muted)
                }
                ForEach(found) { f in
                    Button {
                        chosen = f
                        host = f.host
                        port = "\(f.port)"
                    } label: {
                        HStack {
                            Image(systemName: "desktopcomputer").foregroundStyle(Palette.accent)
                            Text(f.name).foregroundStyle(Palette.text)
                            Spacer()
                            if chosen == f { Image(systemName: "checkmark").foregroundStyle(Palette.accent) }
                        }
                        .padding(14)
                        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }
                }
                HStack {
                    TextField("Address, e.g. 192.168.1.20", text: $host)
                        .keyboardType(.numbersAndPunctuation).textInputAutocapitalization(.never)
                    TextField("Port", text: $port).keyboardType(.numberPad).frame(width: 70)
                }
                .textFieldStyle(.roundedBorder)

                SectionTitle(text: "3. Enter the code")
                TextField("8-digit code", text: $code)
                    .keyboardType(.numberPad).textFieldStyle(.roundedBorder).font(.title3.monospaced())

                if let error { Text(error).font(.footnote).foregroundStyle(Palette.red) }

                Button { Task { await pair() } } label: {
                    Text(busy ? "Pairing…" : "Pair").font(.headline).frame(maxWidth: .infinity).padding(.vertical, 14)
                        .background(Palette.accent, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                        .foregroundStyle(.white)
                }
                .disabled(busy || host.isEmpty || code.filter(\.isNumber).count != 8)
            }
            .padding(.horizontal, 20)
        }
        .background(Palette.bg)
        .onAppear {
            discovery.onChange = { found = $0 }
            discovery.start()
        }
        .onDisappear { discovery.stop() }
    }

    private func pair() async {
        busy = true
        error = nil
        defer { busy = false }
        do {
            store.safetyToCheck = try await store.pair(host: host.trimmingCharacters(in: .whitespaces), port: Int(port) ?? Wire.defaultPort,
                                          code: code.filter(\.isNumber), serviceName: chosen?.name)
        } catch {
            self.error = error.localizedDescription
        }
    }
}
