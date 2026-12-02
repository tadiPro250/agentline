package io.github.tadipro250.agentline

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.sqrt

/** Call audio: 16 kHz mono PCM both ways, voice-call processing (echo cancel, noise suppression). */
class AudioEngine(ctx: Context, private val send: (ByteArray) -> Unit) {
    private val am = ctx.getSystemService(AudioManager::class.java)
    private val queue = LinkedBlockingQueue<ByteArray>(400)
    @Volatile private var running = false
    @Volatile var muted = false
    private var record: AudioRecord? = null
    private var track: AudioTrack? = null
    private val threads = mutableListOf<Thread>()
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null

    @SuppressLint("MissingPermission")
    fun start(speaker: Boolean) {
        if (running) return
        running = true
        am.mode = AudioManager.MODE_IN_COMMUNICATION
        route(speaker)

        val fmtOut = AudioFormat.Builder().setSampleRate(Protocol.RATE)
            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build()
        val minOut = AudioTrack.getMinBufferSize(Protocol.RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(fmtOut).setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(maxOf(minOut * 2, Protocol.FRAME_BYTES * 6)).build()
            .also { it.play() }

        val minIn = AudioRecord.getMinBufferSize(Protocol.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        record = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, Protocol.RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(minIn * 2, Protocol.FRAME_BYTES * 8)).also { r ->
            if (AcousticEchoCanceler.isAvailable()) aec = AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true }
            if (NoiseSuppressor.isAvailable()) ns = NoiseSuppressor.create(r.audioSessionId)?.apply { enabled = true }
            r.startRecording()
        }

        threads += Thread({
            val buf = ByteArray(Protocol.FRAME_BYTES)
            val zero = ByteArray(Protocol.FRAME_BYTES)
            while (running) {
                var off = 0
                while (off < buf.size && running) {
                    val n = record?.read(buf, off, buf.size - off) ?: -1
                    if (n <= 0) break
                    off += n
                }
                if (!running || off < buf.size) continue
                if (!muted) LineHub.level.value = maxOf(LineHub.level.value * 0.6f, level(buf))
                send(if (muted) zero else buf.copyOf())
            }
        }, "line-mic")
        threads += Thread({
            var primed = false
            while (running) {
                if (!primed) {                       // ~80 ms cushion against network jitter
                    if (queue.size < 4) { Thread.sleep(10); continue }
                    primed = true
                }
                val f = queue.poll(200, TimeUnit.MILLISECONDS)
                if (f == null) { primed = false; continue }
                LineHub.level.value = maxOf(LineHub.level.value * 0.7f, level(f))
                track?.write(f, 0, f.size)
            }
        }, "line-speaker")
        threads.forEach { it.priority = Thread.MAX_PRIORITY; it.start() }
    }

    fun play(frame: ByteArray) {
        if (!running) return
        if (!queue.offer(frame)) { queue.poll(); queue.offer(frame) }
    }

    fun route(speaker: Boolean) {
        val devices = am.availableCommunicationDevices
        val headset = devices.firstOrNull {
            it.type in setOf(AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLE_HEADSET,
                AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_USB_HEADSET)
        }
        val want = when {
            speaker -> devices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            headset != null -> headset
            else -> devices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE }
        }
        if (want != null) am.setCommunicationDevice(want)
    }

    val onHeadset: Boolean
        get() = am.communicationDevice?.type?.let { it != AudioDeviceInfo.TYPE_BUILTIN_EARPIECE && it != AudioDeviceInfo.TYPE_BUILTIN_SPEAKER } ?: false

    fun stop() {
        running = false
        threads.forEach { it.join(500) }
        threads.clear()
        runCatching { record?.stop() }; record?.release(); record = null
        runCatching { track?.stop() }; track?.release(); track = null
        aec?.release(); ns?.release(); aec = null; ns = null
        queue.clear()
        am.clearCommunicationDevice()
        am.mode = AudioManager.MODE_NORMAL
        LineHub.level.value = 0f
    }

    private fun level(pcm: ByteArray): Float {
        var sum = 0.0
        var i = 0
        while (i < pcm.size - 1) {
            val s = ((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xff)).toShort().toDouble()
            sum += s * s; i += 2
        }
        return (sqrt(sum / (pcm.size / 2)) / 6000.0).coerceIn(0.0, 1.0).toFloat()
    }
}
