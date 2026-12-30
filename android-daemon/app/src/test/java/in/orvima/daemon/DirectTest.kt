package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DirectTest {
    private val tube = "https://www.youtube.com/results?search_query="

    @Test
    fun `a search in an app is one link`() {
        for (words in listOf(
            "Open YouTube and search for calm music", "search calm music on youtube", "play calm music on YouTube",
            "can you open the youtube app and then search calm music?", "search youtube for calm music", "Hey Orvima, find calm music on YouTube.",
        )) {
            val job = Direct.of(words)
            assertEquals(words, tube + "calm%20music", job?.url)
            assertTrue(words, job!!.whole)
        }
        assertEquals("https://www.google.com/search?q=rock%20and%20roll", Direct.of("search for rock and roll")?.url)
        assertEquals("https://www.google.com/maps/dir/?api=1&destination=the%20airport", Direct.of("take me to the airport")?.url)
    }

    @Test
    fun `when more was asked it says so`() {
        val job = Direct.of("open youtube and search lofi and play the first one")!!
        assertEquals(tube + "lofi", job.url)
        assertFalse(job.whole)
        assertFalse(Direct.of("search shoes on amazon and buy the first one")!!.whole)
    }

    @Test
    fun `what a person types can't become another address`() {
        assertEquals(tube + "a%26b%3Dc%20%23x", Direct.of("search a&b=c #x on youtube")?.url)
    }

    @Test
    fun `other jobs are left to the AI`() {
        for (words in listOf("open youtube", "send hi to mum", "turn on dark mode", "read my notifications")) assertNull(words, Direct.of(words))
    }

    @Test
    fun `talking or doing`() {
        for (words in listOf("open youtube and search for lofi", "can you turn on dark mode", "play some music", "show me how to post a reel", "set the volume to half")) {
            assertTrue(words, Doing.isJob(words))
        }
        for (words in listOf("what is the score", "tell me a joke", "who are you", "how was your day", "what should I play tonight")) assertFalse(words, Doing.isJob(words))
        for (words in listOf("what is the cricket score", "how's the weather", "latest news", "price of gold", "who won the match")) assertTrue(words, Doing.needsToday(words))
        for (words in listOf("tell me a joke", "what is a transformer", "what should I do today", "how was your day today")) assertFalse(words, Doing.needsToday(words))
    }
}
