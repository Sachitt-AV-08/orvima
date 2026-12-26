package `in`.orvima.daemon

import android.content.Context
import android.media.AudioAttributes
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale

class OrvimaTts(
    context: Context,
    attributes: AudioAttributes? = null,
    private val onStateChanged: () -> Unit = {},
) {
    private var tts: TextToSpeech? = null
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
        tts = TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val res = tts?.setLanguage(Locale.US)
                ready = res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED
                failed = !ready
                attributes?.let { tts?.setAudioAttributes(it) }
                tts?.setSpeechRate(1.05f)
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        speaking = true
                        onStateChanged()
                    }

                    override fun onDone(utteranceId: String?) {
                        speaking = false
                        finished = true
                        onStateChanged()
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        speaking = false
                        finished = true
                        onStateChanged()
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        speaking = false
                        finished = true
                        onStateChanged()
                    }
                })
            } else {
                ready = false
                failed = true
            }
            onStateChanged()
        }
    }

    fun setRate(rate: Float) {
        tts?.setSpeechRate(rate.coerceIn(0.6f, 1.8f))
    }

    fun speak(text: String, flush: Boolean = true) {
        val clean = text
            .replace(Regex("```[\\s\\S]*?```"), " code block ")
            .replace(Regex("[`*_#>]"), "")
            .trim()
        if (!ready || clean.isEmpty()) return
        finished = false
        val mode = if (flush) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
        tts?.speak(clean, mode, null, "orvima-${System.currentTimeMillis()}")
    }

    fun stop() {
        speaking = false
        tts?.stop()
        onStateChanged()
    }

    fun shutdown() {
        speaking = false
        tts?.stop()
        tts?.shutdown()
        tts = null
        ready = false
    }
}
