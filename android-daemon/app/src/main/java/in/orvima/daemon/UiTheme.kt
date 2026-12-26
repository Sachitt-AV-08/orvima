package `in`.orvima.daemon

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.view.View

/** Day and evening. A screen picks one with [use] before it draws anything. */
object OrvimaColors {
    var BG = 0
        private set
    var SURFACE_LOW = 0
        private set
    var SURFACE = 0
        private set
    var SURFACE_HIGH = 0
        private set
    var HAIRLINE = 0
        private set
    var HAIRLINE_STRONG = 0
        private set
    var TEXT = 0
        private set
    var TEXT_2 = 0
        private set
    var TEXT_3 = 0
        private set
    var ACCENT = 0
        private set
    var KEY = 0
        private set
    var ON_KEY = 0
        private set
    var ACCENT_2 = 0
        private set
    var ACCENT_TONAL = 0
        private set
    var OK = 0
        private set
    var OK_TONAL = 0
        private set
    var DANGER = 0
        private set
    var ON_DANGER = 0
        private set
    var DANGER_TONAL = 0
        private set

    val SUN = Color.parseColor("#FF7F45")
    val ON_SUN = Color.parseColor("#260B01")

    init {
        use(false)
    }

    fun use(evening: Boolean) {
        fun pick(day: String, eve: String) = Color.parseColor(if (evening) eve else day)
        BG = pick("#BFE6E4", "#0B2A33")
        SURFACE_LOW = pick("#B3FFFFFF", "#9E0A2C36")
        SURFACE = pick("#D9FFFFFF", "#C70F3742")
        SURFACE_HIGH = pick("#06282C", "#1C4E58")
        HAIRLINE = pick("#73FFFFFF", "#29FFFFFF")
        HAIRLINE_STRONG = pick("#40063A40", "#47FFFFFF")
        TEXT = pick("#06282C", "#EEFAF7")
        TEXT_2 = pick("#143A3E", "#CBE2E1")
        TEXT_3 = pick("#2A4E52", "#AECBCA")
        ACCENT = pick("#0E7C86", "#6FD0D0")
        KEY = pick("#06282C", "#EEFAF7")
        ON_KEY = pick("#EEFAF7", "#06282C")
        ACCENT_2 = pick("#0A5F68", "#8FE0DC")
        ACCENT_TONAL = pick("#1F06282C", "#26FFFFFF")
        OK = pick("#0B6B52", "#6FE0BE")
        OK_TONAL = pick("#2612876C", "#335FD6B4")
        DANGER = pick("#A82C0E", "#FF9D85")
        ON_DANGER = pick("#FFFFFF", "#3A0C00")
        DANGER_TONAL = pick("#26B83212", "#33FF7A5C")
    }
}

private val faces = HashMap<Int, android.graphics.Typeface>()

/** Orvima's own type, by weight: 400, 500 or 600. */
fun Context.face(weight: Int): android.graphics.Typeface = faces.getOrPut(weight) {
    try {
        resources.getFont(
            when (weight) {
                600 -> R.font.geologica_semibold
                500 -> R.font.geologica_medium
                else -> R.font.geologica_regular
            },
        )
    } catch (_: Exception) {
        if (weight >= 600) android.graphics.Typeface.DEFAULT_BOLD else android.graphics.Typeface.DEFAULT
    }
}

fun Context.dp(value: Float): Int = (value * resources.displayMetrics.density).toInt()
fun Context.dpF(value: Float): Float = value * resources.displayMetrics.density

fun Context.roundedBox(
    fillColor: Int,
    strokeColor: Int = Color.TRANSPARENT,
    radiusDp: Float = 18f,
    strokeDp: Float = 1f,
): Drawable {
    if (fillColor == OrvimaColors.SURFACE || fillColor == OrvimaColors.SURFACE_LOW) {
        (this as? UnderSky)?.sky?.pane(this, radiusDp, radiusDp, fillColor == OrvimaColors.SURFACE_LOW)?.let { return it }
    }
    return GradientDrawable().apply {
        setColor(fillColor)
        if (strokeColor != Color.TRANSPARENT) {
            setStroke(dp(strokeDp).coerceAtLeast(1), strokeColor)
        }
        cornerRadius = dpF(radiusDp)
    }
}

