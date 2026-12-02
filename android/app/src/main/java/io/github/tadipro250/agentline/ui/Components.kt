package io.github.tadipro250.agentline.ui

import androidx.compose.foundation.background
import androidx.compose.runtime.collectAsState
import io.github.tadipro250.agentline.LineHub
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

val CardShape = RoundedCornerShape(22.dp)

@Composable
fun Card(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, pad: Int = 18,
         content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.fillMaxWidth().clip(CardShape).background(Palette.Surface).border(1.dp, Palette.Line, CardShape)
            .let { if (onClick != null) it.clickable(onClick = onClick) else it }.padding(pad.dp),
        content = content,
    )
}

@Composable
fun SectionHeader(title: String, action: String? = null, onAction: (() -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().padding(top = 14.dp, bottom = 2.dp, start = 4.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(title, color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
        if (action != null && onAction != null) {
            Text(action, color = Palette.Accent, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onAction).padding(6.dp))
        }
    }
}

/** A small step label (pairing). */
@Composable
fun SectionTitle(text: String) {
    Text(text, color = Palette.Muted, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.4.sp,
        modifier = Modifier.padding(top = 8.dp))
}

@Composable
fun ScreenTitle(title: String, subtitle: String? = null, trailing: @Composable (() -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().padding(top = 20.dp, bottom = 6.dp, start = 4.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.Text, fontSize = 30.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.5).sp)
            if (subtitle != null) Text(subtitle, color = Palette.Muted, fontSize = 14.sp, lineHeight = 19.sp)
        }
        trailing?.invoke()
    }
}

@Composable
fun Pill(label: String, color: Color, dot: Boolean = false) {
    Row(Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.14f))
        .padding(horizontal = 10.dp, vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
        if (dot) {
            Box(Modifier.size(7.dp).clip(CircleShape).background(color))
            Spacer(Modifier.width(6.dp))
        }
        Text(label, color = color, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
    }
}

@Composable
fun IconBadge(icon: ImageVector, tint: Color, size: Int = 38) {
    Box(Modifier.size(size.dp).clip(RoundedCornerShape((size * 0.32f).dp)).background(tint.copy(alpha = 0.14f)),
        contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = tint, modifier = Modifier.size((size * 0.52f).dp))
    }
}

@Composable
fun EmptyState(icon: ImageVector, title: String, body: String) {
    Column(Modifier.fillMaxWidth().padding(vertical = 48.dp, horizontal = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        IconBadge(icon, Palette.Accent, 56)
        Text(title, color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
        Text(body, color = Palette.Muted, fontSize = 14.sp, lineHeight = 20.sp, textAlign = TextAlign.Center)
    }
}

fun ago(ms: Long): String {
    if (ms <= 0) return ""
    val d = (System.currentTimeMillis() - ms) / 1000
    val day = SimpleDateFormat("yyyyMMdd", Locale.getDefault())
    return when {
        d < 60 -> "just now"
        d < 3600 -> "${d / 60} min ago"
        day.format(Date(ms)) == day.format(Date()) -> SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(ms))
        d < 6 * 86400 -> SimpleDateFormat("EEE HH:mm", Locale.getDefault()).format(Date(ms))
        else -> SimpleDateFormat("d MMM", Locale.getDefault()).format(Date(ms))
    }
}

// ---------------- a small Markdown renderer for saved results ----------------
private val INLINE = Regex("""\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)]\((https?://[^)\s]+)\)|(https?://[^\s)]+)|\*(?!\s)(.+?)\*""")

fun inlineMarkdown(text: String): AnnotatedString = buildAnnotatedString {
    var i = 0
    for (m in INLINE.findAll(text)) {
        append(text.substring(i, m.range.first))
        val (bold, code, linkText, linkUrl, bare) = m.destructured
        val italic = m.groupValues[6]
        when {
            bold.isNotEmpty() -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(bold) }
            code.isNotEmpty() -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = Palette.SurfaceHi)) { append(code) }
            linkUrl.isNotEmpty() -> withLink(LinkAnnotation.Url(linkUrl, TextLinkStyles(SpanStyle(color = Palette.AccentHi,
                textDecoration = TextDecoration.Underline)))) { append(linkText) }
            bare.isNotEmpty() -> withLink(LinkAnnotation.Url(bare, TextLinkStyles(SpanStyle(color = Palette.AccentHi,
                textDecoration = TextDecoration.Underline)))) { append(bare) }
            italic.isNotEmpty() -> withStyle(SpanStyle(fontStyle = androidx.compose.ui.text.font.FontStyle.Italic)) { append(italic) }
        }
        i = m.range.last + 1
    }
    append(text.substring(i))
}

