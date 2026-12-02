package io.github.tadipro250.agentline.ui

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.CallEnd
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MicOff
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.tadipro250.agentline.CallUi
import io.github.tadipro250.agentline.LineHub
import io.github.tadipro250.agentline.Phase
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class CallActivity : ComponentActivity() {
    companion object { const val ANSWER = "io.github.tadipro250.agentline.ANSWER" }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        handle(intent)
        setContent {
            AppTheme {
                val call by LineHub.call.collectAsState()
                LaunchedEffect(call.phase) {
                    if (call.phase == Phase.NONE) finishAndRemoveTask()
                }
                CallScreen(call)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent?) {
        if (intent?.action == ANSWER) LineHub.service?.answer()
    }
}

@Composable
private fun CallScreen(call: CallUi) {
    Box(
        Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color(0xFF2A1A12), Palette.CallBg, Palette.CallBg)))
            .systemBarsPadding(),
    ) {
        AnimatedContent(call.phase == Phase.INCOMING, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "ph") { ringing ->
            if (ringing) Incoming(call) else InCall(call)
        }
    }
}

@Composable
private fun Incoming(call: CallUi) {
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.fillMaxWidth().padding(top = 64.dp, start = 28.dp, end = 28.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Incoming call", color = Palette.Muted, fontSize = 15.sp, letterSpacing = 0.5.sp)
            Spacer(Modifier.height(10.dp))
            Text(LineHub.caller(call), color = Palette.Text, fontSize = 42.sp, fontWeight = FontWeight.Medium)
            if (call.subtitle.isNotBlank()) {
                Spacer(Modifier.height(8.dp))
                Text(call.subtitle, color = Palette.Muted, fontSize = 17.sp, lineHeight = 23.sp, textAlign = TextAlign.Center)
            }
        }
        Box(Modifier.weight(1f), contentAlignment = Alignment.Center) { Orb(132.dp, ringing = true) }
        Row(Modifier.fillMaxWidth().padding(bottom = 72.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            RoundButton(Icons.Filled.CallEnd, "Decline", Palette.Red) { LineHub.service?.decline() }
            RoundButton(Icons.Filled.Call, "Answer", Palette.Green) { LineHub.service?.answer() }
        }
    }
}