fun Context.groupedRowBox(
    index: Int,
    total: Int,
    fillColor: Int = OrvimaColors.SURFACE_LOW,
    strokeColor: Int = OrvimaColors.HAIRLINE,
): Drawable {
    (this as? UnderSky)?.sky?.pane(this, if (index == 0) 20f else 6f, if (index == total - 1) 20f else 6f, true)?.let { return it }
    val outer = dpF(20f)
    val inner = dpF(6f)
    val top = if (index == 0) outer else inner
    val bot = if (index == total - 1) outer else inner
    return GradientDrawable().apply {
        setColor(fillColor)
        setStroke(dp(1f).coerceAtLeast(1), strokeColor)
        cornerRadii = floatArrayOf(top, top, top, top, bot, bot, bot, bot)
    }
}

/** The logo: a ring with the sun in its gap. */
class OrvimaMarkView(context: Context) : View(context) {
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#FF7440") }

    override fun onDraw(canvas: Canvas) {
        val k = minOf(width, height) / 64f
        ring.color = OrvimaColors.TEXT
        ring.strokeWidth = 10.3f * k
        canvas.drawArc(7f * k, 7f * k, 57f * k, 57f * k, -5f, 280f, false, ring)
        canvas.drawCircle(49.7f * k, 14.3f * k, 7.7f * k, dot)
    }
}

