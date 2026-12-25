package `in`.orvima.daemon

import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.util.Collections
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.PI
import kotlin.math.sin

private fun frame(loud: Double) = ShortArray(NILA_FRAME) { (loud * 1.414 * 32767 * sin(2 * PI * 200 * it / NILA_RATE)).toInt().toShort() }
private val QUIET = frame(.0005)
private val SPEECH = frame(.05)

class SentenceCutterTest {
    private var at = 0.0

    private fun SentenceCutter.hear(frame: ShortArray, times: Int) = (0 until times).mapNotNull {
        at += .02
        feed(frame, at)
    }

    @Test
    fun aSentenceEndsAfter600MillisecondsOfQuiet() {
        val c = SentenceCutter()
        assertTrue(c.hear(QUIET, 100).isEmpty())
        assertTrue(c.hear(SPEECH, 50).isEmpty())
        assertTrue(c.open)
        assertTrue("580 ms is only a pause", c.hear(QUIET, 29).isEmpty())
        val cut = c.hear(QUIET, 1).single()
        assertFalse(c.open)
        // 1 second of speech, what came just before it, and 240 ms of the quiet after it.
        val seconds = cut.sound.size / NILA_RATE.toDouble()
        assertTrue("$seconds", seconds in 1.4..1.65)
        assertEquals(2.0, cut.at, .35)
    }

    @Test
    fun aPauseInsideASentenceDoesNotCutIt() {
        val c = SentenceCutter()
        c.hear(QUIET, 50)
        assertTrue((c.hear(SPEECH, 30) + c.hear(QUIET, 20) + c.hear(SPEECH, 30)).isEmpty())
        assertEquals(1, c.hear(QUIET, 40).size)
    }

    @Test
    fun aKnockIsNotASentenceAndQuietIsNothing() {
        val c = SentenceCutter()
        c.hear(QUIET, 50)
        assertTrue((c.hear(SPEECH, 8) + c.hear(QUIET, 200)).isEmpty())
        assertFalse(c.open)
    }

    @Test
    fun aSteadyFanIsNotSpeech() {
        val c = SentenceCutter()
        c.hear(QUIET, 20)
        assertTrue(c.hear(frame(.004), 1500).size <= 1)
        assertTrue(c.hear(frame(.004), 1500).isEmpty())
    }

    @Test
    fun someoneWhoNeverPausesIsCutAtTheQuietestMomentAndNothingIsLost() {
        val c = SentenceCutter()
        c.hear(QUIET, 50)
        val first = c.hear(SPEECH, 600) + c.hear(frame(.02), 3) + c.hear(SPEECH, 100)
        assertEquals(1, first.size)
        assertTrue(c.open)
        val rest = c.hear(SPEECH, 20) + c.hear(QUIET, 30)
        assertEquals(1, rest.size)
        val frames = (first + rest).sumOf { it.sound.size } / NILA_FRAME
        assertTrue("$frames", frames in 735..755)
        assertEquals("the second begins where the first ended", first[0].at + first[0].sound.size / 16000.0, rest[0].at, .03)
    }

    @Test
    fun stoppingKeepsWhatWasSaidAndForgetsTheRest() {
        val c = SentenceCutter()
        c.hear(QUIET, 50)
        c.hear(SPEECH, 40)
        assertNotNull(c.stop())
        assertNull(c.stop())
        assertFalse(c.open)
    }

    @Test
    fun theSoundFileIsWhatTheComputerExpects() {
        val wav = wavFile(ShortArray(1600) { 1000 })
        assertEquals(44 + 3200, wav.size)
        assertEquals("RIFF", String(wav, 0, 4))
        assertEquals("WAVE", String(wav, 8, 4))
        val b = java.nio.ByteBuffer.wrap(wav).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        assertEquals(listOf(1, 1, 16000, 32000), listOf(b.getShort(20).toInt(), b.getShort(22).toInt(), b.getInt(24), b.getInt(28)))
        assertEquals(3200, b.getInt(40))
        assertEquals(1000, b.getShort(44).toInt())
        assertEquals(2, loudnessOf(wav)!!.size)
        assertNull(loudnessOf(ByteArray(10)))
    }
}

class NilaLogicTest {
    private val empty = readMeeting(meeting())

    @Test
    fun theMoonIsThinFillsAndGlows() {
        val thin = moonFor(NilaMood.LISTENING)
        val filling = moonFor(NilaMood.THINKING)
        val full = moonFor(NilaMood.SPEAKING)
        assertTrue(thin.lit < .3f && thin.glow == 0f)
        assertTrue(filling.lit in .4f..0.7f && filling.glow == 0f)
        assertEquals(Moon(1f, 1f), full)
        assertTrue("off is darker than listening", moonFor(NilaMood.MIC_OFF).lit < thin.lit && moonFor(NilaMood.LOST).lit < thin.lit)
    }

