import SwiftUI

/// The same warm dark palette as the Android app.
enum Palette {
    static let bg = Color(hex: 0x0F0E0D)
    static let callBg = Color(hex: 0x110E0C)
    static let surface = Color(hex: 0x191715)
    static let surfaceHi = Color(hex: 0x24201D)
    static let line = Color(hex: 0x2A2623)
    static let agentBubble = Color(hex: 0x221D1A)
    static let youBubble = Color(hex: 0x1C2620)
    static let accent = Color(hex: 0xD97757)
    static let accentHi = Color(hex: 0xF0A07C)
    static let accentDeep = Color(hex: 0x9E4A2C)
    static let text = Color(hex: 0xF4EFEA)
    static let muted = Color(hex: 0xA79F97)
    static let faint = Color(hex: 0x6E665F)
    static let green = Color(hex: 0x30C85E)
    static let red = Color(hex: 0xFF453A)
    static let amber = Color(hex: 0xE8B04A)
}

extension Color {
    init(hex: UInt32) {
        self.init(red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255)
    }
}

/// The glowing orb: breathes while idle, swells with the voice on a call.
struct Orb: View {
    var size: CGFloat = 44
    var level: Float = 0
    var active = false
    @State private var breathe = false

    var body: some View {
        let swell = active ? 1 + CGFloat(level) * 0.35 : (breathe ? 1.04 : 0.97)
        ZStack {
            Circle()
                .fill(Palette.accent.opacity(active ? 0.25 : 0.12))
                .frame(width: size * 1.6, height: size * 1.6)
                .scaleEffect(swell)
                .blur(radius: size * 0.2)
            Circle()
                .fill(RadialGradient(colors: [Palette.accentHi, Palette.accent, Palette.accentDeep],
                                     center: .init(x: 0.35, y: 0.3), startRadius: 1, endRadius: size * 0.7))
                .frame(width: size, height: size)
                .scaleEffect(swell)
        }
        .animation(.easeOut(duration: 0.12), value: level)
        .onAppear {
            withAnimation(.easeInOut(duration: 2.4).repeatForever(autoreverses: true)) { breathe = true }
        }
    }
}

struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        content
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Palette.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(Palette.line, lineWidth: 1))
    }
}

struct StatusPill: View {
    let store: LineStore
    var body: some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 7, height: 7)
            Text(label).font(.footnote.weight(.medium)).foregroundStyle(Palette.text)
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(Palette.surface, in: Capsule())
        .overlay(Capsule().stroke(Palette.line, lineWidth: 1))
    }

    private var color: Color {
        switch store.conn {
        case .online: return Palette.green
        case .connecting: return Palette.amber
        default: return Palette.red
        }
    }

    private var label: String {
        let name = store.computer.isEmpty ? "Computer" : store.computer
        switch store.conn {
        case .online:
            return name + (store.via == "tailnet" ? " · Tailscale" : store.via == "relay" ? " · relay" : "")
        case .connecting: return "Connecting…"
        case .offline: return "Computer offline"
        case .unpaired: return "Not paired"
        }
    }
}

struct SectionTitle: View {
    let text: String
    var body: some View {
        Text(text).font(.footnote.weight(.semibold)).foregroundStyle(Palette.muted)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

extension Date {
    var shortTime: String {
        let f = DateFormatter()
        f.dateFormat = Calendar.current.isDateInToday(self) ? "HH:mm" : "d MMM, HH:mm"
        return f.string(from: self)
    }
}
