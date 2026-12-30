package `in`.orvima.daemon

import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

// The parts of a meeting with Nila that need no phone, so they can be tested on a computer.

const val NILA_RATE = 16_000

/** 20 milliseconds of sound. */
const val NILA_FRAME = 320

// ----------------------------------------------------------- the PC's address --

/** Where the owner's computer is, from what is typed in Settings, or null when no computer is linked. */
fun pcAddress(typed: String): String? {
    val raw = typed.trim()
    val base = when {
        raw.startsWith("wss://") -> "https://" + raw.removePrefix("wss://")
        raw.startsWith("ws://") -> "http://" + raw.removePrefix("ws://")
        raw.startsWith("https://") || raw.startsWith("http://") -> raw
        else -> "http://$raw"
    }.trimEnd('/')
    val host = base.substringAfter("://", "").substringBefore('/').substringBefore('?')
    // Orvima's own site is what a new phone starts with. It is nobody's computer, so no meeting goes there.
    if (host.isBlank() || host.any { it.isWhitespace() } || host == "orvima.in" || host.endsWith(".orvima.in")) return null
    return base
}

// ------------------------------------------------------------- what is being said --

/** One sentence, or nearly: the sound, and when it began, in seconds from the start of the meeting. */
class Spoken(val sound: ShortArray, val at: Double) {
    /** Sent along, so that a sentence that has to be sent again is written down once. */
    val name: String = java.util.UUID.randomUUID().toString()
}

/**
 * Finds the speech and cuts it into sentences where people are quiet for 600 ms, the same way as the page on the
 * computer. It is given 20 ms at a time.
 */
class SentenceCutter {
    private class Part(val frames: ArrayList<ShortArray>, val loudness: ArrayList<Double>, val at: Double, var voiced: Int, var still: Int = 0)

    private val before = ArrayDeque<ShortArray>()
    private val beforeLoudness = ArrayDeque<Double>()
    private val lately = ArrayDeque<Boolean>()
    private var floor = .004
    private var part: Part? = null

    /** Whether somebody is in the middle of a sentence. */
    val open get() = part != null

    /** How loud it is now, and whether that is somebody speaking. */
    var level = 0.0
        private set
    var hearing = false
        private set

    fun feed(frame: ShortArray, at: Double): Spoken? {
        var sum = 0.0
        for (x in frame) sum += x.toDouble() * x
        val rms = sqrt(sum / frame.size) / 32768
        level = rms
        val now = part
        floor = max(if (rms < floor) floor * .9 + rms * .1 else min(.05, floor * if (now != null) 1.0015 else 1.006), .0008)
        // A phone gives a quieter sound than a browser does, which turns it up.
        val loud = rms > max(.0035, floor * if (now != null) 2.1 else 3.0)
        hearing = loud
        if (now == null) {
            before.addLast(frame)
            beforeLoudness.addLast(rms)
            if (before.size > LEAD) {
                before.removeFirst()
                beforeLoudness.removeFirst()
            }
            lately.addLast(loud)
            if (lately.size > 5) lately.removeFirst()
            if (lately.count { it } >= 4) {
                part = Part(ArrayList(before), ArrayList(beforeLoudness), at - before.size * SECONDS, 4)
                forget()
            }
            return null
        }
        now.frames.add(frame)
        now.loudness.add(rms)
        if (loud) {
            now.voiced++
            now.still = 0
        } else {
            now.still++
        }
        if (now.still >= QUIET) return cut()
        if (now.frames.size < LONGEST) return null
        // Nobody has paused for 14 seconds: cut at the quietest moment of the last three.
        var best = now.frames.size - 1
        for (i in now.frames.size - 150 until now.frames.size) if (now.loudness[i] <= now.loudness[best]) best = i
        val rest = Part(
            ArrayList(now.frames.subList(best, now.frames.size)), ArrayList(now.loudness.subList(best, now.frames.size)),
            now.at + best * SECONDS, LEAST, now.still,
        )
        val done = Part(ArrayList(now.frames.subList(0, best)), now.loudness, now.at, now.voiced)
        part = done
        return cut().also { part = rest }
    }

    /** The microphone is off, or Nila is speaking. What was already said still counts; what follows does not. */
    fun stop(): Spoken? {
        forget()
        level = 0.0
        hearing = false
        return cut()
    }

    private fun forget() {
        before.clear()
        beforeLoudness.clear()
        lately.clear()
    }

    private fun cut(): Spoken? {
        val done = part ?: return null
        part = null
        if (done.voiced < LEAST) return null // a knock or a cough
        val kept = max(1, done.frames.size - max(0, done.still - 12))
        val sound = ShortArray(kept * NILA_FRAME)
        for (i in 0 until kept) done.frames[i].copyInto(sound, i * NILA_FRAME)
        return Spoken(sound, max(0.0, done.at))
    }

