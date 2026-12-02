package io.github.tadipro250.agentline.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.CallMade
import androidx.compose.material.icons.automirrored.filled.CallMissed
import androidx.compose.material.icons.automirrored.filled.CallReceived
import androidx.compose.material.icons.automirrored.filled.Notes
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.material.icons.filled.BookmarkBorder
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Laptop
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.RecordVoiceOver
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.SystemUpdate
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.outlined.Bookmarks
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Phone
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.tadipro250.agentline.CallLog
import io.github.tadipro250.agentline.Conn
import io.github.tadipro250.agentline.LineHub
import io.github.tadipro250.agentline.Note
import io.github.tadipro250.agentline.Prefs
import io.github.tadipro250.agentline.Preview
import io.github.tadipro250.agentline.Protocol
import io.github.tadipro250.agentline.ServerState
import io.github.tadipro250.agentline.TaskItem
import io.github.tadipro250.agentline.VoicePreview
import java.util.Calendar

private data class Tab(val label: String, val on: ImageVector, val off: ImageVector)

private val TABS = listOf(
    Tab("Home", Icons.Filled.Home, Icons.Outlined.Home),
    Tab("Saved", Icons.Filled.Bookmark, Icons.Outlined.Bookmarks),
    Tab("Calls", Icons.Filled.Phone, Icons.Outlined.Phone),
    Tab("Settings", Icons.Filled.Settings, Icons.Outlined.Settings),
)

@Composable
fun AppShell(conn: Conn) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var openNote by remember { mutableStateOf<Note?>(null) }
    val server by LineHub.server.collectAsState()
    LaunchedEffect(conn) { if (conn == Conn.ONLINE) LineHub.service?.refresh() }

    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f)) {
            when (tab) {
                0 -> HomeTab(conn, server, onOpen = { openNote = it }, goTo = { tab = it })
                1 -> SavedTab(server, onOpen = { openNote = it })
                2 -> CallsTab(server)
                else -> SettingsTab(conn, server)
            }
        }
        NavigationBar(containerColor = Palette.Nav, tonalElevation = 0.dp) {
            TABS.forEachIndexed { i, t ->
                NavigationBarItem(
                    selected = tab == i, onClick = { tab = i },
                    icon = { Icon(if (tab == i) t.on else t.off, t.label) },
                    label = { Text(t.label, fontSize = 12.sp) },
                    colors = NavigationBarItemDefaults.colors(
                        selectedIconColor = Palette.Accent, selectedTextColor = Palette.Text,
                        indicatorColor = Palette.Accent.copy(alpha = 0.16f),
                        unselectedIconColor = Palette.Muted, unselectedTextColor = Palette.Muted,
                    ),
                )
            }
        }
    }
    openNote?.let { n -> NoteSheet(n) { openNote = null } }
}

private val listPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 28.dp)

// ============================ Home ============================
@Composable
private fun HomeTab(conn: Conn, server: ServerState, onOpen: (Note) -> Unit, goTo: (Int) -> Unit) {
    val ctx = LocalContext.current
    val prefs = remember { Prefs(ctx) }
    val via by LineHub.via.collectAsState()
    var refresh by remember { mutableIntStateOf(0) }
    val hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)
    val hello = when (hour) { in 5..11 -> "Good morning"; in 12..17 -> "Good afternoon"; else -> "Good evening" }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = listPadding, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            ScreenTitle(hello, null) { ConnPill(conn, server.mac.ifBlank { prefs.macName ?: "Mac" }, via) }
        }
        item { SetupWarnings(refresh) { refresh++ } }
        item { UpdateCard() }
        item { CallHero(conn) }
        item { TrySaying() }
        item { AwayRow(server, conn) }

        val active = server.tasks.filter { it.state == "running" || it.state == "blocked" }
        val recentJobs = (active + server.tasks.filter { it !in active }).take(5)
        item { SectionHeader("On your Mac") }
        if (recentJobs.isEmpty()) item {
            Card { Text("Jobs you hand off on a call show up here while ${LineHub.agent.value} works on them, and it calls you when " +
                "they're done.", color = Palette.Muted, fontSize = 14.sp, lineHeight = 20.sp) }
        } else items(recentJobs, key = { "job" + (it.id ?: it.started) }) { TaskRow(it) }

        if (server.notes.isNotEmpty()) {
            item { SectionHeader("Saved", "See all") { goTo(1) } }
            items(server.notes.take(3), key = { "note" + it.id }) { NoteRow(it) { onOpen(it) } }
        }
        if (server.prs.enabled) item { PrCard(server, conn) }
    }
}

