package io.github.tadipro250.agentline.ui

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.material3.ripple
import androidx.compose.runtime.remember

object Palette {
    val Bg = Color(0xFF0F0E0D)
    val CallBg = Color(0xFF110E0C)
    val Surface = Color(0xFF191715)
    val SurfaceHi = Color(0xFF24201D)
    val Line = Color(0xFF2A2623)
    val Nav = Color(0xFF151311)
    val AgentBubble = Color(0xFF221D1A)
    val YouBubble = Color(0xFF1C2620)
    val Accent = Color(0xFFD97757)
    val AccentHi = Color(0xFFF0A07C)
    val AccentDeep = Color(0xFF9E4A2C)
    val Text = Color(0xFFF4EFEA)
    val Muted = Color(0xFFA79F97)
    val Faint = Color(0xFF6E665F)
    val Green = Color(0xFF30C85E)
    val Red = Color(0xFFFF453A)
    val Amber = Color(0xFFE8B04A)
}

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Palette.Accent, onPrimary = Color.White, background = Palette.Bg, onBackground = Palette.Text,
            surface = Palette.Surface, onSurface = Palette.Text, surfaceVariant = Palette.SurfaceHi,
            onSurfaceVariant = Palette.Muted, outline = Palette.Line, error = Palette.Red,
        ),
        content = content,
    )
}

/** The caller "face": a warm glowing orb. Breathes when ringing, follows the voice when talking. */
@Composable
fun Orb(size: Dp, level: Float = 0f, ringing: Boolean = false) {
    val t = rememberInfiniteTransition(label = "orb")
    val breathe by t.animateFloat(0f, 1f, infiniteRepeatable(tween(2600, easing = LinearEasing), RepeatMode.Restart), label = "b")
    val drift by t.animateFloat(0f, 1f, infiniteRepeatable(tween(5200, easing = FastOutSlowInEasing), RepeatMode.Reverse), label = "d")
    val lvl by animateFloatAsState(level, tween(90), label = "lvl")
    Box(Modifier.size(size * 1.9f), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(size * 1.9f)) {
            val r = size.toPx() / 2
            val c = center
            if (ringing) {
                for (i in 0 until 3) {
                    val p = (breathe + i / 3f) % 1f
                    drawCircle(Palette.Accent.copy(alpha = (1f - p) * 0.35f), radius = r * (1f + p * 0.85f), center = c,
                        style = Stroke(width = 2.dp.toPx()))
                }
            }
            val glow = r * (1.25f + lvl * 0.45f)
            drawCircle(Brush.radialGradient(listOf(Palette.Accent.copy(alpha = 0.35f + lvl * 0.3f), Color.Transparent),
                center = c, radius = glow), radius = glow, center = c)
            val body = r * (1f + lvl * 0.08f)
            drawCircle(Brush.radialGradient(listOf(Palette.AccentHi, Palette.Accent, Palette.AccentDeep),
                center = Offset(c.x - body * (0.35f - drift * 0.2f), c.y - body * 0.4f), radius = body * 1.6f),
                radius = body, center = c)
            drawCircle(Color.White.copy(alpha = 0.18f), radius = body * 0.32f,
                center = Offset(c.x - body * 0.32f, c.y - body * 0.36f))
        }
    }
}

@Composable
fun RoundButton(icon: ImageVector, label: String?, bg: Color, fg: Color = Color.White, size: Dp = 72.dp,
                rotate: Float = 0f, onClick: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(
            Modifier.size(size).clip(CircleShape).background(bg)
                .clickable(remember { MutableInteractionSource() }, ripple(color = Color.White), onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, label, tint = fg, modifier = Modifier.size(size * 0.42f).rotate(rotate))
        }
        if (label != null) Text(label, color = Palette.Muted, fontSize = 13.sp)
        else Spacer(Modifier.height(0.dp))
    }
}
