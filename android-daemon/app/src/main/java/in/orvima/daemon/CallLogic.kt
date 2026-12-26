package `in`.orvima.daemon

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

// The parts of a call that need no phone, so they can be tested on a computer.

/** What Orvima wants to say. The headline is shown while ringing, so it holds nothing private. */
data class TaskReport(val callId: String, val headline: String, val text: String)

enum class CallPhase { RINGING, ACTIVE, ENDED }

enum class CallOutcome(val wire: String) {
    ANSWERED("answered"),
    DECLINED("declined"),
    MISSED("missed"),
    CANCELLED("cancelled"),
}

/** Answer, decline, time running out and the PC stopping the call can all arrive at once. The first one counts. */
class CallState {
    @Volatile
    var phase = CallPhase.RINGING
        private set

    @Volatile
    var outcome: CallOutcome? = null
        private set

    private val decided = CountDownLatch(1)

    fun answer() = decide(CallOutcome.ANSWERED)
    fun decline() = decide(CallOutcome.DECLINED)
    fun miss() = decide(CallOutcome.MISSED)
    fun cancel() = decide(CallOutcome.CANCELLED)

    @Synchronized
    private fun decide(what: CallOutcome): Boolean {
        if (outcome != null) return false
        outcome = what
        phase = if (what == CallOutcome.ANSWERED) CallPhase.ACTIVE else CallPhase.ENDED
        decided.countDown()
        return true
    }

    @Synchronized
    fun hangUp(): Boolean {
        if (phase != CallPhase.ACTIVE) return false
        phase = CallPhase.ENDED
        return true
    }

    /** Waits for the owner to do something. Null if nothing happened in time. */
    fun await(millis: Long): CallOutcome? {
        decided.await(millis, TimeUnit.MILLISECONDS)
        return outcome
    }
}

/** Puts the report's sound back together from the pieces the PC sends ahead of the call. */
class SoundParts(private val maxBytes: Int = 8 * 1024 * 1024, private val maxCalls: Int = 2) {
    private val calls = LinkedHashMap<String, Array<ByteArray?>>()

    /** Null when the piece was kept, else what is wrong with it. */
    @Synchronized
    fun add(callId: String, seq: Int, total: Int, data: ByteArray): String? {
        if (!isCallId(callId)) return "bad call id"
        if (total !in 1..4096 || seq !in 0 until total) return "bad part number"
        if (data.isEmpty()) return "empty part"
        val parts = calls.getOrPut(callId) { arrayOfNulls(total) }
        if (parts.size != total) return "the number of parts changed"
        if (parts.sumOf { it?.size ?: 0 } + data.size > maxBytes) {
            calls.remove(callId)
            return "the sound is too long"
        }
        parts[seq] = data
        while (calls.size > maxCalls) calls.remove(calls.keys.first())
        return null
    }

    /** The whole sound, or null if any of it is missing or it is not a sound. The pieces are dropped either way. */
    @Synchronized
    fun take(callId: String, expected: Int): ByteArray? {
        val parts = calls.remove(callId) ?: return null
        if (expected < 1 || parts.size != expected || parts.any { it == null }) return null
        val whole = ByteArray(parts.sumOf { it!!.size })
        var at = 0
        for (part in parts) {
            part!!.copyInto(whole, at)
            at += part.size
        }
        return whole.takeIf(::isWav)
    }
}

/** The id becomes a file name, so it may hold nothing else. */
fun isCallId(id: String) = Regex("[A-Za-z0-9_-]{1,64}").matches(id)

fun isWav(bytes: ByteArray) =
    bytes.size > 44 && String(bytes, 0, 4, Charsets.US_ASCII) == "RIFF" &&
        String(bytes, 8, 4, Charsets.US_ASCII) == "WAVE"

fun ringMillis(seconds: Int) = seconds.coerceIn(10, 60) * 1000L

fun callClock(seconds: Long) = "%d:%02d".format(java.util.Locale.US, seconds / 60, seconds % 60)
