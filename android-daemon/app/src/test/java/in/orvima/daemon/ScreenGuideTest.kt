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

    @Test fun `the keyboard going away is another screen, a typed word is not`() {
        val was = IntArray(Guiding.ACROSS * Guiding.DOWN) { if (it >= Guiding.ACROSS * 25) 0x3C4043 else 0x131314 }
        assertEquals(0, Guiding.changed(was, was.clone()))
        val gone = IntArray(was.size) { 0x131314 }
        assertTrue(Guiding.changed(was, gone) >= Guiding.ANOTHER)
        val word = was.clone().also { for (i in 60..70) it[i] = 0x777777 }
        assertTrue(Guiding.changed(was, word) < Guiding.ANOTHER)
    }

    @Test fun `what Orvima drew and the clock don't count as a change`() {
        val was = IntArray(Guiding.ACROSS * Guiding.DOWN)
        val now = IntArray(was.size) { if (it < Guiding.ACROSS * 20) 0xFFFFFF else 0 }
        assertEquals(0, Guiding.changed(was, now) { it < Guiding.ACROSS * 20 })
        assertEquals(0, Guiding.changed(was, IntArray(was.size) { if (it < 2 * Guiding.ACROSS) 0xFFFFFF else 0 }))
    }

    @Test fun `the AI can say that a keyboard is there`() {
        assertTrue(GuideStep.read("""{"say":"Press search on the keyboard","typing":true,"keyboard":true}""")!!.keys)
        assertFalse(GuideStep.read("""{"say":"Press the plus"}""")!!.keys)
    }

    private fun page(vararg names: String, keyboard: Int = 0, app: String = "ig") = GuideLook(app, names.mapIndexed { i, n -> GuideThing(n, 0, i * 100, 100, i * 100 + 80) }, keyboard)

    @Test fun `another page, another app or a keyboard gone is another screen`() {
        val list = page("Home", "Reels", "Messages", "Search")
        assertEquals(100, list.left(page("Home", "Reels", "Messages", "Search")))
        assertTrue(list.left(page("Back", "To", "Group chat")) < Guiding.SAME)
        assertEquals(0, list.left(page("Home", "Reels", "Messages", "Search", app = "other")))
        assertEquals(0, page("Search", keyboard = 1500).left(page("Search")))
        assertTrue(list.left(page("Home", "Reels", "Messages", "New")) >= Guiding.SAME)
    }

    @Test fun `the AI gets names, and answers with a number`() {
        val look = GuideLook("ig", listOf(GuideThing("New message", 900, 80, 1000, 160), GuideThing("q", 0, 1500, 90, 1600, key = true), GuideThing("Search", 900, 1900, 1070, 2000, key = true)), 1400)
        assertEquals("1. New message at 900,80\n2. Search (keyboard) at 900,1900", look.words())
        val step = GuideStep.read("""{"page":"messages","press":2,"say":"Press search on the keyboard"}""")!!
        assertTrue(look.listed[step.press - 1].key)
    }

    @Test fun `a feed that plays and scrolls keeps the thing to press`() {
        val was = GuideLook("ig", listOf(GuideThing("Create", 0, 80, 100, 160), GuideThing("21 likes", 0, 500, 100, 560), GuideThing("", 900, 80, 1000, 160)), 0)
        val now = GuideLook("ig", listOf(GuideThing("Create", 0, 130, 100, 210), GuideThing("44 likes", 0, 900, 100, 960), GuideThing("", 900, 80, 1000, 160)), 0)
        assertEquals(130, now.find(was.things[0], "ig")!!.top)
        assertEquals(900, now.find(was.things[1], "ig")!!.top)
        assertEquals(80, now.find(was.things[2], "ig")!!.top)
        assertEquals(null, now.find(was.things[0], "other"))
        assertEquals(null, page("Back", "Photo").find(was.things[0], "ig"))
    }

    @Test fun `words that name one thing are enough`() {
        val look = page("Home", "Reels", "Messages, 3 new", "Reels and more", "Like", "Like")
        assertEquals("Home", look.meant("Press Home at the bottom.", null)?.name)
        assertEquals("Messages, 3 new", look.meant("press messages", null)?.name)
        assertEquals(null, look.meant("Press Like", null))
        assertEquals(null, look.meant("Scroll down", null))
        assertEquals("Reels", look.under(50, 140)?.name)
    }
}
