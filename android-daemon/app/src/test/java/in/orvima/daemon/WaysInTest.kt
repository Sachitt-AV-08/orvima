package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Test

class WaysInTest {
    @Test
    fun `another app cannot open the screen that listens`() {
        for (guess in listOf(null, "", "pass", "00000000-0000-0000-0000-000000000000")) {
            assertEquals("chat", WaysIn.tab("voice", guess))
        }
        assertEquals("voice", WaysIn.tab("voice", WaysIn.pass))
    }

    @Test
    fun `anything unknown opens the chat`() {
        for (asked in listOf(null, "", "VOICE", "somewhere")) assertEquals("chat", WaysIn.tab(asked, null))
        for (asked in listOf("phone", "settings", "chat")) assertEquals(asked, WaysIn.tab(asked, null))
    }

    @Test
    fun `made again, the app shows the screen that was open`() {
        for (was in listOf("phone", "settings", "chat")) assertEquals(was, WaysIn.back(was, "voice", WaysIn.pass))
        assertEquals("phone", WaysIn.back(null, "phone", null))
    }

    @Test
    fun `made again during a call, it only listens if it was asked to`() {
        assertEquals("chat", WaysIn.back("voice", null, null))
        assertEquals("voice", WaysIn.back("voice", "voice", WaysIn.pass))
    }
}
