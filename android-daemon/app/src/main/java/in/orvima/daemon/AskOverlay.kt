package `in`.orvima.daemon

import android.accessibilityservice.AccessibilityService
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.Shader
import android.graphics.drawable.GradientDrawable
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Orvima's sun, with a ring that runs down while it waits for an answer. */
class SunView(context: Context, private val waitMs: Long) : View(context) {
    private val began = SystemClock.elapsedRealtime()
    private val disc = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = Color.WHITE
        strokeWidth = context.dpF(3f)
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        disc.shader = LinearGradient(
            0f, 0f, 0f, h.toFloat(),
            intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")),
            null, Shader.TileMode.CLAMP,
        )
    }

    override fun onDraw(canvas: Canvas) {
        val edge = ring.strokeWidth
        val left = 1f - (SystemClock.elapsedRealtime() - began).toFloat() / waitMs
        canvas.drawCircle(width / 2f, height / 2f, width / 2f - edge * 2.2f, disc)
        canvas.drawArc(edge, edge, width - edge, height - edge, -90f, -360f * left.coerceIn(0f, 1f), false, ring)
        if (left > 0f) postInvalidateDelayed(100)
    }
}

/**
 * The question, over whatever app is open, so saying yes doesn't mean leaving the app the yes is about.
 * It is an accessibility overlay: the phone lets only a service the person turned on draw one. All of this
 * runs on the main thread.
 */
class AskOverlay(private val service: AccessibilityService) {
    private var panel: View? = null

    fun show(question: String, detail: String, waitMs: Long, onAnswer: (Boolean) -> Unit): Boolean {
        hide()
        val row = LinearLayout(service).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row.addView(SunView(service, waitMs), LinearLayout.LayoutParams(service.dp(46f), service.dp(46f)).apply { rightMargin = service.dp(14f) })
        val words = LinearLayout(service).apply { orientation = LinearLayout.VERTICAL }
        words.addView(TextView(service).apply {
            text = question
            textSize = 17f
            typeface = service.face(500)
            setTextColor(Color.parseColor("#EEFAF7"))
        })
        words.addView(TextView(service).apply {
            text = detail
            textSize = 15f
            typeface = service.face(400)
            setTextColor(Color.parseColor("#CBE2E1"))
        })
        row.addView(words, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        val box = LinearLayout(service).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(service.dp(18f), service.dp(16f), service.dp(18f), service.dp(16f))
            background = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(Color.parseColor("#FF0D3F47"), Color.parseColor("#FF062429")),
            ).apply {
                cornerRadius = service.dpF(26f)
                setStroke(service.dp(1f), Color.parseColor("#59FFFFFF"))
            }
            elevation = service.dpF(12f)
        }
        box.addView(row)
        val buttons = LinearLayout(service).apply { setPadding(0, service.dp(14f), 0, 0) }
        fun button(label: String, yes: Boolean) = Button(service).apply {
            text = label
            isAllCaps = false
            textSize = 17f
            typeface = service.face(500)
            stateListAnimator = null
            setTextColor(Color.parseColor(if (yes) "#06282C" else "#EEFAF7"))
            background = service.roundedBox(Color.parseColor(if (yes) "#FFFFFF" else "#33FFFFFF"), radiusDp = 16f)
            // Another app could draw over this and get someone to press yes without seeing the question.
            setOnTouchListener { _, e ->
                yes && e.flags and (MotionEvent.FLAG_WINDOW_IS_OBSCURED or MotionEvent.FLAG_WINDOW_IS_PARTIALLY_OBSCURED) != 0
            }
            setOnClickListener {
                hide()
                onAnswer(yes)
            }
        }
        buttons.addView(button("Not now", false), LinearLayout.LayoutParams(0, service.dp(50f), 1f).apply { rightMargin = service.dp(10f) })
        buttons.addView(button("Allow", true), LinearLayout.LayoutParams(0, service.dp(50f), 1f))
        box.addView(buttons)

        val place = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT,
        ).apply {
            // At the top, because the button being asked about is usually low on the screen.
            gravity = Gravity.TOP
            horizontalMargin = 0.03f
            y = service.dp(44f)
            title = "Orvima asks"
        }
        val frame = LinearLayout(service).apply {
            setPadding(service.dp(12f), 0, service.dp(12f), service.dp(16f))
            addView(box, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        }
        return try {
            (service.getSystemService(Context.WINDOW_SERVICE) as WindowManager).addView(frame, place)
            panel = frame
            // It opens softly but goes at once, so that what Orvima does next never lands on it.
            Movement.play(service, MoveLogic.OPEN_MS) {
                val open = MoveLogic.spring(it)
                box.alpha = open.coerceIn(0f, 1f)
                box.translationY = -service.dpF(18f) * (1f - open)
                box.scaleX = .96f + .04f * open
                box.scaleY = box.scaleX
            }
            true
        } catch (_: Exception) {
            false
        }
    }

    fun hide() {
        val old = panel ?: return
        panel = null
        try {
            (service.getSystemService(Context.WINDOW_SERVICE) as WindowManager).removeViewImmediate(old)
        } catch (_: Exception) {
        }
    }
}
