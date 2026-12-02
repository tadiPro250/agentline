import SwiftUI

struct CallView: View {
    let store: LineStore

    var body: some View {
        let c = store.call
        ZStack {
            Palette.callBg.ignoresSafeArea()
            VStack(spacing: 0) {
                VStack(spacing: 10) {
                    Orb(size: 92, level: store.level, active: c.phase == .active)
                        .frame(height: 150)
                    Text(store.caller).font(.largeTitle.weight(.semibold)).foregroundStyle(Palette.text)
                    Text(subtitle(c)).font(.subheadline).foregroundStyle(Palette.muted).multilineTextAlignment(.center)
                    if c.phase == .active, let at = c.connectedAt {
                        TimelineView(.periodic(from: at, by: 1)) { ctx in
                            let s = Int(ctx.date.timeIntervalSince(at))
                            Text(String(format: "%d:%02d", s / 60, s % 60)).font(.subheadline.monospacedDigit())
                                .foregroundStyle(Palette.faint)
                        }
                    }
                }
                .padding(.top, 40)

                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(spacing: 8) {
                            ForEach(c.captions) { Bubble(caption: $0, agent: store.caller).id($0.id) }
                        }
                        .padding(16)
                    }
                    .onChange(of: c.captions.count) {
                        if let last = c.captions.last { withAnimation { proxy.scrollTo(last.id, anchor: .bottom) } }
                    }
                }

                controls(c).padding(.bottom, 30)
            }
        }
        .preferredColorScheme(.dark)
    }

    private func subtitle(_ c: CallUI) -> String {
        switch c.phase {
        case .incoming: return c.status == "connecting" ? "Connecting…" : (c.subtitle.isEmpty ? "is calling you" : c.subtitle)
        case .dialing: return "Calling…"
        case .ended: return "Call ended" + (c.endReason.map { " · \($0)" } ?? "")
        case .active:
            switch c.status {
            case "listening": return "Listening… talk after the chime"
            case "thinking": return "Thinking…"
            case "speaking": return "Speaking"
            default: return c.subtitle
            }
        case .none: return ""
        }
    }

    @ViewBuilder private func controls(_ c: CallUI) -> some View {
        switch c.phase {
        case .incoming:
            HStack(spacing: 70) {
                round("phone.down.fill", Palette.red, "Decline") { store.decline() }
                round("phone.fill", Palette.green, "Answer") { store.answer() }
            }
        case .dialing:
            round("phone.down.fill", Palette.red, "Cancel") { store.hangup() }
        case .active:
            VStack(spacing: 22) {
                HStack(spacing: 34) {
                    toggle(c.muted ? "mic.slash.fill" : "mic.fill", on: c.muted, "Mute") { store.setMuted(!c.muted) }
                    toggle("checkmark", on: false, "Done talking") { store.doneTalking() }
                        .opacity(c.status == "listening" ? 1 : 0.4)
                    toggle("speaker.wave.2.fill", on: c.speaker, "Speaker") { store.setSpeaker(!c.speaker) }
                }
                round("phone.down.fill", Palette.red, "End") { store.hangup() }
            }
        case .ended, .none:
            Color.clear.frame(height: 80)
        }
    }

    private func round(_ icon: String, _ color: Color, _ label: String, _ action: @escaping () -> Void) -> some View {
        VStack(spacing: 8) {
            Button(action: action) {
                Image(systemName: icon).font(.title).foregroundStyle(.white)
                    .frame(width: 72, height: 72).background(color, in: Circle())
            }
            .accessibilityLabel(label)
            Text(label).font(.caption).foregroundStyle(Palette.muted)
        }
    }

    private func toggle(_ icon: String, on: Bool, _ label: String, _ action: @escaping () -> Void) -> some View {
        VStack(spacing: 8) {
            Button(action: action) {
                Image(systemName: icon).font(.title2).foregroundStyle(on ? Palette.callBg : Palette.text)
                    .frame(width: 60, height: 60).background(on ? Palette.text : Palette.surfaceHi, in: Circle())
            }
            .accessibilityLabel(label)
            Text(label).font(.caption).foregroundStyle(Palette.muted)
        }
    }
}