    private companion object {
        const val SECONDS = NILA_FRAME / NILA_RATE.toDouble()
        const val LEAD = 17
        const val QUIET = 30
        const val LEAST = 15
        const val LONGEST = 700
    }
}

/** A sound file: one channel, 16 bits. */
fun wavFile(sound: ShortArray, rate: Int = NILA_RATE): ByteArray {
    val out = java.nio.ByteBuffer.allocate(44 + sound.size * 2).order(java.nio.ByteOrder.LITTLE_ENDIAN)
    out.put("RIFF".toByteArray()).putInt(36 + sound.size * 2).put("WAVEfmt ".toByteArray()).putInt(16)
    out.putShort(1).putShort(1).putInt(rate).putInt(rate * 2).putShort(2).putShort(16)
    out.put("data".toByteArray()).putInt(sound.size * 2)
    for (x in sound) out.putShort(x)
    return out.array()
}

/** How loud a voice file is, 20 times a second, from 0 to 1, for the moon to follow. Null when it can't be told. */
fun loudnessOf(wav: ByteArray): FloatArray? {
    if (wav.size < 44 || String(wav, 0, 4) != "RIFF") return null
    val b = java.nio.ByteBuffer.wrap(wav).order(java.nio.ByteOrder.LITTLE_ENDIAN)
    var at = 12
    var channels = 0
    var rate = 0
    while (at + 8 <= wav.size) {
        val name = String(wav, at, 4)
        val size = b.getInt(at + 4).let { if (it < 0) wav.size else it }
        if (name == "fmt " && at + 24 <= wav.size) {
            if (b.getShort(at + 8).toInt() != 1 || b.getShort(at + 22).toInt() != 16) return null
            channels = b.getShort(at + 10).toInt()
            rate = b.getInt(at + 12)
        }
        if (name == "data") {
            val step = rate / 20 * channels
            if (step <= 0) return null
            val many = min(size, wav.size - at - 8) / 2
            return FloatArray(many / step) { n ->
                var sum = 0.0
                for (i in n * step until (n + 1) * step) b.getShort(at + 8 + i * 2).toDouble().let { sum += it * it }
                min(1.0, sqrt(sum / step) / 32768 * 5.5).toFloat()
            }
        }
        at += 8 + size + size % 2
    }
    return null
}

// ----------------------------------------------------------------- the moon --

enum class NilaMood { START, LISTENING, THINKING, SPEAKING, MIC_OFF, LOST, ENDED }

/** How much of the moon is lit, and how much it glows, both from 0 to 1. */
data class Moon(val lit: Float, val glow: Float)

fun moonFor(mood: NilaMood) = when (mood) {
    NilaMood.START -> Moon(.80f, 0f)
    NilaMood.LISTENING -> Moon(.20f, 0f)
    NilaMood.THINKING -> Moon(.56f, 0f)
    NilaMood.SPEAKING -> Moon(1f, 1f)
    NilaMood.MIC_OFF, NilaMood.LOST -> Moon(.07f, 0f)
    NilaMood.ENDED -> Moon(.62f, 0f)
}

/** What Nila is doing. She is never said to be listening when nothing she hears can arrive. */
fun moodOf(meeting: NilaMeeting?, talking: Boolean, micOn: Boolean, reachable: Boolean): NilaMood = when {
    meeting == null -> NilaMood.START
    talking -> NilaMood.SPEAKING
    !reachable -> NilaMood.LOST
    meeting.busy.isNotEmpty() -> NilaMood.THINKING
    meeting.ended -> NilaMood.ENDED
    micOn -> NilaMood.LISTENING
    else -> NilaMood.MIC_OFF
}

fun wordsFor(mood: NilaMood, busy: String = "") = when (mood) {
    NilaMood.START -> ""
    NilaMood.LISTENING -> "Nila is listening"
    NilaMood.THINKING -> when (busy) {
        "notes" -> "Nila is taking notes"
        "drafting" -> "Nila is writing a draft"
        else -> "Nila is thinking"
    }
    NilaMood.SPEAKING -> "Nila is speaking"
    NilaMood.MIC_OFF -> "The microphone is off"
    NilaMood.LOST -> "Not connected"
    NilaMood.ENDED -> "Meeting ended"
}

// ------------------------------------------------------------- the meeting --

data class NilaLine(val id: Int, val who: String, val text: String)
data class NilaNote(
    val id: String, val text: String, val who: String, val by: String, val done: Boolean, val draftable: Boolean,
)
data class NilaDraft(
    val id: String, val taskId: String, val kind: String, val to: String, val subject: String, val body: String,
    val state: String, val note: String,
)
data class NilaSaid(val id: Int, val text: String, val audio: String)
data class NilaSlide(val title: String, val points: List<String>, val say: String, val audio: String)
data class NilaSlides(val id: Int, val title: String, val at: Int, val items: List<NilaSlide>) {
    val key get() = "$id:$at"
    val now get() = items[at.coerceIn(0, items.size - 1)]
}

