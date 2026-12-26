package `in`.orvima.daemon

import android.content.ContentUris
import android.content.Context
import android.provider.MediaStore
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** One thing to play. [seconds] is 0 for live radio, which has no end. */
data class Song(val id: String, val title: String, val by: String, val art: String, val url: String, val from: String, val seconds: Int) {
    val live get() = from == RADIO

    fun json(): JSONObject = JSONObject().put("id", id).put("title", title).put("by", by).put("art", art).put("url", url).put("from", from).put("seconds", seconds)

    companion object {
        const val AUDIUS = "Audius"
        const val RADIO = "Live radio"
        const val MINE = "On this phone"

        fun read(j: JSONObject) = Song(j.optString("id"), j.optString("title"), j.optString("by"), j.optString("art"), j.optString("url"), j.optString("from"), j.optInt("seconds"))
    }
}

/**
 * The library: songs that artists put on Audius for anyone to play in any app, live radio from the open Radio Browser
 * list, and the person's own files. Nothing is taken from a service that doesn't allow it. Network calls are not for the main thread.
 */
object Music {
    private const val NAME = "Orvima"
    const val AGENT = "Orvima/0.4"
    private val http = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS).build()

    /** Languages with live stations, as the station list writes them. */
    val radios = listOf("Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Bengali", "Marathi", "Punjabi", "English")

    private fun get(url: String): String = http.newCall(Request.Builder().url(url).header("User-Agent", AGENT).build()).execute().use {
        if (!it.isSuccessful) throw java.io.IOException("HTTP ${it.code}")
        it.body?.string().orEmpty()
    }

    private fun audius(path: String, vararg asked: Pair<String, String>) = "https://api.audius.co/v1/$path".toHttpUrl().newBuilder()
        .apply { asked.forEach { (k, v) -> addQueryParameter(k, v) } }.addQueryParameter("app_name", NAME).build().toString()

    fun search(words: String): List<Song> = songs(get(audius("tracks/search", "query" to words, "limit" to "40")))

    fun trending(): List<Song> = songs(get(audius("tracks/trending", "limit" to "40")))

    fun songs(answer: String): List<Song> {
        val all = JSONObject(answer).optJSONArray("data") ?: return emptyList()
        return (0 until all.length()).mapNotNull { all.optJSONObject(it) }
            // Some are only for buyers or followers. Those are the artist's to give.
            .filter { it.optBoolean("is_streamable", true) && !it.optBoolean("is_stream_gated") && !it.optBoolean("is_delete") && it.optInt("duration") > 20 }
            .map { t ->
                val id = t.getString("id")
                Song(
                    "a-$id", t.optString("title").trim(), t.optJSONObject("user")?.optString("name").orEmpty().trim(),
                    t.optJSONObject("artwork")?.optString("480x480").orEmpty(), audius("tracks/$id/stream"), Song.AUDIUS, t.optInt("duration"),
                )
            }
    }

    fun radio(language: String): List<Song> = stations(
        get(
            "https://de1.api.radio-browser.info/json/stations/search".toHttpUrl().newBuilder().addQueryParameter("language", language.lowercase())
                .addQueryParameter("countrycode", "IN").addQueryParameter("hidebroken", "true").addQueryParameter("order", "clickcount")
                .addQueryParameter("reverse", "true").addQueryParameter("limit", "80").build().toString(),
        ),
    )

    fun stations(answer: String): List<Song> {
        val all = JSONArray(answer)
        return (0 until all.length()).mapNotNull { all.optJSONObject(it) }
            .filter { it.optInt("lastcheckok") == 1 && it.optString("url_resolved").startsWith("https://") && it.optString("name").isNotBlank() }
            .map { s ->
                val place = s.optString("state").ifBlank { s.optString("tags").split(',').first() }.trim()
                Song("r-${s.optString("stationuuid")}", s.optString("name").trim(), place.replaceFirstChar(Char::uppercase), s.optString("favicon").takeIf { it.startsWith("https://") }.orEmpty(), s.optString("url_resolved"), Song.RADIO, 0)
            }.distinctBy { it.title.lowercase() }.take(40)
    }

    /** The station list asks apps to say when one is played, so that good ones rise. No name goes with it. */
    fun played(song: Song) {
        if (!song.live) return
        try {
            get("https://de1.api.radio-browser.info/json/url/${song.id.removePrefix("r-")}")
        } catch (_: Exception) {
        }
    }

    /** The person's own files. */
    fun mine(context: Context): List<Song> {
        val out = mutableListOf<Song>()
        val at = MediaStore.Audio.Media.EXTERNAL_CONTENT_URI
        val columns = arrayOf(MediaStore.Audio.Media._ID, MediaStore.Audio.Media.TITLE, MediaStore.Audio.Media.ARTIST, MediaStore.Audio.Media.DURATION)
        context.contentResolver.query(at, columns, "${MediaStore.Audio.Media.IS_MUSIC} != 0", null, "${MediaStore.Audio.Media.DATE_ADDED} DESC")?.use {
            while (it.moveToNext() && out.size < 1000) {
                val by = it.getString(2).orEmpty().takeIf { name -> name != MediaStore.UNKNOWN_STRING }.orEmpty()
                out += Song("m-${it.getLong(0)}", it.getString(1).orEmpty(), by, "", ContentUris.withAppendedId(at, it.getLong(0)).toString(), Song.MINE, (it.getLong(3) / 1000).toInt())
            }
        }
        return out
    }

    // --------------------------------------------------------------- liked --

    private fun kept(context: Context) = context.getSharedPreferences("orvima_music", Context.MODE_PRIVATE)

    fun liked(context: Context): List<Song> = try {
        JSONArray(kept(context).getString("liked", "[]")).let { a -> (0 until a.length()).map { Song.read(a.getJSONObject(it)) } }
    } catch (_: org.json.JSONException) {
        emptyList()
    }

    /** Likes it, or takes that back. True when it is liked now. */
    fun like(context: Context, song: Song): Boolean {
        val now = liked(context)
        val had = now.any { it.id == song.id }
        val next = if (had) now.filter { it.id != song.id } else listOf(song) + now
        kept(context).edit().putString("liked", JSONArray(next.map { it.json() }).toString()).apply()
        return !had
    }

    /** The last one played, to carry on with. */
    fun remember(context: Context, song: Song) = kept(context).edit().putString("last", song.json().toString()).apply()

    fun last(context: Context): Song? = try {
        kept(context).getString("last", null)?.let { Song.read(JSONObject(it)) }
    } catch (_: org.json.JSONException) {
        null
    }

    fun time(seconds: Int) = "%d:%02d".format(java.util.Locale.US, seconds / 60, seconds % 60)
}

