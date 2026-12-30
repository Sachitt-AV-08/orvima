package `in`.orvima.daemon

import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.audio.TeeAudioProcessor
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * What the music does right now, for the sun that dances to it. It is listened to on its way to the speaker, so it
 * needs no microphone, and nothing of it is kept. The sound comes here a little before it is heard, so what is found
 * in it waits until its moment.
 */
class Beat {
    private class Bit(val due: Double, val loud: Float, val hit: Boolean)

    private val ahead = ArrayDeque<Bit>()
    private var due = 0.0
    private var stopped = 0L
    private var rate = 44100
    private var channels = 2
    private var soft = 0f
    private var deep = 0f
    private var low = 0.0
    private var all = 0.0
    private var count = 0
    private var usual = 0f
    private var most = .05f
    private var last = 0f
    private var since = 99

    private var lastHit = -9999.0
    private var gap = 500f
    private var side = 1f
    private var loud = 0f

    /** Nobody is looking, so only the time is kept. */
    @Volatile
    var watched = false

    /** From 0, on the ground, to 1, at the top of a hop. */
    var hop = 0f
        private set

    /** 1 as it lands. */
    var hit = 0f
        private set

    /** From -1 to 1. */
    var sway = 0f
        private set

    /** New music, or another place in it. */
    @Synchronized
    fun begin(rate: Int, channels: Int) {
        this.rate = rate.coerceAtLeast(8000)
        this.channels = channels.coerceAtLeast(1)
        ahead.clear()
        due = 0.0
        low = 0.0
        all = 0.0
        count = 0
    }

    @Synchronized
    fun hold(now: Long) {
        if (stopped == 0L) stopped = now
    }

    /** What had not been heard yet at the pause is heard now. */
    @Synchronized
    fun goOn(now: Long) {
        if (stopped == 0L) return
        val gone = now - stopped
        stopped = 0L
        due += gone
        val moved = ahead.map { Bit(it.due + gone, it.loud, it.hit) }
        ahead.clear()
        ahead.addAll(moved)
    }

    /** The next [samples], 16 bits each, with the channels taking turns. */
    @Synchronized
    fun hear(samples: java.nio.ShortBuffer, now: Long) {
        if (due < now) due = now.toDouble()
        val frames = samples.remaining() / channels
        if (!watched) {
            due += frames * 1000.0 / rate
            return
        }
        val block = rate / 50
        val k = 1f - exp(-2f * PI.toFloat() * 140f / rate)
        for (i in 0 until frames) {
            var x = 0f
            for (c in 0 until channels) x += samples.get()
            x /= channels * 32768f
            soft += k * (x - soft)
            deep += k * (soft - deep)
            low += deep * deep
            all += x * x
            if (++count < block) continue
            val bass = sqrt(low / count).toFloat()
            val full = sqrt(all / count).toFloat()
            low = 0.0
            all = 0.0
            count = 0
            since++
            val strikes = bass > usual * 1.35f && bass > .008f && bass > last && since >= 14
            if (strikes) since = 0
            usual += (bass - usual) * .04f
            last = bass
            most = maxOf(full, most * .999f, .02f)
            ahead.addLast(Bit(due, full / most, strikes))
            due += 20.0
            if (ahead.size > 500) ahead.removeFirst()
        }
    }

    /** Brings [hop], [hit] and [sway] to where they are at [now]. */
    @Synchronized
    fun look(now: Long) {
        while (ahead.isNotEmpty() && ahead.first().due <= now) {
            val bit = ahead.removeFirst()
            loud += (bit.loud - loud) * .3f
            if (!bit.hit) continue
            val time = (bit.due - lastHit).toFloat()
            if (time in 250f..1100f) gap += (time - gap) * .4f
            lastHit = bit.due
            side = -side
        }
        val p = ((now - lastHit) / gap).toFloat()
        if (p < 3f) {
            val at = p.coerceIn(0f, 1f)
            hop = sin(at * PI.toFloat())
            sway = -side * cos(at * PI.toFloat())
        } else { // talk, or music without a beat: it moves with how loud it is
            hop = loud * .45f
            sway = sin(now % 1_000_000L / 520f) * loud
        }
        hit = (1f - hop) * (1f - hop) * if (p < 3f) 1f else .3f
    }

    companion object {
        /** The one that listens to Orvima's own player. */
        val now = Beat()

        @OptIn(UnstableApi::class)
        fun tee() = TeeAudioProcessor(object : TeeAudioProcessor.AudioBufferSink {
            private var plain = true

            override fun flush(sampleRateHz: Int, channelCount: Int, encoding: Int) {
                plain = encoding == C.ENCODING_PCM_16BIT
                now.begin(sampleRateHz, channelCount)
            }

            override fun handleBuffer(buffer: ByteBuffer) {
                if (plain) now.hear(buffer.duplicate().order(ByteOrder.nativeOrder()).asShortBuffer(), android.os.SystemClock.uptimeMillis())
            }
        })
    }
}
