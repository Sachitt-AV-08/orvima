package `in`.orvima.daemon

import org.json.JSONObject
import java.util.EnumMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** What the computer answered. [code] 0 means that it did not. [pcTime] is its clock, in seconds. */
class PcReply(val code: Int, val body: JSONObject, val pcTime: Double? = null) {
    val gone get() = code == 0 || code == 502 || (code == 503 && !body.has("error") && !body.has("detail"))
    val fine get() = code in 200..299 && body.optBoolean("ok", true)
    val why get() = body.opt("error") as? String ?: body.opt("detail") as? String ?: "That did not work. Please try again."
}

/** The way to the owner's computer. Every call waits for the answer. Paths start after /api/meeting. */
interface NilaLink {
    fun get(path: String): PcReply
    fun post(path: String, body: JSONObject): PcReply
    fun heard(path: String, wav: ByteArray, at: Double, name: String): PcReply
    /** One of Nila's voice files, or null. */
    fun voice(path: String): ByteArray?
}

interface NilaMouth {
    /** Starts, and calls [over] once when the sound has ended or can't be played. */
    fun play(wav: ByteArray, over: () -> Unit)
    fun stop()
}

/** What can be wrong. The first one is the one shown. */
enum class Trouble { NOT_LINKED, KEY, OLD, GONE, MIC_REFUSED, MIC_LOST, ACT, HEARD, LEFT, AI }

/**
 * One meeting with Nila, as the phone sees it. The meeting itself is on the owner's computer: this asks for it,
 * sends it the sound, and plays what Nila says. It needs no Android, so all of it is tested on a computer.
 *
 * Nothing heard, typed or answered can send a draft. Only [sendDraft] can, and only the button calls it.
 */
