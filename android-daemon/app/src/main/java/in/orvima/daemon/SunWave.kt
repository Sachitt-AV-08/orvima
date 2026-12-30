package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.Shader
import android.view.MotionEvent
import android.view.View
import android.view.animation.Interpolator
import android.view.animation.LinearInterpolator
import android.view.animation.PathInterpolator
import android.widget.FrameLayout
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/** One whole look of a screen. It can be shown only inside a circle that grows. */
class Stage(context: Context) : FrameLayout(context) {
    private val round = Path()
    private var cut = false

    /** While something moves across the screen, a touch would land on what is no longer there. */
    var busy = false

    fun only(x: Float, y: Float, r: Float) {
        cut = true
        round.rewind()
        round.addCircle(x, y, r.coerceAtLeast(.01f), Path.Direction.CW)
        invalidate()
    }

    fun whole() {
        cut = false
        invalidate()
    }

    override fun draw(canvas: Canvas) {
        if (!cut) return super.draw(canvas)
        val at = canvas.save()
        canvas.clipPath(round)
        super.draw(canvas)
        canvas.restoreToCount(at)
    }

    override fun onInterceptTouchEvent(ev: MotionEvent) = busy
}

/** Stops on the way from 0 to 1, each with its own pace to the next. */
private class Keys(private val stops: List<Stop>) {
    class Stop(val at: Float, val pace: Interpolator, vararg val to: Float)

    fun at(t: Float, which: Int): Float {
        val next = stops.indexOfFirst { it.at > t }
        if (next < 0) return stops.last().to[which]
        if (next == 0) return stops[0].to[which]
        val a = stops[next - 1]
        val b = stops[next]
        val f = a.pace.getInterpolation(((t - a.at) / (b.at - a.at)).coerceIn(0f, 1f))
        return a.to[which] + (b.to[which] - a.to[which]) * f
    }
}

/**
 * Day turns into evening and back: the sun leaps, and a ring of water breaks out of it and washes the old look off
 * the screen. The new look, [to], is shown inside the ring, and the water hides the seam. [x], [y] and [r] are the sun
 * in pixels. Everything in [old] is shoved aside by the front, and what is in [new] springs into place behind it.
 */
@SuppressLint("ViewConstructor")
class SunWave(context: Context, private val x: Float, private val y: Float, private val r: Float, private val to: Stage, old: List<View>, new: List<View>) : View(context) {
    private class Part(val view: View, val old: Boolean, val dx: Float, val dy: Float, val far: Float, val big: Boolean)
    private class Drop(val angle: Float, val at: Float, val speed: Float, val size: Float, val life: Float, val color: Int)
    private class Streak(val angle: Float, val deep: Float, val long: Float, val wide: Float, val speed: Float)

    private val dp = context.dpF(1f)
    private val face = SunFace()
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val water = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val path = Path()
    private val outer = FloatArray((N + 1) * 2)
    private val inner = FloatArray((N + 1) * 2)
    private val drops = List(46) { i ->
        val early = i < 16
        Drop(
            (if (early) i / 16f * 2 * PI.toFloat() else PI.toFloat() * (.42f + chance(i) * .72f)) + (chance(i + 3) - .5f) * .25f,
            if (early) 0f else .04f + chance(i + 9) * .62f,
            if (early) 150f + chance(i + 5) * 190f else 120f + chance(i + 5) * 170f,
            2f + chance(i + 7) * 4.2f, .42f + chance(i + 1) * .3f,
            Color.parseColor(if (i % 7 == 0) "#FFDF6B" else if (i % 5 == 0) "#FF9A4D" else "#F1FFFD"),
        )
    }
    private val streaks = List(22) { i -> Streak(chance(i + 40) * 360f, .12f + chance(i + 60) * .74f, (.1f + chance(i + 80) * .24f) * 57.3f, 1.5f + chance(i + 20) * 2.5f, (chance(i + 30) - .5f) * 28.6f) }

    // From here on in dp, with the sun at 0, 0.
    private val sx = x / dp
    private val sy = y / dp
    private var wide = 0f
    private var high = 0f
    private var band = 0f
    private var reach = 1f
    private val parts: List<Part>
    private var ms = 0f

