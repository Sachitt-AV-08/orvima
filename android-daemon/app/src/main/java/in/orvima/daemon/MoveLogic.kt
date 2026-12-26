package `in`.orvima.daemon

import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min

/** How the app moves: whether, how long and along which curve. The same as the web chat. Nothing here needs a phone. */
object MoveLogic {
    const val KEY = "move_on"

    const val SLIDE_MS = 320f
    const val LIFT_MS = 420f
    const val RISE_MS = 440f
    const val OPEN_MS = 360f
    const val CLOSE_MS = 150f
    const val TURN_MS = 1700f

    /** What the person [chose] in Settings, or until then what the phone asks for: 0 is "remove animations". */
    fun on(chose: Boolean?, phoneScale: Float) = chose ?: (phoneScale != 0f)

    /** A phone set to slower or faster movement gets that here too. */
    fun pace(phoneScale: Float) = if (phoneScale > 0f) phoneScale else 1f

    /** How long an answer of this many letters takes to flow in. */
    fun flowMs(letters: Int) = min(850f, 260f + letters * .65f)

    private val springAt = floatArrayOf(0f, .09f, .22f, .35f, .44f, .60f, .76f, 1f)
    private val springTo = floatArrayOf(0f, .32f, .77f, 1.02f, 1.06f, 1.02f, .995f, 1f)

    /** Goes a little too far, and comes back. */
    fun spring(t: Float): Float {
        if (t >= 1f) return 1f
        val i = springAt.indexOfLast { it <= t }.coerceAtLeast(0)
        val part = ((t - springAt[i]) / (springAt[i + 1] - springAt[i])).coerceIn(0f, 1f)
        return springTo[i] + (springTo[i + 1] - springTo[i]) * part
    }

    /** Quick at first, then settles. */
    fun out(t: Float): Float {
        val left = 1f - t.coerceIn(0f, 1f)
        return 1f - left * left * left * left
    }

    fun ease(from: Float, to: Float, t: Float): Float {
        val x = ((t - from) / (to - from)).coerceIn(0f, 1f)
        return x * x * (3 - 2 * x)
    }

    /** When the next of several things sets off: soon after the last, and the later ones closer together. */
    fun after(n: Int) = 45f * n * (1f - .04f * n.coerceAtMost(9))

    /** How much of a choice, from [left] to [right], lies under the highlight. */
    fun under(left: Float, right: Float, markLeft: Float, markRight: Float) =
        if (right <= left) 0f else ((min(right, markRight) - max(left, markLeft)) / (right - left)).coerceIn(0f, 1f)

    /** How small a button gets under a finger. A wide row moves its edges about as far as a small button does. */
    fun pressed(widthDp: Float) = when {
        widthDp <= 72f -> .92f
        widthDp <= 200f -> .96f
        else -> .98f
    }

    /** One step from [now] towards [goal]. It can change its mind at any moment without a jump. */
    fun near(now: Float, goal: Float, ms: Float) = goal + (now - goal) * exp(-ms / if (goal < now) 30f else 60f)
}

/** One movement, told the time on every frame. It can be finished at any moment, and it ends only once. */
class Play(private val pace: Float, private val step: (Float) -> Boolean, private val end: () -> Unit) {
    private var last = -1L
    var over = false
        private set

    /** [step] is given the time since the last frame, and says whether there is more to come. */
    fun frame(now: Long) {
        if (over) return
        // After a hold-up it goes on from where it was, rather than skip the rest.
        val gone = if (last < 0) 0L else (now - last).coerceIn(0L, LONGEST_MS)
        last = now
        if (!step(gone / pace)) finish()
    }

    /** Straight to how it ends. */
    fun finish() {
        if (over) return
        over = true
        end()
    }

    /** Stops where it is, because another movement goes on from there. */
    fun drop() {
        over = true
    }

    companion object {
        const val LONGEST_MS = 64L

        /** From 0 to 1 in [ms]. [step] always gets a last 1. */
        fun of(ms: Float, pace: Float, step: (Float) -> Unit, then: () -> Unit = {}): Play {
            var gone = 0f
            return Play(pace, {
                gone += it
                if (gone < ms) step(gone / ms)
                gone < ms
            }, {
                step(1f)
                then()
            })
        }
    }
}

/** An answer flowing in: letters before the front are there, and just behind it they are still coming up. */
class Flow {
    private var total = 0
    private var front = 0f
    private var tail = 0f
    private var speed = 0f
    private var kept = 0

    /** A text of [letters] begins to flow in. The first [there] of them are on the screen already. */
    fun begin(letters: Int, there: Int = 0) {
        kept = there
        front = there.toFloat()
        tail = ((letters - there) * .5f).coerceIn(24f, 400f)
        grow(letters)
    }

    /** More of it has come, while it flows. The soft edge stays as it is, or words already there would fade again. */
    fun grow(letters: Int) {
        total = letters
        speed = (total + tail - front) / MoveLogic.flowMs((total + tail - front).toInt())
    }

    /** True while there is more to come. */
    fun step(ms: Float): Boolean {
        front = min(front + speed * ms, total + tail)
        return front < total + tail
    }

    fun seen(letter: Int) = if (letter < kept || tail == 0f) 1f else ((front - letter) / tail).coerceIn(0f, 1f)

    /** The soft edge as [parts] steps: where each begins, and last where nothing shows yet. */
    fun edge(parts: Int, out: IntArray) {
        for (i in 0..parts) out[i] = (front - tail + tail * i / parts).toInt().coerceIn(kept, max(kept, total))
    }

    companion object {
        /** The start of the word at or after [at], so no letter is drawn cut in two. Without spaces, just there. */
        fun word(text: CharSequence, at: Int): Int {
            if (at <= 0) return 0
            for (i in at until min(text.length, at + 24)) if (text[i - 1].isWhitespace()) return i
            if (at + 24 >= text.length) return text.length
            return if (Character.isLowSurrogate(text[at])) at + 1 else at
        }
    }
}

/** Where the sun is as the look changes. [light] is how much of it and its glow there is, [night] how dark the sky is. */
class SunTurn(val x: Float, val y: Float, val light: Float, val night: Float, val glass: Float) {
    companion object {
        const val X = .84f
        const val Y = .17f
        private const val SEA_X = .7f
        private const val SEA_Y = 1.04f

        /** Into the sea, and then the evening's own sun lights up. */
        fun set(t: Float): SunTurn {
            val night = MoveLogic.ease(.05f, .65f, t)
            val glass = MoveLogic.ease(0f, .25f, t)
            if (t >= .7f) return SunTurn(X, Y, MoveLogic.ease(.7f, 1f, t), night, glass)
            val down = MoveLogic.ease(0f, .66f, t)
            return SunTurn(X + (SEA_X - X) * down, Y + (SEA_Y - Y) * down, 1f - MoveLogic.ease(.5f, .7f, t), night, glass)
        }

        /** The evening's sun goes out, and the day's comes up out of the sea. */
        fun rise(t: Float): SunTurn {
            val night = 1f - MoveLogic.ease(.05f, .65f, t)
            val glass = 1f - MoveLogic.ease(0f, .25f, t)
            if (t < .22f) return SunTurn(X, Y, 1f - MoveLogic.ease(0f, .22f, t), night, glass)
            val up = MoveLogic.ease(.22f, 1f, t)
            return SunTurn(SEA_X + (X - SEA_X) * up, SEA_Y + (Y - SEA_Y) * up, MoveLogic.ease(.22f, .4f, t), night, glass)
        }
    }
}
