package `in`.orvima.daemon

import android.app.NotificationManager
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.provider.Settings

/** What a ringing call may do, from how the person has set their phone. */
data class RingWays(val sound: Boolean, val shake: Boolean) {
    companion object {
        /** [quiet] is Do Not Disturb. Android then decides through the notification, as for any app. */
        fun of(ringerMode: Int, quiet: Boolean) = when {
            quiet || ringerMode == AudioManager.RINGER_MODE_SILENT -> RingWays(sound = false, shake = false)
            ringerMode == AudioManager.RINGER_MODE_VIBRATE -> RingWays(sound = false, shake = true)
            else -> RingWays(sound = true, shake = true)
        }
    }
}

/**
 * Rings and shakes for a call, by itself. Left to the notification, some phones stay silent: they take the sound
 * and the importance away from apps that did not come from a store, and nothing tells the app.
 */
class Ringer(private val context: Context) {
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val notices = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    private var player: MediaPlayer? = null
    private var shaking: Vibrator? = null

    fun ways(): RingWays {
        val filter = notices.currentInterruptionFilter
        val quiet = filter != NotificationManager.INTERRUPTION_FILTER_ALL && filter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
        return RingWays.of(audio.ringerMode, quiet)
    }

    fun start() {
        stop()
        val ways = ways()
        if (ways.sound) sound()
        if (ways.shake) shake()
    }

    private fun sound() {
        val own = Uri.parse("android.resource://${context.packageName}/${R.raw.orvima_ring}")
        // The person's own ringtone, if the phone lets an app open it. Orvima's otherwise.
        val choices = listOfNotNull(
            try {
                RingtoneManager.getActualDefaultRingtoneUri(context, RingtoneManager.TYPE_RINGTONE)
            } catch (_: Exception) {
                null
            },
            Settings.System.DEFAULT_RINGTONE_URI, own,
        )
        for (choice in choices) {
            val next = MediaPlayer()
            try {
                next.setAudioAttributes(
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build(),
                )
                next.setDataSource(context, choice)
                next.isLooping = true
                next.prepare()
                next.start()
                player = next
                return
            } catch (_: Exception) {
                next.release()
            }
        }
    }

    private fun shake() {
        val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            (context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager).defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            context.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
        }
        if (!vibrator.hasVibrator()) return
        val beat = VibrationEffect.createWaveform(longArrayOf(0, 900, 700), 0)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                vibrator.vibrate(beat, VibrationAttributes.createForUsage(VibrationAttributes.USAGE_RINGTONE))
            } else {
                @Suppress("DEPRECATION")
                vibrator.vibrate(
                    beat, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE).build(),
                )
            }
            shaking = vibrator
        } catch (_: Exception) {
            // Some phones let the person turn vibration off for an app. The sound still plays.
        }
    }

    fun stop() {
        player?.release()
        player = null
        shaking?.cancel()
        shaking = null
    }
}
