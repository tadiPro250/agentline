package io.github.tadipro250.agentline

import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import io.github.tadipro250.agentline.ui.CallActivity
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.OutputStream
import java.net.SocketTimeoutException
import javax.net.ssl.SSLSocket

/** Owns the private line to the Mac: connection, reconnection, and every call. */
class LineService : Service() {
    companion object {
        fun start(ctx: Context) = ctx.startForegroundService(Intent(ctx, LineService::class.java))

        /** One-time pairing. Returns (macName, safetyWords) or throws with a readable message. */
        fun pair(ctx: Context, host: String, port: Int, code: String, serviceName: String?): Pair<String, String> {
            val prefs = Prefs(ctx)
            val pin = Protocol.Pin(null)
            val s = Protocol.open(host, port, pin, 8000)
            s.use {
                val fp = pin.seen ?: error("no certificate")
                val out = s.outputStream
                out.write(Protocol.json(JSONObject().put("t", "pair").put("platform", "android").put("proof", Protocol.pairProof(code, fp))
                    .put("device", "${Build.MANUFACTURER} ${Build.MODEL}").put("id", prefs.deviceId)))
                out.flush()
                val (_, payload) = Protocol.read(DataInputStream(s.inputStream))
                val m = JSONObject(String(payload))
                if (m.optString("t") != "paired") error(m.optString("why", "pairing refused"))
                prefs.host = host; prefs.port = port; prefs.fingerprint = Protocol.hex(fp)
                prefs.token = m.getString("token"); prefs.macName = m.optString("mac", host)
                prefs.serviceName = serviceName ?: prefs.macName
                prefs.saveRelay(m.optJSONObject("relay"))
                prefs.saveTailnet(m.optJSONObject("tailnet"))
                m.optString("agent").ifBlank { null }?.let { prefs.agentName = it; LineHub.agent.value = it }
                return prefs.macName!! to Protocol.safety(fp)
            }
        }
    }

