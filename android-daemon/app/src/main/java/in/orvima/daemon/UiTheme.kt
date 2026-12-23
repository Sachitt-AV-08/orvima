package `in`.orvima.daemon

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.drawable.GradientDrawable
import android.view.View

object OrvimaColors {
    val BG = Color.parseColor("#0B0D12")
    val SURFACE_LOW = Color.parseColor("#12151E")
    val SURFACE = Color.parseColor("#181C27")
    val SURFACE_HIGH = Color.parseColor("#212636")
    val HAIRLINE = Color.parseColor("#17FFFFFF")
    val HAIRLINE_STRONG = Color.parseColor("#26FFFFFF")
    val TEXT = Color.parseColor("#F4F6FB")
    val TEXT_2 = Color.parseColor("#B0B9CC")
    val TEXT_3 = Color.parseColor("#8D96AD")
    val ACCENT = Color.parseColor("#3B82F6")
    val ACCENT_PRIMARY = Color.parseColor("#2563EB")
    val ACCENT_2 = Color.parseColor("#60A5FA")
    val ACCENT_TONAL = Color.parseColor("#293B82F6")
    val OK = Color.parseColor("#22C55E")
    val OK_TONAL = Color.parseColor("#2422C55E")
    val WARN = Color.parseColor("#F59E0B")
    val WARN_STROKE = Color.parseColor("#59F59E0B")
    val DANGER = Color.parseColor("#EF4444")
    val DANGER_TONAL = Color.parseColor("#29EF4444")
}

fun Context.dp(value: Float): Int = (value * resources.displayMetrics.density).toInt()
fun Context.dpF(value: Float): Float = value * resources.displayMetrics.density

fun Context.roundedBox(
    fillColor: Int,
    strokeColor: Int = Color.TRANSPARENT,
    radiusDp: Float = 18f,
    strokeDp: Float = 1f,
): GradientDrawable {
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
): GradientDrawable {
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

class OrvimaMarkView(context: Context) : View(context) {
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = OrvimaColors.ACCENT
    }
    private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = OrvimaColors.TEXT
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val cx = width / 2f
        val cy = height / 2f
        val r = minOf(width, height) * 0.34f
        ringPaint.strokeWidth = minOf(width, height) * 0.14f
        canvas.drawCircle(cx, cy, r, ringPaint)
        canvas.drawCircle(cx, cy, minOf(width, height) * 0.12f, dotPaint)
    }
}

class VectorIconView(
    context: Context,
    private val kind: String,
    initialColor: Int = OrvimaColors.TEXT_2,
) : View(context) {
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
            "plus" -> {
                canvas.drawLine(x(12f), y(5f), x(12f), y(19f), strokePaint)
                canvas.drawLine(x(5f), y(12f), x(19f), y(12f), strokePaint)
            }
            "send" -> {
                canvas.drawLine(x(12f), y(19f), x(12f), y(5f), strokePaint)
                canvas.drawLine(x(6f), y(11f), x(12f), y(5f), strokePaint)
                canvas.drawLine(x(18f), y(11f), x(12f), y(5f), strokePaint)
            }
            "mic" -> {
                rect.set(x(9f), y(3f), x(15f), y(13f))
                canvas.drawRoundRect(rect, s * 0.13f, s * 0.13f, strokePaint)
                rect.set(x(6f), y(7f), x(18f), y(16.5f))
                canvas.drawArc(rect, 0f, 180f, false, strokePaint)
                canvas.drawLine(x(12f), y(16.5f), x(12f), y(21f), strokePaint)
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
