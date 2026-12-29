package `in`.orvima.daemon

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import android.widget.Toast
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.lang.ref.WeakReference
import java.util.Locale
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

object Speech {
    const val MOST = 260

    fun plain(text: String) = text.replace(Regex("```[\\s\\S]*?```"), " code block ").replace(Regex("[`*_#>]"), "").trim()

    /** Sentences, the first alone so that speaking starts soon, the rest joined up to [MOST] letters. */
    fun parts(text: String): List<String> {
        val out = mutableListOf<String>()
        for (sentence in text.split(Regex("(?<=[.!?।])\\s+|\\n+"))) {
            var rest = sentence.trim()
            while (rest.length > MOST) {
                val cut = rest.lastIndexOf(' ', MOST).takeIf { it > 0 } ?: MOST
                out += rest.substring(0, cut).trim()
                rest = rest.substring(cut).trim()
            }
            if (rest.isEmpty()) continue
            if (out.size > 1 && out.last().length + rest.length < MOST) out[out.size - 1] = "${out.last()} $rest" else out += rest
        }
        return out
    }
}

/** Orvima's own voice, made on the linked computer. */
private object ComputerVoice {
    private val http = OkHttpClient.Builder().connectTimeout(2, TimeUnit.SECONDS).readTimeout(12, TimeUnit.SECONDS)
        .followRedirects(false).build() // the link key must not follow one elsewhere

    /** After it could not be reached, the phone speaks by itself for a while instead of waiting each time. */
    @Volatile
    private var restUntil = 0L

    class Way(val base: String, val header: String, val key: String, val laptop: OkHttpClient?)

    /** The way to the linked computer, or null if none is linked. */
    fun link(context: Context): Way? {
        if (System.currentTimeMillis() >= restUntil) {
            val laptop = if (Laptop.linked(context)) Laptop.client(context) else null
            val at = Laptop.base(context)
            if (laptop != null && at != null) {
                return Way(at, Laptop.HEADER, Laptop.key(context), laptop.newBuilder().connectTimeout(2, TimeUnit.SECONDS).readTimeout(12, TimeUnit.SECONDS).build())
            }
        }
        val prefs = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        val key = prefs.getString("api_key", "").orEmpty().trim()
        val saved = prefs.getString("server_url", "").orEmpty().trim().trimEnd('/')
        if (saved.isEmpty() || System.currentTimeMillis() < restUntil) return null
        val base = when {
            saved.startsWith("wss://") -> "https://" + saved.removePrefix("wss://")
            saved.startsWith("ws://") -> "http://" + saved.removePrefix("ws://")
            saved.startsWith("http") -> saved
            else -> "http://$saved"
        }
        return Way(base, "X-Orvima-Token", key, null)
    }

    fun say(link: Way, text: String): ByteArray? = try {
        val request = Request.Builder().url("${link.base}/api/voice/speak").post(FormBody.Builder().add("text", text).build())
        if (link.key.isNotEmpty()) request.header(link.header, link.key)
        (link.laptop ?: http).newCall(request.build()).execute().use { if (it.isSuccessful) it.body?.bytes() else null }
    } catch (_: Exception) {
        null
    }.also { if (it == null) restUntil = System.currentTimeMillis() + 60_000L }
}

/**
 * Speaks with Orvima's own voice from the linked computer. Without one, with the phone's clear deep voices, which begin
 * at once and are one kind of voice in every language. The heavier voice made here is used only when the person turned it on.
 */
