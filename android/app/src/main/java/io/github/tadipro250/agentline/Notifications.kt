package io.github.tadipro250.agentline

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Person
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.Icon
import android.media.AudioAttributes
import android.media.RingtoneManager
import io.github.tadipro250.agentline.ui.CallActivity
import io.github.tadipro250.agentline.ui.MainActivity

object Notifications {
    const val CH_LINE = "line"
    const val CH_RING = "ring_v1"
    const val CH_ONGOING = "ongoing"
    const val CH_MISSED = "missed"
    const val ID_SERVICE = 1
    const val ID_RING = 2
    const val ID_MISSED = 3
    private val ACCENT = Color.parseColor("#D97757")

    fun ensureChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_LINE, "Connection", NotificationManager.IMPORTANCE_MIN).apply {
            description = "Keeps the private line to your computer open"; setShowBadge(false)
        })
        nm.createNotificationChannel(NotificationChannel(CH_RING, "Incoming calls", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "When your agent calls you"
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE), AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 900, 700, 900, 700)
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        })
        nm.createNotificationChannel(NotificationChannel(CH_ONGOING, "Ongoing call", NotificationManager.IMPORTANCE_DEFAULT).apply {
            setSound(null, null); enableVibration(false)
        })
        nm.createNotificationChannel(NotificationChannel(CH_MISSED, "Missed calls", NotificationManager.IMPORTANCE_DEFAULT))
    }

    private fun claude(ctx: Context) = Person.Builder().setName(LineHub.caller()).setImportant(true)
        .setIcon(Icon.createWithResource(ctx, R.mipmap.ic_launcher)).build()

    private fun openApp(ctx: Context) = PendingIntent.getActivity(ctx, 10,
        Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)

    fun callScreen(ctx: Context, action: String?, req: Int) = PendingIntent.getActivity(ctx, req,
        Intent(ctx, CallActivity::class.java).setAction(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun action(ctx: Context, action: String, req: Int) = PendingIntent.getBroadcast(ctx, req,
        Intent(ctx, CallActionReceiver::class.java).setAction(action), PendingIntent.FLAG_IMMUTABLE)

    fun service(ctx: Context, conn: Conn, mac: String?): Notification =
        Notification.Builder(ctx, CH_LINE)
            .setSmallIcon(R.drawable.ic_stat_line)
            .setContentTitle(when (conn) {
                Conn.ONLINE -> "Line open to ${mac ?: "your computer"}"
                Conn.CONNECTING -> "Connecting to ${mac ?: "your computer"}…"
                Conn.OFFLINE -> "Computer not reachable, retrying"
                Conn.UNPAIRED -> "Not paired yet"
            })
            .setContentIntent(openApp(ctx)).setOngoing(true).setColor(ACCENT)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            .build()

    fun incoming(ctx: Context, subtitle: String): Notification =
        Notification.Builder(ctx, CH_RING)
            .setSmallIcon(R.drawable.ic_stat_line)
            .setContentTitle(LineHub.caller())
            .setContentText(subtitle.ifBlank { "Incoming call" })
            .setStyle(Notification.CallStyle.forIncomingCall(claude(ctx),
                action(ctx, CallActionReceiver.DECLINE, 21), callScreen(ctx, CallActivity.ANSWER, 22)))
            .setFullScreenIntent(callScreen(ctx, null, 23), true)
            .setCategory(Notification.CATEGORY_CALL)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setOngoing(true).setColor(ACCENT)
            .build().apply { flags = flags or Notification.FLAG_INSISTENT }   // ring until answered

    fun ongoing(ctx: Context, subtitle: String, since: Long): Notification =
        Notification.Builder(ctx, CH_ONGOING)
            .setSmallIcon(R.drawable.ic_stat_line)
            .setContentTitle(LineHub.caller())
            .setContentText(subtitle.ifBlank { "On a call" })
            .setStyle(Notification.CallStyle.forOngoingCall(claude(ctx), action(ctx, CallActionReceiver.HANGUP, 24)))
            .setContentIntent(callScreen(ctx, null, 25))
            .setUsesChronometer(true).setWhen(since).setShowWhen(true)
            .setCategory(Notification.CATEGORY_CALL).setOngoing(true).setColor(ACCENT)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            .build()

    fun missed(ctx: Context, subtitle: String) {
        ctx.getSystemService(NotificationManager::class.java).notify(ID_MISSED,
            Notification.Builder(ctx, CH_MISSED)
                .setSmallIcon(R.drawable.ic_stat_line)
                .setContentTitle("Missed call from ${LineHub.caller()}")
                .setContentText(subtitle.ifBlank { "${LineHub.caller()} tried to reach you" })
                .setContentIntent(openApp(ctx)).setAutoCancel(true).setColor(ACCENT)
                .setCategory(Notification.CATEGORY_MISSED_CALL)
                .build())
    }

    fun cancelRing(ctx: Context) = ctx.getSystemService(NotificationManager::class.java).cancel(ID_RING)
}