    init {
        val here = IntArray(2)
        val root = IntArray(2)
        to.getLocationInWindow(root)
        parts = listOf(old to true, new to false).flatMap { (views, isOld) ->
            views.filter { it.isShown && it.width > 0 }.map {
                it.getLocationInWindow(here)
                val dx = here[0] - root[0] + it.width / 2f - x
                val dy = here[1] - root[1] + it.height / 2f - y
                val far = hypot(dx, dy).coerceAtLeast(1f)
                Part(it, isOld, dx / far, dy / far, far / dp, it.width > 200 * dp)
            }
        }
        size(to.width, to.height)
        step(0f)
    }

    private fun size(w: Int, h: Int) {
        wide = w / dp
        high = h / dp
        band = min(230f, high * .27f)
        reach = hypot(max(sx, wide - sx), max(sy, high - sy)) + band + 70f
    }

    private fun front(u: Float) = (1f - (1f - u).pow(1.75f)) * reach

    /** When the front is [far] from the sun. */
    private fun time(far: Float) = WAIT + RUN * (1f - (1f - min(1f, far / reach)).pow(1f / 1.75f))

    /** [part] of the way, from 0 to 1. */
    fun step(part: Float) {
        ms = part * ALL_MS
        val f = front(((ms - WAIT) / RUN).coerceIn(0f, 1f))
        if (part >= 1f) to.whole() else to.only(x, y, max(0f, f - min(band, f * .8f) * .55f) * dp)
        for (p in parts) {
            var push: Float
            var scale: Float
            var turn: Float
            if (p.old) {
                val t = AWAY.getInterpolation(((ms - max(0f, time(p.far) - 170f)) / 260f).coerceIn(0f, 1f))
                push = (if (p.big) 20f else 26f) * t
                scale = 1f - .05f * t
                turn = (if (p.big) -1.5f else -9f) * t
            } else {
                val t = ((ms - min(LAST_MS - 420f, time(p.far + band * .55f))) / 760f).coerceIn(0f, 1f)
                val which = if (p.big) BIG else SMALL
                push = which.at(t, 0)
                scale = which.at(t, 1)
                turn = which.at(t, 2)
            }
            p.view.translationX = p.dx * push * dp
            p.view.translationY = p.dy * push * dp
            p.view.scaleX = scale
            p.view.scaleY = scale
            p.view.rotation = turn
        }
        invalidate()
    }

    /** Everything stands where it belongs again. */
    fun settle() {
        to.whole()
        for (p in parts) {
            p.view.translationX = 0f
            p.view.translationY = 0f
            p.view.scaleX = 1f
            p.view.scaleY = 1f
            p.view.rotation = 0f
        }
    }

    // --------------------------------------------------------------- water --

    private var from = 0f
    private var until = 0f

    /** Only the part of a ring that can be on the screen is worked out. The rest of a big one is far outside it. */
    private fun range(r: Float) {
        val right = (wide - sx + 60f) / r
        val top = (sy + 60f) / r
        if (right >= 1f || top >= 1f || sx < wide / 2) {
            from = -PI.toFloat() / 2
            until = from + 2 * PI.toFloat()
        } else {
            from = min(acos(right), PI.toFloat() / 2)
            until = PI.toFloat() + asin(top)
        }
    }

    /** A wavy ring. Its points gather at the top of each wave, so that the wave leans forward. */
    private fun ring(out: FloatArray, r: Float, high: Float, waves: Int, turn: Float, lean: Float) {
        for (i in 0..N) {
            val q = from + (until - from) * i / N
            val h = waves * q + turn
            val far = r + high * (sin(h) + .14f * sin(h * 2 + .6f) + .3f * sin(4 * q - turn * .7f))
            val w = q + lean * cos(h) / waves
            out[i * 2] = cos(w) * far
            out[i * 2 + 1] = sin(w) * far
        }
    }

    private fun trace(p: FloatArray, back: Boolean, first: Boolean) {
        fun px(i: Int) = p[(if (back) N - i else i) * 2]
        fun py(i: Int) = p[(if (back) N - i else i) * 2 + 1]
        if (first) path.moveTo(px(0), py(0)) else path.lineTo(px(0), py(0))
        for (i in 1 until N) path.quadTo(px(i), py(i), (px(i) + px(i + 1)) / 2, (py(i) + py(i + 1)) / 2)
        path.lineTo(px(N), py(N))
    }

