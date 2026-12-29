package `in`.orvima.daemon

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** The AI that decides each step on this phone. The key says which service it is, so nobody has to type an address. */
object Brain {
    enum class Kind { GEMINI, CLAUDE, CHAT }

    /** Where a key belongs. [models] are tried in turn when one is busy or gone. */
    data class Home(val name: String, val kind: Kind, val base: String, val models: List<String>)

    class Refused(val code: Int, service: String, said: String) : IOException("$service HTTP $code: ${said.take(180)}")
    class NotSet : IOException("no AI is set up")

    /** Addresses of a computer at the maker's home that older versions put here by themselves. */
    private val never = listOf("http://192.168.31.32:8765/v1", "http://192.168.31.133:11434/v1")

    fun home(key: String, address: String = "", model: String = ""): Home? {
        val k = key.trim()
        val own = address.trim().trimEnd('/').takeIf { it.isNotEmpty() && it !in never }
        fun chat(name: String, base: String, vararg models: String) = Home(name, Kind.CHAT, own ?: base, models.toList())
        val found = when {
            k.startsWith("AIza") || k.startsWith("AQ.") -> Home(
                "Google Gemini", Kind.GEMINI, "https://generativelanguage.googleapis.com/v1beta",
                listOf("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-flash-lite-latest"),
            )
            k.startsWith("sk-ant-") -> Home("Claude", Kind.CLAUDE, "https://api.anthropic.com/v1", listOf("claude-sonnet-5-6"))
            k.startsWith("sk-or-") -> chat(
                "OpenRouter", "https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free", "google/gemma-4-31b-it:free",
            )
            k.startsWith("nvapi-") -> chat(
                "NVIDIA", "https://integrate.api.nvidia.com/v1", "nvidia/nemotron-3-ultra-550b-a55b", "qwen/qwen4-35b-a3b",
            )
            k.startsWith("gsk_") -> chat("Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile")
            own != null -> Home("your own AI", Kind.CHAT, own, listOf(if (own.contains("11434")) "bhaasm:v2.1" else "bhaasm-v2"))
            else -> null
        } ?: return null
        val asked = model.trim()
        return if (asked.isEmpty()) found else found.copy(models = (listOf(asked) + found.models).distinct())
    }

    fun ready(key: String, address: String) = home(key, address) != null

    /** What went wrong, for the person. Never shows the key or an address. */
    fun why(problem: Throwable): String = when {
        problem is NotSet -> "I need an AI key before I can use apps here. Add a free one in Settings."
        problem is Refused && problem.code in listOf(400, 401, 403) -> "The AI service didn't accept the key. Check it in Settings."
        problem is Refused && problem.code == 402 -> "The AI service says this account has no credit left."
        problem is Refused && problem.code == 429 -> "The free limit of the AI service is used up for now. Try again in a little while."
        problem is Refused -> "The AI service has a problem right now. Try again in a moment."
        problem is IOException -> "I couldn't reach the AI service. Check your internet."
        else -> "The AI gave an answer I couldn't use. Try saying it another way."
    }

    /** The app to open when that is all that was asked for, or null. */
    fun appToOpen(goal: String): String? {
        val asked = Regex("^(?:open(?: up)?|launch|start|go to)\\s+(?:the\\s+|my\\s+)?(.{2,30}?)(?:\\s+app)?(?:\\s+(?:please|now|for me))*[.!?]*$", RegexOption.IGNORE_CASE)
        val name = asked.find(Doing.bare(goal))?.groupValues?.get(1)?.trim() ?: return null
        val more = Regex("\\b(and|then|to|for|with|in|on|https?|www)\\b|/", RegexOption.IGNORE_CASE)
        return name.takeIf { !more.containsMatchIn(it) }
    }

    private val json = "application/json; charset=utf-8".toMediaType()
    private val busy = listOf(404, 408, 429, 500, 502, 503, 504)

    /** Asks, and gives back the words of the answer. */
    fun ask(
        client: OkHttpClient, key: String, address: String, model: String, system: String, prompt: String, picture: String, asJson: Boolean = true,
    ): String {
        val home = home(key, address, model) ?: throw NotSet()
        var last: IOException? = null
        for ((turn, name) in home.models.withIndex()) {
            try {
                return once(client, home, key.trim(), name, system, prompt, picture, asJson)
            } catch (refused: Refused) {
                if (refused.code !in busy) throw refused
                last = refused
                if (turn < home.models.size - 1) Thread.sleep(400)
            }
        }
        throw last ?: NotSet()
    }