class NilaSession(
    private val link: NilaLink,
    private val mouth: NilaMouth,
    private val pollMillis: Long = 700,
    private val clock: () -> Long = System::currentTimeMillis,
    private val changed: () -> Unit = {},
) {
    private class Words(val audio: String, val text: String, val slide: String? = null, val then: () -> Unit = {}) {
        val wake = CountDownLatch(1)
        val off get() = wake.count == 0L
        fun drop() = wake.countDown()
    }

    private val lock = Object()
    private val acts = Executors.newSingleThreadExecutor { Thread(it, "nila-acts").apply { isDaemon = true } }
    private val cutter = SentenceCutter()
    private val outbox = ArrayDeque<Spoken>()
    private val queue = ArrayDeque<Words>()
    private val troubles = EnumMap<Trouble, String>(Trouble::class.java)
    private var now: Words? = null
    private var sending = false
    private var closed = false
    private var kicked = false
    private var watched = true
    private var lastSaid: Int? = null
    private var slideKey = ""
    private var ahead = 0.0
    private var quietUntil = 0L
    private var waved = ""

    @Volatile
    var meeting: NilaMeeting? = null
        private set

    @Volatile
    var past: List<PastMeeting> = emptyList()
        private set

    /** Nila's voice is on. Whatever the microphone hears meanwhile is Nila, so it is thrown away. */
    @Volatile
    var talking = false
        private set

    @Volatile
    var micOn = false
        private set

    @Volatile
    var ending = false
        private set

    /** The draft that is being sent or saved at this moment. */
    @Volatile
    var busyDraft = ""
        private set

    /** How loud the current voice is over time, 20 times a second, and when it began. */
    @Volatile
    var loudness: FloatArray? = null
        private set

    @Volatile
    var spokeAt = 0L
        private set

    val level get() = cutter.level
    val hearing get() = cutter.hearing
    val reachable get() = synchronized(lock) { Trouble.GONE !in troubles && Trouble.KEY !in troubles }
    val writingDown get() = synchronized(lock) { sending }
    val mood get() = moodOf(meeting, talking, micOn, reachable)
    val trouble: Pair<Trouble, String>? get() = synchronized(lock) { troubles.entries.firstOrNull()?.toPair() }

    init {
        thread(isDaemon = true, name = "nila-watch") { watch() }
        thread(isDaemon = true, name = "nila-voice") { talk() }
        thread(isDaemon = true, name = "nila-sound") { ship() }
    }

    fun close() {
        micOff()
        synchronized(lock) {
            closed = true
            outbox.clear()
            lock.notifyAll()
        }
        hush()
        acts.shutdown()
    }

    /** While nobody looks and nobody listens, there is nothing to ask for. */
    fun watch(on: Boolean) {
        synchronized(lock) {
            watched = on
            lock.notifyAll()
        }
        if (!on) hush()
    }

    fun tell(what: Trouble, words: String?) {
        synchronized(lock) {
            if (troubles[what] == words) return
            if (words == null) troubles.remove(what) else troubles[what] = words
        }
        changed()
    }

    fun dismiss(what: Trouble) {
        if (what == Trouble.AI) waved = meeting?.trouble.orEmpty()
        tell(what, null)
    }

    /** Whether the computer answered as it should. Says in plain words what to do when it did not. */
    private fun check(reply: PcReply): Boolean {
        reply.pcTime?.let { ahead = it - clock() / 1000.0 }
        val old = reply.code == 404 && reply.why == "Not Found"
        tell(Trouble.GONE, if (reply.gone) GONE else null)
        if (!reply.gone) {
            tell(Trouble.KEY, if (reply.code == 401 || reply.code == 403) KEY else null)
            tell(Trouble.OLD, if (old) OLD else null)
        }
        return reply.fine
    }

    // -------------------------------------------------------- start and end --

    /** Asks whether the computer is there, and which meetings it has. */
    fun look(then: (Boolean) -> Unit = {}) = act {
        val reply = link.get("")
        val fine = check(reply)
        if (fine) past = readPast(reply.body)
        changed()
        then(fine)
    }

    fun start(title: String, then: (Boolean) -> Unit = {}) = act {
        val reply = link.post("", JSONObject().put("title", title.trim()))
        val fine = check(reply) && take(reply.body, first = true)
        if (!fine && !reply.gone && trouble == null) tell(Trouble.ACT, reply.why)
        then(fine)
    }

    fun open(id: String, then: (Boolean) -> Unit = {}) = act {
        val reply = link.get("/$id")
        then(check(reply) && take(reply.body, first = true))
    }

    /** Hands over what was heard, then asks for the last look at the notes. */
    fun end() {
        val id = meeting?.id ?: return
        if (ending) return
        ending = true
        micOff()
        hush()
        changed()
        act {
            synchronized(lock) {
                val late = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
                while (sending || outbox.isNotEmpty()) {
                    val left = TimeUnit.NANOSECONDS.toMillis(late - System.nanoTime())
                    if (left <= 0) break
                    lock.wait(left)
                }
            }
            val reply = link.post("/$id/end", JSONObject())
            ending = false
            if (check(reply)) {
                take(reply.body)
            } else {
                tell(Trouble.ACT, "The microphone is off, but the meeting is still open on your computer. Press End the meeting again.")
            }
            changed()
        }
    }

    fun leave() {
        micOff()
        hush()
        synchronized(lock) {
            outbox.clear()
            meeting = null
            lastSaid = null
            slideKey = ""
            for (t in listOf(Trouble.ACT, Trouble.HEARD, Trouble.AI, Trouble.LEFT, Trouble.MIC_LOST)) troubles.remove(t)
        }
        look()
    }

    private fun act(what: () -> Unit) {
        try {
            acts.execute {
                try {
                    what()
                } catch (_: org.json.JSONException) {
                    tell(Trouble.OLD, OLD)
                }
            }
        } catch (_: java.util.concurrent.RejectedExecutionException) {
        }
    }

    /** Asks the computer again now. */
    fun nudge() = kick()

    private fun kick() = synchronized(lock) {
        kicked = true
        lock.notifyAll()
    }

    private fun watch() {
        while (true) {
            val had = synchronized(lock) {
                val pause = meeting.let { if (it != null && it.ended && it.busy.isEmpty()) pollMillis * 4 else if (Trouble.GONE in troubles) pollMillis * 5 / 2 else pollMillis }
                if (!kicked && !closed) lock.wait(pause)
                while (!closed && (meeting == null || !(watched || micOn))) lock.wait()
                if (closed) return
                kicked = false
                meeting
            } ?: continue
            val reply = link.get("/${had.id}?rev=${had.rev}")
            if (meeting?.id != had.id) continue
            if (check(reply)) {
                try {
                    take(reply.body)
                } catch (_: org.json.JSONException) {
                    tell(Trouble.OLD, OLD)
                }
            } else if (reply.code == 404) {
                leave()
                tell(Trouble.ACT, "This meeting is no longer on your computer.")
            }
        }
    }

    // ----------------------------------------------------- what came back --

    private fun take(body: JSONObject, first: Boolean = false): Boolean {
        val fresh = readMeeting(body.optJSONObject("meeting") ?: return false)
        var stopped = false
        synchronized(lock) {
            val old = meeting
            if (!first && (old == null || old.id != fresh.id || fresh.rev <= old.rev)) return true
            meeting = fresh
            if (first) {
                lastSaid = fresh.said?.id
                slideKey = fresh.slides?.key.orEmpty()
            } else {
                if (old?.said != null && fresh.said == null) stopped = true // somebody said stop
            }
        }
        if (stopped) hush()
        fresh.said?.takeIf { it.id != lastSaid }?.let {
            lastSaid = it.id
            speak(Words(it.audio, it.text))
        }
        if (fresh.said == null) lastSaid = null
        val key = fresh.slides?.key.orEmpty()
        if (key != slideKey) {
            slideKey = key
            dropSlideWords()
            if (fresh.slides != null && !fresh.ended) present(fresh.slides)
        }
        if (fresh.trouble != waved) waved = ""
        tell(Trouble.AI, fresh.trouble.takeIf { it.isNotEmpty() && it != waved })
        changed()
        if (first) kick()
        return true
    }

    // --------------------------------------------------------- Nila's voice --

    private fun present(s: NilaSlides) {
        val slide = s.now
        speak(Words(slide.audio, slide.say.ifEmpty { slide.title }, s.key) {
            if (slideKey == s.key && s.at + 1 < s.items.size) turn(s.at + 1)
        })
    }

    private fun speak(words: Words) = synchronized(lock) {
        queue.addLast(words)
        lock.notifyAll()
    }

    private fun dropSlideWords() = synchronized(lock) {
        queue.filter { it.slide != null }.forEach { it.drop() }
        queue.removeAll { it.slide != null }
        now?.takeIf { it.slide != null }?.drop()
    }

    /** Stops the voice at once, and what was still to be said. The words stay on the screen. */
    fun hush() {
        synchronized(lock) {
            queue.forEach { it.drop() }
            queue.clear()
            now?.drop()
        }
        changed()
    }

    private fun talk() {
        while (true) {
            val words = synchronized(lock) {
                while (queue.isEmpty() && !closed) lock.wait()
                if (closed) return
                queue.removeFirst().also { now = it }
            }
            try {
                say(words)
            } finally {
                synchronized(lock) { now = null }
            }
            if (!words.off) words.then()
        }
    }

    private fun say(words: Words) {
        val sound = if (words.audio.startsWith("/api/voice/")) link.voice(words.audio) else null
        if (sound == null) {
            // Nothing to hear, so a slide stays long enough to be read.
            if (words.slide != null) words.wake.await(1800L + words.text.split(' ').size * 330L, TimeUnit.MILLISECONDS)
            return
        }
        // Let people finish their sentence first.
        var waits = 0
        while (cutter.open && micOn && waits++ < 75) if (words.wake.await(80, TimeUnit.MILLISECONDS)) return
        if (words.off) return
        val curve = loudnessOf(sound)
        loudness = curve
        spokeAt = clock()
        talking = true
        changed()
        val over = CountDownLatch(1)
        try {
            mouth.play(sound) { over.countDown() }
            val most = clock() + (curve?.size ?: 600) * 50L + 3000
            while (!words.off && clock() < most) if (over.await(40, TimeUnit.MILLISECONDS)) break
        } finally {
            mouth.stop()
            quietUntil = clock() + ECHO_MILLIS
            talking = false
            loudness = null
            changed()
        }
    }

    // ------------------------------------------------------ the microphone --

    /** The microphone is open and what it hears is about to come. */
    fun micOn() {
        micOn = true
        tell(Trouble.LEFT, null)
        tell(Trouble.MIC_LOST, null)
        tell(Trouble.MIC_REFUSED, null)
        changed()
        kick()
    }

    fun micOff() {
        if (!micOn) return
        micOn = false
        synchronized(cutter) { cutter.stop() }?.let(::post)
        changed()
    }

    /** 20 milliseconds from the microphone. [covered]: another voice of Orvima's is on. */
    fun ear(frame: ShortArray, covered: Boolean = false) {
        val m = meeting ?: return
        if (!micOn || m.ended) return
        val nilaTalks = talking || clock() < quietUntil
        val piece = synchronized(cutter) {
            if (nilaTalks || covered) cutter.stop() else cutter.feed(frame, seconds(m))
        }
        piece?.let(::post)
    }

    /** Seconds since the meeting began, by the computer's clock. */
    fun seconds(m: NilaMeeting) = max0(clock() / 1000.0 + ahead - m.started)

    private fun max0(x: Double) = if (x > 0) x else 0.0

    private fun post(piece: Spoken) = synchronized(lock) {
        outbox.addLast(piece)
        while (outbox.size > MOST_KEPT) outbox.removeFirst()
        lock.notifyAll()
    }

    /** One sentence after the other, so that they are written down in order. */
    private fun ship() {
        while (true) {
            val (id, piece) = synchronized(lock) {
                sending = false
                lock.notifyAll()
                while (outbox.isEmpty() && !closed) lock.wait()
                if (closed) return
                sending = true
                meeting?.id to outbox.first()
            }
            if (id == null) {
                synchronized(lock) { outbox.clear() }
                continue
            }
            changed()
            val reply = link.heard("/$id/heard", wavFile(piece.sound), piece.at, piece.name)
            check(reply)
            if (reply.gone) {
                synchronized(lock) { if (!closed) lock.wait(pollMillis * 3) }
                continue
            }
            synchronized(lock) { if (outbox.firstOrNull() === piece) outbox.removeFirst() }
            tell(Trouble.HEARD, if (reply.fine || reply.code in listOf(401, 403, 409)) null else reply.why)
            changed()
            kick()
        }
    }

    // ------------------------------------------------- typed, and the notes --

    private fun change(path: String, body: JSONObject, then: (PcReply) -> Unit = {}) {
        val id = meeting?.id ?: return
        act {
            val reply = link.post("/$id$path", body)
            val fine = check(reply)
            if (reply.body.has("meeting") && meeting?.id == id) take(reply.body)
            tell(Trouble.ACT, if (fine || reply.gone) null else reply.why)
            then(reply)
            kick()
        }
    }

    fun say(text: String, then: (Boolean) -> Unit = {}) {
        if (text.isNotBlank()) change("/say", JSONObject().put("text", text.trim())) { then(it.fine) }
    }

    fun tick(note: String) = change("/notes/$note", JSONObject().put("act", "tick"))
    fun remove(note: String) = change("/notes/$note", JSONObject().put("act", "remove"))
    fun edit(note: String, text: String) = change("/notes/$note", JSONObject().put("act", "edit").put("text", text.trim()))
    fun turn(at: Int) = change("/slides", JSONObject().put("at", at))

    fun closeSlides() {
        hush()
        change("/slides", JSONObject().put("close", true))
    }

    // ------------------------------------------------------------- drafts --

    fun askDraft(task: String) = change("/drafts", JSONObject().put("task_id", task))
    fun dropDraft(draft: String) = change("/drafts/$draft", JSONObject().put("act", "drop"))

    fun editDraft(draft: String, to: String, subject: String, body: String, then: (Boolean) -> Unit = {}) =
        change("/drafts/$draft", words("edit", to, subject, body)) { then(it.fine) }

    fun saveDraft(draft: String, to: String, subject: String, body: String, then: (PcReply) -> Unit) {
        if (busyDraft.isEmpty()) finish(draft, words("save", to, subject, body), then)
    }

    /**
     * Sends one draft from the owner's computer, in the words that are on the screen. Call this from the press on
     * Send it and from nowhere else.
     */
    fun sendDraft(draft: String, to: String, subject: String, body: String, then: (PcReply) -> Unit) {
        val m = meeting ?: return
        val d = m.drafts.firstOrNull { it.id == draft } ?: return
        if (busyDraft.isNotEmpty() || wayOut(d.kind, d.state, to, m.canSend) != DraftWay.SEND) return
        finish(draft, words("send", to, subject, body)) {
            if (it.gone) tell(Trouble.ACT, "Your computer was lost while sending. Look in your Sent folder before you send it again.")
            then(it)
        }
    }

    private fun words(act: String, to: String, subject: String, body: String) =
        JSONObject().put("act", act).put("to", to.trim()).put("subject", subject).put("body", body)

    private fun finish(draft: String, body: JSONObject, then: (PcReply) -> Unit) {
        busyDraft = draft
        changed()
        change("/drafts/$draft", body) {
            busyDraft = ""
            then(it)
            changed()
        }
    }

    companion object {
        /** A room and a phone go on sounding for a moment after a voice has ended. */
        const val ECHO_MILLIS = 450L
        const val MOST_KEPT = 40
        const val GONE = "Your computer can't be reached. Check that it is on, that Orvima is open on it, and that this phone " +
            "is on the same Wi-Fi. Still trying."
        const val KEY = "Your computer doesn't accept this phone. Put its link key in Settings, under Link to your computer."
        const val OLD = "The Orvima on your computer is too old for meetings. Update it, then try again."
        const val NOT_LINKED = "Nila works on your own computer, and this phone isn't linked to one yet. Put its address in Settings, " +
            "under Link to your computer."
    }
}
