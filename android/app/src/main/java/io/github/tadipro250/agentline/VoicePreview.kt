package io.github.tadipro250.agentline

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Handler
import android.os.Looper

/** Plays a voice sample from the Mac (16 kHz mono PCM) through the loudspeaker, at media volume. */
object VoicePreview {
    private val main = Handler(Looper.getMainLooper())
    private var track: AudioTrack? = null
    private val finish = Runnable { stop() }

    fun play(pcm: ByteArray) {
        main.post {
            if (LineHub.preview.value == null) return@post        // stopped while the sample was on its way
            release()
            if (LineHub.call.value.phase != Phase.NONE) { LineHub.preview.value = null; return@post }
            val t = runCatching {
                AudioTrack.Builder()
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.size).build()
            }.getOrNull()
            if (t == null) { LineHub.preview.value = null; return@post }
            t.write(pcm, 0, pcm.size)
            t.play()
            track = t
            LineHub.preview.value = LineHub.preview.value?.copy(playing = true)
            main.postDelayed(finish, pcm.size / 32L + 250)      // 32 bytes per ms at 16 kHz, 16-bit
        }
    }

    /** Stop and forget any sample. Runs at once on the UI thread, so a new request made right after isn't undone. */
    fun stop() {
        val work = Runnable { release(); LineHub.preview.value = null }
        if (Looper.myLooper() == Looper.getMainLooper()) work.run() else main.post(work)
    }

    private fun release() {
        main.removeCallbacks(finish)
        track?.let { runCatching { it.stop() }; it.release() }
        track = null
    }
}
