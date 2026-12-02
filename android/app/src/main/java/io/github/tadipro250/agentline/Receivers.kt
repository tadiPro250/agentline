package io.github.tadipro250.agentline

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class LineApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Notifications.ensureChannels(this)
        if (Prefs(this).paired) runCatching { LineService.start(this) }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (Prefs(ctx).paired) LineService.start(ctx)
    }
}

/** Buttons on the call notifications. */
class CallActionReceiver : BroadcastReceiver() {
    companion object {
        const val DECLINE = "io.github.tadipro250.agentline.DECLINE"
        const val HANGUP = "io.github.tadipro250.agentline.HANGUP"
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        val s = LineHub.service ?: return
        when (intent.action) {
            DECLINE -> s.decline()
            HANGUP -> s.hangup()
        }
    }
}
