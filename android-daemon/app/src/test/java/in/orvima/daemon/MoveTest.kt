package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MoveTest {
    @Test
    fun `until the person chooses, the phone's own setting counts`() {
        assertTrue(MoveLogic.on(null, 1f))
        assertTrue(MoveLogic.on(null, .5f))
        assertFalse(MoveLogic.on(null, 0f))
    }

    @Test
    fun `what the person chose wins`() {
        assertTrue(MoveLogic.on(true, 0f))
        assertFalse(MoveLogic.on(false, 1f))
    }

    @Test
    fun `closing is quicker than opening, and a long answer does not take longer and longer`() {
        assertTrue(MoveLogic.CLOSE_MS < MoveLogic.OPEN_MS)
        assertTrue(MoveLogic.flowMs(40) < MoveLogic.flowMs(400))
        assertEquals(850f, MoveLogic.flowMs(20_000), 0f)
    }

    @Test
    fun `curves begin at 0 and end at 1`() {
        for (curve in listOf(MoveLogic::spring, MoveLogic::out)) {
            assertEquals(0f, curve(0f), .001f)
            assertEquals(1f, curve(1f), 0f)
        }
        assertTrue((1..99).maxOf { MoveLogic.spring(it / 100f) } in 1.03f..1.07f)
    }

    @Test
    fun `a movement gives every frame and ends with 1, once`() {
        val seen = ArrayList<Float>()
        var ended = 0
        val play = Play.of(100f, 1f, { seen.add(it) }) { ended++ }
        for (now in 0L..200L step 20) play.frame(1000 + now)
        assertEquals(listOf(0f, .2f, .4f, .6f, .8f, 1f), seen.map { Math.round(it * 10) / 10f })
        assertEquals(1, ended)
        assertTrue(play.over)
    }

    @Test
    fun `finishing goes straight to the end, and nothing moves after it`() {
        val seen = ArrayList<Float>()
        var ended = 0
        val play = Play.of(100f, 1f, { seen.add(it) }) { ended++ }
        play.frame(0)
        play.finish()
        play.finish()
        play.frame(50)
        assertEquals(listOf(0f, 1f), seen)
        assertEquals(1, ended)
    }

    @Test
    fun `a dropped movement stays where it is`() {
        val seen = ArrayList<Float>()
        var ended = 0
        val play = Play.of(100f, 1f, { seen.add(it) }) { ended++ }
        play.frame(0)
        play.frame(50)
        play.drop()
        play.frame(100)
        play.finish()
        assertEquals(listOf(0f, .5f), seen)
        assertEquals(0, ended)
    }

    @Test
    fun `a hold-up does not skip the movement, and a slower phone moves slower`() {
        var at = 0f
        val play = Play.of(1000f, 1f, { at = it })
        play.frame(0)
        play.frame(900)
        assertEquals(Play.LONGEST_MS / 1000f, at, .001f)
        val slow = Play.of(100f, 2f, { at = it })
        slow.frame(0)
        slow.frame(50)
        assertEquals(.25f, at, .001f)
    }

    @Test
    fun `a button goes in, and comes back when the finger leaves half way`() {
        var size = 1f
        repeat(3) { size = MoveLogic.near(size, .92f, 16f) }
        assertTrue(size > .92f && size < .96f)
        val half = size
        size = MoveLogic.near(size, 1f, 16f)
        assertTrue(size > half && size < 1f)
        repeat(60) { size = MoveLogic.near(size, 1f, 16f) }
        assertEquals(1f, size, .001f)
    }

    @Test
    fun `a choice is lit by as much of the highlight as lies behind it`() {
        assertEquals(1f, MoveLogic.under(0f, 100f, 0f, 100f), 0f)
        assertEquals(.25f, MoveLogic.under(0f, 100f, 75f, 175f), 0f)
        assertEquals(0f, MoveLogic.under(0f, 100f, 100f, 200f), 0f)
        assertEquals(0f, MoveLogic.under(0f, 0f, 0f, 0f), 0f)
    }

    /** Runs [flow] and checks that no letter ever gets fainter. Returns how long it took. */
    private fun run(flow: Flow, letters: Int, atMost: Int = 10_000, before: FloatArray = FloatArray(letters)): Int {
        var ms = 0
        while (ms < atMost) {
            ms += 16
            val more = flow.step(16f)
            for (i in 0 until letters) {
                assertTrue("letter $i got fainter", flow.seen(i) >= before[i] - .001f)
                before[i] = flow.seen(i)
            }
            if (!more) break
        }
        return ms
    }

    @Test
    fun `an answer is all there in the end, in time`() {
        for (letters in listOf(1, 40, 400, 6000)) {
            val flow = Flow().apply { begin(letters) }
            assertEquals(0f, flow.seen(0), 0f)
            assertTrue(run(flow, letters) <= 880)
            assertEquals(1f, flow.seen(letters - 1), 0f)
        }
    }

    @Test
    fun `an answer that grows on the way never fades again`() {
        val seen = FloatArray(1200)
        val flow = Flow().apply { begin(30) }
        for (letters in 30..1200 step 45) {
            flow.grow(letters)
            run(flow, letters, 96, seen)
        }
        flow.grow(1200)
        assertTrue(run(flow, 1200, before = seen) <= 880)
        assertEquals(1f, flow.seen(1199), 0f)
    }

    @Test
    fun `what was on the screen stays when more comes later`() {
        val flow = Flow().apply { begin(200, there = 120) }
        assertEquals(1f, flow.seen(119), 0f)
        assertEquals(0f, flow.seen(120), 0f)
        val edge = IntArray(11)
        flow.edge(10, edge)
        assertTrue(edge.all { it == 120 })
        run(flow, 200)
        flow.edge(10, edge)
        assertEquals(200, edge.first())
    }

    @Test
    fun `no word and no sign is cut in two`() {
        assertEquals(4, Flow.word("one two three four five six seven", 2))
        assertEquals(4, Flow.word("one two three four five six seven", 4))
        assertEquals(0, Flow.word("one", 0))
        assertEquals(3, Flow.word("one", 2))
        val faces = "\uD83D\uDE00".repeat(40)
        assertEquals(12, Flow.word(faces, 11))
        assertEquals(12, Flow.word(faces, 12))
    }

    @Test
    fun `the sun sets into the sea, and the evening's own sun is there at the end`() {
        val first = SunTurn.set(0f)
        assertEquals(listOf(SunTurn.X, SunTurn.Y, 1f, 0f, 0f), listOf(first.x, first.y, first.light, first.night, first.glass))
        val last = SunTurn.set(1f)
        assertEquals(listOf(SunTurn.X, SunTurn.Y, 1f, 1f, 1f), listOf(last.x, last.y, last.light, last.night, last.glass))
        assertTrue((1..69).all { SunTurn.set(it / 100f).y >= SunTurn.set((it - 1) / 100f).y })
        // It changes places only while there is nothing of it to see.
        assertEquals(0f, SunTurn.set(.7f).light, .001f)
        assertEquals(0f, SunTurn.set(.6999f).light, .001f)
    }

    @Test
    fun `by day it rises out of the sea`() {
        val first = SunTurn.rise(0f)
        assertEquals(listOf(SunTurn.X, SunTurn.Y, 1f, 1f, 1f), listOf(first.x, first.y, first.light, first.night, first.glass))
        val last = SunTurn.rise(1f)
        assertEquals(SunTurn.X, last.x, .0001f)
        assertEquals(SunTurn.Y, last.y, .0001f)
        assertEquals(listOf(1f, 0f, 0f), listOf(last.light, last.night, last.glass))
        assertEquals(0f, SunTurn.rise(.2199f).light, .001f)
        assertEquals(0f, SunTurn.rise(.22f).light, .001f)
        assertTrue((23..100).all { SunTurn.rise(it / 100f).y <= SunTurn.rise((it - 1) / 100f).y })
    }
}