    /** As [ask], for when somebody is waiting to hear the answer: when the first model is slow the next one is asked too, and the first to answer counts. */
    fun soonest(client: OkHttpClient, key: String, address: String, model: String, system: String, prompt: String): String {
        val models = home(key, address, model)?.models ?: throw NotSet()
        return first(listOf(model) + models.drop(1).take(1), WAIT_MS) { ask(client, key, address, it, system, prompt, "", asJson = false) }
    }

    /** Runs [one] with the first of [ways], and with the next as soon as that failed or took [wait] ms. Fails only when all did. */
    internal fun first(ways: List<String>, wait: Long, one: (String) -> String): String {
        val came = LinkedBlockingQueue<Result<String>>()
        var out = 0
        var problem: Throwable? = null
        for (way in ways) {
            thread { came.put(runCatching { one(way) }) }
            out++
            val got = came.poll(wait, TimeUnit.MILLISECONDS) ?: continue
            out--
            got.onSuccess { return it }.onFailure { problem = it }
        }
        while (out-- > 0) came.take().onSuccess { return it }.onFailure { problem = it }
        throw problem ?: NotSet()
    }

    private const val WAIT_MS = 2500L

    private fun once(
        client: OkHttpClient, home: Home, key: String, model: String, system: String, prompt: String, picture: String, asJson: Boolean,
    ): String {
        val request = Request.Builder()
        val body = JSONObject()
        when (home.kind) {
            Kind.GEMINI -> {
                val parts = JSONArray().put(JSONObject().put("text", "$system\n\n$prompt"))
                if (picture.isNotEmpty()) {
                    parts.put(JSONObject().put("inline_data", JSONObject().put("mime_type", mime(picture)).put("data", picture)))
                }
                body.put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", parts)))
                    .put("generationConfig", JSONObject().put("temperature", if (asJson) 0.0 else .6).apply { if (asJson) put("responseMimeType", "application/json") })
                request.url("${home.base}/models/$model:generateContent").header("x-goog-api-key", key)
            }
            Kind.CLAUDE -> {
                val parts = JSONArray()
                if (picture.isNotEmpty()) {
                    val source = JSONObject().put("type", "base64").put("media_type", mime(picture)).put("data", picture)
                    parts.put(JSONObject().put("type", "image").put("source", source))
                }
                parts.put(JSONObject().put("type", "text").put("text", prompt))
                body.put("model", model).put("max_tokens", 4000).put("system", system)
                    .put("output_config", JSONObject().put("effort", "low"))
                    .put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", parts)))
                request.url("${home.base}/messages").header("x-api-key", key).header("anthropic-version", "2023-06-01")
            }
            Kind.CHAT -> {
                body.put("model", model).put("temperature", if (asJson) 0.0 else .6).put(
                    "messages",
                    JSONArray().put(JSONObject().put("role", "system").put("content", system))
                        .put(JSONObject().put("role", "user").put("content", if (picture.isEmpty()) prompt else both(prompt, picture))),
                )
                if (key.isEmpty()) body.put("think", false) // only an AI on one's own computer knows this word
                request.url("${home.base}/chat/completions")
                if (key.isNotEmpty()) request.header("Authorization", "Bearer $key")
            }
        }
        client.newCall(request.post(body.toString().toRequestBody(json)).build()).execute().use { answer ->
            val raw = answer.body?.string() ?: "{}"
            if (!answer.isSuccessful) throw Refused(answer.code, home.name, raw)
            val root = JSONObject(raw)
            return when (home.kind) {
                Kind.GEMINI -> words(root.getJSONArray("candidates").getJSONObject(0).getJSONObject("content").getJSONArray("parts"))
                Kind.CLAUDE -> words(root.getJSONArray("content"))
                Kind.CHAT -> root.getJSONArray("choices").getJSONObject(0).getJSONObject("message").getString("content")
            }
        }
    }

    private fun mime(picture: String) = if (picture.startsWith("/9j/")) "image/jpeg" else "image/png"

    private fun both(prompt: String, picture: String) = JSONArray().put(JSONObject().put("type", "text").put("text", prompt)).put(
        JSONObject().put("type", "image_url").put("image_url", JSONObject().put("url", "data:${mime(picture)};base64,$picture")),
    )

    /** The spoken parts only: an AI may put its thinking in front. */
    private fun words(parts: JSONArray): String = (0 until parts.length()).map { parts.getJSONObject(it) }
        .filter { !it.optBoolean("thought", false) && it.has("text") }.joinToString("") { it.getString("text") }
}