class VectorIconView(
    context: Context,
    kind: String,
    initialColor: Int = OrvimaColors.TEXT_2,
) : View(context) {
    var kind = kind
        set(value) {
            if (field == value) return
            field = value
            invalidate()
        }
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        color = initialColor
    }
    private val path = Path()
    private val rect = RectF()

    var iconColor: Int = initialColor
        set(value) {
            field = value
            strokePaint.color = value
            invalidate()
        }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        val s = minOf(w, h)
        val ox = (w - s) / 2f
        val oy = (h - s) / 2f
        strokePaint.strokeWidth = s * 0.09f

        fun x(v: Float) = ox + (v / 24f) * s
        fun y(v: Float) = oy + (v / 24f) * s

        when (kind) {
            "chat" -> {
                path.reset()
                path.moveTo(x(21f), y(15f))
                path.lineTo(x(21f), y(5f))
                path.quadTo(x(21f), y(3f), x(19f), y(3f))
                path.lineTo(x(5f), y(3f))
                path.quadTo(x(3f), y(3f), x(3f), y(5f))
                path.lineTo(x(3f), y(21f))
                path.lineTo(x(7f), y(17f))
                path.lineTo(x(19f), y(17f))
                path.quadTo(x(21f), y(17f), x(21f), y(15f))
                canvas.drawPath(path, strokePaint)
            }
            "voice" -> {
                canvas.drawLine(x(4f), y(10f), x(4f), y(14f), strokePaint)
                canvas.drawLine(x(9f), y(6f), x(9f), y(18f), strokePaint)
                canvas.drawLine(x(14f), y(4f), x(14f), y(20f), strokePaint)
                canvas.drawLine(x(19f), y(8f), x(19f), y(16f), strokePaint)
            }
            "phone" -> {
                rect.set(x(6f), y(2.5f), x(18f), y(21.5f))
                canvas.drawRoundRect(rect, s * 0.10f, s * 0.10f, strokePaint)
                canvas.drawPoint(x(12f), y(18f), strokePaint)
            }
            "settings" -> {
                canvas.drawCircle(x(12f), y(12f), s * 0.15f, strokePaint)
                for (i in 0 until 8) {
                    val ang = Math.toRadians(i * 45.0)
                    val r1 = s * 0.28f
                    val r2 = s * 0.38f
                    canvas.drawLine(
                        x(12f) + (Math.cos(ang) * r1).toFloat(),
                        y(12f) + (Math.sin(ang) * r1).toFloat(),
                        x(12f) + (Math.cos(ang) * r2).toFloat(),
                        y(12f) + (Math.sin(ang) * r2).toFloat(),
                        strokePaint,
                    )
                }
            }
            "music" -> {
                path.reset()
                path.moveTo(x(9f), y(18f))
                path.lineTo(x(9f), y(5.5f))
                path.lineTo(x(20f), y(3.5f))
                path.lineTo(x(20f), y(16f))
                canvas.drawPath(path, strokePaint)
                canvas.drawCircle(x(6.2f), y(18f), s * .115f, strokePaint)
                canvas.drawCircle(x(17.2f), y(16f), s * .115f, strokePaint)
            }
            "heart", "hearton" -> {
                path.reset()
                path.moveTo(x(12f), y(20.5f))
                path.cubicTo(x(4f), y(15f), x(2.5f), y(11f), x(3.2f), y(8f))
                path.cubicTo(x(4.2f), y(3.8f), x(9.8f), y(3f), x(12f), y(7.2f))
                path.cubicTo(x(14.2f), y(3f), x(19.8f), y(3.8f), x(20.8f), y(8f))
                path.cubicTo(x(21.5f), y(11f), x(20f), y(15f), x(12f), y(20.5f))
                path.close()
                if (kind == "hearton") strokePaint.style = Paint.Style.FILL_AND_STROKE
                canvas.drawPath(path, strokePaint)
                strokePaint.style = Paint.Style.STROKE
            }
            "play", "pause", "skip", "before" -> {
                strokePaint.style = Paint.Style.FILL_AND_STROKE
                path.reset()
                when (kind) {
                    "pause" -> {
                        path.addRect(x(7f), y(5.5f), x(9f), y(18.5f), Path.Direction.CW)
                        path.addRect(x(15f), y(5.5f), x(17f), y(18.5f), Path.Direction.CW)
                    }
                    "play" -> {
                        path.moveTo(x(8f), y(5f))
                        path.lineTo(x(19f), y(12f))
                        path.lineTo(x(8f), y(19f))
                        path.close()
                    }
                    else -> {
                        val left = kind == "before"
                        fun side(v: Float) = x(if (left) 24f - v else v)
                        path.moveTo(side(6f), y(6f))
                        path.lineTo(side(15f), y(12f))
                        path.lineTo(side(6f), y(18f))
                        path.close()
                        path.moveTo(side(18.5f), y(6f))
                        path.lineTo(side(18.5f), y(18f))
                    }
                }
                canvas.drawPath(path, strokePaint)
                strokePaint.style = Paint.Style.STROKE
            }
            "plus" -> {
                canvas.drawLine(x(12f), y(5f), x(12f), y(19f), strokePaint)
                canvas.drawLine(x(5f), y(12f), x(19f), y(12f), strokePaint)
            }
            "send" -> {
                canvas.drawLine(x(12f), y(19f), x(12f), y(5f), strokePaint)
                canvas.drawLine(x(6f), y(11f), x(12f), y(5f), strokePaint)
                canvas.drawLine(x(18f), y(11f), x(12f), y(5f), strokePaint)
            }
            "back", "next" -> {
                val far = if (kind == "back") 9f else 15f
                path.reset()
                path.moveTo(x(24f - far), y(5f))
                path.lineTo(x(far), y(12f))
                path.lineTo(x(24f - far), y(19f))
                canvas.drawPath(path, strokePaint)
            }
            "check" -> {
                path.reset()
                path.moveTo(x(5f), y(12.5f))
                path.lineTo(x(10f), y(17.5f))
                path.lineTo(x(19f), y(7f))
                canvas.drawPath(path, strokePaint)
            }
            "moon" -> {
                path.reset()
                path.moveTo(x(13.5f), y(3.2f))
                path.cubicTo(x(1f), y(2.5f), x(0f), y(20.5f), x(12f), y(20.8f))
                path.cubicTo(x(16.5f), y(20.8f), x(19.6f), y(18.4f), x(20.6f), y(15.2f))
                path.cubicTo(x(13f), y(17f), x(8.6f), y(9.5f), x(13.5f), y(3.2f))
                path.close()
                canvas.drawPath(path, strokePaint)
            }
            "mic", "micoff" -> {
                rect.set(x(9f), y(3f), x(15f), y(13f))
                canvas.drawRoundRect(rect, s * 0.13f, s * 0.13f, strokePaint)
                rect.set(x(6f), y(7f), x(18f), y(16.5f))
                canvas.drawArc(rect, 0f, 180f, false, strokePaint)
                canvas.drawLine(x(12f), y(16.5f), x(12f), y(21f), strokePaint)
                if (kind == "micoff") canvas.drawLine(x(4f), y(3f), x(20f), y(21f), strokePaint)
            }
            "pen" -> {
                path.reset()
                path.moveTo(x(4f), y(20f))
                path.lineTo(x(5.2f), y(15.2f))
                path.lineTo(x(16.2f), y(4.2f))
                path.lineTo(x(19.8f), y(7.8f))
                path.lineTo(x(8.8f), y(18.8f))
                path.close()
                canvas.drawPath(path, strokePaint)
            }
            "board" -> {
                rect.set(x(3f), y(4f), x(21f), y(16.5f))
                canvas.drawRoundRect(rect, s * 0.10f, s * 0.10f, strokePaint)
                canvas.drawLine(x(9f), y(16.5f), x(7f), y(21f), strokePaint)
                canvas.drawLine(x(15f), y(16.5f), x(17f), y(21f), strokePaint)
            }
            "ask" -> {
                canvas.drawCircle(x(12f), y(12f), s * 0.375f, strokePaint)
                path.reset()
                path.moveTo(x(9.4f), y(9.8f))
                path.cubicTo(x(9.6f), y(6.4f), x(14.8f), y(6.6f), x(14.6f), y(9.8f))
                path.cubicTo(x(14.5f), y(11.8f), x(12f), y(11.8f), x(12f), y(13.6f))
                canvas.drawPath(path, strokePaint)
                canvas.drawPoint(x(12f), y(16.9f), strokePaint)
            }
            "undo" -> {
                path.reset()
                path.moveTo(x(8f), y(5f))
                path.lineTo(x(4f), y(9f))
                path.lineTo(x(8f), y(13f))
                path.moveTo(x(4f), y(9f))
                path.lineTo(x(14f), y(9f))
                path.cubicTo(x(21.5f), y(9f), x(21.5f), y(19f), x(14f), y(19f))
                path.lineTo(x(10f), y(19f))
                canvas.drawPath(path, strokePaint)
            }
            "bin" -> {
                canvas.drawLine(x(4f), y(7f), x(20f), y(7f), strokePaint)
                path.reset()
                path.moveTo(x(9f), y(7f))
                path.lineTo(x(9f), y(4f))
                path.lineTo(x(15f), y(4f))
                path.lineTo(x(15f), y(7f))
                path.moveTo(x(6f), y(7f))
                path.lineTo(x(7f), y(20f))
                path.lineTo(x(17f), y(20f))
                path.lineTo(x(18f), y(7f))
                canvas.drawPath(path, strokePaint)
            }
            "find" -> {
                canvas.drawCircle(x(10.5f), y(10.5f), s * .27f, strokePaint)
                canvas.drawLine(x(15.5f), y(15.5f), x(20.5f), y(20.5f), strokePaint)
            }
            "queue" -> {
                canvas.drawLine(x(3.5f), y(6f), x(20.5f), y(6f), strokePaint)
                canvas.drawLine(x(3.5f), y(12f), x(12f), y(12f), strokePaint)
                canvas.drawLine(x(3.5f), y(18f), x(12f), y(18f), strokePaint)
                path.reset()
                path.moveTo(x(17.5f), y(10.5f))
                path.lineTo(x(17.5f), y(19.5f))
                path.moveTo(x(14.5f), y(16.5f))
                path.lineTo(x(17.5f), y(19.5f))
                path.lineTo(x(20.5f), y(16.5f))
                canvas.drawPath(path, strokePaint)
            }
            "close" -> {
                canvas.drawLine(x(6f), y(6f), x(18f), y(18f), strokePaint)
                canvas.drawLine(x(18f), y(6f), x(6f), y(18f), strokePaint)
            }
            "down" -> {
                path.reset()
                path.moveTo(x(5f), y(9f))
                path.lineTo(x(12f), y(16f))
                path.lineTo(x(19f), y(9f))
                canvas.drawPath(path, strokePaint)
            }
            "sun" -> {
                canvas.drawCircle(x(12f), y(12f), s * 0.19f, strokePaint)
                for (i in 0 until 8) {
                    val a = Math.toRadians(i * 45.0)
                    canvas.drawLine(
                        x(12f + 8f * Math.cos(a).toFloat()), y(12f + 8f * Math.sin(a).toFloat()),
                        x(12f + 10f * Math.cos(a).toFloat()), y(12f + 10f * Math.sin(a).toFloat()), strokePaint,
                    )
                }
            }
            "bell" -> {
                path.reset()
                path.moveTo(x(5f), y(17f))
                path.lineTo(x(19f), y(17f))
                path.cubicTo(x(16.5f), y(14.5f), x(17.5f), y(12f), x(17f), y(9f))
                path.cubicTo(x(16f), y(3f), x(8f), y(3f), x(7f), y(9f))
                path.cubicTo(x(6.5f), y(12f), x(7.5f), y(14.5f), x(5f), y(17f))
                canvas.drawPath(path, strokePaint)
                canvas.drawLine(x(10.5f), y(20.5f), x(13.5f), y(20.5f), strokePaint)
            }
            "hangup" -> {
                path.reset()
                path.moveTo(x(4f), y(15f))
                path.quadTo(x(12f), y(8f), x(20f), y(15f))
                canvas.drawPath(path, strokePaint)
            }
        }
    }
}
