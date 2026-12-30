package `in`.orvima.daemon

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

class CallLogicTest {
    private fun wav(size: Int) = ByteArray(size) { (it % 251).toByte() }.also {
        "RIFF".toByteArray().copyInto(it, 0)
        "WAVE".toByteArray().copyInto(it, 8)
    }

    private fun SoundParts.addAll(id: String, whole: ByteArray, piece: Int): Int {
        val pieces = whole.toList().chunked(piece)
        pieces.forEachIndexed { i, bytes -> assertNull(add(id, i, pieces.size, bytes.toByteArray())) }
        return pieces.size
    }

    @Test
    fun answeredThenHungUp() {
        val call = CallState()
        assertEquals(CallPhase.RINGING, call.phase)
        assertFalse("nothing to hang up while it rings", call.hangUp())
        assertTrue(call.answer())
        assertEquals(CallPhase.ACTIVE, call.phase)
        assertEquals(CallOutcome.ANSWERED, call.await(0))
        assertTrue(call.hangUp())
        assertFalse(call.hangUp())
        assertEquals("answered", call.outcome!!.wire)
    }

    @Test
    fun theFirstOfTwoAnswersCounts() {
        val call = CallState()
        assertTrue(call.decline())
        assertFalse(call.answer())
        assertFalse(call.miss())
        assertEquals(CallPhase.ENDED, call.phase)
        assertEquals(CallOutcome.DECLINED, call.outcome)
    }

    @Test
    fun onlyOneOfManyAtOnceWins() {
        repeat(200) {
            val call = CallState()
            val go = CountDownLatch(1)
            val won = AtomicInteger()
            val all = listOf(call::answer, call::decline, call::miss, call::cancel).map { act ->
                thread {
                    go.await()
                    if (act()) won.incrementAndGet()
                }
            }
            go.countDown()
            all.forEach { it.join() }
            assertEquals(1, won.get())
        }
    }

    @Test
    fun waitingIsWokenByTheOutcomeAndGivesUpWithoutOne() {
        val call = CallState()
        assertNull(call.await(20))
        thread {
            Thread.sleep(30)
            call.miss()
        }
        assertEquals(CallOutcome.MISSED, call.await(5000))
    }

    @Test
    fun soundComesBackWholeEvenOutOfOrder() {
        val parts = SoundParts()
        val whole = wav(1000)
        assertNull(parts.add("a", 1, 2, whole.copyOfRange(600, 1000)))
        assertNull(parts.add("a", 0, 2, whole.copyOfRange(0, 600)))
        assertArrayEquals(whole, parts.take("a", 2))
        assertNull("taken once", parts.take("a", 2))
    }

    @Test
    fun aMissingPieceMeansNoSound() {
        val parts = SoundParts()
        parts.add("a", 0, 2, wav(100))
        assertNull(parts.take("a", 2))
        assertNull(parts.take("never", 1))
        parts.add("b", 0, 1, wav(100))
        assertNull("the PC says it sent none", parts.take("b", 0))
    }

    @Test
    fun wrongPiecesAreRefused() {
        val parts = SoundParts(maxBytes = 150)
        assertNotNull(parts.add("../x", 0, 1, wav(50)))
        assertNotNull(parts.add("a", 2, 2, wav(50)))
        assertNotNull(parts.add("a", -1, 2, wav(50)))
        assertNotNull(parts.add("a", 0, 0, wav(50)))
        assertNotNull(parts.add("a", 0, 1, ByteArray(0)))
        assertNull(parts.add("a", 0, 2, wav(100)))
        assertNotNull(parts.add("a", 1, 3, ByteArray(10)))
        assertNotNull("too long", parts.add("a", 1, 2, wav(100)))
        assertNull("and forgotten", parts.take("a", 2))
    }

    @Test
    fun onlyTheLatestCallsAreHeld() {
        val parts = SoundParts(maxCalls = 2)
        for (id in listOf("a", "b", "c")) parts.addAll(id, wav(300), 100)
        assertNull(parts.take("a", 3))
        assertNotNull(parts.take("b", 3))
        assertNotNull(parts.take("c", 3))
    }

    @Test
    fun somethingThatIsNotAWavIsNotPlayed() {
        val parts = SoundParts()
        parts.add("a", 0, 1, ByteArray(500))
        assertNull(parts.take("a", 1))
        assertFalse(isWav(wav(20)))
    }

    @Test
    fun ringingLastsWithinReason() {
        assertEquals(40_000L, ringMillis(40))
        assertEquals(10_000L, ringMillis(0))
        assertEquals(60_000L, ringMillis(9999))
        assertEquals("1:05", callClock(65))
    }
}