@Composable
private fun CallHero(conn: Conn) {
    val online = conn == Conn.ONLINE
    Box(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(28.dp))
            .background(Brush.linearGradient(listOf(Color(0xFF41241A), Color(0xFF231712), Palette.Surface)))
            .border(1.dp, Palette.Line, RoundedCornerShape(28.dp)).padding(22.dp),
    ) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(64.dp), contentAlignment = Alignment.Center) { Orb(34.dp) }
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text("Call ${LineHub.agent.collectAsState().value}", color = Palette.Text, fontSize = 24.sp, fontWeight = FontWeight.SemiBold)
                    Text(if (online) "Ready on your Mac" else if (conn == Conn.CONNECTING) "Connecting to your Mac…"
                        else "Your Mac is offline", color = if (online) Palette.Green else Palette.Muted, fontSize = 14.sp)
                }
            }
            Spacer(Modifier.height(14.dp))
            Text("Ask anything, the way you'd ask a person: look something up, save it for later, or get " +
                "something done on your Mac.", color = Palette.Muted, fontSize = 15.sp, lineHeight = 21.sp)
            Spacer(Modifier.height(18.dp))
            Row(
                Modifier.fillMaxWidth().height(54.dp).clip(RoundedCornerShape(18.dp))
                    .background(if (online) Palette.Green else Palette.SurfaceHi)
                    .clickable(enabled = online) { LineHub.service?.dial() },
                horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Filled.Call, null, tint = if (online) Color.White else Palette.Faint, modifier = Modifier.size(22.dp))
                Spacer(Modifier.width(10.dp))
                Text("Call", color = if (online) Color.White else Palette.Faint, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

private val EXAMPLES = listOf(
    "“What's the weather tomorrow? Keep it for me.”",
    "“Find a good ramen place near the office.”",
    "“Summarise the PDFs in my Downloads.”",
    "“Fix the failing test in my project.”",
    "“What are you working on right now?”",
    "“Remind me what you saved yesterday.”",
)

@Composable
private fun TrySaying() {
    Column {
        Text("Try saying", color = Palette.Faint, fontSize = 13.sp, fontWeight = FontWeight.Medium,
            modifier = Modifier.padding(start = 4.dp, bottom = 8.dp))
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(EXAMPLES) { e ->
                Text(e, color = Palette.Text, fontSize = 14.sp, modifier = Modifier.clip(RoundedCornerShape(14.dp))
                    .background(Palette.Surface).border(1.dp, Palette.Line, RoundedCornerShape(14.dp))
                    .padding(horizontal = 14.dp, vertical = 10.dp))
            }
        }
    }
}

@Composable
private fun AwayRow(server: ServerState, conn: Conn) {
    Card(pad = 16) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Filled.RecordVoiceOver, if (server.away) Palette.Accent else Palette.Muted)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("Away mode", color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                Text(if (server.away) "${LineHub.agent.value} calls you when a job needs you." else "${LineHub.agent.value} only calls when you ask it to.",
                    color = Palette.Muted, fontSize = 13.sp, lineHeight = 18.sp)
            }
            Switch(server.away, { LineHub.service?.setAway(it) }, enabled = conn == Conn.ONLINE,
                colors = SwitchDefaults.colors(checkedTrackColor = Palette.Accent))
        }
    }
}

@Composable
private fun PrCard(server: ServerState, conn: Conn) {
    val can = conn == Conn.ONLINE && !server.prs.running
    Card(pad = 16) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Pull request reviews", color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                Text(when {
                    server.prs.running -> "Reviewing now…"
                    server.prs.queued == 0 -> "Nothing waiting for you"
                    else -> "${server.prs.queued} waiting for you"
                }, color = Palette.Muted, fontSize = 13.sp)
            }
            Text("Review now", color = if (can) Palette.Accent else Palette.Faint, fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold, modifier = Modifier.clip(RoundedCornerShape(10.dp))
                    .clickable(enabled = can) { LineHub.service?.reviewPrs() }.padding(8.dp))
        }
    }
}

