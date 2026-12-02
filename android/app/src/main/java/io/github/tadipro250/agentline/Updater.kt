package io.github.tadipro250.agentline

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest

/** App updates straight from your Mac over the private line. Android still asks you to confirm. */
object Updater {
    private var file: File? = null
    private var out: FileOutputStream? = null
    private var digest: MessageDigest? = null
    private var expected = ""
    private var size = 1L
    private var got = 0L

    fun installedVersion(ctx: Context): Long = ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode

    fun begin(ctx: Context, size: Long, sha256: String) {
        file = File(ctx.cacheDir, "update.apk").also { it.delete() }
        out = FileOutputStream(file!!)
        digest = MessageDigest.getInstance("SHA-256")
        expected = sha256.lowercase(); this.size = maxOf(1, size); got = 0
        LineHub.updateProgress.value = 0f
    }

    fun chunk(bytes: ByteArray) {
        val o = out ?: return
        o.write(bytes); digest?.update(bytes); got += bytes.size
        LineHub.updateProgress.value = (got.toFloat() / size).coerceAtMost(1f)
    }

    fun finish(ctx: Context) {
        val f = file ?: return
        out?.close(); out = null
        val sha = Protocol.hex(digest!!.digest())
        LineHub.updateProgress.value = null
        if (sha != expected) {
            f.delete(); LineHub.toast.tryEmit("Update didn't arrive intact; try again.")
            return
        }
        val pi = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            .apply { setAppPackageName(ctx.packageName) }
        val id = pi.createSession(params)
        pi.openSession(id).use { s ->
            s.openWrite("agentline.apk", 0, f.length()).use { o -> f.inputStream().use { it.copyTo(o) }; s.fsync(o) }
            val done = PendingIntent.getBroadcast(ctx, 40, Intent(ctx, InstallReceiver::class.java),
                PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            s.commit(done.intentSender)
        }
        f.delete()
    }
}

class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION ->
                intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)?.let {
                    ctx.startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                }
            PackageInstaller.STATUS_SUCCESS -> LineHub.update.value = null
            else -> LineHub.toast.tryEmit("Update not installed: " +
                (intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "cancelled"))
        }
    }
}