    @Test
    fun whatNilaIsDoing() {
        val busy = empty.copy(busy = "answering")
        assertEquals(NilaMood.START, moodOf(null, false, false, true))
        assertEquals(NilaMood.LISTENING, moodOf(empty, false, true, true))
        assertEquals(NilaMood.MIC_OFF, moodOf(empty, false, false, true))
        assertEquals(NilaMood.THINKING, moodOf(busy, false, true, true))
        assertEquals(NilaMood.SPEAKING, moodOf(busy, true, true, true))
        assertEquals("never listening when the computer is away", NilaMood.LOST, moodOf(empty, false, true, false))
        assertEquals(NilaMood.ENDED, moodOf(empty.copy(ended = true), false, false, true))
        assertEquals("Nila is taking notes", wordsFor(NilaMood.THINKING, "notes"))
    }

    @Test
    fun theComputerIsTheOneTheOwnerLinked() {
        assertEquals("http://192.168.1.5:8301", pcAddress("ws://192.168.1.5:8301/"))
        assertEquals("https://my-pc.example", pcAddress("wss://my-pc.example"))
        assertEquals("http://10.0.2.2:8950", pcAddress(" 10.0.2.2:8950 "))
        for (none in listOf("", "  ", "wss://api.orvima.in", "https://api.orvima.in/", "orvima.in", "http://")) assertNull(none, pcAddress(none))
    }

    @Test
    fun aDraftHasOneWayOut() {
        assertEquals(DraftWay.SEND, wayOut("mail", "waiting", "a@b.co", canSend = true))
        assertEquals(DraftWay.SEND, wayOut("mail", "saved", " a@b.co ", canSend = true))
        assertEquals(DraftWay.MAIL_APP, wayOut("mail", "waiting", "a@b.co", canSend = false))
        for (bad in listOf("", "Meera", "a@b", "a b@c.co", "a@b.co, c@d.co")) assertEquals(bad, DraftWay.MAIL_APP, wayOut("mail", "waiting", bad, true))
        assertEquals(DraftWay.SHARE, wayOut("document", "waiting", "a@b.co", true))
        assertEquals(DraftWay.NONE, wayOut("mail", "sent", "a@b.co", true))
    }

    @Test
    fun theMailLinkKeepsEveryLetter() {
        assertEquals(
            "mailto:a+b@c.co?subject=Q%26A%3F%20100%25&body=Hello%2C%0D%0A%E2%82%B990".replace("a+b", "a%2Bb"),
            mailLink("a+b@c.co", "Q&A? 100%", "Hello,\n₹90"),
        )
    }

    @Test
    fun theNotesAsWords() {
        val m = readMeeting(meeting(notes = JSONObject("""{"summary":"Prices.","decisions":[{"id":"d1","text":"Start in May"}],
            "tasks":[{"id":"t1","text":"Send it","who":"Ravi","by":"","done":true}],"questions":[]}""")))
        assertEquals("Shop\nPrices.\n\nDecided\n- Start in May\n\nTo do\n- (done) Send it (Ravi, no date yet)\n", notesText(m))
    }
}

private const val ID = "0123456789abcdef0123456789abcdef"

private fun meeting(rev: Int = 1, vararg more: Pair<String, Any>, notes: JSONObject = JSONObject()): JSONObject =
    JSONObject().put("id", ID).put("title", "Shop").put("status", "listening").put("busy", "").put("rev", rev).put("started", 0)
        .put("lines", JSONArray()).put("notes", notes).put("said", JSONObject.NULL).put("slides", JSONObject.NULL)
        .put("drafts", JSONArray()).put("can_send", true).put("trouble", "").apply { more.forEach { put(it.first, it.second) } }

/** A pretend computer that keeps everything it is asked, and a pretend loudspeaker. */
private class Pretend : NilaLink, NilaMouth {
    val asked: MutableList<Pair<String, JSONObject>> = Collections.synchronizedList(mutableListOf())
    val heard: MutableList<ByteArray> = Collections.synchronizedList(mutableListOf())
    val names: MutableList<String> = Collections.synchronizedList(mutableListOf())
    val played: MutableList<String> = Collections.synchronizedList(mutableListOf())
    val away = AtomicBoolean(false)

    @Volatile
    var now = meeting()

    @Volatile
    var over: (() -> Unit)? = null

    @Volatile
    var code = 200

    private fun reply(body: JSONObject) = if (away.get()) PcReply(0, JSONObject()) else PcReply(code, if (code == 200) body else JSONObject().put("detail", "no"))

    override fun get(path: String) =
        if (path.isEmpty()) reply(JSONObject().put("ok", true).put("meetings", JSONArray())) else reply(JSONObject().put("ok", true).put("meeting", now))

