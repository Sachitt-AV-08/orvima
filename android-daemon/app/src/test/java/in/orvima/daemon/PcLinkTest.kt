package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PcLinkTest {
    @Test fun `no address means no link, never a guess`() {
        assertNull(linkAddress("", "phone"))
        assertNull(linkAddress("  / ", "phone"))
    }

    @Test fun `an address works however it is typed`() {
        assertEquals("ws://192.168.1.20:8301/ws/android/My%20phone", linkAddress(" 192.168.1.20:8301/ ", "My phone"))
        assertEquals("wss://pc.example/ws/android/a", linkAddress("https://pc.example", "a"))
        assertEquals("ws://pc:8301/ws/android/android-phone", linkAddress("http://pc:8301", " "))
    }

    @Test fun `a name can't lead somewhere else`() {
        assertEquals("ws://pc/ws/android/..%2F..%2Fapi%3Fx", linkAddress("pc", "../../api?x"))
    }

    @Test fun `it tries less often the longer the computer is away`() {
        val waits = (0..8).map(::linkWait)
        assertEquals(waits.sorted(), waits)
        assertEquals(60_000L, linkWait(99))
    }

    @Test fun `without the screen permission it rings but touches nothing`() {
        assertTrue("task_call" in WITHOUT_SCREEN)
        for (touch in listOf("tap_xy", "type", "swipe", "key", "snapshot", "screenshot", "open_settings", "get_clipboard")) assertFalse(touch in WITHOUT_SCREEN)
    }

    @Test fun `the computer can only ask to open a web page, and nothing that acts by itself`() {
        for (page in listOf("https://orvima.in", "http://example.com/a?b=c")) assertEquals(page, TapToOpen.page(page))
        for (other in listOf("tel:112", "intent://x#Intent;end", "upi://pay?pa=x", "file:///sdcard/a", "javascript:alert(1)", "https://bank.example@evil.example/")) assertEquals(null, TapToOpen.page(other))
    }
}
