package `in`.orvima.daemon

import android.content.Context
import android.os.Build
import java.io.File
import java.io.RandomAccessFile

/**
 * Test builds only: the release build has its own OpenMic.kt, without any of this. When the file practice.wav (16 kHz,
 * one channel, 16 bits) is in the app's own folder, the meeting hears it in place of the microphone, once, at the
 * speed of real speech. Only adb can put it there. A virtual phone never opens a real microphone.
 */
fun openMic(context: Context): SoundSource {
    val file = File(context.filesDir, "practice.wav")
    val virtual = Build.HARDWARE.contains("ranchu") || Build.FINGERPRINT.contains("generic")
    return if (file.exists() || virtual) PracticeSound(file.takeIf { it.exists() }) else PhoneMic()
}

private class PracticeSound(file: File?) : SoundSource {
    override val practice = if (file != null) "Practice sound" else "No microphone here"
    private val sound = file?.let { RandomAccessFile(it, "r").apply { seek(44) } }
    private val bytes = ByteArray(NILA_FRAME * 2)
    private var next = System.nanoTime()

    override fun read(frame: ShortArray): Boolean {
        next += 20_000_000L
        val wait = (next - System.nanoTime()) / 1_000_000L
        if (wait > 0) Thread.sleep(wait)
        val got = sound?.read(bytes) ?: -1
        for (i in frame.indices) {
            frame[i] = if (got >= (i + 1) * 2) ((bytes[i * 2 + 1].toInt() shl 8) or (bytes[i * 2].toInt() and 255)).toShort() else 0
        }
        return true
    }

    override fun close() {
        sound?.close()
    }
}
