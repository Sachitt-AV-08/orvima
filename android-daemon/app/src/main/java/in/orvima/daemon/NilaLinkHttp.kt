package `in`.orvima.daemon

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

/** The owner's computer, at the address and with the link key this phone is already linked with. */
class NilaLinkHttp(private val base: String, private val key: String, private val laptop: OkHttpClient? = null) : NilaLink {
    private val http = (laptop?.newBuilder() ?: OkHttpClient.Builder())
        .connectTimeout(4, TimeUnit.SECONDS)
        .writeTimeout(20, TimeUnit.SECONDS)
        .readTimeout(90, TimeUnit.SECONDS)
        // The link key must not follow a redirect to somewhere else.
        .followRedirects(false)
        .build()

    /** The answer to a plain question comes at once or not at all. */
    private val quick = http.newBuilder().readTimeout(12, TimeUnit.SECONDS).build()

    private fun request(path: String) = Request.Builder().url(base + path).apply { if (key.isNotEmpty()) header(if (laptop != null) Laptop.HEADER else "X-Orvima-Token", key) }

    private fun ask(client: OkHttpClient, path: String, body: RequestBody? = null): PcReply = try {
        client.newCall(request("/api/meeting$path").apply { if (body != null) post(body) }.build()).execute().use { got ->
            val text = got.body?.string().orEmpty()
            val json = try {
                JSONObject(text)
            } catch (_: JSONException) {
                JSONObject()
            }
            // The header holds whole seconds.
            PcReply(got.code, json, got.headers.getDate("Date")?.let { it.time / 1000.0 + .5 })
        }
    } catch (_: IOException) {
        PcReply(0, JSONObject())
    } catch (_: IllegalArgumentException) { // an address or a key that can't be one
        PcReply(0, JSONObject())
    }

    override fun get(path: String) = ask(quick, path)

    override fun post(path: String, body: JSONObject) = ask(http, path, body.toString().toRequestBody("application/json".toMediaType()))

    override fun heard(path: String, wav: ByteArray, at: Double, name: String) = ask(
        http, path,
        MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("who", "room")
            .addFormDataPart("piece", name)
            .addFormDataPart("at", String.format(java.util.Locale.US, "%.2f", at))
            .addFormDataPart("file", "heard.wav", wav.toRequestBody("audio/wav".toMediaType()))
            .build(),
    )

    override fun voice(path: String): ByteArray? = try {
        quick.newCall(request(path).build()).execute().use { if (it.isSuccessful) it.body?.bytes() else null }
    } catch (_: IOException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }
}
