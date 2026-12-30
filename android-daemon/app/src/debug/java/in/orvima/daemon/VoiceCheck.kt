package `in`.orvima.daemon

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import okhttp3.OkHttpClient
import java.io.File
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** Test builds only: writes what this phone would say into files, without a sound, so that it can be measured. Only adb can ask. */
class VoiceCheck : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        thread {
            val home = File(app.filesDir, "voicecheck").apply { deleteRecursively(); mkdirs() }
            val log = File(home, "log.txt")
            fun note(line: String) = log.appendText(line + "\n")
            try {
                if (intent.getBooleanExtra("own", true)) own(app, home, ::note)
                if (intent.getBooleanExtra("engine", true)) engine(app, home, ::note)
                choice(app, ::note)
                if (intent.getBooleanExtra("talk", false)) talk(app, ::note)
            } catch (e: Throwable) {
                note("stopped: $e")
            }
            note("end")
        }
    }

    private fun own(app: Context, home: File, note: (String) -> Unit) {
        note("own voice here: ${OwnVoice.ready(app)}")
        for (tongue in listOf(Tongue.ENGLISH, Tongue.HINDI)) repeat(2) { n ->
            val began = System.nanoTime()
            val sound = OwnVoice.say(app, SAID.getValue(tongue), 1f)
            note("own ${tongue.code} $n: ${sound?.size} bytes in ${(System.nanoTime() - began) / 1_000_000} ms")
            sound?.let { File(home, "${tongue.code}-own$n.wav").writeBytes(it) }
        }
    }

    /** What the person's own AI makes of a few questions, and how long it takes. Nothing is done and the key is never written. */
    private fun talk(app: Context, note: (String) -> Unit) {
        val prefs = app.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        fun kept(name: String) = prefs.getString(name, "").orEmpty()
        val asked = listOf(
            emptyList<Pair<String, String>>() to "अपने बारे में कुछ बताओ", emptyList<Pair<String, String>>() to "तुम मुझे बता सकते हो कि आईपीएल 2027 कब से चालू होने वाला है",
            listOf("Person" to "आईपीएल 2027 कब से चालू होगा", "Orvima" to "मुझे नहीं पता।") to "ढूंढ के बता सकते हो",
            emptyList<Pair<String, String>>() to "మీరు ఏ ఏ భాషలో మాట్లాడగలరు", emptyList<Pair<String, String>>() to "aap kya kar sakte hain",
        )
        for ((before, said) in asked) {
            val began = System.nanoTime()
            val turn = try { Talk.ask(OkHttpClient(), kept("brain_key"), kept("brain_url"), kept("brain_model"), before, said, true).toString() } catch (e: Exception) { e.javaClass.simpleName }
            note("$said -> $turn in ${(System.nanoTime() - began) / 1_000_000} ms")
        }
    }

    /** The voice Orvima itself picks for each language. */
    private fun choice(app: Context, note: (String) -> Unit) {
        val main = Handler(Looper.getMainLooper())
        val begun = CountDownLatch(1)
        var voice: OrvimaTts? = null
        main.post { voice = OrvimaTts(app) { begun.countDown() } }
        begun.await(15, TimeUnit.SECONDS)
        val told = CountDownLatch(1)
        main.post {
            for ((tongue, words) in SAID) note("picked ${tongue.code}: ${voice?.voiceFor(words)}")
            note("studio voice wanted: ${OwnVoice.wanted(app)}")
            voice?.shutdown()
            told.countDown()
        }
        told.await(15, TimeUnit.SECONDS)
    }

    private fun engine(app: Context, home: File, note: (String) -> Unit) {
        val started = CountDownLatch(1)
        var status = -9
        val voice = TextToSpeech(app, { status = it; started.countDown() }, "com.google.android.tts")
        started.await(15, TimeUnit.SECONDS)
        note("engine: $status")
        for (tongue in SAID.keys) {
            val at = if (tongue == Tongue.ENGLISH) Locale.US else Locale(tongue.code, "IN")
            note("${tongue.code} setLanguage: ${voice.setLanguage(at)}, then ${voice.voice?.name}")
            val all = voice.voices.orEmpty().filter { it.locale.language == tongue.code && (tongue != Tongue.ENGLISH || it.locale.country in listOf("US", "IN")) }
            val names = all.map { it.name }.filter { n -> if (tongue == Tongue.ENGLISH) n in ENGLISH_ONES else n.endsWith("-network") || n.endsWith("-local") }
            for (name in names.sorted()) {
                val set = voice.setVoice(all.first { it.name == name })
                val file = File(home, "${tongue.code}-$name.wav")
                val over = CountDownLatch(1)
                var how = "no answer"
                voice.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(id: String?) {}
                    override fun onDone(id: String?) { how = "made"; over.countDown() }
                    @Deprecated("Deprecated in Java")
                    override fun onError(id: String?) { how = "error"; over.countDown() }
                    override fun onError(id: String?, code: Int) { how = "error $code"; over.countDown() }
                })
                val began = System.nanoTime()
                voice.synthesizeToFile(SAID.getValue(tongue), null, file, "check")
                over.await(12, TimeUnit.SECONDS)
                note("$name: set=$set $how ${file.length()} bytes in ${(System.nanoTime() - began) / 1_000_000} ms, now ${voice.voice?.features}")
            }
        }
        voice.shutdown()
    }

    private companion object {
        val ENGLISH_ONES = setOf("en-us-x-iom-local", "en-us-x-iol-local", "en-us-x-tpd-local", "en-in-x-end-local", "en-in-x-ene-local", "en-us-x-iom-network")
        val SAID = linkedMapOf(
            Tongue.ENGLISH to "Hi, I'm Orvima. I've opened Instagram for you, and your report is ready.",
            Tongue.HINDI to "नमस्ते, मैं ओर्विमा हूँ। मैंने आपके लिए इंस्टाग्राम खोल दिया है।",
            Tongue.TELUGU to Tongue.TELUGU.sample,
            Tongue.KANNADA to Tongue.KANNADA.sample,
            Tongue.TAMIL to Tongue.TAMIL.sample,
        )
    }
}
