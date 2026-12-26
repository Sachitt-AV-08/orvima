package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View

/** Where a touch on the picture is on the computer's screen, as a part of its width and height. */
object ScreenPlace {
    /** [left], [top], [wide] and [high] are where the whole picture lies in the view. Null outside it. */
    fun of(x: Float, y: Float, left: Float, top: Float, wide: Float, high: Float): Pair<Float, Float>? {
        if (wide <= 0 || high <= 0) return null
        val at = (x - left) / wide to (y - top) / high
        return at.takeIf { it.first in 0f..1f && it.second in 0f..1f }
    }

    /** Keeps the picture filling the view, or in its middle when it is smaller. */
    fun held(offset: Float, size: Float, room: Float) = if (size <= room) (room - size) / 2 else offset.coerceIn(room - size, 0f)

    /** "1920x1080" and a place in parts, as a point. Null when the computer didn't say how large it is. */
    fun point(screen: String, at: Pair<Float, Float>): Pair<Int, Int>? {
        val (w, h) = screen.split('x').mapNotNull { it.toIntOrNull() }.takeIf { it.size == 2 && it[0] > 0 && it[1] > 0 } ?: return null
        return (at.first * w).toInt().coerceIn(0, w - 1) to (at.second * h).toInt().coerceIn(0, h - 1)
    }
}

/** The computer's screen. A tap is a click there, a long press the right button, two fingers make it larger. */
@SuppressLint("ViewConstructor")
class LaptopScreenView(context: Context, private val pressed: (String, Pair<Float, Float>) -> Unit, private val scrolled: (Int, Pair<Float, Float>) -> Unit) : View(context) {
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val mark = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FF7440")
        style = Paint.Style.STROKE
        strokeWidth = context.dpF(3f)
    }
    private val matrix2 = Matrix()
    private var picture: Bitmap? = null
    private var scale = 1f
    private var left = 0f
    private var top = 0f
    private var ring: Pair<Float, Float>? = null
    private var rest = 0f

    /** One finger moves the enlarged picture, or, when this is on, scrolls on the computer. */
    var scrolling = false

    fun show(next: Bitmap) {
        picture = next
        settle()
        invalidate()
    }

    private fun fit(): Float = picture?.let { minOf(width / it.width.toFloat(), height / it.height.toFloat()) } ?: 1f

    private fun settle() {
        val p = picture ?: return
        left = ScreenPlace.held(left, p.width * fit() * scale, width.toFloat())
        top = ScreenPlace.held(top, p.height * fit() * scale, height.toFloat())
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) = settle()

    override fun onDraw(canvas: Canvas) {
        val p = picture ?: return
        val size = fit() * scale
        matrix2.setScale(size, size)
        matrix2.postTranslate(left, top)
        canvas.drawBitmap(p, matrix2, paint)
        ring?.let { canvas.drawCircle(left + it.first * p.width * size, top + it.second * p.height * size, context.dpF(16f), mark) }
    }

    private fun place(e: MotionEvent) = picture?.let { ScreenPlace.of(e.x, e.y, left, top, it.width * fit() * scale, it.height * fit() * scale) }

    private fun press(what: String, e: MotionEvent): Boolean {
        val at = place(e) ?: return false
        ring = at
        invalidate()
        postDelayed({
            ring = null
            invalidate()
        }, 600)
        pressed(what, at)
        return true
    }

    private val zoom = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: ScaleGestureDetector): Boolean {
            val was = scale
            scale = (scale * d.scaleFactor).coerceIn(1f, 6f)
            val by = scale / was
            left = d.focusX - (d.focusX - left) * by
            top = d.focusY - (d.focusY - top) * by
            settle()
            invalidate()
            return true
        }
    })
    private val touch = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent) = true
        override fun onSingleTapConfirmed(e: MotionEvent) = press("click", e)
        override fun onDoubleTap(e: MotionEvent) = press("dblclick", e)
        override fun onLongPress(e: MotionEvent) {
            if (!zoom.isInProgress) press("rightclick", e)
        }
        override fun onScroll(first: MotionEvent?, now: MotionEvent, dx: Float, dy: Float): Boolean {
            if (scrolling) {
                rest += dy
                val step = context.dpF(28f)
                val lines = (rest / step).toInt()
                if (lines != 0) place(now)?.let { scrolled(-lines, it) }
                rest -= lines * step
            } else {
                left -= dx
                top -= dy
                settle()
                invalidate()
            }
            return true
        }
    })

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        zoom.onTouchEvent(e)
        if (!zoom.isInProgress && e.pointerCount == 1) touch.onTouchEvent(e) else touch.onTouchEvent(MotionEvent.obtain(e).apply { action = MotionEvent.ACTION_CANCEL })
        return true
    }
}
