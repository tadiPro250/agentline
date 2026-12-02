package io.github.tadipro250.agentline

import org.json.JSONObject
import java.io.DataInputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/** Same wire format as agentline/proto.py: kind(1) + length(4, big-endian) + payload. */
object Protocol {
    const val RATE = 16000
    const val FRAME_BYTES = 640          // 20 ms of 16-bit mono @ 16 kHz
    const val SERVICE_TYPE = "_agentline._tcp."
    const val DEFAULT_PORT = 7465

    fun json(obj: JSONObject): ByteArray = frame('J', obj.toString().toByteArray())
    fun audio(pcm: ByteArray): ByteArray = frame('A', pcm)

    private fun frame(kind: Char, payload: ByteArray): ByteArray =
        ByteBuffer.allocate(5 + payload.size).put(kind.code.toByte()).putInt(payload.size).put(payload).array()

    fun read(input: DataInputStream): Pair<Char, ByteArray> {
        val kind = input.readByte().toInt().toChar()
        val n = input.readInt()
        if (n < 0 || n > (1 shl 20)) throw IllegalStateException("bad frame")
        val b = ByteArray(n)
        input.readFully(b)
        return kind to b
    }

    fun sha256(b: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(b)
    fun hex(b: ByteArray) = b.joinToString("") { "%02x".format(it) }
    fun unhex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    /** Proves we know the pairing code *for the certificate we actually see* (a MITM sees a different one). */
    fun pairProof(code: String, fingerprint: ByteArray): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(code.toByteArray(), "HmacSHA256"))
        return hex(mac.doFinal(fingerprint))
    }

    fun safety(fp: ByteArray) = hex(fp).uppercase().take(16).chunked(4).joinToString(" ")

    /** Trusts exactly one certificate (by SHA-256), or records whatever it sees when pairing. */
    class Pin(private val expected: ByteArray?) : X509TrustManager {
        @Volatile var seen: ByteArray? = null
        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
            val fp = sha256(chain[0].encoded)
            seen = fp
            if (expected != null && !MessageDigest.isEqual(fp, expected)) {
                throw CertificateException("The computer's certificate changed. Pair again if you reinstalled it.")
            }
        }
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
            throw CertificateException("not a server")
        override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
    }

    fun open(host: String, port: Int, pin: Pin, timeoutMs: Int = 5000): SSLSocket {
        val raw = Socket()
        raw.connect(InetSocketAddress(host, port), timeoutMs)
        return tls(raw, host, port, pin, timeoutMs)
    }

    /** Through your relay: ask for the Mac's line, wait for "OK", then TLS end-to-end with the Mac. */
    fun openViaRelay(relayHost: String, relayPort: Int, line: String, pin: Pin, timeoutMs: Int = 8000): SSLSocket {
        val raw = Socket()
        raw.connect(InetSocketAddress(relayHost, relayPort), timeoutMs)
        raw.soTimeout = 15_000
        raw.getOutputStream().apply { write("CLR1 PHONE $line\n".toByteArray()); flush() }
        val input = raw.getInputStream()
        val ok = ByteArray(3)
        var n = 0
        while (n < 3) {
            val r = input.read(ok, n, 3 - n)
            if (r < 0) { raw.close(); throw java.io.IOException("Computer isn't connected to the relay") }
            n += r
        }
        if (String(ok) != "OK\n") { raw.close(); throw java.io.IOException("relay refused") }
        return tls(raw, relayHost, relayPort, pin, timeoutMs)
    }

    private fun tls(raw: Socket, host: String, port: Int, pin: Pin, timeoutMs: Int): SSLSocket {
        val ctx = SSLContext.getInstance("TLS")
        ctx.init(null, arrayOf(pin), null)
        raw.tcpNoDelay = true
        raw.keepAlive = true
        val s = ctx.socketFactory.createSocket(raw, host, port, true) as SSLSocket
        s.soTimeout = timeoutMs
        s.startHandshake()
        return s
    }
}
