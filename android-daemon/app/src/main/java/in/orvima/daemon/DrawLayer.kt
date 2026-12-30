package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.graphics.RectF
import android.os.SystemClock
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager.LayoutParams
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * The screen as something to write on. The person's pen is blue and Orvima's is orange, over any app, or on a
 * plain board. "Keep" leaves the drawing up and lets touches through to the app.
 */
class DrawLayer(private val service: OrvimaAccessibilityService, private val sun: OrvimaSun) {
    private var sheet: Sheet? = null
    private var sheetAt: LayoutParams? = null
    private var tools: View? = null
    private var drawing = false

    val hasMarks get() = sheet?.isEmpty == false

    fun open(asBoard: Boolean) {
        val s = ensure() ?: return
        if (asBoard && !s.board) s.clear()
        s.board = asBoard
        drawing = true
        touchable(true)
        showTools()
    }

    /** Orvima's mark around something on the screen, with a few words beside it. */
    fun point(bounds: Rect, shape: String, words: String) {
        val s = ensure() ?: return
        s.point(bounds, shape, words)
        if (!drawing) touchable(false)
    }

    fun forgetPointing() {
        val s = sheet ?: return
        s.point(null, "", "")
        if (s.isEmpty && !drawing) close()
    }

    fun clear() {
        sheet?.clear()
        if (!drawing) close()
    }

    fun close() {
        drawing = false
        tools?.let { sun.drop(it) }
        tools = null
        sheet?.let { sun.drop(it) }
        sheet = null
        sheetAt = null
    }

    fun stepAside(aside: Boolean) {
        if (drawing) touchable(!aside)
        val t = tools ?: return
        val at = t.layoutParams as? LayoutParams ?: return
        at.flags = if (aside) at.flags or LayoutParams.FLAG_NOT_TOUCHABLE else at.flags and LayoutParams.FLAG_NOT_TOUCHABLE.inv()
        sun.update(t, at)
    }

    fun unseen(hide: Boolean) {
        sheet?.alpha = if (hide) 0f else 1f
        tools?.alpha = if (hide) 0f else 1f
    }

    private fun ensure(): Sheet? {
        sheet?.let { return it }
        val s = Sheet(service)
        val at = sun.panel(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT).apply {
            gravity = Gravity.TOP or Gravity.START
            flags = flags or LayoutParams.FLAG_NOT_TOUCHABLE
            title = "Orvima's drawing"
        }
        if (!sun.add(s, at)) return null
        sheet = s
        sheetAt = at
        return s
    }

    private fun touchable(yes: Boolean) {
        val at = sheetAt ?: return
        at.flags = if (yes) at.flags and LayoutParams.FLAG_NOT_TOUCHABLE.inv() else at.flags or LayoutParams.FLAG_NOT_TOUCHABLE
        sheet?.let { sun.update(it, at) }
    }

