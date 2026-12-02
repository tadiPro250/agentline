package io.github.tadipro250.agentline

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.Executors

data class FoundMac(val name: String, val host: String, val port: Int)

/** Finds Macs running the line daemon on this network (Bonjour / mDNS). Nothing leaves the LAN. */
class Discovery(private val ctx: Context, private val onChange: (List<FoundMac>) -> Unit) {
    private val nsd = ctx.getSystemService(NsdManager::class.java)
    private val found = linkedMapOf<String, FoundMac>()
    private val pending = ConcurrentLinkedQueue<NsdServiceInfo>()
    private val exec = Executors.newSingleThreadExecutor()
    private var resolving = false
    private var lock: WifiManager.MulticastLock? = null
    private var listener: NsdManager.DiscoveryListener? = null

    fun start() {
        lock = ctx.getSystemService(WifiManager::class.java).createMulticastLock("agentline").apply {
            setReferenceCounted(false); acquire()
        }
        listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(t: String) {}
            override fun onDiscoveryStopped(t: String) {}
            override fun onStartDiscoveryFailed(t: String, e: Int) {}
            override fun onStopDiscoveryFailed(t: String, e: Int) {}
            override fun onServiceFound(info: NsdServiceInfo) { pending.add(info); next() }
            override fun onServiceLost(info: NsdServiceInfo) {
                synchronized(found) { found.remove(info.serviceName) }
                onChange(snapshot())
            }
        }
        nsd.discoverServices(Protocol.SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
    }

    @Suppress("DEPRECATION")
    private fun next() = synchronized(this) {
        if (resolving) return
        val info = pending.poll() ?: return
        resolving = true
        nsd.resolveService(info, object : NsdManager.ResolveListener {
            override fun onResolveFailed(i: NsdServiceInfo, e: Int) { done() }
            override fun onServiceResolved(i: NsdServiceInfo) {
                val host = i.host?.hostAddress
                if (host != null && !host.contains(":")) {        // prefer IPv4 on a LAN
                    synchronized(found) { found[i.serviceName] = FoundMac(i.serviceName, host, i.port) }
                    onChange(snapshot())
                }
                done()
            }
        })
    }

    private fun done() { synchronized(this) { resolving = false }; exec.execute { next() } }

    fun snapshot() = synchronized(found) { found.values.toList() }

    fun stop() {
        runCatching { listener?.let { nsd.stopServiceDiscovery(it) } }
        lock?.release()
        exec.shutdownNow()
    }
}