    private fun between(canvas: Canvas, paint: Paint) {
        path.rewind()
        trace(outer, back = false, first = true)
        trace(inner, back = true, first = false)
        path.close()
        canvas.drawPath(path, paint)
    }

    private fun stroke(canvas: Canvas, p: FloatArray, color: Int, wide: Float) {
        path.rewind()
        trace(p, back = false, first = true)
        line.color = color
        line.strokeWidth = wide
        canvas.drawPath(path, line)
    }

    override fun onDraw(canvas: Canvas) {
        canvas.save()
        canvas.translate(x, y)
        canvas.scale(dp, dp)
        val sun = r / dp
        if (ms < WAIT) { // drawing breath
            val u = ms / WAIT
            for ((far, thick) in BREATH) {
                line.color = Color.argb((204 * u).toInt(), 63, 185, 185)
                line.strokeWidth = thick * u
                if (u > 0f) canvas.drawCircle(0f, 0f, sun * 1.5f + far * (1f - u).pow(1.6f), line)
            }
        } else if (ms < LAST_MS) {
            wash(canvas)
        }
        val t = min(1f, ms / LAST_MS)
        val k = sun / 20f
        canvas.translate(0f, LEAP.at(t, 0) * k)
        canvas.translate(0f, .7f * sun)
        canvas.rotate(LEAP.at(t, 3))
        canvas.scale(LEAP.at(t, 1), LEAP.at(t, 2))
        canvas.translate(0f, -.7f * sun)
        canvas.scale(sun / 50f, sun / 50f)
        face.draw(canvas, HEAD.at(t, 0), HEAD.at(t, 1))
        canvas.restore()
    }

    private fun wash(canvas: Canvas) {
        val sec = ms / 1000f
        val u = min(1f, (ms - WAIT) / RUN)
        val f = front(u)
        if (f < 1f) return
        val b = min(band, f * .8f)
        val high = min(17f, 2f + f * .055f)
        val roll = sec * 5.2f
        val hole = max(0f, f - b)
        range(max(1f, hole))
        // Two paler sheets run ahead of the wave itself.
        ring(inner, hole, min(high * .75f, hole * .07f), 7, -roll * .6f, .3f)
        fill.color = Color.parseColor("#B8F0EA")
        ring(outer, f + min(40f, f * .16f), min(high * 1.2f, f * .09f), 7, roll * .62f, .5f)
        between(canvas, fill)
        fill.color = Color.parseColor("#54C8C6")
        ring(outer, f + min(21f, f * .09f), min(high * 1.1f, f * .09f), 8, roll * .8f + 2f, .55f)
        between(canvas, fill)
        val far = f + high
        val start = hole / far
        water.shader = RadialGradient(0f, 0f, far, DEPTH, floatArrayOf(start, start + .45f * (1 - start), start + .82f * (1 - start), 1f), Shader.TileMode.CLAMP)
        ring(outer, f, min(high, f * .09f), 9, roll, .62f)
        between(canvas, water)
        for (s in streaks) {
            val at = f - b * s.deep
            if (at < 8f) continue
            line.color = if (s.deep < .4f) Color.argb(140, 244, 255, 253) else Color.argb(107, 140, 226, 222)
            line.strokeWidth = s.wide
            canvas.drawArc(-at, -at, at, at, s.angle + sec * s.speed, s.long, false, line)
        }
        stroke(canvas, outer, Color.parseColor("#F6FFFE"), min(6f, 1f + f * .03f))
        ring(outer, f - min(15f, f * .08f), min(high * .9f, f * .08f), 9, roll - .3f, .55f)
        stroke(canvas, outer, Color.argb(115, 246, 255, 254), 2.5f)
        stroke(canvas, inner, Color.parseColor("#EAFFFC"), min(5f, 1f + f * .025f))
        // Sunlight running after the water.
        for (i in 0..1) {
            val at = f - b - (if (i == 0) 24f else 44f) - high
            if (at < 26f) continue
            val seen = (255 * max(0f, 1f - u * 1.15f)).toInt()
            ring(outer, at, min(high * .45f, at * .05f), 7, -roll * .6f, .25f)
            stroke(canvas, outer, if (i == 0) Color.argb(seen, 255, 223, 107) else Color.argb(seen, 255, 138, 76), if (i == 0) 4f else 2.5f)
        }
        for (d in drops) {
            val q = (u - d.at) * RUN / 1000f / d.life
            if (q <= 0f || q >= 1f) continue
            val gone = q * d.life
            val begin = if (d.at > 0f) front(d.at) else 22f
            val speed = d.speed + if (d.at > 0f) 380f else 0f
            val vx = cos(d.angle) * speed
            val vy = sin(d.angle) * speed - 60f + 860f * gone
            val size = d.size * (1f - q * q)
            val long = min(2.1f, 1f + hypot(vx, vy) / 620f)
            canvas.save()
            canvas.translate(cos(d.angle) * begin + vx * gone, sin(d.angle) * begin + (vy - 430f * gone) * gone)
            canvas.rotate(atan2(vy, vx) * 57.3f)
            fill.color = d.color
            canvas.drawOval(-size * long, -size / sqrt(long), size * long, size / sqrt(long), fill)
            canvas.restore()
        }
    }