    override fun post(path: String, body: JSONObject): PcReply {
        asked.add(path to body)
        if (body.optString("act") == "send") Thread.sleep(60) // a post office takes its time
        return reply(JSONObject().put("ok", true).put("meeting", now))
    }

    override fun heard(path: String, wav: ByteArray, at: Double, name: String): PcReply {
        names.add(name)
        if (!away.get()) heard.add(wav)
        return reply(JSONObject().put("ok", true).put("line", JSONObject.NULL))
    }

    override fun voice(path: String): ByteArray? = wavFile(ShortArray(16000)).also { played.add(path) }

    override fun play(wav: ByteArray, over: () -> Unit) {
        this.over = over
    }

    override fun stop() {
        over = null
    }

    fun acts(what: String) = synchronized(asked) { asked.filter { it.second.optString("act") == what } }
}

class NilaSessionTest {
    private val pc = Pretend()
    private val s = NilaSession(pc, pc, pollMillis = 10)

    @After
    fun over() = s.close()

    private fun until(what: String, seconds: Int = 5, ready: () -> Boolean) {
        val end = System.nanoTime() + seconds * 1_000_000_000L
        while (!ready()) {
            assertTrue("waited too long: $what", System.nanoTime() < end)
            Thread.sleep(3)
        }
    }

    private fun open() {
        s.start("Shop")
        until("open") { s.meeting != null }
        s.micOn()
    }

    private fun hear(frame: ShortArray, times: Int) = repeat(times) { s.ear(frame) }

    private fun sentence() {
        hear(QUIET, 20)
        hear(SPEECH, 40)
        hear(QUIET, 31)
    }

    private fun says(rev: Int, id: Int) = meeting(rev, "said" to JSONObject().put("id", id).put("text", "Yes?").put("audio", "/api/voice/artifacts/$id.wav"))

    private fun draft(id: String = "w1", state: String = "waiting", to: String = "a@b.co") = JSONObject().put("id", id).put("task_id", "t1")
        .put("kind", "mail").put("to", to).put("subject", "Quote").put("body", "Hello").put("state", state).put("note", "")

    @Test
    fun aSentenceGoesToTheComputerOnlyWhileTheMicrophoneIsOn() {
        open()
        sentence()
        until("one sentence") { pc.heard.size == 1 }
        s.micOff()
        sentence()
        Thread.sleep(80)
        assertEquals(1, pc.heard.size)
        assertEquals(NilaMood.MIC_OFF, s.mood)
    }

    @Test
    fun whatNilaSaysIsNeverHeardAsAPerson() {
        open()
        pc.now = says(2, 7)
        until("the voice") { s.talking && pc.over != null }
        assertEquals(NilaMood.SPEAKING, s.mood)
        sentence()
        sentence()
        pc.over!!()
        until("quiet again") { !s.talking }
        sentence() // the room still rings with it
        Thread.sleep(80)
        assertEquals(0, pc.heard.size)
        Thread.sleep(NilaSession.ECHO_MILLIS)
        sentence()
        until("a person again") { pc.heard.size == 1 }
        assertEquals("said once, though asked for again and again", listOf("/api/voice/artifacts/7.wav"), pc.played.toList())
    }

    @Test
    fun nilaWaitsUntilASentenceIsOver() {
        open()
        hear(QUIET, 20)
        hear(SPEECH, 40)
        pc.now = says(2, 7)
        until("the voice file") { pc.played.isNotEmpty() }
        Thread.sleep(200)
        assertFalse(s.talking)
        hear(QUIET, 31)
        until("Nila's turn") { s.talking }
        until("the sentence") { pc.heard.size == 1 }
    }

    @Test
    fun hushStopsTheVoiceAndWhatWasStillToCome() {
        open()
        pc.now = says(2, 7)
        until("the voice") { s.talking }
        pc.now = says(3, 8)
        until("the next one") { s.meeting?.rev == 3 }
        s.hush()
        until("quiet") { !s.talking }
        Thread.sleep(80)
        assertFalse(s.talking)
        assertEquals(1, pc.played.size)
    }

    @Test
    fun whenSomebodySaysStopTheVoiceStops() {
        open()
        pc.now = says(2, 7)
        until("the voice") { s.talking }
        pc.now = meeting(3)
        until("quiet") { !s.talking }
    }

