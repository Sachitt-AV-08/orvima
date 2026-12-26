package `in`.orvima.daemon

import android.media.AudioManager
import org.junit.Assert.assertEquals
import org.junit.Test

class RingWaysTest {
    @Test
    fun `a call rings the way the phone is set`() {
        assertEquals(RingWays(sound = true, shake = true), RingWays.of(AudioManager.RINGER_MODE_NORMAL, quiet = false))
        assertEquals(RingWays(sound = false, shake = true), RingWays.of(AudioManager.RINGER_MODE_VIBRATE, quiet = false))
        assertEquals(RingWays(sound = false, shake = false), RingWays.of(AudioManager.RINGER_MODE_SILENT, quiet = false))
        assertEquals(RingWays(sound = false, shake = false), RingWays.of(AudioManager.RINGER_MODE_NORMAL, quiet = true))
    }

    @Test
    fun `long answers are cut between sentences, and nothing is lost`() {
        val text = "One is short. " + "Two goes on and on, ".repeat(20) + "and ends. Three!"
        val parts = Speech.parts(text)
        assertEquals("One is short.", parts.first())
        assertEquals(text.filterNot { it == ' ' }, parts.joinToString("").filterNot { it == ' ' })
        assert(parts.all { it.length <= Speech.MOST })
    }
}
