package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import android.os.Build
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** What the code on the computer's screen says. [hosts] is where the computer may be. */
data class LinkCode(val code: String, val hosts: List<String>, val port: Int, val name: String) {
    companion object {
        private val letters = Regex("[ABCDEFGHJKMNPQRSTVWXYZ2-9]{12}")
        private val address = Regex("\\d{1,3}(?:\\.\\d{1,3}){3}")

        fun plain(typed: String) = typed.uppercase().filter { it.isLetterOrDigit() }.takeIf { letters.matches(it) }

        /** The picture's words: orvima://link?c=...&h=...&p=...&n=... Null when it is something else. */
        fun read(text: String): LinkCode? {
            if (!text.startsWith("orvima://link?")) return null
            val parts = text.substringAfter('?').split('&').associate { it.substringBefore('=') to java.net.URLDecoder.decode(it.substringAfter('=', ""), "UTF-8") }
            return of(parts["c"].orEmpty(), parts["h"].orEmpty(), parts["p"].orEmpty(), parts["n"].orEmpty())
        }

        /** Only addresses inside a home or an office: a code from elsewhere must not send the phone out to the internet. */
        fun of(code: String, hosts: String, port: String, name: String): LinkCode? {
            val at = hosts.split(',').map { it.trim() }.filter { address.matches(it) && near(it) }.take(6)
            return LinkCode(plain(code) ?: return null, at, port.toIntOrNull()?.takeIf { it in 1024..65535 } ?: 0, name.filter { !it.isISOControl() }.trim().take(40).ifEmpty { "your computer" })
        }

        fun near(host: String): Boolean {
            val n = host.split('.').map { it.toIntOrNull() ?: return false }
            return n.size == 4 && n.all { it in 0..255 } && (n[0] == 10 || n[0] == 192 && n[1] == 168 || n[0] == 172 && n[1] in 16..31 || n[0] == 169 && n[1] == 254 || n[0] == 100 && n[1] in 64..127)
        }
    }
}

object LinkProof {
    fun of(code: String, who: String, nonce: String, print: String): String = Mac.getInstance("HmacSHA256").run {
        init(SecretKeySpec(code.toByteArray(), "HmacSHA256"))
        doFinal("$who|$nonce|$print".toByteArray()).joinToString("") { "%02x".format(it) }
    }

    fun same(a: String, b: String) = MessageDigest.isEqual(a.lowercase().toByteArray(), b.lowercase().toByteArray())

    fun print(certificate: X509Certificate) = MessageDigest.getInstance("SHA-256").digest(certificate.encoded).joinToString("") { "%02x".format(it) }
}

class LinkProblem(message: String) : IOException(message)

/**
 * The computer this phone is linked with. It is known by its certificate, seen once while linking and checked every time
 * after, so nothing else on the network can pass itself off as it. Everything goes there encrypted, and nowhere else.
 */
object Laptop {
    private const val PRINT = "laptop_print"
    private const val KEY = "laptop_key"
    private const val HOSTS = "laptop_hosts"
    private const val PORT = "laptop_port"
    private const val NAME = "laptop_name"
    private const val FIND_PORT = 8330
    const val HEADER = "X-Orvima-Phone"
    private val json = "application/json".toMediaType()

