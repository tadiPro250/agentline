package io.github.tadipro250.agentline.ui

import android.Manifest
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.CallMade
import androidx.compose.material.icons.automirrored.filled.CallMissed
import androidx.compose.material.icons.automirrored.filled.CallReceived
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.tadipro250.agentline.CallLog
import io.github.tadipro250.agentline.Conn
import io.github.tadipro250.agentline.Discovery
import io.github.tadipro250.agentline.FoundMac
import io.github.tadipro250.agentline.LineHub
import io.github.tadipro250.agentline.LineService
import io.github.tadipro250.agentline.Prefs
import io.github.tadipro250.agentline.Protocol
import io.github.tadipro250.agentline.ServerState
import io.github.tadipro250.agentline.TaskItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

const val LOCAL_NETWORK = "android.permission.ACCESS_LOCAL_NETWORK"   // Android 17+: reaching devices on your Wi-Fi

class MainActivity : ComponentActivity() {
    private val perms = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        LineHub.agent.value = Prefs(this).agentName
        enableEdgeToEdge()
        perms.launch(arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS, LOCAL_NETWORK))
        LineService.start(this)
        lifecycleScopeToasts()
        readPairExtras(intent)
        setContent {
            AppTheme {
                val conn by LineHub.conn.collectAsState()
                val preset by pairPreset.collectAsState()
                Box(Modifier.fillMaxSize().background(Palette.Bg).systemBarsPadding()) {
                    if (conn == Conn.UNPAIRED) {
                        androidx.compose.runtime.key(preset) { PairScreen(preset?.first, preset?.second ?: Protocol.DEFAULT_PORT, preset?.third) }
                    } else AppShell(conn)
                }
            }
        }
    }

    private val pairPreset = kotlinx.coroutines.flow.MutableStateFlow<Triple<String, Int, String?>?>(null)

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        readPairExtras(intent)
    }

    /** `adb shell am start ... --es host <ip> --ei port <port> --es code <code>` pre-fills (and runs) pairing. */
    private fun readPairExtras(i: Intent?) {
        val host = i?.getStringExtra("host") ?: return
        pairPreset.value = Triple(host, i.getIntExtra("port", Protocol.DEFAULT_PORT), i.getStringExtra("code"))
    }

    private fun lifecycleScopeToasts() {
        val scope = kotlinx.coroutines.MainScope()
        scope.launch { LineHub.toast.collect { Toast.makeText(this@MainActivity, it, Toast.LENGTH_LONG).show() } }
    }
}

