package `in`.orvima.daemon

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale

class OrvimaTts(context: Context, private val onStateChanged: () -> Unit = {}) {
    private var tts: TextToSpeech? = null
    @Volatile
    var ready: Boolean = false
        private set

    @Volatile
    var speaking: Boolean = false
        private set

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val res = tts?.setLanguage(Locale.US)
                ready = res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED
                tts?.setSpeechRate(1.05f)
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        speaking = true
                        onStateChanged()
                    }

                    override fun onDone(utteranceId: String?) {
                        speaking = false
                        onStateChanged()
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        speaking = false
                        onStateChanged()
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        speaking = false
                        onStateChanged()
                    }
                })
            } else {
                ready = false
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
