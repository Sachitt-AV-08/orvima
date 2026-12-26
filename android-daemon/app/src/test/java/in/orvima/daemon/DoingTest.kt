package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DoingTest {
    @Test
    fun `asking to be guided in one's own words is understood`() {
        for (words in listOf(
            "can you guide me on how to upload reels on instagram", "show it to me", "Show me how to change my wallpaper",
            "how do I turn on dark mode?", "walk me through it", "Show me!", "teach me to use split screen",
        )) assertTrue(words, Doing.wantsGuide(words))
    }

    @Test
    fun `asking for something to be done is not`() {
        for (words in listOf("Open YouTube", "show me my photos", "Read my notifications", "Show me the weather", "turn on dark mode")) {
            assertFalse(words, Doing.wantsGuide(words))
        }
    }

    @Test
    fun `done is not believed when nothing was done`() {
        assertNotNull(Doing.tooEarly(showMe = false, did = 0, marked = 0, answer = false, failed = false))
        assertNotNull(Doing.tooEarly(showMe = true, did = 1, marked = 0, answer = true, failed = false))
        assertNull(Doing.tooEarly(showMe = false, did = 1, marked = 0, answer = false, failed = false))
        assertNull(Doing.tooEarly(showMe = true, did = 0, marked = 1, answer = false, failed = false))
        assertNull(Doing.tooEarly(showMe = false, did = 0, marked = 0, answer = true, failed = false))
        assertNull(Doing.tooEarly(showMe = true, did = 0, marked = 0, answer = false, failed = true))
    }

    @Test
    fun `a job knows what was said before it`() {
        val chat = listOf("user" to "how do I post a reel", "assistant" to "Press\nplus", "assistant" to "")
        assertEquals("Person: how do I post a reel\nYou: Press plus", Doing.before(chat))
    }
}
