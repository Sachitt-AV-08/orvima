package `in`.orvima.daemon

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ScreenGuideTest {
    @Test fun `a box is turned from top-left-bottom-right into left-top-right-bottom`() {
        val step = GuideStep.read("""{"box":[900,450,960,550],"say":"Press the plus"}""")!!
        assertArrayEquals(intArrayOf(450, 900, 550, 960), step.box)
        assertEquals("Press the plus", step.say)
    }

    @Test fun `words round the answer do no harm`() = assertTrue(GuideStep.read("Sure!\n```json\n{\"done\":true,\"say\":\"That's it.\"}\n```")!!.done)

    @Test fun `a box that can't be right marks nothing`() {
        for (box in listOf("[960,450,900,550]", "[0,0,1000,1000]", "[-5,0,10,10]", "[0,0,10,1200]", "[1,2,3]")) assertNull(box, GuideStep.read("""{"box":$box,"say":"x"}""")!!.box)
    }

    @Test fun `an answer with nothing in it is no answer`() {
        for (answer in listOf("", "no", "{}", """{"box":[1,1,2,2]}""", "}{", "[1]")) assertNull(answer, GuideStep.read(answer))
    }

    @Test fun `the app is found in the words, the longest name first`() {
        val apps = listOf("Instagram", "Maps", "Google Maps", "X", "Clock")
        assertEquals("Instagram", Guiding.named("can you guide me on how to upload reels on instagram", apps))
        assertEquals("Google Maps", Guiding.named("show me how to save a place in Google Maps.", apps))
        assertNull(Guiding.named("show me how to set up my clockwork", apps))
    }

    @Test fun `a black picture is a hidden app, a dark one is not`() {
        assertTrue(Guiding.hidden(98, 100))
        assertFalse(Guiding.hidden(90, 100))
        assertFalse(Guiding.hidden(0, 0))
    }

    @Test fun `the whole way is read, and an empty one is no way`() {
        val way = GuideWay.read("""Here: {"app":"Instagram","steps":["Press the plus at the bottom"," ","Choose Reel"]}""")!!
        assertEquals("Instagram", way.app)
        assertEquals(listOf("Press the plus at the bottom", "Choose Reel"), way.steps)
        for (answer in listOf("", "no", "{}", """{"steps":[]}""", """{"steps":[""]}""", "}{")) assertNull(answer, GuideWay.read(answer))
    }
}