    private lateinit var prefs: Prefs
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var running = true
    @Volatile private var socket: SSLSocket? = null
    @Volatile private var out: OutputStream? = null
    private val writeLock = Any()
    private val wake = Object()
    private var audio: AudioEngine? = null
    private var proximity: PowerManager.WakeLock? = null
    private var cpu: PowerManager.WakeLock? = null
    private var rxWake: PowerManager.WakeLock? = null
    private var netCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var lastPong = 0L
    @Volatile private var onlineSince = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        LineHub.agent.value = prefs.agentName
        Notifications.ensureChannels(this)
        foreground(callActive = false)
        LineHub.service = this
        val pm = getSystemService(PowerManager::class.java)
        proximity = pm.newWakeLock(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK, "agentline:ear")
        cpu = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "agentline:call")
        rxWake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "agentline:ping").apply { setReferenceCounted(false) }
        netCallback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) = reconnectNow()
        }
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(netCallback!!)
        Thread(::connectLoop, "line-conn").start()
        Thread(::pingLoop, "line-ping").start()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        foreground(callActive = LineHub.call.value.phase == Phase.ACTIVE)
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        endLocally("app stopped")
        runCatching { socket?.close() }
        netCallback?.let { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) }
        LineHub.service = null
        super.onDestroy()
    }

    // ---------------- connection ----------------
    private fun foreground(callActive: Boolean) {
        val c = LineHub.call.value
        if (callActive) {
            startForeground(Notifications.ID_SERVICE, Notifications.ongoing(this, c.subtitle, c.connectedAt),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE or
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL)
        } else {
            startForeground(Notifications.ID_SERVICE, Notifications.service(this, LineHub.conn.value, prefs.macName),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        }
    }

    private fun setConn(c: Conn) {
        if (LineHub.conn.value == c) return
        LineHub.conn.value = c
        if (LineHub.call.value.phase != Phase.ACTIVE) main.post { foreground(false) }
    }

    fun reconnectNow() {
        runCatching { socket?.close() }
        synchronized(wake) { wake.notifyAll() }
    }

    private fun connectLoop() {
        var failures = 0
        while (running) {
            if (!prefs.paired) {
                setConn(Conn.UNPAIRED)
                synchronized(wake) { wake.wait(3000) }
                continue
            }
            setConn(Conn.CONNECTING)
            try {
                val fp = Protocol.unhex(prefs.fingerprint!!)
                // Same network first (fast, never leaves the LAN); then the Mac's Tailscale address (any network,
                // no server); then your relay. Every route ends in the same pinned TLS to the Mac.
                val routes = buildList<Pair<String, () -> SSLSocket>> {
                    add("wifi" to { Protocol.open(prefs.host!!, prefs.port, Protocol.Pin(fp), 2500) })
                    prefs.tailnetHost?.let { h -> add("tailnet" to { Protocol.open(h, prefs.tailnetPort, Protocol.Pin(fp), 4000) }) }
                    if (prefs.hasRelay) add("relay" to {
                        Protocol.openViaRelay(prefs.relayHost!!, prefs.relayPort, prefs.relayLine!!, Protocol.Pin(fp))
                    })
                }
                var first: Exception? = null
                var opened: Pair<SSLSocket, String>? = null
                for ((name, open) in routes) {
                    try { opened = open() to name; break } catch (e: Exception) { if (first == null) first = e }
                }
                val (s, via) = opened ?: throw (first ?: java.io.IOException("no route to the computer"))
                LineHub.via.value = via
                s.soTimeout = 75_000
                socket = s
                out = s.outputStream
                send(JSONObject().put("t", "hello").put("platform", "android").put("id", prefs.deviceId).put("token", prefs.token))
                lastPong = System.currentTimeMillis()
                readLoop(s)
            } catch (e: Exception) {
                failures++
                android.util.Log.w("AgentLine", "line dropped: $e")
            } finally {
                runCatching { socket?.close() }
                socket = null; out = null
                LineHub.via.value = null
                if (LineHub.call.value.phase in setOf(Phase.ACTIVE, Phase.INCOMING, Phase.DIALING)) endLocally("connection lost")
            }
            if (!running) break
            if (onlineSince > 0) { failures = 0; onlineSince = 0 }   // it worked for a while: retry fast
            if (prefs.paired) setConn(Conn.OFFLINE)
            if (failures >= 2 && failures % 2 == 0) rediscover()
            val backoff = longArrayOf(1000, 2000, 4000, 8000, 15000)[minOf(failures, 4)]
            synchronized(wake) { wake.wait(backoff) }
        }
    }

    /** The Mac's address changed (new DHCP lease, other network): find it again by its mDNS name. */
    private fun rediscover() {
        val name = prefs.serviceName ?: return
        val done = Object()
        val d = Discovery(this) { list ->
            list.firstOrNull { it.name == name }?.let { m ->
                if (m.host != prefs.host || m.port != prefs.port) { prefs.host = m.host; prefs.port = m.port }
                synchronized(done) { done.notifyAll() }
            }
        }
        runCatching { d.start(); synchronized(done) { done.wait(4000) } }
        d.stop()
    }

    private fun readLoop(s: SSLSocket) {
        val input = DataInputStream(BufferedInputStream(s.inputStream, 16384))
        while (running) {
            val (kind, payload) = try { Protocol.read(input) } catch (e: SocketTimeoutException) { throw e }
            if (kind == 'A') { audio?.play(payload); continue }
            if (kind == 'F') { Updater.chunk(payload); continue }
            if (kind == 'S') { if (LineHub.preview.value != null) VoicePreview.play(payload); continue }
            handle(JSONObject(String(payload)))
        }
    }

    private fun pingLoop() {
        while (running) {
            Thread.sleep(25_000)
            if (LineHub.conn.value == Conn.ONLINE) {
                if (System.currentTimeMillis() - lastPong > 70_000) reconnectNow()
                else runCatching { send(JSONObject().put("t", "ping")) }
            }
        }
    }

    fun send(m: JSONObject) = write(Protocol.json(m))

    /** All socket writes go through one thread: never the UI thread (Android forbids it), and always in order. */
    private val writer = java.util.concurrent.Executors.newSingleThreadExecutor { Thread(it, "line-write") }

    private fun write(bytes: ByteArray) {
        val o = out ?: return
        writer.execute {
            synchronized(writeLock) {
                if (out !== o) return@synchronized          // that connection is gone
                try { o.write(bytes); o.flush() } catch (e: Exception) { runCatching { socket?.close() } }
            }
        }
    }

    // ---------------- messages from the Mac ----------------
    private fun handle(m: JSONObject) {
        when (m.optString("t")) {
            "ping" -> {
                rxWake?.acquire(3000)            // stay awake just long enough to answer from Doze
                send(JSONObject().put("t", "pong"))
                lastPong = System.currentTimeMillis()
            }
            "apk_begin" -> Updater.begin(this, m.optLong("size"), m.optString("sha256"))
            "apk_end" -> Updater.finish(this)
            "welcome" -> {
                prefs.macName = m.optString("mac", prefs.macName)
                m.optString("agent").ifBlank { null }?.let { prefs.agentName = it; LineHub.agent.value = it }
                if (m.has("relay")) prefs.saveRelay(m.optJSONObject("relay"))
                if (m.has("tailnet")) prefs.saveTailnet(m.optJSONObject("tailnet"))
                m.optJSONObject("app")?.let { a ->
                    val v = a.optLong("version")
                    LineHub.update.value = if (v > Updater.installedVersion(this))
                        AppUpdate(v, a.optString("name"), a.optLong("size"), a.optString("sha256")) else null
                }
                onlineSince = System.currentTimeMillis()
                setConn(Conn.ONLINE)
                send(JSONObject().put("t", "state_req"))
            }
            "pong" -> lastPong = System.currentTimeMillis()
            "denied" -> {
                prefs.clearPairing()
                setConn(Conn.UNPAIRED)
                LineHub.toast.tryEmit("The computer no longer recognises this phone. Pair again.")
                runCatching { socket?.close() }
            }
            "state" -> {
                LineHub.server.value = LineHub.parseState(m)
                m.optString("agent").ifBlank { null }?.let { if (it != prefs.agentName) prefs.agentName = it; LineHub.agent.value = it }
            }
            "ring" -> onRing(m.getString("call"), m.optString("subtitle"), m.optString("caller"))
            "connected" -> onConnected(m.getString("call"))
            "caption" -> LineHub.call.value.let { c ->
                LineHub.call.value = c.copy(captions = (c.captions + Caption(m.optString("who"), m.optString("text"))).takeLast(400))
            }
            "phase" -> LineHub.call.value = LineHub.call.value.copy(status = m.optString("phase"))
            "ended" -> if (m.optString("call") == LineHub.call.value.id || LineHub.call.value.id == null) {
                val wasRinging = LineHub.call.value.phase == Phase.INCOMING
                val sub = LineHub.call.value.subtitle
                endLocally(m.optString("reason"))
                if (wasRinging) Notifications.missed(this, sub)
            }
            "toast" -> LineHub.toast.tryEmit(m.optString("text"))
            "saved" -> LineHub.toast.tryEmit("Saved: " + m.optString("title"))
            "sample" -> if (!m.optBoolean("ok")) {
                if (LineHub.preview.value != null) LineHub.toast.tryEmit("Couldn't play that voice")
                LineHub.preview.value = null
            }
            "busy" -> { endLocally("line busy"); LineHub.toast.tryEmit("${LineHub.agent.value} is on another call") }
        }
    }

    // ---------------- calls ----------------
    private fun onRing(id: String, subtitle: String, caller: String = "") {
        VoicePreview.stop()
        if (LineHub.call.value.phase in setOf(Phase.ACTIVE, Phase.DIALING)) {
            send(JSONObject().put("t", "decline").put("call", id)); return
        }
        LineHub.call.value = CallUi(id = id, phase = Phase.INCOMING, subtitle = subtitle, caller = caller)
        getSystemService(NotificationManager::class.java)
            .notify(Notifications.ID_RING, Notifications.incoming(this, subtitle))
    }

    fun answer() {
        val c = LineHub.call.value
        if (c.phase != Phase.INCOMING) return
        Notifications.cancelRing(this)
        LineHub.call.value = c.copy(status = "connecting")
        send(JSONObject().put("t", "answer").put("call", c.id))
    }

    fun decline() {
        val c = LineHub.call.value
        Notifications.cancelRing(this)
        if (c.phase == Phase.INCOMING) send(JSONObject().put("t", "decline").put("call", c.id))
        LineHub.call.value = CallUi()
    }

    fun dial() {
        VoicePreview.stop()
        if (LineHub.conn.value != Conn.ONLINE) { LineHub.toast.tryEmit("Not connected to your computer"); return }
        if (LineHub.call.value.phase != Phase.NONE) return
        LineHub.call.value = CallUi(phase = Phase.DIALING, subtitle = "Calling ${LineHub.agent.value}", status = "connecting")
        send(JSONObject().put("t", "dial"))
        startActivity(Intent(this, CallActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private fun onConnected(id: String) {
        val c = LineHub.call.value
        LineHub.call.value = c.copy(id = id, phase = Phase.ACTIVE, connectedAt = System.currentTimeMillis(),
            subtitle = if (c.phase == Phase.DIALING) "You called ${LineHub.agent.value}" else c.subtitle)
        Notifications.cancelRing(this)
        main.post {
            runCatching { foreground(callActive = true) }
            cpu?.acquire(60 * 60 * 1000L)
            audio = runCatching {
                AudioEngine(this) { pcm -> write(Protocol.audio(pcm)) }.also { it.start(LineHub.call.value.speaker) }
            }.onFailure {
                android.util.Log.w("AgentLine", "audio failed: $it")
                LineHub.toast.tryEmit("Couldn't open the microphone. Check the app's permissions.")
            }.getOrNull()
            updateProximity()
        }
    }

    fun hangup() {
        val c = LineHub.call.value
        if (c.id != null) send(JSONObject().put("t", "hangup").put("call", c.id))
        endLocally("you hung up")
    }

    fun doneTalking() {
        LineHub.call.value.id?.let { send(JSONObject().put("t", "done").put("call", it)) }
    }

    fun setMuted(on: Boolean) {
        audio?.muted = on
        LineHub.call.value = LineHub.call.value.copy(muted = on)
    }

    fun setSpeaker(on: Boolean) {
        LineHub.call.value = LineHub.call.value.copy(speaker = on)
        audio?.route(on)
        updateProximity()
    }

    private fun updateProximity() {
        val p = proximity ?: return
        val want = LineHub.call.value.phase == Phase.ACTIVE && !LineHub.call.value.speaker && audio?.onHeadset != true
        if (want && !p.isHeld) p.acquire(60 * 60 * 1000L) else if (!want && p.isHeld) p.release()
    }

    private fun endLocally(reason: String) {
        val c = LineHub.call.value
        if (c.phase == Phase.NONE) return
        Notifications.cancelRing(this)
        main.post {
            audio?.stop(); audio = null
            if (proximity?.isHeld == true) proximity?.release()
            if (cpu?.isHeld == true) cpu?.release()
            runCatching { foreground(callActive = false) }
        }
        LineHub.call.value = c.copy(phase = Phase.ENDED, endReason = reason)
        main.postDelayed({ if (LineHub.call.value.phase == Phase.ENDED) LineHub.call.value = CallUi() }, 1600)
    }

    fun setAway(on: Boolean) {
        LineHub.server.value = LineHub.server.value.copy(away = on)
        send(JSONObject().put("t", "away").put("on", on))
    }

    fun reviewPrs() = send(JSONObject().put("t", "review_prs"))
    fun setVoice(name: String?) = send(JSONObject().put("t", "set_voice").put("voice", name ?: JSONObject.NULL))
    /** Hear a voice before (or after) choosing it. Tapping the same voice again stops it. */
    fun previewVoice(name: String?) {
        val cur = LineHub.preview.value
        VoicePreview.stop()
        if (cur != null && cur.voice == name) return
        if (LineHub.conn.value != Conn.ONLINE) { LineHub.toast.tryEmit("Not connected to your computer"); return }
        val asked = Preview(name)
        LineHub.preview.value = asked
        send(JSONObject().put("t", "voice_sample").put("voice", name ?: JSONObject.NULL))
        main.postDelayed({                             // the computer didn't answer (offline, or an older daemon)
            if (LineHub.preview.value === asked) {
                LineHub.preview.value = null
                LineHub.toast.tryEmit("Your computer didn't send a sample. Update agentline on the computer and try again.")
            }
        }, 15_000)
    }

    fun setPrs(on: Boolean) {
        LineHub.server.value = LineHub.server.value.let { it.copy(prs = it.prs.copy(enabled = on)) }
        send(JSONObject().put("t", "set_prs").put("on", on))
    }
    fun deleteNote(id: String) {
        LineHub.server.value = LineHub.server.value.let { s -> s.copy(notes = s.notes.filter { it.id != id }) }
        send(JSONObject().put("t", "delete_note").put("id", id))
    }
    fun requestUpdate() = send(JSONObject().put("t", "get_apk"))
    fun refresh() = send(JSONObject().put("t", "state_req"))
}
