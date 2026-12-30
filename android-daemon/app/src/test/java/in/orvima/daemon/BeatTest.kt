package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ShortBuffer
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

class BeatTest {
    private val rate = 44100

    /** [seconds] of a drum of 60 Hz struck every [every] milliseconds over a quiet high tone, in two channels. */
    private fun drum(seconds: Int, every: Int) = ShortArray(seconds * rate * 2) { i ->
        val t = (i / 2) / rate.toDouble()
        val since = t % (every / 1000.0)
        ((.7 * sin(2 * PI * 60 * since) * exp(-since * 14) + .06 * sin(2 * PI * 900 * t)) * 32767).toInt().toShort()
    }

    private fun Beat.landings(from: Long, ms: Int): List<Long> {
        val out = mutableListOf<Long>()
        var before = 1f
        for (t in from until from + ms step 8) {
            look(t)
            if (hit > .8f && before <= .8f) out += t
            before = hit
        }
        return out
    }

    @Test
    fun itLandsOnEveryDrum() {
        for (every in listOf(420, 500, 650)) {
            val beat = Beat().apply {
                watched = true
                begin(rate, 2)
                hear(ShortBuffer.wrap(drum(9, every)), 1000)
            }
            val gaps = beat.landings(3000, 6000).zipWithNext { a, b -> b - a }
            assertTrue("$every: $gaps", gaps.size in (6000 / every - 3)..(6000 / every + 1))
            assertTrue("$every: $gaps", gaps.all { it in every - 60..every + 60 })
        }
    }

    @Test
    fun aPauseMovesWhatIsStillToCome() {
        val beat = Beat().apply {
            watched = true
            begin(rate, 2)
            hear(ShortBuffer.wrap(drum(6, 500)), 1000)
        }
        val before = beat.landings(3000, 1000).last()
        beat.hold(4000)
        beat.goOn(9000)
        val after = beat.landings(9000, 1000).first()
        assertEquals(0.0, (((after - 5000 - before) % 500 + 250) % 500 - 250).toDouble(), 60.0)
    }

    @Test
    fun itHardlyMovesInSilence() {
        val beat = Beat().apply {
            watched = true
            begin(rate, 2)
            hear(ShortBuffer.wrap(ShortArray(rate * 2 * 4)), 1000)
        }
        for (t in 3000L..5000L step 16) {
            beat.look(t)
            assertTrue(beat.hop < .05f)
        }
    }

    @Test
    fun soundThatNobodyWatchesStillTakesItsTime() {
        val beat = Beat().apply { begin(rate, 2) }
        val sound = drum(4, 500)
        beat.hear(ShortBuffer.wrap(sound, 0, rate * 2 * 2), 1000) // two seconds that are not looked at
        beat.watched = true
        beat.hear(ShortBuffer.wrap(sound, rate * 2 * 2, rate * 2 * 2), 1010)
        assertTrue(beat.landings(1010, 1900).size <= 1)
        assertTrue(beat.landings(3000, 1900).size in 2..4)
    }
}