/** Markdown-ish body: headings, bullets, numbered lists, quotes and inline styles. Selectable. */
@Composable
fun MarkdownBody(md: String) {
    SelectionContainer {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            var inCode = false
            val code = StringBuilder()
            for (raw in md.lines()) {
                val line = raw.trimEnd()
                if (line.trimStart().startsWith("```")) {
                    if (inCode) {
                        Text(code.toString().trimEnd(), color = Palette.Text, fontSize = 13.sp, fontFamily = FontFamily.Monospace,
                            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Palette.SurfaceHi).padding(12.dp))
                        code.clear()
                    }
                    inCode = !inCode
                    continue
                }
                if (inCode) { code.appendLine(raw); continue }
                val t = line.trimStart()
                when {
                    t.isEmpty() -> Spacer(Modifier.size(2.dp))
                    t.startsWith("#") -> {
                        val level = t.takeWhile { it == '#' }.length
                        Text(inlineMarkdown(t.drop(level).trim()), color = Palette.Text,
                            fontSize = if (level <= 1) 20.sp else if (level == 2) 17.sp else 15.sp,
                            fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 6.dp))
                    }
                    t.startsWith("- ") || t.startsWith("* ") || t.startsWith("• ") ->
                        Row(Modifier.padding(start = ((line.length - t.length).coerceAtMost(8) * 5).dp)) {
                            Text("•", color = Palette.Accent, fontSize = 15.sp, modifier = Modifier.width(16.dp))
                            Text(inlineMarkdown(t.drop(2)), color = Palette.Text, fontSize = 15.sp, lineHeight = 22.sp)
                        }
                    Regex("""^\d+[.)]\s""").containsMatchIn(t) -> Row {
                        val n = t.substringBefore(' ')
                        Text(n, color = Palette.Accent, fontSize = 15.sp, modifier = Modifier.width(26.dp))
                        Text(inlineMarkdown(t.substringAfter(' ')), color = Palette.Text, fontSize = 15.sp, lineHeight = 22.sp)
                    }
                    t.startsWith(">") -> Row(Modifier.height(IntrinsicSize.Min)) {
                        Box(Modifier.width(3.dp).fillMaxHeight().clip(RoundedCornerShape(2.dp))
                            .background(Palette.Accent.copy(alpha = 0.5f)))
                        Spacer(Modifier.width(10.dp))
                        Text(inlineMarkdown(t.drop(1).trim()), color = Palette.Muted, fontSize = 15.sp, lineHeight = 22.sp)
                    }
                    t.matches(Regex("^-{3,}$")) -> Box(Modifier.fillMaxWidth().padding(vertical = 6.dp).size(1.dp)
                        .background(Palette.Line))
                    else -> Text(inlineMarkdown(t), color = Palette.Text, fontSize = 15.sp, lineHeight = 22.sp)
                }
            }
        }
    }
}

/** Plain-text preview of a Markdown body, for list rows. */
fun plainPreview(md: String, max: Int = 160): String =
    md.lines().map { it.trim().trimStart('#', '-', '*', '>', ' ').replace(Regex("""\*\*|`"""), "")
        .replace(Regex("""\[([^\]]+)]\([^)]+\)"""), "$1") }
        .filter { it.isNotBlank() }.joinToString(" · ").take(max)

/** One line of a conversation: the agent on the left, you on the right. Never truncated. */
@Composable
fun Bubble(who: String, text: String, compact: Boolean = false, agent: String? = null) {
    val you = who == "you"
    val shape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp, bottomStart = if (you) 20.dp else 6.dp,
        bottomEnd = if (you) 6.dp else 20.dp)
    Row(Modifier.fillMaxWidth(), horizontalArrangement = if (you) Arrangement.End else Arrangement.Start) {
        Column(
            Modifier.fillMaxWidth(0.86f).wrapContentWidth(if (you) Alignment.End else Alignment.Start)
                .clip(shape).background(if (you) Palette.YouBubble else Palette.AgentBubble)
                .padding(horizontal = 14.dp, vertical = if (compact) 9.dp else 11.dp),
        ) {
            Text(if (you) "You" else agent ?: LineHub.agent.collectAsState().value, color = if (you) Palette.Green else Palette.AccentHi,
                fontSize = 11.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.3.sp)
            Spacer(Modifier.height(2.dp))
            Text(text, color = Palette.Text, fontSize = if (compact) 14.sp else 16.sp,
                lineHeight = if (compact) 20.sp else 23.sp)
        }
    }
}
