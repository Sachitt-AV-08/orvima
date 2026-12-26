package `in`.orvima.daemon

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

class OwnVoiceTest {
    private val rate = 44100
    private fun tone(hz: Double) = FloatArray(rate) { (.3 * sin(2 * PI * hz * it / rate)).toFloat() }
    private fun crossings(s: FloatArray) = (1 until s.size).count { s[it - 1] < 0 && s[it] >= 0 } / (s.size / rate.toDouble())

    @Test
    fun `the voice becomes lower and longer by the same amount, and never too loud`() {
        val out = VisionSound.of(tone(200.0), rate)
        assertEquals(rate / VisionSound.PITCH.toDouble(), out.size.toDouble(), 2.0)
        assertEquals(200 * VisionSound.PITCH.toDouble(), crossings(out), 2.0)
        assertEquals(.9f, out.maxOf { abs(it) }, .001f)
        assertEquals(0, VisionSound.of(FloatArray(0), rate).size)
    }

    @Test
    fun `the sound file says how long it is`() {
        val file = VisionSound.wav(FloatArray(100) { .5f }, rate)
        assertEquals(244, file.size)
        assertEquals("RIFF", String(file, 0, 4))
        assertTrue(file[45].toInt() != 0)
    }

    @Test
    fun `letters it doesn't know are left out, and a sentence ends`() {
        val known = IntArray(65536) { if (it in 32..126) it else -1 }
        val read = { text: String -> OwnVoice.letters(text, known).map { it.toInt().toChar() }.joinToString("") }
        assertEquals("<en>It's done - 5 percent.</en>", read("It’s done — 5% 🎉"))
        assertEquals("<en>cafe?</en>", read("café?"))
        assertArrayEquals(OwnVoice.letters("a b", known), OwnVoice.letters("  a \n b ", known))
    }
}