@Composable
private fun TaskRow(t: TaskItem) {
    val (label, color) = when (t.state) {
        "running" -> "Working" to Palette.Amber
        "blocked" -> "Needs you" to Palette.Red
        "done" -> "Done" to Palette.Green
        "failed" -> "Didn't start" to Palette.Red
        else -> t.state.replaceFirstChar { it.uppercase() } to Palette.Muted
    }
    var open by remember { mutableStateOf(false) }
    Card(pad = 14, onClick = { open = !open }, modifier = Modifier.animateContentSize()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Filled.Laptop, color, 36)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(t.label, color = Palette.Text, fontSize = 15.sp, maxLines = if (open) 6 else 1,
                    overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
                Text(listOf(t.project.ifBlank { if (t.kind == "prs") "Pull requests" else "General" }, ago(t.started))
                    .filter { it.isNotBlank() }.joinToString(" · "), color = Palette.Faint, fontSize = 12.sp)
            }
            Spacer(Modifier.width(8.dp))
            Pill(label, color, dot = t.state == "running")
        }
        if (open && t.text.isNotBlank() && t.text != t.label) {
            Spacer(Modifier.height(10.dp))
            Text(t.text, color = Palette.Muted, fontSize = 14.sp, lineHeight = 20.sp)
        }
    }
}

// ============================ Saved ============================
@Composable
private fun SavedTab(server: ServerState, onOpen: (Note) -> Unit) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = listPadding, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { ScreenTitle("Saved", "Look-ups and results ${LineHub.agent.value} kept for you") }
        if (server.notes.isEmpty()) item {
            EmptyState(Icons.Filled.BookmarkBorder, "Nothing saved yet",
                "On a call, ask ${LineHub.agent.value} to look something up and keep it, or to save a note. Results from jobs land " +
                    "here too.")
        }
        items(server.notes, key = { it.id }) { NoteRow(it) { onOpen(it) } }
    }
}

@Composable
private fun NoteRow(n: Note, onClick: () -> Unit) {
    Card(pad = 16, onClick = onClick) {
        Row(verticalAlignment = Alignment.Top) {
            IconBadge(Icons.AutoMirrored.Filled.Notes, Palette.Accent, 36)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(n.title, color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium, maxLines = 2,
                    overflow = TextOverflow.Ellipsis)
                val preview = plainPreview(n.body)
                if (preview.isNotBlank()) {
                    Spacer(Modifier.height(3.dp))
                    Text(preview, color = Palette.Muted, fontSize = 13.sp, lineHeight = 18.sp, maxLines = 2,
                        overflow = TextOverflow.Ellipsis)
                }
                Spacer(Modifier.height(5.dp))
                Text(ago(n.at) + (if (n.source == "call") " · from a call" else if (n.source.isNotBlank()) " · ${n.source}" else ""),
                    color = Palette.Faint, fontSize = 12.sp)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NoteSheet(n: Note, onClose: () -> Unit) {
    val ctx = LocalContext.current
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var confirm by remember { mutableStateOf(false) }
    var copied by remember { mutableStateOf(false) }
    ModalBottomSheet(onClose, sheetState = sheet, containerColor = Palette.Surface,
        dragHandle = { Box(Modifier.padding(top = 10.dp, bottom = 6.dp).size(40.dp, 4.dp).clip(CircleShape).background(Palette.Line)) }) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 22.dp)
            .navigationBarsPadding().padding(bottom = 24.dp)) {
            Text(n.title, color = Palette.Text, fontSize = 22.sp, fontWeight = FontWeight.SemiBold, lineHeight = 28.sp)
            Text(ago(n.at) + if (n.source == "call") " · from a call" else "", color = Palette.Faint, fontSize = 13.sp)
            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SheetAction(if (copied) Icons.Filled.Check else Icons.Filled.ContentCopy, if (copied) "Copied" else "Copy") {
                    ctx.getSystemService(ClipboardManager::class.java)
                        .setPrimaryClip(ClipData.newPlainText(n.title, "${n.title}\n\n${n.body}"))
                    copied = true
                }
                SheetAction(Icons.Filled.Share, "Share") {
                    ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain")
                        .putExtra(Intent.EXTRA_SUBJECT, n.title).putExtra(Intent.EXTRA_TEXT, "${n.title}\n\n${n.body}"), null))
                }
                SheetAction(Icons.Filled.DeleteOutline, "Delete", Palette.Red) { confirm = true }
            }
            Spacer(Modifier.height(18.dp))
            Box(Modifier.fillMaxWidth().height(1.dp).background(Palette.Line))
            Spacer(Modifier.height(16.dp))
            MarkdownBody(n.body.ifBlank { "(empty)" })
        }
    }
    if (confirm) AlertDialog(
        onDismissRequest = { confirm = false }, containerColor = Palette.SurfaceHi,
        title = { Text("Delete “${n.title}”?", color = Palette.Text) },
        text = { Text("It's removed from your phone and your Mac.", color = Palette.Muted) },
        confirmButton = { TextButton({ LineHub.service?.deleteNote(n.id); confirm = false; onClose() }) {
            Text("Delete", color = Palette.Red) } },
        dismissButton = { TextButton({ confirm = false }) { Text("Keep", color = Palette.Text) } },
    )
}