    @Test
    fun nothingIsSentWithoutAPress() {
        open()
        pc.now = meeting(2, "drafts" to JSONArray().put(draft()).put(draft("w2")))
        until("the drafts") { s.meeting?.drafts?.size == 2 }
        s.say("Nila, send it")
        s.say("Yes, send it now")
        sentence()
        s.tick("t1")
        s.askDraft("t1")
        s.editDraft("w1", "a@b.co", "Quote", "Hello you")
        s.saveDraft("w1", "a@b.co", "Quote", "Hello you") {}
        until("all asked") { pc.acts("save").size == 1 && pc.heard.size == 1 }
        s.end()
        until("the end") { pc.asked.any { it.first.endsWith("/end") } }
        assertEquals("nothing asks to send", 0, pc.acts("send").size)
        until("idle") { s.busyDraft.isEmpty() }
        s.sendDraft("w1", "a@b.co", "Quote", "Hello you") {}
        until("the press") { pc.acts("send").size == 1 }
        val (path, body) = pc.acts("send").single()
        assertEquals("/$ID/drafts/w1", path)
        assertEquals("Hello you", body.getString("body"))
    }

    @Test
    fun aPressSendsOnceAndOnlyWhatMayBeSent() {
        open()
        pc.now = meeting(2, "drafts" to JSONArray().put(draft()).put(draft("w2", "sent")).put(draft("w3", to = "")))
        until("the drafts") { s.meeting?.drafts?.size == 3 }
        s.sendDraft("w2", "a@b.co", "Quote", "Hello") {}
        s.sendDraft("w3", "", "Quote", "Hello") {}
        s.sendDraft("w9", "a@b.co", "Quote", "Hello") {}
        s.sendDraft("w1", "a@b.co", "Quote", "Hello") {}
        s.sendDraft("w1", "a@b.co", "Quote", "Hello") {} // two quick presses
        until("sent") { s.busyDraft.isEmpty() && pc.acts("send").isNotEmpty() }
        Thread.sleep(50)
        assertEquals(listOf("/$ID/drafts/w1"), pc.acts("send").map { it.first })
        pc.now = meeting(3, "can_send" to false, "drafts" to JSONArray().put(draft()))
        until("no mail account") { s.meeting?.canSend == false }
        s.sendDraft("w1", "a@b.co", "Quote", "Hello") {}
        Thread.sleep(50)
        assertEquals(1, pc.acts("send").size)
    }

    @Test
    fun onlyTheButtonOnTheScreenCallsSend() {
        val code = File("src/main/java/in/orvima/daemon").listFiles()!!.associate { it.name to it.readText() }
        assertTrue(code.size > 10)
        assertEquals(mapOf("MeetingActivity.kt" to 1), code.mapValues { Regex("\\.sendDraft\\(").findAll(it.value).count() }.filterValues { it > 0 })
        val screen = code.getValue("MeetingActivity.kt")
        assertTrue(screen.substringBefore("s.sendDraft(").takeLast(140).contains("\"Send it\", Look.SHINE) {"))
        assertEquals("nobody presses it for the person", 1, Regex("performClick").findAll(screen).count())
        assertTrue(screen.contains("settings.performClick()"))
    }

    @Test
    fun whenTheComputerIsAwayItSaysSoAndKeepsWhatWasHeard() {
        open()
        pc.away.set(true)
        sentence()
        until("told") { s.trouble?.first == Trouble.GONE && pc.names.isNotEmpty() }
        assertEquals(NilaMood.LOST, s.mood)
        assertTrue(s.trouble!!.second.contains("Wi-Fi"))
        pc.away.set(false)
        until("sent after all") { pc.heard.size == 1 }
        assertTrue("the same sentence, by the same name", pc.names.size > 1 && pc.names.toSet().size == 1)
        until("well again") { s.trouble == null && s.mood == NilaMood.LISTENING }
    }

    @Test
    fun noMeetingIsShownThatTheComputerDidNotGive() {
        pc.away.set(true)
        s.start("Shop")
        until("told") { s.trouble != null }
        assertNull(s.meeting)
        pc.away.set(false)
        pc.code = 401
        s.start("Shop")
        until("the key") { s.trouble?.first == Trouble.KEY }
        assertNull(s.meeting)
        hear(SPEECH, 100)
        hear(QUIET, 40)
        assertEquals(0, pc.heard.size)
    }

    @Test
    fun slidesAreReadOutOneAfterTheOther() {
        open()
        val items = JSONArray((1..2).map { JSONObject().put("title", "Idea $it").put("points", JSONArray()).put("say", "One.").put("audio", "/api/voice/artifacts/s$it.wav") })
        fun slides(at: Int) = JSONObject().put("id", 5).put("title", "Ideas").put("at", at).put("items", items)
        pc.now = meeting(2, "slides" to slides(0))
        until("the first") { s.talking && pc.over != null }
        pc.over!!()
        until("asks for the second") { pc.asked.any { it.first.endsWith("/slides") && it.second.optInt("at") == 1 } }
        pc.now = meeting(3, "slides" to slides(1))
        until("the second") { pc.played.lastOrNull() == "/api/voice/artifacts/s2.wav" && s.talking }
        pc.now = meeting(4)
        until("closed") { !s.talking }
    }
}
