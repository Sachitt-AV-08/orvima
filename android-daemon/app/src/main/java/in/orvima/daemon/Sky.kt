package `in`.orvima.daemon

import android.content.Context
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.Shader
import android.graphics.drawable.Drawable
import android.os.Handler
import android.os.Looper
import kotlin.concurrent.thread
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

fun Context.isEvening() =
    resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES

/**
 * The website's sky: a sun over water behind ridged glass. It is worked out once, off the main thread, and kept.
 * [veil] fades it back, from 0 to 1, when there are words to read over it.
 */
class SkyDrawable(context: Context, private val evening: Boolean, private val sunX: Float = .84f, private val sunY: Float = .17f, private val sunR: Float = .2f) : Drawable() {
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val plain = Paint()
    private val shelf = context.cacheDir
    private val main = Handler(Looper.getMainLooper())
    var veil = 0f
        set(value) {
            field = value
            invalidateSelf()
        }

    /** False where Orvima itself is the sun: only its glow is left, behind the middle of the screen. */
    var sunUp = true
        set(value) {
            field = value
            invalidateSelf()
        }

    override fun onBoundsChange(bounds: Rect) {
        val top = if (evening) "#0A2933" else "#E3F6F3"
        val low = if (evening) "#0B3A44" else "#8FD6D6"
        plain.shader = LinearGradient(0f, 0f, 0f, bounds.height().toFloat(), Color.parseColor(top), Color.parseColor(low), Shader.TileMode.CLAMP)
    }

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.width() <= 0 || b.height() <= 0) return
        val w = min(432, b.width())
        val h = (b.height() * w.toLong() / b.width()).toInt()
        val key = "$w $h $evening $sunX $sunY $sunR $sunUp"
        val ready = done[key]
        if (ready != null) {
            canvas.drawBitmap(ready, null, b, paint)
        } else {
            canvas.drawRect(b, plain)
            val up = sunUp
            if (busy.add(key)) {
                thread {
                    // Kept on the phone too, so the next start has it at once.
                    val file = java.io.File(shelf, "sky1 $key.png".replace(' ', '_'))
                    val made = android.graphics.BitmapFactory.decodeFile(file.path) ?: paintSky(w, h, up).also { new ->
                        try {
                            file.outputStream().use { new.compress(Bitmap.CompressFormat.PNG, 100, it) }
                        } catch (_: java.io.IOException) {
                        }
                    }
                    main.post {
                        if (done.size > 3) done.clear()
                        done[key] = made
                        busy.remove(key)
                        invalidateSelf()
                    }
                }
            }
        }
        if (veil > 0f) canvas.drawColor(if (evening) Color.argb((veil * 255).toInt(), 9, 36, 45) else Color.argb((veil * 255).toInt(), 214, 240, 238))
    }

    private fun mix(a: FloatArray, b: FloatArray, t: Float) = FloatArray(3) { a[it] + (b[it] - a[it]) * t }

    private fun smooth(from: Float, to: Float, v: Float): Float {
        val t = ((v - from) / (to - from)).coerceIn(0f, 1f)
        return t * t * (3 - 2 * t)
    }

    /** One point of the view, before the glass. */
    private fun scene(px: Float, py: Float, w: Int, h: Int, up: Boolean, out: FloatArray) {
        val x = px / w
        val y = py / h
        val cx = (if (up) sunX else .5f) * w
        val cy = (if (up) sunY else .33f) * h
        val r = sunR * min(w.toFloat(), h * 1.25f)
        val d = hypot(px - cx, py - cy)
        var k = if (evening) mix(EVE_TOP, EVE_LOW, smooth(0f, .8f, y)) else mix(DAY_TOP, DAY_LOW, smooth(-.1f, 1.05f, y * .8f + x * .32f))
        val far = max(d - r * .55f, 0f) / (r * 1.02f)
        k = mix(k, if (evening) EVE_GLOW else DAY_GLOW, exp(-far * far) * if (evening) .72f else .86f)
        val edge = smooth(1f, -1f, d - r)
        if (up && edge > 0f) {
            val sun = mix(SUN_TOP, SUN_LOW, smooth(cy - r, cy + r * .8f, py))
            if (evening) {
                sun[1] *= .86f
                sun[2] *= .8f
            }
            k = mix(k, sun, edge)
        }
        val shore = .845f - .052f * sin(x * 3.1f + .25f) - .03f * x + if (evening) .03f else 0f
        if (y > shore - .01f) {
            val deep = smooth(shore, 1f, y)
            var sea = if (evening) mix(EVE_SEA, EVE_DEEP, deep) else mix(DAY_SEA, DAY_DEEP, deep)
            val spread = (px - cx) / (r * (.45f + 3.9f * max(y - shore, 0f)))
            val lit = (exp(-spread * spread) * (.55f + .45f * sin((y - shore) * 150f + sin(x * 21f) * 1.6f))).coerceIn(0f, 1f)
            sea = mix(sea, if (evening) EVE_LIT else DAY_LIT, lit * if (evening) .62f else .34f)
            k = mix(k, sea, smooth(-.8f, .8f, (y - shore) * h))
        }
        out[0] += k[0]
        out[1] += k[1]
        out[2] += k[2]
    }

    private fun paintSky(w: Int, h: Int, up: Boolean): Bitmap {
        val rib = max(9f, w / 24f)
        val dots = IntArray(w * h)
        val hands = 4
        (0 until hands).map { hand -> thread { paintRows(hand * h / hands, (hand + 1) * h / hands, w, h, up, rib, dots) } }.forEach { it.join() }
        return Bitmap.createBitmap(dots, w, h, Bitmap.Config.ARGB_8888)
    }

    private fun paintRows(from: Int, to: Int, w: Int, h: Int, up: Boolean, rib: Float, dots: IntArray) {
        val sum = FloatArray(3)
        for (row in from until to) for (col in 0 until w) {
            val a = (col / rib) % 1f * 2f - 1f
            val bend = a * abs(a) * rib * 1.55f - a * rib * .45f
            sum.fill(0f)
            scene(col + bend - rib * .06f, row.toFloat(), w, h, up, sum)
            scene(col + bend + rib * .06f, row.toFloat(), w, h, up, sum)
            val shine = smooth(-.62f, -1f, a) * if (evening) .038f else .1f
            val shade = smooth(.55f, 1f, a) * .045f
            val v = sin(col * 12.98f + row * 78.23f) * 43758.547f
            val grain = (v - kotlin.math.floor(v) - .5f) / 170f
            fun part(i: Int) = ((sum[i] / 2f + shine - shade + grain).coerceIn(0f, 1f) * 255).toInt()
            dots[row * w + col] = Color.rgb(part(0), part(1), part(2))
        }
    }

    override fun setAlpha(alpha: Int) {}
    override fun setColorFilter(colorFilter: ColorFilter?) {}

    @Deprecated("Deprecated in Java")
    override fun getOpacity() = PixelFormat.OPAQUE

    private companion object {
        val done = HashMap<String, Bitmap>()
        val busy = HashSet<String>()
        val DAY_TOP = floatArrayOf(.9f, .97f, .96f)
        val DAY_LOW = floatArrayOf(.6f, .86f, .865f)
        val EVE_TOP = floatArrayOf(.035f, .15f, .2f)
        val EVE_LOW = floatArrayOf(.33f, .27f, .32f)
        val DAY_GLOW = floatArrayOf(1f, .86f, .56f)
        val EVE_GLOW = floatArrayOf(.98f, .47f, .27f)
        val SUN_TOP = floatArrayOf(1f, .73f, .2f)
        val SUN_LOW = floatArrayOf(1f, .37f, .19f)
        val DAY_SEA = floatArrayOf(.4f, .78f, .78f)
        val DAY_DEEP = floatArrayOf(.16f, .6f, .63f)
        val EVE_SEA = floatArrayOf(.05f, .27f, .32f)
        val EVE_DEEP = floatArrayOf(.02f, .12f, .16f)
        val DAY_LIT = floatArrayOf(1f, .8f, .5f)
        val EVE_LIT = floatArrayOf(1f, .5f, .28f)
    }
}