@Composable
private fun SheetAction(icon: ImageVector, label: String, tint: Color = Palette.Text, onClick: () -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(50)).background(Palette.SurfaceHi).clickable(onClick = onClick)
        .padding(horizontal = 14.dp, vertical = 9.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(17.dp))
        Spacer(Modifier.width(6.dp))
        Text(label, color = tint, fontSize = 14.sp, fontWeight = FontWeight.Medium)
    }
}

// ============================ Calls ============================
@Composable
private fun CallsTab(server: ServerState) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = listPadding, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { ScreenTitle("Calls", "Tap a call to read it back") }
        if (server.calls.isEmpty()) item {
            EmptyState(Icons.Outlined.Phone, "No calls yet", "Call ${LineHub.agent.value} from Home, or turn on away mode so it can " +
                "call you when a job needs you.")
        }
        items(server.calls, key = { "c" + it.at }) { CallRow(it) }
    }
}

@Composable
private fun CallRow(c: CallLog) {
    var open by remember { mutableStateOf(false) }
    val (icon, tint) = when {
        !c.answered -> Icons.AutoMirrored.Filled.CallMissed to Palette.Red
        c.dir == "in" -> Icons.AutoMirrored.Filled.CallMade to Palette.Green
        else -> Icons.AutoMirrored.Filled.CallReceived to Palette.Accent
    }
    Card(pad = 14, onClick = { open = !open }, modifier = Modifier.animateContentSize()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(icon, tint, 36)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(if (c.dir == "in") "You called ${c.caller.ifBlank { LineHub.agent.value }}"
                     else c.subtitle.ifBlank { "${c.caller.ifBlank { LineHub.agent.value }} called you" },
                    color = Palette.Text, fontSize = 15.sp, fontWeight = FontWeight.Medium,
                    maxLines = if (open) 3 else 1, overflow = TextOverflow.Ellipsis)
                Text(ago(c.at) + if (c.answered) " · %d:%02d".format(c.secs / 60, c.secs % 60) else " · ${c.reason ?: "missed"}",
                    color = Palette.Faint, fontSize = 12.sp)
            }
            if (c.transcript.isNotEmpty()) Text("${c.transcript.size}", color = Palette.Faint, fontSize = 12.sp)
        }
        if (open) {
            Spacer(Modifier.height(12.dp))
            if (c.transcript.isEmpty()) Text("Nothing was said on this call.", color = Palette.Faint, fontSize = 13.sp)
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                c.transcript.forEach { Bubble(it.who, it.text, compact = true, agent = c.caller.ifBlank { null }) }
            }
        }
    }
}

