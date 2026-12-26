package `in`.orvima.daemon

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import java.io.File

/**
 * Speaks a report: Orvima's own voice if its sound arrived, else the phone's speech engine.
 *
 * [likeACall] sends it to the earpiece and lets the call volume apply. Otherwise it plays like media.
 */
class ReportPlayer(
    private val context: Context,
    private val text: String,
    private val sound: File?,
    private val likeACall: Boolean,
    private val onChange: () -> Unit,
) {
    enum class State { WAITING, SPEAKING, DONE, SILENT }

    @Volatile
    var state = State.WAITING
        private set

    private val attributes = AudioAttributes.Builder()
        .setUsage(if (likeACall) AudioAttributes.USAGE_VOICE_COMMUNICATION else AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
        .setAudioAttributes(attributes)
        .build()
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var tts: OrvimaTts? = null
    private var wantsSpeech = false
    private var released = false

    /** Gets the voice ready while the phone rings, so that it speaks as soon as it is answered. */
    fun warm() {
        if (released || sound?.exists() == true || tts != null) return
        tts = OrvimaTts(context, attributes) { main.post { ttsChanged() } }
    }

    fun play() {
        if (released) return
        stopSound()
        audio.requestAudioFocus(focus)
        if (sound == null || !sound.exists() || !playFile(sound)) speak()
    }

    private fun playFile(file: File): Boolean = try {
        player = MediaPlayer().apply {
            setAudioAttributes(attributes)
            setDataSource(file.path)
            setOnCompletionListener { finish(State.DONE) }
            setOnErrorListener { _, _, _ ->
                stopSound()
                speak()
                true
            }
            prepare()
            start()
        }
        move(State.SPEAKING)
        true
    } catch (_: Exception) {
        stopSound()
        false
    }

    private fun speak() {
        wantsSpeech = true
        val engine = tts
        if (engine == null) {
            // Its first change says whether it can speak at all.
            tts = OrvimaTts(context, attributes) { main.post { ttsChanged() } }
        } else {
            ttsChanged()
        }
    }

    private fun ttsChanged() {
        val engine = tts ?: return
        when {
            released -> Unit
            engine.failed -> finish(State.SILENT)
            wantsSpeech && engine.ready -> {
                wantsSpeech = false
                move(State.SPEAKING)
                engine.speak(text)
            }
            state == State.SPEAKING && engine.finished -> finish(State.DONE)
        }
    }

    private fun finish(end: State) {
        audio.abandonAudioFocusRequest(focus)
        move(end)
    }

    private fun move(to: State) {
        state = to
        onChange()
    }

    private fun stopSound() {
        wantsSpeech = false
        player?.release()
        player = null
        if (tts?.speaking == true) tts?.stop()
    }

    fun release() {
        if (released) return
        released = true
        stopSound()
        tts?.shutdown()
        tts = null
        audio.abandonAudioFocusRequest(focus)
    }
}