    private fun showTools() {
        tools?.let { sun.drop(it) }
        val bar = LinearLayout(service).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Glass.pane(service, 26f)
            setPadding(service.dp(6f), service.dp(6f), service.dp(6f), service.dp(6f))
        }
        fun tool(icon: String, label: String, press: () -> Unit) = LinearLayout(service).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            isClickable = true
            contentDescription = label
            addView(VectorIconView(service, icon, Glass.INK), LinearLayout.LayoutParams(service.dp(22f), service.dp(22f)))
            addView(TextView(service).apply {
                text = label
                textSize = 13f
                gravity = Gravity.CENTER
                typeface = service.face(500)
                setTextColor(Glass.INK)
                setPadding(0, service.dp(3f), 0, 0)
            })
            setOnClickListener { press() }
            bar.addView(this, LinearLayout.LayoutParams(0, service.dp(56f), 1f))
        }
        tool("ask", "Explain") { explain() }
        tool("board", "Board") { sheet?.let { it.board = !it.board } }
        tool("undo", "Undo") { sheet?.undo() }
        tool("bin", "Clear") { sheet?.clear() }
        tool("phone", "Keep") { keep() }
        tool("close", "Done") { close() }
        val at = sun.panel(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
            gravity = Gravity.BOTTOM
            y = service.dp(40f)
            title = "Orvima's pens"
        }
        val frame = LinearLayout(service).apply {
            setPadding(service.dp(10f), 0, service.dp(10f), 0)
            addView(bar, LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
        }
        if (sun.add(frame, at)) tools = frame
    }

    /** Leaves the drawing up and gives the screen back. A board would hide the app, so it goes. */
    private fun keep() {
        drawing = false
        sheet?.board = false
        touchable(false)
        tools?.let { sun.drop(it) }
        tools = null
        if (sheet?.isEmpty == true) close()
    }

    /** Explains what the person drew round. */
    private fun explain() {
        val s = sheet ?: return
        val round = s.lastBounds()
        if (round == null) {
            val screen = sun.screen()
            val low = screen.height() * 3 / 4
            s.point(Rect(screen.width() / 2 - 1, low, screen.width() / 2 + 1, low + 1), "words", "Draw round something first.")
            return
        }
        service.explainInside(round, if (s.board) s.picture() else null)
    }

    @SuppressLint("ViewConstructor")
    internal class Sheet(context: Context) : View(context) {
        private class Line(val path: Path, val box: RectF)

        var board = false
            set(value) {
                field = value
                invalidate()
            }
        private val lines = mutableListOf<Line>()
        private var last = Pair(0f, 0f)
        private var aim: Rect? = null
        private var shape = ""
        private var words: StaticLayout? = null
        private var aimedAt = 0L
        private val where = IntArray(2)
        private val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
            strokeWidth = context.dpF(5f)
        }
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
        private val ink = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Glass.ON_SUN
            textSize = 17f * context.resources.displayMetrics.scaledDensity
            typeface = context.face(500)
        }

        val isEmpty get() = lines.isEmpty() && aim == null

        fun lastBounds(): Rect? = lines.lastOrNull()?.box?.let { b ->
            getLocationOnScreen(where)
            Rect(b.left.toInt() + where[0], b.top.toInt() + where[1], b.right.toInt() + where[0], b.bottom.toInt() + where[1])
        }

        /** What is on the board, as a small PNG. */
        fun picture(): ByteArray {
            val scale = 720f / width.coerceAtLeast(1)
            val shot = android.graphics.Bitmap.createBitmap(720, (height * scale).toInt().coerceAtLeast(1), android.graphics.Bitmap.Config.ARGB_8888)
            val canvas = Canvas(shot)
            canvas.drawColor(Color.WHITE)
            canvas.scale(scale, scale)
            pen.color = Color.BLACK
            pen.strokeWidth = context.dpF(5f)
            for (line in lines) canvas.drawPath(line.path, pen)
            return java.io.ByteArrayOutputStream().also { shot.compress(android.graphics.Bitmap.CompressFormat.PNG, 90, it) }.toByteArray()
        }

        fun undo() {
            if (lines.isNotEmpty()) lines.removeAt(lines.size - 1) else aim = null
            invalidate()
        }

        fun clear() {
            lines.clear()
            aim = null
            invalidate()
        }

        /** The same mark at another place, without drawing it anew. */
        fun follow(bounds: Rect) {
            aim = bounds
            invalidate()
        }

        fun point(bounds: Rect?, kind: String, say: String) {
            aim = bounds
            shape = kind
            aimedAt = SystemClock.uptimeMillis()
            words = if (say.isEmpty()) null else {
                val most = minOf(context.dp(280f), resources.displayMetrics.widthPixels - context.dp(64f))
                val wide = minOf(most, Layout.getDesiredWidth(say, ink).toInt() + 2)
                StaticLayout.Builder.obtain(say, 0, say.length, ink, wide).setMaxLines(9).build()
            }
            invalidate()
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(e: MotionEvent): Boolean {
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    lines.add(Line(Path().apply { moveTo(e.x, e.y); lineTo(e.x + .1f, e.y) }, RectF(e.x, e.y, e.x, e.y)))
                    last = Pair(e.x, e.y)
                }
                MotionEvent.ACTION_MOVE -> lines.lastOrNull()?.let { line ->
                    for (i in 0..e.historySize) {
                        val x = if (i < e.historySize) e.getHistoricalX(i) else e.x
                        val y = if (i < e.historySize) e.getHistoricalY(i) else e.y
                        line.path.quadTo(last.first, last.second, (last.first + x) / 2, (last.second + y) / 2)
                        line.box.union(x, y)
                        last = Pair(x, y)
                    }
                }
            }
            invalidate()
            return true
        }

        override fun onDraw(canvas: Canvas) {
            if (board) canvas.drawColor(Color.parseColor("#FFF4FBFA"))
            // A pale edge first, so the pen shows on dark screens and light ones.
            for (pass in 0..1) {
                pen.color = if (pass == 0) Color.parseColor("#D9FFFFFF") else Color.parseColor("#1F5BFF")
                pen.strokeWidth = context.dpF(if (pass == 0) 9f else 5f)
                for (line in lines) canvas.drawPath(line.path, pen)
            }
            val target = aim ?: return
            getLocationOnScreen(where)
            val gone = ((SystemClock.uptimeMillis() - aimedAt) / 520f).coerceIn(0f, 1f)
            val f = if (android.animation.ValueAnimator.getDurationScale() == 0f) 1f else gone
            val b = RectF(target).apply { offset(-where[0].toFloat(), -where[1].toFloat()) }
            val drawn = Path()
            val gap = context.dpF(8f)
            if (shape == "words") {
                // Only the words: the person has already drawn round it.
            } else if (shape == "underline") {
                drawn.moveTo(b.left, b.bottom + gap / 2)
                drawn.lineTo(b.left + b.width() * f, b.bottom + gap / 2)
            } else {
                // Round, a little past where it began, the way a hand does it.
                val rx = b.width() / 2 + gap * 1.6f
                val ry = b.height() / 2 + gap * 1.2f
                val steps = (44 * f).toInt()
                for (i in 0..steps) {
                    val a = -2.2 + i / 44.0 * 2.12 * PI
                    val k = 1f + .035f * sin(i * .21f)
                    val x = b.centerX() + rx * k * cos(a).toFloat()
                    val y = b.centerY() + ry * k * sin(a).toFloat()
                    val inX = x.coerceIn(gap, width - gap)
                    if (i == 0) drawn.moveTo(inX, y) else drawn.lineTo(inX, y)
                }
            }
            for (pass in 0..1) {
                pen.color = if (pass == 0) Color.parseColor("#D9FFFFFF") else Color.parseColor("#FF6A2B")
                pen.strokeWidth = context.dpF(if (pass == 0) 9f else 5f)
                canvas.drawPath(drawn, pen)
            }
            words?.let { said ->
                val padX = context.dpF(16f)
                val padY = context.dpF(11f)
                val w = said.width + padX * 2
                val h = said.height + padY * 2
                val x = (b.centerX() - w / 2).coerceIn(padX, maxOf(padX, width - w - padX))
                val below = b.bottom + gap * 4
                val y = if (below + h < height - context.dpF(110f)) below else b.top - gap * 4 - h
                fill.color = Color.parseColor("#FF8A4D")
                fill.setShadowLayer(context.dpF(8f), 0f, context.dpF(3f), Color.parseColor("#55000000"))
                canvas.drawRoundRect(x, y, x + w, y + h, context.dpF(18f), context.dpF(18f), fill)
                canvas.save()
                canvas.translate(x + padX, y + padY)
                said.draw(canvas)
                canvas.restore()
            }
            if (f < 1f) postInvalidateOnAnimation()
        }
    }
}