    companion object {
        private const val WAIT = 230f
        private const val LAST_MS = 1750f
        private const val RUN = LAST_MS - WAIT
        const val ALL_MS = LAST_MS + 340f
        private const val N = 150
        private val BREATH = listOf(74f to 3f, 48f to 4f)
        private val DEPTH = intArrayOf(Color.parseColor("#064D56"), Color.parseColor("#0D7F86"), Color.parseColor("#25AEB0"), Color.parseColor("#74DCD7"))
        private val AWAY = PathInterpolator(.5f, 0f, .9f, .6f)
        private val QUICK = PathInterpolator(.2f, .7f, .3f, 1f)
        private val EVEN = PathInterpolator(.42f, 0f, .58f, 1f)
        private val PLAIN = LinearInterpolator()

        // How far out, how big, how much turned.
        private val BIG = Keys(listOf(Keys.Stop(0f, QUICK, -24f, .93f, 2.5f), Keys.Stop(.48f, EVEN, 7f, 1.018f, -.8f), Keys.Stop(.76f, EVEN, -2f, .995f, 0f), Keys.Stop(1f, PLAIN, 0f, 1f, 0f)))
        private val SMALL = Keys(listOf(Keys.Stop(0f, QUICK, -34f, .72f, 14f), Keys.Stop(.48f, EVEN, 9f, 1.09f, -5f), Keys.Stop(.76f, EVEN, -2f, .995f, 0f), Keys.Stop(1f, PLAIN, 0f, 1f, 0f)))

        /** The sun crouches, leaps and lands: how far down, how wide, how tall, how much turned. */
        private val LEAP = Keys(listOf(
            Keys.Stop(0f, PathInterpolator(.4f, 0f, .6f, 1f), 0f, 1f, 1f, 0f), Keys.Stop(.125f, PathInterpolator(.2f, .8f, .3f, 1f), 7f, 1.24f, .68f, 0f), Keys.Stop(.2f, EVEN, -9f, .84f, 1.3f, -9f),
            Keys.Stop(.34f, EVEN, 3f, 1.42f, 1.26f, 7f), Keys.Stop(.52f, EVEN, 0f, .92f, 1.05f, -4f), Keys.Stop(.7f, EVEN, 0f, 1.05f, .97f, 2f), Keys.Stop(1f, PLAIN, 0f, 1f, 1f, 0f),
        ))

        /** Its headphones come down a moment later. */
        private val HEAD = Keys(listOf(
            Keys.Stop(0f, EVEN, 0f, 0f), Keys.Stop(.125f, EVEN, 5f, 0f), Keys.Stop(.27f, PathInterpolator(.42f, 0f, 1f, 1f), -27f, -13f), Keys.Stop(.43f, EVEN, 4f, 5f),
            Keys.Stop(.55f, EVEN, -3f, -2f), Keys.Stop(.68f, PLAIN, 0f, 0f), Keys.Stop(1f, PLAIN, 0f, 0f),
        ))

        /** The same every time, so that the wave looks the same every time. */
        private fun chance(n: Int): Float {
            val v = abs(sin(n * 127.1) * 43758.5453)
            return (v - floor(v)).toFloat()
        }
    }
}
