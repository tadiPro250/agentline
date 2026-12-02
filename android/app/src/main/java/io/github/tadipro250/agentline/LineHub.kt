package io.github.tadipro250.agentline

import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import org.json.JSONObject

enum class Conn { UNPAIRED, CONNECTING, ONLINE, OFFLINE }
enum class Phase { NONE, INCOMING, DIALING, ACTIVE, ENDED }

data class Caption(val who: String, val text: String)
data class TaskItem(
    val id: String?, val project: String, val text: String, val title: String, val state: String,
    val started: Long, val kind: String,
) {
    /** What to show: the short title the job was given, else the request itself. */
    val label get() = title.removePrefix("☎").trim().ifBlank { text }
}
data class PrInfo(
    val enabled: Boolean = false, val queued: Int = 0, val items: List<String> = emptyList(),
    val running: Boolean = false, val rule: String = "",
)
data class CallLog(
    val dir: String, val subtitle: String, val at: Long, val secs: Int, val answered: Boolean,
    val reason: String?, val transcript: List<Caption>, val caller: String = "",
)
data class Note(val id: String, val title: String, val body: String, val source: String, val at: Long)
data class VoiceOption(val name: String, val locale: String, val quality: String)
data class VoiceInfo(val current: String = "", val auto: Boolean = true, val options: List<VoiceOption> = emptyList(),
                     val hint: String = "")      // the computer's own tip for a more natural voice
data class ServerState(
    val away: Boolean = false, val mac: String = "", val tasks: List<TaskItem> = emptyList(),
    val prs: PrInfo = PrInfo(), val calls: List<CallLog> = emptyList(), val notes: List<Note> = emptyList(),
    val voice: VoiceInfo = VoiceInfo(), val assistant: Boolean = true, val loaded: Boolean = false,
)
/** A voice sample being fetched (playing = false) or played. `voice` null = the automatic choice. */
data class Preview(val voice: String?, val playing: Boolean = false)
data class AppUpdate(val version: Long, val name: String, val size: Long, val sha256: String)
data class CallUi(
    val id: String? = null, val phase: Phase = Phase.NONE, val subtitle: String = "",
    val connectedAt: Long = 0, val status: String = "", val captions: List<Caption> = emptyList(),
    val muted: Boolean = false, val speaker: Boolean = false, val endReason: String? = null,
    val caller: String = "",
)

/** Shared state between the service and the screens. */
object LineHub {
    val conn = MutableStateFlow(Conn.UNPAIRED)
    val server = MutableStateFlow(ServerState())
    val call = MutableStateFlow(CallUi())
    val level = MutableStateFlow(0f)            // live audio level for the call orb
    val via = MutableStateFlow<String?>(null)   // "wifi" (direct), "tailnet" (Tailscale) or "relay"
    val agent = MutableStateFlow("Assistant")  // the agent's name as the computer reports it ("Claude", "Codex"…)

    /** Who's on the line: the agent that placed this call, else the one that answers on the Mac. */
    fun caller(c: CallUi = call.value) = c.caller.ifBlank { agent.value }
    val update = MutableStateFlow<AppUpdate?>(null)
    val updateProgress = MutableStateFlow<Float?>(null)
    val preview = MutableStateFlow<Preview?>(null)
    val toast = MutableSharedFlow<String>(extraBufferCapacity = 4)
    @Volatile var service: LineService? = null

    private fun <T> JSONArray?.map(f: (JSONObject) -> T): List<T> =
        if (this == null) emptyList() else (0 until length()).map { f(getJSONObject(it)) }

    private fun ms(o: JSONObject, k: String) = (o.optDouble(k, 0.0) * 1000).toLong()

    fun parseState(m: JSONObject): ServerState {
        fun caps(a: JSONArray?) = a.map { Caption(it.optString("who"), it.optString("text")) }
        val tasks = m.optJSONArray("tasks").map { t ->
            TaskItem(t.optString("id").ifEmpty { null }.takeIf { it != "null" }, t.optString("project"),
                t.optString("text"), t.optString("title").takeIf { it != "null" } ?: "", t.optString("state"),
                ms(t, "started"), t.optString("kind"))
        }
        val p = m.optJSONObject("prs")
        val prs = if (p == null) PrInfo() else PrInfo(
            p.optBoolean("enabled"), p.optInt("queued"), p.optJSONArray("items").map { it.optString("title") },
            p.optBoolean("batch_running"), p.optString("rule"),
        )
        val calls = m.optJSONArray("calls").map { c ->
            CallLog(c.optString("dir"), c.optString("subtitle"), ms(c, "at"), c.optInt("secs"), c.optBoolean("answered"),
                c.optString("reason").ifEmpty { null }?.takeIf { it != "null" }, caps(c.optJSONArray("transcript")),
                c.optString("caller").takeIf { it != "null" } ?: "")
        }
        val notes = m.optJSONArray("notes").map { n ->
            Note(n.optString("id"), n.optString("title"), n.optString("body"), n.optString("source"), ms(n, "at"))
        }
        val v = m.optJSONObject("voice")
        val voice = if (v == null) VoiceInfo() else VoiceInfo(
            v.optString("current").takeIf { it != "null" } ?: "", v.optBoolean("auto", true),
            v.optJSONArray("options").map { VoiceOption(it.optString("name"), it.optString("locale"), it.optString("quality")) },
            v.optString("hint").takeIf { it != "null" } ?: "",
        )
        return ServerState(m.optBoolean("away"), m.optString("mac"), tasks, prs, calls, notes, voice,
            m.optBoolean("assistant", true), loaded = true)
    }
}
