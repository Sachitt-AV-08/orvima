package `in`.orvima.daemon

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.os.Build
import android.text.Spannable
import android.text.style.ForegroundColorSpan
import android.view.Choreographer
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.AbsSeekBar
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import java.util.WeakHashMap
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Everything that moves in the app goes through here. With movement off, things simply appear and go. It keeps its
 * own time, because Android's animations do nothing on a phone that has them removed, even for someone who has
 * switched movement on in Orvima. Main thread only.
 */
object Movement {
    private val playing = ArrayList<Play>()
    private var beating = false
    private val beat = object : Choreographer.FrameCallback {
        override fun doFrame(frameTimeNanos: Long) {
            playing.toList().forEach { it.frame(frameTimeNanos / 1_000_000) }
            playing.removeAll { it.over }
            beating = playing.isNotEmpty()
            if (beating) Choreographer.getInstance().postFrameCallback(this)
        }
    }

    private fun phoneScale() = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU -> ValueAnimator.getDurationScale()
        ValueAnimator.areAnimatorsEnabled() -> 1f
        else -> 0f
    }

    fun on(context: Context): Boolean {
        val prefs = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        return MoveLogic.on(if (prefs.contains(MoveLogic.KEY)) prefs.getBoolean(MoveLogic.KEY, true) else null, phoneScale())
    }

    /** Runs [step] from 0 to 1, starting now. With movement off it is at 1 at once. */
    fun play(context: Context, ms: Float, then: () -> Unit = {}, step: (Float) -> Unit): Play {
        val play = Play.of(ms, MoveLogic.pace(phoneScale()), step, then)
        if (on(context)) {
            step(0f)
            start(play)
        } else {
            play.finish()
        }
        return play
    }

    /** Runs until [step], given the milliseconds since the last frame, says there is no more. */
    fun loop(step: (Float) -> Boolean, end: () -> Unit) = Play(MoveLogic.pace(phoneScale()), step, end).also { start(it) }

    private fun start(play: Play) {
        playing.add(play)
        if (beating) return
        beating = true
        Choreographer.getInstance().postFrameCallback(beat)
    }

    fun finishAll() = playing.toList().forEach { it.finish() }
}

/** A row of choices. The highlight lies behind the chosen one and slides to the next. [dress] colours a choice by how much of it is lit. */
@SuppressLint("ViewConstructor")
class SlideBox(context: Context, fill: Int, radiusDp: Float, private val dress: (Int, Float) -> Unit) : LinearLayout(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = fill }
    private val radius = context.dpF(radiusDp)
    private val mark = RectF()
    private var chosen = -1
    private var play: Play? = null

    init {
        setWillNotDraw(false)
    }

    fun choose(index: Int) {
        if (index == chosen) return
        chosen = index
        play?.drop()
        if (!isLaidOut || !isShown || mark.isEmpty) return place(1f, mark, mark)
        val from = RectF(mark)
        play = Movement.play(context, MoveLogic.SLIDE_MS) { place(MoveLogic.spring(it), from, mark) }
    }

    private fun place(f: Float, from: RectF, to: RectF) {
        val at = getChildAt(chosen) ?: return
        fun mix(a: Float, b: Int) = if (f == 1f) b.toFloat() else a + (b - a) * f
        to.set(
            mix(from.left, at.left).coerceIn(paddingLeft.toFloat(), (width - paddingRight).coerceAtLeast(paddingLeft).toFloat()),
            mix(from.top, at.top),
            mix(from.right, at.right).coerceIn(paddingLeft.toFloat(), (width - paddingRight).coerceAtLeast(paddingLeft).toFloat()),
            mix(from.bottom, at.bottom),
        )
        for (i in 0 until childCount) {
            val child = getChildAt(i)
            dress(i, if (f == 1f || child.width == 0) (if (i == chosen) 1f else 0f) else MoveLogic.under(child.left.toFloat(), child.right.toFloat(), to.left, to.right))
        }
        invalidate()
    }

    override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) {
        super.onLayout(changed, l, t, r, b)
        if (play?.over != false) place(1f, mark, mark)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val round = minOf(radius, mark.width() / 2, mark.height() / 2)
        if (chosen >= 0) canvas.drawRoundRect(mark, round, round, paint)
    }
}

/** Holds a card that comes and goes. The rest of the screen makes room as it opens and takes it back as it closes. */
class Slot(context: Context) : FrameLayout(context) {
    private var open = 0f
    private var wanted = false
    private var play: Play? = null

    init {
        visibility = GONE
    }

    fun show(yes: Boolean) {
        if (yes == wanted) return
        wanted = yes
        play?.drop()
        val from = open
        if (yes) visibility = VISIBLE
        val done = { if (!yes) visibility = GONE }
        play = if ((parent as? View)?.isLaidOut == true) {
            Movement.play(context, if (yes) MoveLogic.OPEN_MS else MoveLogic.CLOSE_MS, done) {
                put(if (yes) from + (1f - from) * MoveLogic.spring(it) else from * (1f - it * it))
            }
        } else {
            put(if (yes) 1f else 0f)
            done()
            null
        }
    }