// ============================ pairing ============================
@Composable
private fun PairScreen(presetHost: String?, presetPort: Int, presetCode: String?) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val found = remember { mutableStateListOf<FoundMac>() }
    var chosen by remember { mutableStateOf<FoundMac?>(presetHost?.let { FoundMac(it, it, presetPort) }) }
    var manual by remember { mutableStateOf(presetHost ?: "") }
    var code by remember { mutableStateOf(presetCode ?: "") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var success by remember { mutableStateOf<String?>(null) }

    DisposableEffect(Unit) {
        val d = Discovery(ctx) { list -> ctx.mainExecutor.execute { found.clear(); found.addAll(list) } }
        d.start()
        onDispose { d.stop() }
    }

    fun doPair() {
        val target = chosen ?: manual.trim().takeIf { it.isNotEmpty() }?.let {
            val parts = it.split(":"); FoundMac(parts[0], parts[0], parts.getOrNull(1)?.toIntOrNull() ?: Protocol.DEFAULT_PORT)
        }
        if (target == null || code.length != 8) { error = "Pick your computer and enter the 8-digit code"; return }
        busy = true; error = null
        scope.launch {
            val r = withContext(Dispatchers.IO) {
                runCatching { LineService.pair(ctx, target.host, target.port, code, if (target.name != target.host) target.name else null) }
            }
            busy = false
            r.onSuccess { (mac, safety) -> success = "Paired with $mac\nSafety code $safety"; LineHub.service?.reconnectNow() }
                .onFailure { error = it.message ?: "Couldn't reach the computer" }
        }
    }
    LaunchedEffect(Unit) { if (presetHost != null && presetCode?.length == 8) doPair() }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 22.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        item {
            Column(Modifier.fillMaxWidth().padding(top = 36.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Orb(64.dp)
                Text("AgentLine", color = Palette.Text, fontSize = 30.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(6.dp))
                Text("Call your AI agent on your computer from anywhere, and let it call you back. Private: just your phone and your computer.",
                    color = Palette.Muted, fontSize = 15.sp, lineHeight = 21.sp)
            }
        }
        item { SectionTitle("1  ·  On your computer, run  agentline pair") }
        item { SectionTitle("2  ·  Pick your computer") }
        if (found.isEmpty()) item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp, color = Palette.Muted)
                Spacer(Modifier.width(10.dp))
                Text("Looking on this Wi-Fi…", color = Palette.Muted, fontSize = 14.sp)
            }
        }
        items(found) { m ->
            val sel = chosen == m
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
                    .background(if (sel) Palette.Accent.copy(alpha = 0.16f) else Palette.Surface)
                    .border(1.dp, if (sel) Palette.Accent else Palette.Line, RoundedCornerShape(16.dp))
                    .clickable { chosen = m; manual = "" }.padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Filled.Computer, null, tint = if (sel) Palette.Accent else Palette.Muted)
                Spacer(Modifier.width(12.dp))
                Column {
                    Text(m.name, color = Palette.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                    Text("${m.host}:${m.port}", color = Palette.Muted, fontSize = 13.sp)
                }
            }
        }
        item {
            Field(manual, { manual = it; chosen = null }, "Or type its address (e.g. 192.168.1.20)", KeyboardType.Uri)
        }
        item { SectionTitle("3  ·  Enter the code") }
        item { Field(code, { code = it.filter(Char::isDigit).take(8) }, "8-digit code", KeyboardType.NumberPassword, mono = true) }
        error?.let { item { Text(it, color = Palette.Red, fontSize = 14.sp) } }
        success?.let { item { Text(it, color = Palette.Green, fontSize = 15.sp, lineHeight = 21.sp) } }
        item {
            Button(::doPair, enabled = !busy, modifier = Modifier.fillMaxWidth().height(54.dp),
                shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) {
                if (busy) CircularProgressIndicator(Modifier.size(20.dp), color = Color.White, strokeWidth = 2.dp)
                else Text("Pair", fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            }
        }
        item {
            Text("Compare the safety code shown after pairing with the one in your terminal. If they differ, someone " +
                "is in the middle: unpair and try again on a network you trust.", color = Palette.Faint, fontSize = 12.sp,
                lineHeight = 17.sp, modifier = Modifier.padding(bottom = 40.dp))
        }
    }
}

@Composable
private fun Field(value: String, onChange: (String) -> Unit, hint: String, type: KeyboardType, mono: Boolean = false) {
    OutlinedTextField(
        value, onChange, Modifier.fillMaxWidth(), singleLine = true,
        placeholder = { Text(hint, color = Palette.Faint) },
        textStyle = androidx.compose.ui.text.TextStyle(color = Palette.Text, fontSize = if (mono) 22.sp else 16.sp,
            fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default, letterSpacing = if (mono) 4.sp else 0.sp),
        keyboardOptions = KeyboardOptions(keyboardType = type, autoCorrectEnabled = false),
        shape = RoundedCornerShape(16.dp),
        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Palette.Accent, unfocusedBorderColor = Palette.Line,
            cursorColor = Palette.Accent),
    )
}

// ============================ setup checks ============================
@Composable
internal fun SetupWarnings(refresh: Int, onFix: () -> Unit) {
    val ctx = LocalContext.current
    val nm = ctx.getSystemService(NotificationManager::class.java)
    val pm = ctx.getSystemService(PowerManager::class.java)
    val issues = buildList {
        if (ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
            add("Allow the microphone so your agent can hear you" to Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:${ctx.packageName}")))
        if (android.os.Build.VERSION.SDK_INT >= 36 && ctx.checkSelfPermission(LOCAL_NETWORK) != PackageManager.PERMISSION_GRANTED)
            add("Allow local network access so the phone can reach your computer" to Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:${ctx.packageName}")))
        if (!nm.areNotificationsEnabled())
            add("Allow notifications so calls can ring" to Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, ctx.packageName))
        if (android.os.Build.VERSION.SDK_INT >= 34 && !nm.canUseFullScreenIntent())
            add("Allow full-screen calls on the lock screen" to Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,
                Uri.parse("package:${ctx.packageName}")))
        if (!pm.isIgnoringBatteryOptimizations(ctx.packageName))
            add("Let the line stay open in the background" to Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:${ctx.packageName}")))
    }
    @Suppress("UNUSED_EXPRESSION") refresh
    if (issues.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        issues.forEach { (text, intent) ->
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Palette.Amber.copy(alpha = 0.12f))
                .clickable { runCatching { ctx.startActivity(intent) }; onFix() }.padding(14.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.Warning, null, tint = Palette.Amber, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(10.dp))
                Text(text, color = Palette.Text, fontSize = 14.sp, modifier = Modifier.weight(1f))
                Text("Fix", color = Palette.Amber, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}


