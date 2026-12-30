package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AboutTest {
    @Test fun `the maker is named`() {
        for (q in listOf("who made you", "Who made you?", "hey orvima, who created you?", "who is your developer", "who\u2019s your maker")) assertEquals(q, "A V Sachitt made me.", About.answer(q))
    }

    @Test fun `other questions go to the AI`() {
        for (q in listOf("who made you cry", "who made the iPhone", "who are you", "")) assertNull(q, About.answer(q))
    }
}
