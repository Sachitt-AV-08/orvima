package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AskFirstTest {
    private fun item(label: String, ref: String = "a1", x: Int = 500, y: Int = 900, words: Boolean = true, role: String = "Button") =
        ScreenItem(ref, label, role, x, y, x - 40, y - 20, x + 40, y + 20, words)

    private fun tap(item: ScreenItem?, target: String = "a1") = AskFirst.reason("tap", item, target)

    @Test
    fun asksBeforeAnythingThatCommits() {
        for (label in listOf("Send", "Pay now", "Place order", "Delete", "Post", "Confirm", "Uninstall", "Call", "भेजें", "送信", "Senden", "Allow")) {
            assertNotNull(label, tap(item(label)))
        }
        assertNotNull(AskFirst.reason("android_long_press", item("Delete chat")))
    }

    @Test
    fun knowsTheSameOrdersAsTheLaptop() {
        for (label in listOf(
            "Cancel subscription", "Cancel my order", "Proceed to payment", "Check out", "Close account", "Apply now", "Hold to say yes",
            "Yes, I am sure I want to delete it", "Отправить", "إرسال", "அனுப்பு", "ส่ง", "Satın al", "Kündigen", "Upgrade",
        )) assertNotNull(label, tap(item(label)))
        for (label in listOf("Cancel", "Close", "Apply filters", "Yes", "OK", "Go to settings", "Plan your week")) assertNull(label, tap(item(label)))
    }

    @Test
    fun aSwipeThatStaysInPlaceIsAPress() {
        assertTrue(AskFirst.staysInPlace(500.0, 900.0, 500.0, 900.0))
        assertTrue(AskFirst.staysInPlace(500.0, 900.0, 520.0, 940.0))
        assertTrue("no real number", AskFirst.staysInPlace(500.0, Double.NaN, 500.0, 200.0))
        assertFalse(AskFirst.staysInPlace(540.0, 1600.0, 540.0, 600.0))
        assertFalse(AskFirst.staysInPlace(900.0, 800.0, 100.0, 800.0))
    }

    @Test
    fun ordinaryButtonsGoAhead() {
        for (label in listOf("Battery", "Wi-Fi", "Back", "Next", "Order history", "Sign in", "Clear filters", "See the message Meera asked me to send on")) {
            assertNull(label, tap(item(label)))
        }
    }

    @Test
    fun buttonsWithoutWords() {
        assertNotNull("a send button known only by its name in the code", tap(item("compose_send_button", words = false)))
        assertNotNull(tap(item("sendButton", words = false)))
        assertNotNull("nothing at all to go by", tap(item("<ImageButton>", words = false)))
        assertNull(tap(item("navigate_up", words = false)))
    }

    @Test
    fun aRowIsJudgedByTheWordsInsideIt() {
        fun row(vararg words: String): ScreenLook {
            val frame = ScreenItem("a1", "<LinearLayout>", "LinearLayout", 500, 300, 0, 200, 1000, 400, false)
            return ScreenLook("app", listOf(frame, item("Outside", "a9", 500, 900)) + words.mapIndexed { i, w -> item(w, "b$i", 200 + i * 90, 300, role = "TextView") })
        }
        fun tapRow(look: ScreenLook) = AskFirst.reason("tap", look.items[0], "a1", inside = AskFirst.inside(look, look.items[0]))
        assertNull(tapRow(row("Battery", "64%")))
        assertNotNull(tapRow(row("Send")))
        assertNotNull(tapRow(row()))
        val before = row("Send", "Meera")
        assertNull("another row", AskFirst.stillThere(before, before.items[0], ScreenLook("app", row("Send", "Ravi").items + item("Meera", "a7", 500, 1500))))
    }

    @Test
    fun asksWhenItCannotTellWhatItWouldPress() {
        assertNotNull(tap(null))
        assertNotNull(AskFirst.reason("tap_xy", null))
    }

    @Test
    fun typing() {
        val box = item("Message", role = "EditText")
        assertNull(AskFirst.reason("type", box, text = "hello"))
        assertNotNull(AskFirst.reason("type", box, text = "hello", submit = true))
        assertNotNull(AskFirst.reason("type", box, text = "hello\n"))
        assertNotNull("no idea which box", AskFirst.reason("type", null, text = "hello", submit = true))
        assertNull("searching sends nothing", AskFirst.reason("type", item("Search settings", role = "EditText"), text = "wifi", submit = true))
        assertNull(AskFirst.reason("type", item("search_src_text", words = false), text = "wifi", submit = true))
    }

    @Test
    fun addressesAndKeys() {
        for (url in listOf("tel:123", "SMS:123", " intent://x", "upi://pay", "whatsapp://send")) assertNotNull(url, AskFirst.reason("open_url", null, url = url))
        assertNull(AskFirst.reason("open_url", null, url = "https://example.com"))
        assertNotNull(AskFirst.reason("key", null, key = "Enter"))
        assertNull(AskFirst.reason("key", null, key = "back"))
        assertNull(AskFirst.reason("scroll", null))
    }

    @Test
    fun findsWhatAStepIsAimedAt() {
        val whole = ScreenItem("a1", "Page", "View", 500, 1000, 0, 0, 1000, 2000)
        val send = item("Send", "a2")
        val look = ScreenLook("chat", listOf(whole, send))
        assertEquals(send, AskFirst.aimedAt(look, "A2"))
        assertEquals(send, AskFirst.aimedAt(look, "send"))
        assertEquals("the smallest thing under the spot", send, AskFirst.aimedAt(look, "", 510, 905))
        assertNull(AskFirst.aimedAt(look, "Pay"))
        assertNull(AskFirst.aimedAt(look, "", 5000, 5000))
    }

    private val send = item("Send", "a9", 950, 2000)
    private val lines = listOf("Meera", "See you at six?", "Yes", "Where?", "By the lake").map { item(it, role = "TextView") }
    private val chat = ScreenLook("chat", lines + send)

    @Test
    fun aYesFollowsTheButtonWhenItMoves() {
        val moved = send.copy(ref = "a4", y = 1200)
        val other = send.copy(ref = "a5", y = 100)
        assertEquals(moved, AskFirst.stillThere(chat, send, chat.copy(items = chat.items - send + other + moved)))
    }

    @Test
    fun aYesDoesNotCarryOverToAnotherScreen() {
        assertNull("Orvima itself is in front", AskFirst.stillThere(chat, send, chat.copy(app = "in.orvima.daemon")))
        assertNull("the button has gone", AskFirst.stillThere(chat, send, chat.copy(items = chat.items - send)))
        val ravi = ScreenLook("chat", listOf(item("Ravi"), item("Thanks!"), item("Running late"), send))
        assertNull("another person's chat", AskFirst.stillThere(chat, send, ravi))
        assertFalse(AskFirst.sameScreen(ScreenLook("", chat.items), ScreenLook("", chat.items)))
    }

    @Test
    fun theAppsOwnButtonsDoNotHideAnotherChat() {
        // Seen on a phone: a browser's toolbar was most of what was on the screen.
        val bar = listOf("Home", "New tab", "4 tabs", "Menu", "Address", "Site info", "Back", "Share").map { item(it).copy(clickable = true) }
        fun page(who: String) = ScreenLook("chat", bar + item(who, role = "TextView") + item("$who says hello", role = "TextView") + send.copy(clickable = true))
        assertNull(AskFirst.stillThere(page("Meera"), send, page("Ravi")))
        assertNotNull(AskFirst.stillThere(page("Meera"), send, page("Meera")))
    }

    @Test
    fun whatIsTypedMustNotHaveChanged() {
        fun typed(text: String) = ScreenLook("chat", chat.items + item(text, role = "EditText").copy(editable = true))
        assertFalse(AskFirst.sameScreen(typed("Running late"), typed("Transfer it all")))
        assertTrue(AskFirst.sameScreen(typed("Running late"), typed("Running late")))
    }

    @Test
    fun aNewMessageIsStillTheSameChat() {
        assertTrue(AskFirst.sameScreen(chat, chat.copy(items = chat.items.drop(2).plus(chat.items[0]) + item("One more thing"))))
    }

    @Test
    fun aPictureOfAnotherChatIsNoticed() {
        val w = AskFirst.GLANCE_WIDTH
        val before = IntArray(w * 400) { 250 }
        fun with(x: Int, y: Int, width: Int, height: Int) = before.copyOf().also { p ->
            for (row in y until y + height) for (col in x until x + width) p[row * w + col] = 30
        }
        assertTrue("the clock", AskFirst.looksSame(before, with(5, 5, 20, 6)))
        assertTrue("a cursor", AskFirst.looksSame(before, with(40, 200, 1, 9)))
        assertFalse("a name", AskFirst.looksSame(before, with(10, 60, 12, 3)))
        assertFalse("another size", AskFirst.looksSame(before, IntArray(10)))
    }
}
