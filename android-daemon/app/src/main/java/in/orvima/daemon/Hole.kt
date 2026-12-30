package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.view.View
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/** Where each point of the screen goes as it falls into the hole. The same fall as on the laptop. */
object HoleMath {
    /** When the screen is gone and the hole starts to become the sun. */
    const val GONE = .80f

    fun ease(from: Float, to: Float, t: Float): Float {
        val x = ((t - from) / (to - from)).coerceIn(0f, 1f)
        return x * x * (3 - 2 * x)
    }

    /** Slow at both ends, so that it neither starts nor stops with a jerk. */
    fun evenly(t: Float) = t - .11f * sin(2 * PI.toFloat() * t)

    /**
     * [dx], [dy] from the hole's middle, at [t] of the fall, on a screen whose far corner is [edge] away.
     * Nothing is squeezed on the way in, as with water going down a drain. [scale] is pixels per dp.
     */
    fun fallen(dx: Float, dy: Float, edge: Float, t: Float, scale: Float, out: FloatArray, at: Int) {
        val pull = (edge * 1.03f).pow(2) * t * t * (.35f + .65f * t)
        val from = hypot(dx, dy)
        val far = sqrt(maxOf(0f, from * from - pull))
        val turn = 2.4f * PI.toFloat() * t.pow(1.3f) * exp(-far / (95 * scale)) + .10f * PI.toFloat() * t * t
        val near = if (from < .5f) 0f else far / from
        val c = cos(turn) * near
        val s = sin(turn) * near
        out[at] = dx * c + dy * s
        out[at + 1] = dy * c - dx * s
    }
}