/** What was asked about music, told apart without an AI. A song by its name still goes to YouTube, where nearly every song is. */
sealed class Tune {
    data class Radio(val language: String) : Tune()
    data class Find(val words: String) : Tune()
    data object Any : Tune()
    data object Mine : Tune()
    data object Liked : Tune()
    data object Open : Tune()
    data object Pause : Tune()
    data object Resume : Tune()
    data object Next : Tune()
    data object Back : Tune()

    companion object {
        private const val SOUND = "(?:music|songs?|tunes?|beats|tracks?)"
        private val elsewhere = Regex("\\b(?:on|in|using|from|with)\\s+(?:youtube|spotify|yt|gaana|wynk|jio ?saavn|amazon|apple|my (?:laptop|computer|pc)|the (?:laptop|computer|pc))\\b", RegexOption.IGNORE_CASE)
        private val radio = Regex("^(?:play|start|put on|turn on|listen to|open)\\s+(?:me\\s+)?(?:some\\s+|a\\s+|the\\s+|live\\s+)*(\\w+)\\s+(?:live\\s+)?(?:$SOUND|radio|station|fm|hits)(?:\\s+(?:radio|station|channel))?$", RegexOption.IGNORE_CASE)
        private val any = Regex("^(?:play|start|put on)\\s+(?:me\\s+)?(?:some\\s+|a\\s+|any\\s+|the\\s+)*(?:$SOUND|something)$", RegexOption.IGNORE_CASE)
        private val mood = Regex(
            "^(?:play|start|put on)\\s+(?:me\\s+)?(?:some\\s+|a\\s+)*((?:lo-?fi|calm|relaxing|chill|happy|sad|party|workout|gym|jazz|rock|pop|classical|devotional|bhakti|instrumental|" +
                "piano|guitar|flute|sleep|study|focus|romantic|hip ?hop|rap|edm|electronic|dance|folk|ambient|house|techno|indie|acoustic|carnatic)(?:\\s+\\w+)?)(?:\\s+$SOUND)?$",
            RegexOption.IGNORE_CASE,
        )
        private val told = listOf(
            Regex("^(?:pause|stop)(?:\\s+(?:the\\s+|this\\s+)?(?:$SOUND|radio|playing))$", RegexOption.IGNORE_CASE) to Pause,
            Regex("^(?:resume|continue|unpause)(?:\\s+(?:the\\s+|this\\s+)?(?:$SOUND|radio|playing))$", RegexOption.IGNORE_CASE) to Resume,
            Regex("^(?:(?:play\\s+)?(?:the\\s+)?next\\s+(?:song|track|station)|skip(?:\\s+(?:this|the))?\\s+(?:song|track|station))$", RegexOption.IGNORE_CASE) to Next,
            Regex("^(?:(?:play\\s+)?(?:the\\s+)?(?:previous|last)\\s+(?:song|track|station))$", RegexOption.IGNORE_CASE) to Back,
            Regex("^(?:open|show(?: me)?)\\s+(?:the\\s+|my\\s+|orvima\\s+)*(?:music|music library|song library|songs library)$", RegexOption.IGNORE_CASE) to Open,
            Regex("^play\\s+(?:my|the)\\s+(?:own\\s+)?$SOUND(?:\\s+on (?:this|my) phone)?$", RegexOption.IGNORE_CASE) to Mine,
            Regex("^play\\s+(?:my\\s+|the\\s+)?(?:liked|favou?rite|loved)\\s+$SOUND$", RegexOption.IGNORE_CASE) to Liked,
        )

        fun of(asked: String): Tune? {
            if (elsewhere.containsMatchIn(asked)) return null
            val text = Doing.bare(asked).trim().trimEnd('.', '!', '?', ' ').replace(Regex(",? (?:please|for me|now)$", RegexOption.IGNORE_CASE), "")
            told.firstOrNull { it.first.matches(text) }?.let { return it.second }
            if (any.matches(text)) return Any
            radio.find(text)?.let { hit -> Music.radios.firstOrNull { it.equals(hit.groupValues[1], ignoreCase = true) }?.let { return Radio(it) } }
            return mood.find(text)?.let { Find(it.groupValues[1].trim()) }
        }
    }
}