@Composable
private fun InCall(call: CallUi) {
    val level by LineHub.level.collectAsState()
    val now = remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(call.phase) {
        while (call.phase == Phase.ACTIVE) { now.longValue = System.currentTimeMillis(); delay(500) }
    }
    val status = when {
        call.phase == Phase.ENDED -> "Call ended" + (call.endReason?.let { " · $it" } ?: "")
        call.phase == Phase.DIALING || call.connectedAt == 0L -> "Connecting…"
        else -> {
            val s = ((now.longValue - call.connectedAt) / 1000).coerceAtLeast(0)
            "%d:%02d".format(s / 60, s % 60)
        }
    }
    val talking = call.captions.isNotEmpty()
    val orb by animateDpAsState(if (talking) 46.dp else 110.dp, label = "orb")

    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        // header: big and centred before anyone speaks, a compact bar once the conversation is on screen
        if (talking) {
            Row(Modifier.fillMaxWidth().padding(start = 18.dp, end = 18.dp, top = 14.dp, bottom = 6.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(orb * 1.25f), contentAlignment = Alignment.Center) { Orb(orb * 0.66f, level) }
                Spacer(Modifier.size(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(LineHub.caller(call), color = Palette.Text, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
                    Text(status, color = Palette.Muted, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                StatusChip(call)
            }
        } else {
            Column(Modifier.fillMaxWidth().padding(top = 56.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(status, color = Palette.Muted, fontSize = 15.sp, letterSpacing = 0.5.sp)
                Spacer(Modifier.height(10.dp))
                Text(LineHub.caller(call), color = Palette.Text, fontSize = 40.sp, fontWeight = FontWeight.Medium)
                if (call.subtitle.isNotBlank()) {
                    Spacer(Modifier.height(6.dp))
                    Text(call.subtitle, color = Palette.Muted, fontSize = 16.sp, textAlign = TextAlign.Center,
                        modifier = Modifier.padding(horizontal = 32.dp))
                }
            }
        }

        Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
            if (talking) Transcript(call)
            else Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Orb(orb, level)
                Spacer(Modifier.height(28.dp))
                StatusChip(call)
            }
        }

        Row(Modifier.fillMaxWidth().padding(top = 10.dp, start = 24.dp, end = 24.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            RoundButton(if (call.muted) Icons.Filled.MicOff else Icons.Filled.Mic, if (call.muted) "Unmute" else "Mute",
                if (call.muted) Palette.Text else Palette.SurfaceHi, if (call.muted) Palette.Bg else Palette.Text, 62.dp) {
                LineHub.service?.setMuted(!call.muted)
            }
            RoundButton(Icons.AutoMirrored.Filled.VolumeUp, "Speaker",
                if (call.speaker) Palette.Text else Palette.SurfaceHi, if (call.speaker) Palette.Bg else Palette.Text, 62.dp) {
                LineHub.service?.setSpeaker(!call.speaker)
            }
            RoundButton(Icons.Filled.Check, "Done talking",
                if (call.status == "listening") Palette.Accent else Palette.SurfaceHi, Palette.Text, 62.dp) {
                LineHub.service?.doneTalking()
            }
        }
        Spacer(Modifier.height(22.dp))
        RoundButton(Icons.Filled.CallEnd, null, Palette.Red, size = 72.dp) { LineHub.service?.hangup() }
        Spacer(Modifier.height(30.dp))
    }
}

/** The whole conversation, newest at the bottom. Follows along unless you scroll back to read. */
@Composable
private fun Transcript(call: CallUi) {
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val atBottom by remember {
        derivedStateOf {
            val info = list.layoutInfo
            val last = info.visibleItemsInfo.lastOrNull() ?: return@derivedStateOf true
            last.index >= info.totalItemsCount - 1 && last.offset + last.size <= info.viewportEndOffset + 8
        }
    }
    val count = call.captions.size + 1                     // + the status line at the end
    LaunchedEffect(call.captions.size, call.status) {
        if (atBottom || call.captions.lastOrNull()?.who == "you") list.animateScrollToItem(count - 1, Int.MAX_VALUE / 2)
    }
    Box(Modifier.fillMaxSize()) {
        LazyColumn(state = list, modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            itemsIndexed(call.captions, key = { i, _ -> i }) { _, c ->
                Box(Modifier.animateContentSize()) { Bubble(c.who, c.text, agent = LineHub.caller(call)) }
            }
            item(key = "status") { LiveHint(call) }
        }
        AnimatedVisibility(!atBottom, enter = fadeIn(), exit = fadeOut(),
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 10.dp)) {
            Row(Modifier.clip(RoundedCornerShape(50)).background(Palette.SurfaceHi)
                .clickable { scope.launch { list.animateScrollToItem(count - 1, Int.MAX_VALUE / 2) } }
                .padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.KeyboardArrowDown, null, tint = Palette.Text, modifier = Modifier.size(18.dp))
                Spacer(Modifier.size(4.dp))
                Text("Latest", color = Palette.Text, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            }
        }
    }
}

@Composable
private fun LiveHint(call: CallUi) {
    val text = when (call.status) {
        "listening" -> "Listening… talk, then pause (or tap Done talking)"
        "thinking" -> "${LineHub.caller(call)} is thinking…"
        else -> ""
    }
    Text(text, color = Palette.Faint, fontSize = 13.sp, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth().padding(top = 2.dp).height(if (text.isEmpty()) 1.dp else 22.dp))
}

@Composable
private fun StatusChip(call: CallUi) {
    val (label, color) = when (call.status) {
        "speaking" -> "Speaking" to Palette.Accent
        "listening" -> "Your turn" to Palette.Green
        "thinking" -> "Thinking" to Palette.Amber
        else -> (if (call.phase == Phase.ACTIVE) "Connected" else if (call.phase == Phase.ENDED) "Ended" else "Connecting") to Palette.Muted
    }
    Row(
        Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.14f)).padding(horizontal = 12.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(color))
        Spacer(Modifier.size(7.dp))
        Text(label, color = color, fontSize = 13.sp, fontWeight = FontWeight.Medium)
    }
}
