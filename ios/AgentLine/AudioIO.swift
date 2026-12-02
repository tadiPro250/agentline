import AVFoundation

/// The call's audio: the microphone goes to the computer as 20 ms frames of 16 kHz PCM, and the computer's voice
/// is played as it arrives. Voice processing (echo cancellation, noise suppression) is Apple's, as in FaceTime.
final class AudioIO: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let playFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Wire.rate, channels: 1,
                                           interleaved: false)!
    private let wireFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Wire.rate, channels: 1,
                                           interleaved: true)!
    private var converter: AVAudioConverter?
    private var pending = Data()
    private let lock = NSLock()
    private(set) var running = false
    var muted = false
    var onFrame: ((Data) -> Void)?
    var onLevel: ((Float) -> Void)?

    /// Configure the audio session for a call. With CallKit, the system activates it (see CallCenter).
    static func configureSession() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetoothHFP])
        try? s.setPreferredSampleRate(48_000)
        try? s.setPreferredIOBufferDuration(0.02)
    }

    func start(speaker: Bool, activateSession: Bool = true) throws {
        guard !running else { return }
        AudioIO.configureSession()
        if activateSession { try AVAudioSession.sharedInstance().setActive(true) }
        let input = engine.inputNode
        try? input.setVoiceProcessingEnabled(true)
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0, let conv = AVAudioConverter(from: inFormat, to: wireFormat) else {
            throw LineError.refused("No microphone available.")
        }
        converter = conv
        input.installTap(onBus: 0, bufferSize: 1024, format: inFormat) { [weak self] buf, _ in self?.capture(buf) }
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        engine.prepare()
        try engine.start()
        player.play()
        running = true
        route(speaker: speaker)
    }

    func stop(deactivateSession: Bool = true) {
        guard running else { return }
        running = false
        engine.inputNode.removeTap(onBus: 0)
        player.stop()
        engine.stop()
        engine.detach(player)
        lock.lock(); pending.removeAll(); lock.unlock()
        if deactivateSession {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    func route(speaker: Bool) {
        try? AVAudioSession.sharedInstance().overrideOutputAudioPort(speaker ? .speaker : .none)
    }

    var onHeadset: Bool {
        AVAudioSession.sharedInstance().currentRoute.outputs.contains {
            [.headphones, .bluetoothHFP, .bluetoothA2DP, .bluetoothLE, .carAudio].contains($0.portType)
        }
    }

    // ---------------------------------------------------------------- microphone → computer
    private func capture(_ buf: AVAudioPCMBuffer) {
        guard let converter else { return }
        let cap = AVAudioFrameCount(Double(buf.frameLength) * Wire.rate / buf.format.sampleRate + 64)
        guard let out = AVAudioPCMBuffer(pcmFormat: wireFormat, frameCapacity: cap) else { return }
        var given = false
        var err: NSError?
        converter.convert(to: out, error: &err) { _, status in
            if given {
                status.pointee = .noDataNow
                return nil
            }
            given = true
            status.pointee = .haveData
            return buf
        }
        let n = Int(out.frameLength)
        guard n > 0, let ch = out.int16ChannelData?[0] else { return }
        var sum: Float = 0
        for i in 0..<n { let v = Float(ch[i]) / 32768; sum += v * v }
        if !muted { onLevel?(min(1, sqrt(sum / Float(n)) * 4)) }
        var chunk = muted ? Data(count: n * 2) : Data(bytes: ch, count: n * 2)
        lock.lock()
        pending.append(chunk)
        var frames: [Data] = []
        while pending.count >= Wire.frameBytes {
            frames.append(Data(pending.prefix(Wire.frameBytes)))
            pending = Data(pending.dropFirst(Wire.frameBytes))
        }
        lock.unlock()
        chunk.removeAll()
        frames.forEach { onFrame?($0) }
    }

    // ---------------------------------------------------------------- computer → speaker
    func play(_ pcm: Data) {
        guard running else { return }
        let n = pcm.count / 2
        guard n > 0, let buf = AVAudioPCMBuffer(pcmFormat: playFormat, frameCapacity: AVAudioFrameCount(n)),
              let out = buf.floatChannelData?[0] else { return }
        buf.frameLength = AVAudioFrameCount(n)
        var sum: Float = 0
        pcm.withUnsafeBytes { raw in
            let s = raw.bindMemory(to: Int16.self)
            for i in 0..<n {
                let v = Float(Int16(littleEndian: s[i])) / 32768
                out[i] = v
                sum += v * v
            }
        }
        onLevel?(min(1, sqrt(sum / Float(n)) * 4))
        player.scheduleBuffer(buf, completionHandler: nil)
    }
}

/// Plays a voice sample (an "S" frame: 16 kHz PCM) from the Settings voice picker.
enum VoicePreview {
    nonisolated(unsafe) private static var player: AVAudioPlayer?

    static func play(_ pcm: Data, done: @escaping () -> Void) {
        stop()
        var wav = Data("RIFF".utf8)
        func u32(_ v: UInt32) { var x = v.littleEndian; wav.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: UInt16) { var x = v.littleEndian; wav.append(Data(bytes: &x, count: 2)) }
        u32(UInt32(36 + pcm.count)); wav.append(Data("WAVEfmt ".utf8)); u32(16); u16(1); u16(1)
        u32(16_000); u32(32_000); u16(2); u16(16); wav.append(Data("data".utf8)); u32(UInt32(pcm.count))
        wav.append(pcm)
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
        try? AVAudioSession.sharedInstance().setActive(true)
        player = try? AVAudioPlayer(data: wav)
        player?.play()
        let secs = Double(pcm.count) / 32_000
        DispatchQueue.main.asyncAfter(deadline: .now() + secs + 0.2) { done() }
    }

    static func stop() {
        player?.stop()
        player = nil
    }
}