/** Orvima's screen falling into a small black hole that becomes the sun. It lies over everything and takes no touch. */
@SuppressLint("ViewConstructor")
class HoleView(
    context: Context,
    private val shot: Bitmap,
    private val midX: Float,
    private val midY: Float,
    private val sunRadius: Float,
    /** Whether the next app is there. Until then the picture lies still over it, so nothing else is seen in between. */
    private val there: () -> Boolean,
    private val shown: () -> Unit,
    private val landed: () -> Unit,
) : View(context) {
    private val dp = context.dpF(1f)
    private val radius = RADIUS * dp
    private val edge = listOf(0f, shot.width.toFloat()).flatMap { x -> listOf(0f, shot.height.toFloat()).map { y -> hypot(x - midX, y - midY) } }.max()
    private val points = FloatArray((ACROSS + 1) * (DOWN + 1) * 2)
    private val smooth = Paint(Paint.FILTER_BITMAP_FLAG)
    private val black = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK }
    private val halo = light(REACH, 0f to "#00FF7440", .36f to "#A8FF7440", .55f to "#4DFF5F38", .78f to "#14B22614", 1f to "#00B22614")
    private val ring = light(1.55f, 0f to "#00FFE9A0", .63f to "#FFFFE9A0", .71f to "#FFFFB45E", .80f to "#99FF7440", 1f to "#00FF5F38")
    private val flat = light(2.62f, 0f to "#00FFE9A0", .41f to "#00FFE9A0", .47f to "#F2FFE9A0", .62f to "#E6FF8A4A", .80f to "#80E0482A", 1f to "#00B22614")
    private val sun = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        shader = LinearGradient(0f, -radius, 0f, radius, intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")), null, Shader.TileMode.CLAMP)
    }
    private val glow = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        shader = RadialGradient(0f, 0f, radius / SunBall.RADIUS / 2, intArrayOf(Color.parseColor("#B3FF9A4D"), Color.parseColor("#40FF8A3D"), Color.TRANSPARENT), floatArrayOf(.5f, .72f, 1f), Shader.TileMode.CLAMP)
    }
    private var began = 0L
    private var before = 0L
    private var gone = -60f // the real screen needs a moment to go from under it
    private var over = false
    private var falling = false

    private fun light(reach: Float, vararg stops: Pair<Float, String>) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        shader = RadialGradient(0f, 0f, radius * reach, stops.map { Color.parseColor(it.second) }.toIntArray(), stops.map { it.first }.toFloatArray(), Shader.TileMode.CLAMP)
    }

    override fun onDraw(canvas: Canvas) {
        val now = drawingTime
        if (before == 0L) {
            began = now
            postDelayed(shown, COVERED_MS)
        } else if (falling || now - began > COVERED_MS && (there() || now - began > PATIENCE_MS)) {
            falling = true
            // The app that is opening can hold the phone up. Then the fall waits, rather than skip most of itself.
            gone += minOf(now - before, LONGEST_STEP_MS)
        }
        before = now
        val t = (gone / TAKES_MS).coerceIn(0f, 1f)
        if (t < HoleMath.GONE) screen(canvas, HoleMath.evenly(t / HoleMath.GONE))
        canvas.save()
        canvas.translate(midX, midY)
        if (t < HoleMath.GONE + .08f) hole(canvas, maxOf(.42f * HoleMath.ease(0f, 420f, (now - began).toFloat()), HoleMath.ease(0f, .30f, t)) * (1 - .25f * HoleMath.ease(HoleMath.GONE - .1f, HoleMath.GONE + .08f, t)))
        if (t > HoleMath.GONE) becomeSun(canvas, t)
        canvas.restore()
        if (t < 1f) {
            postInvalidateOnAnimation()
        } else if (!over) {
            over = true
            post(landed)
        }
    }

    private fun screen(canvas: Canvas, t: Float) {
        var i = 0
        for (row in 0..DOWN) for (column in 0..ACROSS) {
            HoleMath.fallen(shot.width * column / ACROSS.toFloat() - midX, shot.height * row / DOWN.toFloat() - midY, edge, t, dp, points, i)
            points[i++] += midX
            points[i++] += midY
        }
        canvas.drawBitmapMesh(shot, ACROSS, DOWN, points, 0, null, 0, smooth)
    }

    private fun hole(canvas: Canvas, size: Float) {
        if (size < .02f) return
        canvas.save()
        canvas.scale(size, size)
        canvas.drawCircle(0f, 0f, radius * REACH, halo)
        canvas.drawCircle(0f, 0f, radius * 1.55f, ring)
        disc(canvas)
        canvas.drawCircle(0f, 0f, radius, black)
        canvas.save() // the near half of the disc passes in front
        canvas.clipRect(-radius * REACH, 0f, radius * REACH, radius * REACH)
        disc(canvas)
        canvas.restore()
        canvas.restore()
    }

    private fun disc(canvas: Canvas) {
        canvas.save()
        canvas.scale(1f, .17f)
        canvas.drawCircle(0f, 0f, radius * 2.62f, flat)
        canvas.restore()
    }

    private fun becomeSun(canvas: Canvas, t: Float) {
        val large = radius * .75f * (1 + .16f * HoleMath.ease(HoleMath.GONE, HoleMath.GONE + .07f, t))
        val size = (large + (sunRadius - large) * HoleMath.ease(HoleMath.GONE + .07f, 1f, t)) / radius
        val solid = (255 * HoleMath.ease(HoleMath.GONE, HoleMath.GONE + .08f, t)).toInt()
        canvas.scale(size, size)
        glow.alpha = solid
        sun.alpha = solid
        canvas.drawCircle(0f, 0f, radius / SunBall.RADIUS / 2, glow)
        canvas.drawCircle(0f, 0f, radius, sun)
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        over = true
    }

    companion object {
        const val TAKES_MS = 1900f
        const val RADIUS = 40f
        private const val LONGEST_STEP_MS = 40L
        private const val PATIENCE_MS = 2200L

        /** Android fades a new window in. The app must not open before that is over, or it shines through. */
        private const val COVERED_MS = 260L
        private const val REACH = 2.9f
        private const val ACROSS = 28
        private const val DOWN = 56
    }
}
