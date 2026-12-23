package `in`.orvima.daemon

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.Shader
import android.view.View
import android.view.animation.LinearInterpolator
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

enum class VoiceOrbState {
    IDLE,
    LISTENING,
    THINKING,
    SPEAKING,
}

class VoiceOrbView(context: Context) : View(context) {
    var orbState: VoiceOrbState = VoiceOrbState.IDLE
        set(value) {
            field = value
            invalidate()
        }

    private var phase = 0f
    private val ringPath = Path()

    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val wavePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
    }
    private val coreFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = OrvimaColors.SURFACE_LOW
    }
    private val coreStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
    }
    private val coreDotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = OrvimaColors.TEXT
    }

    private val animator = ValueAnimator.ofFloat(0f, (2.0 * PI).toFloat()).apply {
        duration = 3200L
        repeatCount = ValueAnimator.INFINITE
        interpolator = LinearInterpolator()
        addUpdateListener {
            val speed = when (orbState) {
                VoiceOrbState.IDLE -> 0.025f
                VoiceOrbState.LISTENING -> 0.045f
                VoiceOrbState.THINKING -> 0.075f
                VoiceOrbState.SPEAKING -> 0.06f
            }
            phase += speed
            invalidate()
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (!animator.isStarted) animator.start()
    }

    override fun onDetachedFromWindow() {
        animator.cancel()
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        val cx = w / 2f
        val cy = h / 2f
        val s = minOf(w, h)

        val (ringColor, ampFactor, haloAlpha) = when (orbState) {
            VoiceOrbState.IDLE -> Triple(OrvimaColors.ACCENT, 0.015f, 40)
            VoiceOrbState.LISTENING -> Triple(OrvimaColors.ACCENT, 0.042f, 64)
            VoiceOrbState.THINKING -> Triple(Color.parseColor("#818CF8"), 0.022f, 56)
            VoiceOrbState.SPEAKING -> Triple(Color.parseColor("#38BDF8"), 0.058f, 76)
        }

        val haloRadius = s * 0.46f
        haloPaint.shader = RadialGradient(
            cx,
            cy,
            haloRadius,
            Color.argb(haloAlpha, Color.red(ringColor), Color.green(ringColor), Color.blue(ringColor)),
            Color.TRANSPARENT,
            Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(cx, cy, haloRadius, haloPaint)

        val amp = s * ampFactor
        val pts = 72
        for (layer in 0 until 3) {
            ringPath.reset()
            val baseR = s * (0.26f + layer * 0.045f)
            for (i in 0..pts) {
                val ang = (i.toFloat() / pts) * (2.0 * PI).toFloat()
                val wave = sin(ang * 3f + phase * (1f + layer * 0.35f)) * amp * 0.6f +
                    cos(ang * 5f - phase * 1.4f + layer) * amp * 0.4f
                val r = baseR + wave
                val px = cx + cos(ang) * r
                val py = cy + sin(ang) * r
                if (i == 0) ringPath.moveTo(px, py) else ringPath.lineTo(px, py)
            }
            ringPath.close()
            wavePaint.color = ringColor
            wavePaint.alpha = (185 - layer * 52).coerceAtLeast(35)
            wavePaint.strokeWidth = s * (0.009f - layer * 0.002f)
            canvas.drawPath(ringPath, wavePaint)
        }

        val coreR = s * 0.125f + sin(phase * 1.5f) * (s * 0.007f)
        canvas.drawCircle(cx, cy, coreR, coreFillPaint)
        coreStrokePaint.color = ringColor
        coreStrokePaint.strokeWidth = s * 0.022f
        canvas.drawCircle(cx, cy, coreR, coreStrokePaint)
        canvas.drawCircle(cx, cy, s * 0.032f, coreDotPaint)
    }
}