// ============================ Settings ============================
@Composable
private fun SettingsTab(conn: Conn, server: ServerState) {
    val ctx = LocalContext.current
    val prefs = remember { Prefs(ctx) }
    val via by LineHub.via.collectAsState()
    var unpair by remember { mutableStateOf(false) }
    val version = remember {
        runCatching { ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName }.getOrNull() ?: ""
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = listPadding, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { ScreenTitle("Settings") }

        item { SectionHeader("Your Mac") }
        item {
            Card {
                SettingLine("Mac", server.mac.ifBlank { prefs.macName ?: "—" })
                SettingLine("Connection", when (conn) {
                    Conn.ONLINE -> when (via) {
                        "relay" -> "Online · through your relay"
                        "tailnet" -> "Online · over Tailscale"
                        else -> "Online · same network"
                    }
                    Conn.CONNECTING -> "Connecting…"
                    Conn.OFFLINE -> "Offline" + if (prefs.hasRelay) "" else " · no relay set up for other networks"
                    Conn.UNPAIRED -> "Not paired"
                })
                SettingLine("Safety code", prefs.fingerprint?.let { Protocol.safety(Protocol.unhex(it)) } ?: "—", mono = true)
                Spacer(Modifier.height(6.dp))
                Text("Reconnect", color = Palette.Accent, fontSize = 14.sp, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable { LineHub.service?.reconnectNow() }
                        .padding(vertical = 6.dp))
            }
        }

        item { SectionHeader("${LineHub.agent.value}'s voice") }
        item { VoiceCard(server, conn) }

        item { SectionHeader("Calls from ${LineHub.agent.value}") }
        item { AwayRow(server, conn) }

        item { SectionHeader("Extras") }
        item {
            Card(pad = 16) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Pull request reviews", color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                        Text(if (server.prs.enabled) "${LineHub.agent.value} reviews PRs waiting on you in batches and calls you with " +
                            "the drafts. Needs the GitHub CLI on your Mac." else "For developers: batch-review pull " +
                            "requests waiting on you (needs the GitHub CLI on your Mac).",
                            color = Palette.Muted, fontSize = 13.sp, lineHeight = 18.sp)
                        if (server.prs.enabled && server.prs.rule.isNotBlank())
                            Text(server.prs.rule.replaceFirstChar { it.uppercase() } + ".", color = Palette.Faint,
                                fontSize = 12.sp, lineHeight = 17.sp, modifier = Modifier.padding(top = 4.dp))
                    }
                    Spacer(Modifier.width(10.dp))
                    Switch(server.prs.enabled, { LineHub.service?.setPrs(it) }, enabled = conn == Conn.ONLINE,
                        colors = SwitchDefaults.colors(checkedTrackColor = Palette.Accent))
                }
            }
        }

        item { SectionHeader("App") }
        item { UpdateCard() }
        item {
            Card {
                SettingLine("Version", version)
                SettingLine("Source", "Open source · agentline")
                Spacer(Modifier.height(6.dp))
                Text("Unpair this phone", color = Palette.Red, fontSize = 14.sp, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable { unpair = true }.padding(vertical = 6.dp))
            }
        }
    }
    if (unpair) AlertDialog(
        onDismissRequest = { unpair = false }, containerColor = Palette.SurfaceHi,
        title = { Text("Unpair this phone?", color = Palette.Text) },
        text = { Text("${LineHub.agent.value} won't be able to call you, and you'll need a new code from  agentline pair  to " +
            "connect again.", color = Palette.Muted) },
        confirmButton = { TextButton({ prefs.clearPairing(); LineHub.service?.reconnectNow(); unpair = false }) {
            Text("Unpair", color = Palette.Red) } },
        dismissButton = { TextButton({ unpair = false }) { Text("Cancel", color = Palette.Text) } },
    )
}

@Composable
private fun SettingLine(label: String, value: String, mono: Boolean = false) {
    Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, color = Palette.Muted, fontSize = 14.sp, modifier = Modifier.width(110.dp))
        Text(value, color = Palette.Text, fontSize = 14.sp, fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
            modifier = Modifier.weight(1f))
    }
}

private fun qualityLabel(q: String) = when (q) {
    "siri" -> "Natural"; "premium" -> "Premium"; "enhanced" -> "Enhanced"; else -> "Basic"
}

@Composable
private fun VoiceCard(server: ServerState, conn: Conn) {
    val v = server.voice
    var open by remember { mutableStateOf(false) }
    val online = conn == Conn.ONLINE
    val preview by LineHub.preview.collectAsState()
    DisposableEffect(Unit) { onDispose { VoicePreview.stop() } }     // leaving Settings stops a sample
    Card(pad = 16, modifier = Modifier.animateContentSize()) {
        Row(Modifier.fillMaxWidth().clickable(enabled = v.options.isNotEmpty()) {
            open = !open
            if (!open) VoicePreview.stop()
        }, verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Filled.RecordVoiceOver, Palette.Accent)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(v.current.ifBlank { "—" }, color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                val q = v.options.firstOrNull { it.name == v.current }?.quality
                Text((if (v.auto) "Automatic · " else "") + (q?.let { qualityLabel(it) } ?: "") + " voice",
                    color = Palette.Muted, fontSize = 13.sp)
            }
            Text(if (open) "Done" else "Change", color = if (online) Palette.Accent else Palette.Faint, fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold)
        }
        if (open) {
            Spacer(Modifier.height(6.dp))
            Text("Tap a voice to use it and hear how it sounds. ▶ just plays a sample.", color = Palette.Faint,
                fontSize = 12.sp, lineHeight = 17.sp, modifier = Modifier.padding(start = 10.dp, bottom = 6.dp))
            VoiceChoice("Automatic", "The most natural voice on your Mac", v.auto, online, preview, null) {
                if (!v.auto) LineHub.service?.setVoice(null)
                LineHub.service?.previewVoice(null)
            }
            v.options.forEach { o ->
                VoiceChoice(o.name, qualityLabel(o.quality) + " · " + o.locale.replace('_', '-'),
                    !v.auto && o.name == v.current, online, preview, o.name) {
                    if (v.auto || o.name != v.current) LineHub.service?.setVoice(o.name)
                    LineHub.service?.previewVoice(o.name)
                }
            }
            if (v.options.none { it.quality != "standard" }) {
                Spacer(Modifier.height(8.dp))
                Text("For a voice that sounds like a person, download one on your Mac: System Settings → " +
                    "Accessibility → Spoken Content → System voice → Manage Voices (pick a Premium or Siri voice).",
                    color = Palette.Faint, fontSize = 12.sp, lineHeight = 17.sp)
            }
        }
    }
}