class OrvimaTts(
    context: Context,
    private val attributes: AudioAttributes? = null,
    private val onStateChanged: () -> Unit = {},
) {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var tts: TextToSpeech? = null
    private var player: MediaPlayer? = null
    private var rate = USUAL_RATE
    private var deep: Voice? = null
    private var dressed: Tongue? = Tongue.ENGLISH

    /** Goes up when something new is said or it is stopped, so late sound from before is dropped. */
    @Volatile
    private var turn = 0
    private var lastPart = ""

    /** The words being said, whole, and those added while speaking. */
    private var words = ""
    private var more = ""

    @Volatile
    var ready: Boolean = false
        private set

    /** There is no speech engine, or none that knows the language. */
    @Volatile
    var failed: Boolean = false
        private set

    @Volatile
    var speaking: Boolean = false
        private set

    /** The last thing it was asked to say is over. */
    @Volatile
    var finished: Boolean = false
        private set

    init {
        // Phone makers often set their own flat voice as the usual one. Google's is on nearly every phone.
        start(if (has(GOOGLE)) GOOGLE else null)
    }

    private fun has(engine: String) = try {
        app.packageManager.getPackageInfo(engine, 0)
        true
    } catch (_: Exception) {
        false
    }

    private fun start(engine: String?) {
        tts = TextToSpeech(app, { status -> main.post { started(status == TextToSpeech.SUCCESS, engine) } }, engine)
    }

    private fun started(worked: Boolean, engine: String?) {
        val voice = tts ?: return
        val language = if (worked) voice.setLanguage(Locale.US) else TextToSpeech.LANG_NOT_SUPPORTED
        if (language == TextToSpeech.LANG_MISSING_DATA || language == TextToSpeech.LANG_NOT_SUPPORTED) {
            voice.shutdown()
            if (engine != null) return start(null)
            tts = null
            failed = true
            return onStateChanged()
        }
        attributes?.let { voice.setAudioAttributes(it) }
        try {
            val here = voice.voices.orEmpty().filter { TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty() }
            DEEP.firstNotNullOfOrNull { name -> here.firstOrNull { it.name == name } }?.let {
                voice.voice = it
                voice.setPitch(.93f)
                deep = it
            }
        } catch (_: Exception) {
            // It keeps the engine's own choice.
        }
        voice.setSpeechRate(rate)
        voice.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) = main.post {
                if (!mine(id)) return@post
                move(true)
                if (id == "orvima-$turn-0") heard?.invoke(words) else if (id?.startsWith("orvima-$turn-more-") == true) heard?.invoke(more)
            }.let {}
            override fun onDone(id: String?) = main.post { if (mine(id) && id == lastPart) move(false) }.let {}

            @Deprecated("Deprecated in Java")
            override fun onError(id: String?) = onDone(id)
            override fun onError(id: String?, errorCode: Int) = onDone(id)
        })
        ready = true
        onStateChanged()
    }

    private fun mine(id: String?) = id?.startsWith("orvima-$turn-") == true

    private fun move(on: Boolean) {
        speaking = on
        MusicService.quieter(on)
        if (!on) finished = true
        onStateChanged()
    }

    fun setRate(rate: Float) {
        this.rate = rate.coerceIn(0.6f, 1.8f)
        tts?.setSpeechRate(this.rate)
    }

    /** False when nothing on this phone can say it. [heard] is told the words when the sound begins. */
    fun speak(text: String, flush: Boolean = true): Boolean {
        val clean = Speech.plain(text)
        val own = OwnVoice.ready(app) && (OwnVoice.wanted(app) || failed)
        if (clean.isEmpty() || !ready && !own && ComputerVoice.link(app) == null) return false
        if (!flush && speaking) {
            more = clean
            lastPart = "orvima-$turn-more-${System.nanoTime()}"
            tts?.let { dress(it, clean) }
            tts?.speak(clean, TextToSpeech.QUEUE_ADD, null, lastPart)
            return true
        }
        // One Orvima speaks at a time. A report on a call is not cut short.
        latest?.get()?.let { if (it !== this && it.attributes == null && it.speaking) it.stop() }
        latest = WeakReference(this)
        hush()
        words = clean
        finished = false
        val now = turn
        val link = ComputerVoice.link(app)
        if (link == null && !own) {
            phone(Speech.parts(clean), now)
            return true
        }
        speaking = true
        MusicService.quieter(true)
        onStateChanged()
        val pace = rate / USUAL_RATE
        // The computer can go away in the middle: then this phone's own voice says the rest.
        thread { made(Speech.parts(clean), now) { part -> sound(app, part, pace) } }
        return true
    }

    private fun phone(parts: List<String>, now: Int) {
        val voice = tts ?: return move(false)
        // Named first: a very short text can be over before the call returns.
        lastPart = "orvima-$now-${parts.size - 1}"
        parts.forEachIndexed { n, part ->
            dress(voice, part)
            voice.speak(part, if (n == 0) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD, null, "orvima-$now-$n")
        }
    }

    /** Gives the phone's speech engine the best voice it has for the language of [text]. Each part keeps the one it was given. */
    private fun dress(voice: TextToSpeech, text: String) {
        val tongue = Tongue.of(text)
        if (tongue == dressed) return
        dressed = tongue
        try {
            if (tongue == Tongue.ENGLISH) {
                voice.language = Locale.US
                deep?.let { voice.voice = it }
                voice.setPitch(if (deep != null) .93f else 1f)
                return
            }
            voice.setPitch(1f)
            if (voice.setLanguage(Locale(tongue.code, "IN")) < TextToSpeech.LANG_AVAILABLE) {
                dressed = null // so that it is tried again next time, once the voice has been added
                main.post { Toast.makeText(app, "Your phone has no ${tongue.own} voice yet. Add it in Android's Settings, under Text-to-speech.", Toast.LENGTH_LONG).show() }
                return
            }
            man(voice, tongue)?.let { voice.voice = it }
        } catch (_: Exception) {
            // It keeps the engine's own choice.
        }
    }

    /** The name of the voice that would say [text], for the check in test builds. */
    internal fun voiceFor(text: String): String? = tts?.let {
        dress(it, text)
        it.voice?.name
    }

    /** The deep voice for [tongue]: one that is on the phone, or one from the internet while the phone fetches its own. */
    private fun man(voice: TextToSpeech, tongue: Tongue): Voice? {
        val all = voice.voices.orEmpty().associateBy { it.name }
        val names = MEN[tongue.code].orEmpty()
        return names.firstNotNullOfOrNull { n -> all["$n-local"]?.takeIf { TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty() } }
            ?: names.firstNotNullOfOrNull { all["$it-network"] }
    }

    /** Each part is made while the one before is playing. What can't be made is said by the phone's usual voice. */
    private fun made(parts: List<String>, now: Int, make: (String) -> ByteArray?) {
        val got = LinkedBlockingQueue<Pair<Int, ByteArray>>()
        val none = ByteArray(0)
        thread {
            for ((n, part) in parts.withIndex()) {
                if (turn != now) return@thread
                val sound = make(part)
                got.put(n to (sound ?: none))
                if (sound == null) return@thread
            }
        }
        for (n in parts.indices) {
            var sound: ByteArray? = null
            while (sound == null) {
                if (turn != now) return // nothing more is coming
                sound = got.poll(200, TimeUnit.MILLISECONDS)?.second
            }
            if (turn != now) return
            if (n == 0 && sound.isNotEmpty()) main.post { if (turn == now) heard?.invoke(words) }
            if (sound.isEmpty() || !play(sound, now)) {
                main.post { if (turn == now) phone(parts.drop(n), now) }
                return
            }
        }
        main.post { if (turn == now) move(false) }
    }

    private fun play(sound: ByteArray, now: Int): Boolean {
        val file = File.createTempFile("said", ".wav", app.cacheDir)
        val over = LinkedBlockingQueue<Boolean>()
        try {
            file.writeBytes(sound)
            val next = MediaPlayer()
            synchronized(this) {
                if (turn != now) {
                    next.release()
                    return true
                }
                player = next
            }
            next.setAudioAttributes(attributes ?: AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            next.setDataSource(file.path)
            next.setOnCompletionListener { over.put(true) }
            next.setOnErrorListener { _, _, _ -> over.offer(false) }
            next.prepare()
            next.start()
            while (turn == now) over.poll(150, TimeUnit.MILLISECONDS)?.let { return it }
            return true
        } catch (_: Exception) {
            return turn != now
        } finally {
            synchronized(this) {
                player?.release()
                player = null
            }
            file.delete()
        }
    }

    private fun hush() {
        turn++
        if (speaking) MusicService.quieter(false)
        speaking = false
        tts?.stop()
        synchronized(this) {
            try {
                player?.pause()
            } catch (_: IllegalStateException) {
                // It had not started. Its own thread puts it away.
            }
        }
    }

    fun stop() {
        hush()
        onStateChanged()
    }

    fun shutdown() {
        hush()
        tts?.shutdown()
        tts = null
        ready = false
    }

    companion object {
        private var latest: WeakReference<OrvimaTts>? = null

        /** Told the words at the moment they begin to be heard, so that the screen never runs ahead of the voice. */
        var heard: ((String) -> Unit)? = null

        /** What was made lately, so that it is not made twice: a report is made before the phone rings. */
        private val kept = object : LinkedHashMap<String, ByteArray>(8, .75f, true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, ByteArray>?) = size > 6
        }

        /** One piece in Orvima's own voice: from the computer, else made here, else null. Not on the main thread. */
        private fun sound(app: Context, part: String, pace: Float): ByteArray? {
            val name = "$pace $part"
            fun known() = synchronized(kept) { kept[name] }
            known()?.let { return it }
            val made = ComputerVoice.link(app)?.let { ComputerVoice.say(it, part) }
                ?: synchronized(OwnVoice) { known() ?: if (OwnVoice.wanted(app) && OwnVoice.knows(part) && OwnVoice.ready(app)) OwnVoice.say(app, part, pace) else null }
            if (made != null) synchronized(kept) { kept[name] = made }
            return made
        }

        /** Makes [text] ahead of time. [first] is told once the first piece can be played. */
        fun prepare(context: Context, text: String, first: () -> Unit) {
            val app = context.applicationContext
            Speech.parts(Speech.plain(text)).forEachIndexed { n, part ->
                if (sound(app, part, 1f) == null) return
                if (n == 0) first()
            }
        }

        private const val USUAL_RATE = 1.02f
        private const val GOOGLE = "com.google.android.tts"

        /** Google's men, by language, so that Orvima stays one person when the language changes. */
        private val MEN = mapOf(
            "hi" to listOf("hi-in-x-hid", "hi-in-x-hie"), "te" to listOf("te-in-x-teg", "te-in-x-tem"),
            "kn" to listOf("kn-in-x-knd", "kn-in-x-knm"), "ta" to listOf("ta-in-x-tad"),
        )

        /** Google's deep American voices, the calmest first. The ones on the phone answer at once. */
        private val DEEP = listOf("iom", "iol", "tpd").flatMap { listOf("en-us-x-$it-local", "en-us-x-$it-network") }
    }
}