/** What the computer last said the meeting is. Nothing in it is ever made up on the phone. */
data class NilaMeeting(
    val id: String, val title: String, val ended: Boolean, val busy: String, val rev: Int, val started: Double,
    val lines: List<NilaLine>, val summary: String, val decisions: List<NilaNote>, val tasks: List<NilaNote>,
    val questions: List<NilaNote>, val said: NilaSaid?, val slides: NilaSlides?, val drafts: List<NilaDraft>,
    val canSend: Boolean, val trouble: String,
) {
    /** Drafts that were not put away. */
    val shownDrafts get() = drafts.filter { it.state != "dropped" }
}

private fun <T> JSONArray?.each(read: (JSONObject) -> T): List<T> =
    if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }.map(read)

fun readMeeting(o: JSONObject): NilaMeeting {
    val notes = o.optJSONObject("notes") ?: JSONObject()
    fun kind(name: String) = notes.optJSONArray(name).each {
        NilaNote(it.getString("id"), it.optString("text"), it.optString("who"), it.optString("by"), it.optBoolean("done"), it.optBoolean("draftable"))
    }
    return NilaMeeting(
        id = o.getString("id"), title = o.optString("title"), ended = o.optString("status") == "ended",
        busy = o.optString("busy"), rev = o.optInt("rev"), started = o.optDouble("started", 0.0),
        lines = o.optJSONArray("lines").each { NilaLine(it.getInt("id"), it.optString("who"), it.optString("text")) },
        summary = notes.optString("summary"), decisions = kind("decisions"), tasks = kind("tasks"), questions = kind("questions"),
        said = o.optJSONObject("said")?.let { NilaSaid(it.getInt("id"), it.optString("text"), it.optString("audio")) },
        slides = o.optJSONObject("slides")?.let { s ->
            val items = s.optJSONArray("items").each { i ->
                val points = i.optJSONArray("points")
                NilaSlide(i.optString("title"), (0 until (points?.length() ?: 0)).map { points!!.optString(it) }, i.optString("say"), i.optString("audio"))
            }
            if (items.isEmpty()) null else NilaSlides(s.optInt("id"), s.optString("title"), s.optInt("at"), items)
        },
        drafts = o.optJSONArray("drafts").each {
            NilaDraft(
                it.getString("id"), it.optString("task_id"), it.optString("kind"), it.optString("to"), it.optString("subject"),
                it.optString("body"), it.optString("state"), it.optString("note"),
            )
        },
        canSend = o.optBoolean("can_send"), trouble = o.optString("trouble"),
    )
}

data class PastMeeting(val id: String, val title: String, val started: Double, val open: Boolean)

fun readPast(o: JSONObject): List<PastMeeting> = o.optJSONArray("meetings").each {
    PastMeeting(it.getString("id"), it.optString("title"), it.optDouble("started", 0.0), it.optString("status") == "listening")
}

// ------------------------------------------------------------------ drafts --

private val ADDRESS = Regex("[^\\s@]+@[^\\s@]+\\.[^\\s@]+")

enum class DraftWay { SEND, MAIL_APP, SHARE, NONE }

/** The one way out that a draft offers. The computer checks all of this again before anything is sent. */
fun wayOut(kind: String, state: String, to: String, canSend: Boolean): DraftWay = when {
    state == "sent" -> DraftWay.NONE
    kind != "mail" -> DraftWay.SHARE
    canSend && ADDRESS.matches(to.trim()) -> DraftWay.SEND
    else -> DraftWay.MAIL_APP
}

/** A mailto link, which any mail app on the phone can open. */
fun mailLink(to: String, subject: String, body: String): String {
    fun coded(text: String) = URLEncoder.encode(text, "UTF-8").replace("+", "%20")
    return "mailto:${coded(to.trim()).replace("%40", "@")}?subject=${coded(subject)}&body=${coded(body.replace(Regex("\r?\n"), "\r\n"))}"
}

/** The notes as plain words, to share. */
fun notesText(m: NilaMeeting): String {
    fun part(name: String, rows: List<String>) = if (rows.isEmpty()) "" else "\n$name\n" + rows.joinToString("\n") { "- $it" } + "\n"
    return "${m.title}\n" + (if (m.summary.isEmpty()) "" else "${m.summary}\n") +
        part("Decided", m.decisions.map { it.text }) +
        part("To do", m.tasks.map { "${if (it.done) "(done) " else ""}${it.text} (${it.who.ifEmpty { "no name yet" }}, ${it.by.ifEmpty { "no date yet" }})" }) +
        part("Still open", m.questions.map { it.text })
}