/** One voice: tap the row to choose it (and hear it); the round button only plays a sample. */
@Composable
private fun VoiceChoice(name: String, detail: String, selected: Boolean, enabled: Boolean, preview: Preview?,
                        voice: String?, onChoose: () -> Unit) {
    val mine = preview != null && preview.voice == voice
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
        .background(if (selected) Palette.Accent.copy(alpha = 0.12f) else Color.Transparent)
        .clickable(enabled = enabled, onClick = onChoose).padding(start = 10.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(name, color = Palette.Text, fontSize = 15.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
                if (selected) {
                    Spacer(Modifier.width(6.dp))
                    Icon(Icons.Filled.Check, null, tint = Palette.Accent, modifier = Modifier.size(16.dp))
                }
            }
            Text(if (mine && preview!!.playing) "Playing sample…" else if (mine) "Getting a sample from your Mac…" else detail,
                color = if (mine) Palette.AccentHi else Palette.Faint, fontSize = 12.sp)
        }
        Box(Modifier.size(40.dp).clip(CircleShape)
            .background(if (mine) Palette.Accent.copy(alpha = 0.2f) else Palette.SurfaceHi)
            .clickable(enabled = enabled) { LineHub.service?.previewVoice(voice) },
            contentAlignment = Alignment.Center) {
            when {
                mine && !preview!!.playing -> CircularProgressIndicator(Modifier.size(18.dp), color = Palette.Accent,
                    strokeWidth = 2.dp)
                mine -> Icon(Icons.Filled.Stop, "Stop sample", tint = Palette.Accent, modifier = Modifier.size(20.dp))
                else -> Icon(Icons.Filled.PlayArrow, "Play a sample of $name",
                    tint = if (enabled) Palette.Text else Palette.Faint, modifier = Modifier.size(22.dp))
            }
        }
    }
}

// ============================ shared bits ============================
@Composable
fun ConnPill(conn: Conn, mac: String, via: String?) {
    val (label, color) = when (conn) {
        Conn.ONLINE -> when (via) {
            "relay" -> "$mac · relay"
            "tailnet" -> "$mac · Tailscale"
            else -> mac
        } to Palette.Green
        Conn.CONNECTING -> "Connecting" to Palette.Amber
        Conn.OFFLINE -> "Mac offline" to Palette.Red
        Conn.UNPAIRED -> "Not paired" to Palette.Muted
    }
    Row(
        Modifier.clip(RoundedCornerShape(50)).background(Palette.Surface).border(1.dp, Palette.Line, RoundedCornerShape(50))
            .padding(horizontal = 12.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(7.dp))
        Text(label, color = Palette.Text, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.widthIn(max = 150.dp))
    }
}

@Composable
fun UpdateCard() {
    val ctx = LocalContext.current
    val update by LineHub.update.collectAsState()
    val progress by LineHub.updateProgress.collectAsState()
    val u = update ?: return
    Card(pad = 14, onClick = onClick@{
        if (progress != null) return@onClick
        if (!ctx.packageManager.canRequestPackageInstalls()) {
            LineHub.toast.tryEmit("Allow AgentLine to install updates from your Mac, then tap again")
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}")))
        } else LineHub.service?.requestUpdate()
    }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Filled.SystemUpdate, Palette.Accent, 36)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("Update ready from your Mac", color = Palette.Text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
                Text(progress?.let { "Downloading… ${(it * 100).toInt()}%" } ?: "Version ${u.name} · ${u.size / 1024} KB",
                    color = Palette.Muted, fontSize = 12.sp)
            }
            if (progress == null) Text("Install", color = Palette.Accent, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        }
    }
}
