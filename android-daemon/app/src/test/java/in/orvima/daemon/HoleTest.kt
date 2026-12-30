package `in`.orvima.daemon

import kotlin.math.hypot
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class HoleTest {
    private val out = FloatArray(2)

    private fun far(dx: Float, dy: Float, t: Float): Float {
        HoleMath.fallen(dx, dy, 1000f, t, 2.6f, out, 0)
        return hypot(out[0], out[1])
    }

    @Test
    fun `it starts as the screen was`() {
        HoleMath.fallen(-300f, -700f, 1000f, 0f, 2.6f, out, 0)
        assertEquals(-300f, out[0], .01f)
        assertEquals(-700f, out[1], .01f)
    }

    @Test
    fun `every point only ever comes nearer, and all of it is gone at the end`() {
        for ((dx, dy) in listOf(-600f to -800f, 600f to -800f, 0f to -500f, 40f to 30f)) {
            var last = hypot(dx, dy)
            for (i in 1..20) {
                val now = far(dx, dy, i / 20f)
                assertTrue("$dx $dy at $i", now <= last + .01f)
                last = now
            }
            assertEquals(0f, last, .01f)
        }
    }

    @Test
    fun `what is nearer goes first`() {
        assertEquals(0f, far(0f, -200f, .5f), .01f)
        assertTrue(far(0f, -900f, .5f) > 300f)
    }

    @Test
    fun `the middle itself does not break it`() = assertEquals(0f, far(0f, 0f, .3f), 0f)
}
