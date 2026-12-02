package io.github.tadipro250.agentline

import android.content.Context
import java.util.UUID

/** Pairing lives in app-private storage; only this app (and nothing in the cloud) can read it. */
class Prefs(ctx: Context) {
    private val p = ctx.getSharedPreferences("line", Context.MODE_PRIVATE)

    var host: String?
        get() = p.getString("host", null)
        set(v) = p.edit().putString("host", v).apply()
    var port: Int
        get() = p.getInt("port", Protocol.DEFAULT_PORT)
        set(v) = p.edit().putInt("port", v).apply()
    var fingerprint: String?
        get() = p.getString("fp", null)
        set(v) = p.edit().putString("fp", v).apply()
    var token: String?
        get() = p.getString("token", null)
        set(v) = p.edit().putString("token", v).apply()
    var macName: String?
        get() = p.getString("mac", null)
        set(v) = p.edit().putString("mac", v).apply()
    var serviceName: String?          // mDNS name, to find the computer again if its address changes
        get() = p.getString("svc", null)
        set(v) = p.edit().putString("svc", v).apply()
    val deviceId: String
        get() = p.getString("id", null) ?: UUID.randomUUID().toString().replace("-", "").also {
            p.edit().putString("id", it).apply()
        }

    // Your relay (optional): how to reach the Mac from other networks. The line ID only routes; it isn't a secret.
    var relayHost: String?
        get() = p.getString("relay_host", null)
        set(v) = p.edit().putString("relay_host", v).apply()
    var relayPort: Int
        get() = p.getInt("relay_port", 443)
        set(v) = p.edit().putInt("relay_port", v).apply()
    var relayLine: String?
        get() = p.getString("relay_line", null)
        set(v) = p.edit().putString("relay_line", v).apply()

    fun saveRelay(r: org.json.JSONObject?) {
        if (r == null) { relayHost = null; relayLine = null; return }
        relayHost = r.optString("host").ifEmpty { null }
        relayPort = r.optInt("port", 443)
        relayLine = r.optString("line").ifEmpty { null }
    }

    val hasRelay get() = relayHost != null && relayLine != null

    // The Mac's Tailscale address (optional): reachable from any network while Tailscale runs on this phone.
    var tailnetHost: String?
        get() = p.getString("tailnet_host", null)
        set(v) = p.edit().putString("tailnet_host", v).apply()
    var tailnetPort: Int
        get() = p.getInt("tailnet_port", Protocol.DEFAULT_PORT)
        set(v) = p.edit().putInt("tailnet_port", v).apply()

    fun saveTailnet(t: org.json.JSONObject?) {
        tailnetHost = t?.optString("host")?.ifEmpty { null }
        if (t != null) tailnetPort = t.optInt("port", Protocol.DEFAULT_PORT)
    }

    var agentName: String
        get() = p.getString("agent", null) ?: "Assistant"
        set(v) = p.edit().putString("agent", v).apply()

    val paired get() = token != null && fingerprint != null && host != null

    fun clearPairing() = p.edit().remove("token").remove("fp").remove("mac").remove("svc").apply()
}