    private fun prefs(context: Context) = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)

    fun linked(context: Context) = prefs(context).getString(KEY, "").orEmpty().isNotEmpty()

    fun name(context: Context) = prefs(context).getString(NAME, "").orEmpty().ifEmpty { "your computer" }

    fun key(context: Context) = prefs(context).getString(KEY, "").orEmpty()

    /** What the computer called this phone. Its own line is open to this name only. */
    fun phoneId(context: Context) = prefs(context).getString("laptop_phone", "").orEmpty()

    fun base(context: Context): String? {
        val saved = prefs(context)
        val host = saved.getString(HOSTS, "").orEmpty().substringBefore(',').ifEmpty { return null }
        return "https://$host:${saved.getInt(PORT, 8331)}"
    }

    fun forget(context: Context) {
        prefs(context).edit().remove(PRINT).remove(KEY).remove(HOSTS).remove(PORT).remove(NAME).remove("laptop_phone").apply()
        known = null
    }

    @Volatile
    private var known: Pair<String, OkHttpClient>? = null

    /** A connection that talks to that one certificate only. */
    fun client(context: Context): OkHttpClient? {
        val print = prefs(context).getString(PRINT, "").orEmpty().ifEmpty { return null }
        known?.let { if (it.first == print) return it.second }
        return only { it == print }.also { known = print to it }
    }

    /** The host's name says nothing here: the certificate itself is what is checked, whole. */
    @SuppressLint("CustomX509TrustManager", "BadHostnameVerifier", "TrustAllX509TrustManager")
    private fun only(right: (String) -> Boolean): OkHttpClient {
        val trust = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, how: String) = throw CertificateException()
            override fun checkServerTrusted(chain: Array<X509Certificate>, how: String) {
                if (chain.isEmpty() || !right(LinkProof.print(chain[0]))) throw CertificateException("another computer")
            }
            override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
        }
        val tls = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), SecureRandom()) }
        return OkHttpClient.Builder().sslSocketFactory(tls.socketFactory, trust).hostnameVerifier { _, _ -> true }
            .followRedirects(false).followSslRedirects(false)
            .connectTimeout(4, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).writeTimeout(20, TimeUnit.SECONDS).build()
    }

    // ------------------------------------------------------------- linking --

    /** Links, or says why not in words for the person. Not on the main thread. */
    fun link(context: Context, from: LinkCode) {
        val places = (from.hosts.map { it to from.port } + find("pair")).filter { it.second > 0 }.distinct()
        if (places.isEmpty()) throw LinkProblem("I can't find your computer. Is it on the same Wi-Fi as this phone, with the code still showing?")
        var why: IOException = LinkProblem("Your computer didn't answer. Put both on the same Wi-Fi. If Windows asked about its firewall, press Allow.")
        for ((host, port) in places) {
            try {
                return linkAt(context, from, host, port)
            } catch (e: LinkProblem) {
                throw e
            } catch (e: IOException) {
                if (e.message?.contains("CLEARTEXT") == true) why = e
            }
        }
        throw why
    }

    private fun linkAt(context: Context, from: LinkCode, host: String, port: Int) {
        var seen = ""
        val first = only {
            seen = it
            true // Not trusted yet. The code decides, below, before anything is told.
        }
        val nonce = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
        val hello = post(first, "https://$host:$port/link/hello", JSONObject().put("nonce", nonce).put("phone", Build.MODEL))
        val print = seen
        if (!LinkProof.same(hello.optString("proof"), LinkProof.of(from.code, "laptop", nonce, print))) {
            throw LinkProblem("That code isn't right, or it isn't your computer that answered. Nothing was linked.")
        }
        val finish = post(
            only { it == print }, "https://$host:$port/link/finish",
            JSONObject().put("nonce", hello.optString("nonce")).put("proof", LinkProof.of(from.code, "phone", hello.optString("nonce"), print))
                .put("phone", Build.MODEL).put("id", prefs(context).getString("device_id", Build.MODEL.replace(" ", "_"))),
        )
        val key = finish.optString("key")
        if (key.isEmpty()) throw LinkProblem("Your computer didn't finish the link. Show a new code and try again.")
        prefs(context).edit().putString(PRINT, print).putString(KEY, key).putString(HOSTS, host).putInt(PORT, port)
            .putString(NAME, finish.optString("name", from.name)).putString("laptop_phone", finish.optString("id")).apply()
        known = null
    }

    private fun post(client: OkHttpClient, at: String, body: JSONObject): JSONObject =
        client.newCall(Request.Builder().url(at).post(body.toString().toRequestBody(json)).build()).execute().use { got ->
            val text = got.body?.string().orEmpty()
            val answer = try {
                JSONObject(text)
            } catch (_: JSONException) {
                JSONObject()
            }
            when {
                got.isSuccessful -> answer
                got.code == 404 -> throw LinkProblem("That code has run out or was used. Show a new one on your computer.")
                got.code == 403 -> throw LinkProblem("The code does not match. Check it and try again.")
                else -> throw LinkProblem(answer.optString("detail").ifEmpty { "Your computer said no (${got.code})." })
            }
        }

    // ---------------------------------------------- finding it when it has moved --

    /** Asks the network where the computer is now. What answers is still checked by its certificate. */
    private fun find(who: String, last: String = ""): List<Pair<String, Int>> = try {
        DatagramSocket().use { socket ->
            socket.broadcast = true
            socket.soTimeout = 900
            val ask = JSONObject().put("orvima", "find").put("id", who).toString().toByteArray()
            val everyone = mutableSetOf<InetAddress>(InetAddress.getByName("255.255.255.255"))
            for (card in NetworkInterface.getNetworkInterfaces()) if (card.isUp && !card.isLoopback) card.interfaceAddresses.mapNotNullTo(everyone) { it.broadcast }
            // Some routers don't pass on what is said to everyone. Often only the port has changed.
            if (LinkCode.near(last)) everyone += InetAddress.getByName(last)
            for (to in everyone) try {
                socket.send(DatagramPacket(ask, ask.size, to, FIND_PORT))
            } catch (_: IOException) {
            }
            val found = mutableListOf<Pair<String, Int>>()
            val room = ByteArray(1024)
            try {
                while (found.size < 4) {
                    val got = DatagramPacket(room, room.size)
                    socket.receive(got)
                    val told = JSONObject(String(got.data, 0, got.length))
                    val port = told.optInt("port")
                    if (told.optString("orvima") == "here" && told.optString("id") == who && port in 1024..65535 && got.address is Inet4Address) found += got.address.hostAddress!! to port
                }
            } catch (_: SocketTimeoutException) {
            }
            found
        }
    } catch (_: Exception) {
        emptyList()
    }

    /** True when it has moved and the new place is kept. Not on the main thread. */
    fun lookAgain(context: Context): Boolean {
        val saved = prefs(context)
        val print = saved.getString(PRINT, "").orEmpty().ifEmpty { return false }
        val (host, port) = find(print.take(16), saved.getString(HOSTS, "").orEmpty()).firstOrNull() ?: return false
        if (host == saved.getString(HOSTS, "") && port == saved.getInt(PORT, 0)) return false
        saved.edit().putString(HOSTS, host).putInt(PORT, port).apply()
        return true
    }

    // ------------------------------------------------------------- talking --

    class Answer(val code: Int, val bytes: ByteArray, val screen: String, val said: Boolean) {
        val json by lazy {
            try {
                JSONObject(String(bytes))
            } catch (_: JSONException) {
                JSONObject()
            }
        }
        val ok get() = code in 200..299

        /** Why not, in words for the person. */
        fun why(name: String) = when (code) {
            0 -> "I can't reach $name. Is it on, with Orvima open, and on the same Wi-Fi?"
            401, 403 -> "$name no longer knows this phone. Link it again."
            else -> json.optString("detail").ifEmpty { "$name couldn't do that ($code)." }
        }
    }

    /** [body] null reads, otherwise it is sent. Not on the main thread. */
    fun ask(context: Context, path: String, body: JSONObject? = null): Answer {
        repeat(2) { again ->
            val base = base(context)
            val client = client(context)
            if (base == null || client == null) return Answer(403, ByteArray(0), "", false)
            try {
                val request = Request.Builder().url(base + path).header(HEADER, key(context))
                if (body != null) request.post(body.toString().toRequestBody(json))
                client.newCall(request.build()).execute().use {
                    return Answer(it.code, it.body?.bytes() ?: ByteArray(0), it.header("X-Orvima-Screen").orEmpty(), true)
                }
            } catch (e: IOException) {
                // Something that acts is not sent twice, unless it surely never arrived.
                val never = e is java.net.ConnectException || e is java.net.NoRouteToHostException || e is javax.net.ssl.SSLHandshakeException || e is SocketTimeoutException && e.message?.contains("connect") == true
                if (again == 1 || body != null && !never || !lookAgain(context)) return Answer(0, ByteArray(0), "", false)
            }
        }
        return Answer(0, ByteArray(0), "", false)
    }

    /** "On my laptop, open Notepad": the job, or null when it isn't meant for the computer. */
    fun jobFor(text: String): String? {
        val where = "(?:on|in|using|with|from) (?:my |the )?(?:laptop|computer|pc|desktop)"
        val first = Regex("^$where[,:]? +(?:please )?(.+)$", RegexOption.IGNORE_CASE).find(Doing.bare(text))
        val last = Regex("^(.+?),? $where(?: please)?[.!?]*$", RegexOption.IGNORE_CASE).find(Doing.bare(text))
        return (first ?: last)?.groupValues?.get(1)?.trim()?.takeIf { it.length > 2 && !Doing.wantsGuide(text) }
    }
}