    private fun put(at: Float) {
        open = at
        getChildAt(0)?.apply {
            alpha = at.coerceIn(0f, 1f)
            scaleX = .94f + .06f * at
            scaleY = scaleX
        }
        requestLayout()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        super.onMeasure(widthMeasureSpec, heightMeasureSpec)
        setMeasuredDimension(measuredWidth, (measuredHeight * open.coerceIn(0f, 1f)).roundToInt())
    }

    /** What is on its way out can't be pressed any more. */
    override fun onInterceptTouchEvent(ev: MotionEvent) = !wanted
}

/** Orvima's words. New ones flow in; all of them are there from the start for a screen reader and for the layout. */
@SuppressLint("AppCompatCustomView")
class FlowText(context: Context) : TextView(context) {
    private val flow = Flow()
    private var play: Play? = null
    private var words = ""
    private val at = IntArray(PARTS + 1)
    private var bands: List<ForegroundColorSpan> = emptyList()

    fun say(new: String, moving: Boolean) {
        if (new == words) {
            if (new == THINKING && play?.over != false) shimmer()
            return
        }
        paint.shader = null
        val more = words.isNotEmpty() && new.startsWith(words)
        val going = play?.over == false
        play?.drop()
        val had = words.length
        words = new
        if (!moving || !Movement.on(context)) {
            text = new
            if (new == THINKING) shimmer()
            return
        }
        if (bands.isEmpty()) {
            val full = currentTextColor
            bands = List(PARTS + 1) { i ->
                val seen = if (i == PARTS) 0f else 1f - (i + .5f) / PARTS
                ForegroundColorSpan(Color.argb((Color.alpha(full) * seen).toInt(), Color.red(full), Color.green(full), Color.blue(full)))
            }
        }
        setText(new, BufferType.SPANNABLE)
        if (more && going) flow.grow(new.length) else flow.begin(new.length, if (more) had else 0)
        paintEdge()
        play = Movement.loop({
            val left = flow.step(it)
            paintEdge()
            left
        }) { (text as? Spannable)?.let { t -> bands.forEach(t::removeSpan) } }
    }

    /** Light passes over the word for as long as there is nothing else to show. */
    private fun shimmer() {
        if (!Movement.on(context)) return
        val full = currentTextColor
        val dim = Color.argb(Color.alpha(full) * 2 / 5, Color.red(full), Color.green(full), Color.blue(full))
        val wide = textSize * 6
        val light = LinearGradient(0f, 0f, wide, 0f, intArrayOf(dim, full, dim), null, Shader.TileMode.CLAMP)
        val at = Matrix()
        var gone = 0f
        play = Movement.loop({
            gone = (gone + it) % 1500f
            at.setTranslate(-wide + wide * 2 * gone / 1500f, 0f)
            light.setLocalMatrix(at)
            paint.shader = light
            invalidate()
            words == THINKING && isAttachedToWindow
        }) {
            paint.shader = null
            invalidate()
        }
    }

    private fun paintEdge() {
        val t = text as? Spannable ?: return
        flow.edge(PARTS, at)
        for (i in 0..PARTS) at[i] = Flow.word(t, at[i])
        for (i in 0..PARTS) {
            val end = if (i == PARTS) t.length else at[i + 1]
            if (at[i] < end) t.setSpan(bands[i], at[i], end, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE) else t.removeSpan(bands[i])
        }
    }

    companion object {
        const val THINKING = "Thinking…"
        private const val PARTS = 10
    }
}

/** Buttons give a little under the finger. It only watches the touches, so every button works as before. */
class Press {
    private val playing = WeakHashMap<View, Play>()
    private val seen = Rect()
    private var held: View? = null

    fun touched(root: View, e: MotionEvent) {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> held = find(root, e.x.toInt(), e.y.toInt())?.also { if (Movement.on(root.context)) follow(it) }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> held = null
        }
    }

    private fun follow(view: View) {
        if (playing[view]?.over == false) return
        val small = MoveLogic.pressed(view.width / view.resources.displayMetrics.density)
        var size = 1f
        playing[view] = Movement.loop({
            size = MoveLogic.near(size, if (view.isPressed) small else 1f, it)
            view.scaleX = size
            view.scaleY = size
            view.isAttachedToWindow && (view.isPressed || held === view || abs(size - 1f) > .001f)
        }) {
            view.scaleX = 1f
            view.scaleY = 1f
        }
    }

    private fun find(view: View, x: Int, y: Int): View? {
        if (view.visibility != View.VISIBLE || !view.getGlobalVisibleRect(seen) || !seen.contains(x, y)) return null
        if (view is ViewGroup) for (i in view.childCount - 1 downTo 0) find(view.getChildAt(i), x, y)?.let { return it }
        return view.takeIf { it.isClickable && it.isEnabled && it !is EditText && it !is AbsSeekBar }
    }
}

/** Two colours mixed, for words that go from one to the other. */
fun blend(from: Int, to: Int, f: Float): Int {
    fun part(shift: Int): Int {
        val a = from ushr shift and 255
        return (a + ((to ushr shift and 255) - a) * f).roundToInt().coerceIn(0, 255) shl shift
    }
    return part(24) or part(16) or part(8) or part(0)
}
