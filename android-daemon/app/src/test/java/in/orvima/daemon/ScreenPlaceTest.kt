package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ScreenPlaceTest {
    @Test fun `a touch on the picture is the same place on the laptop`() {
        // A 1080 wide phone shows a 1920x1080 screen 607 high, 400 from the top.
        val at = ScreenPlace.of(540f, 400f + 303.75f, 0f, 400f, 1080f, 607.5f)!!
        assertEquals(960 to 540, ScreenPlace.point("1920x1080", at))
    }

    @Test fun `beside the picture is no click`() {
        assertNull(ScreenPlace.of(540f, 100f, 0f, 400f, 1080f, 607.5f))
        assertNull(ScreenPlace.of(5f, 5f, 0f, 0f, 0f, 0f))
    }

    @Test fun `the far corner is still on the screen`() = assertEquals(1919 to 1079, ScreenPlace.point("1920x1080", 1f to 1f))

    @Test fun `a laptop that doesn't say its size gets no click at all`() {
        for (screen in listOf("", "0x0", "abc", "1920")) assertNull(screen, ScreenPlace.point(screen, .5f to .5f))
    }

    @Test fun `the picture can't be pushed out of sight`() {
        assertEquals(-500f, ScreenPlace.held(-900f, 1500f, 1000f))
        assertEquals(0f, ScreenPlace.held(80f, 1500f, 1000f))
        assertEquals(250f, ScreenPlace.held(-40f, 500f, 1000f))
    }
}
