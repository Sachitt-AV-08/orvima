package `in`.orvima.daemon

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.PixelCopy
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.view.WindowManager
import android.view.WindowManager.LayoutParams
import android.view.inputmethod.InputMethodManager
import kotlin.concurrent.thread
import kotlin.math.hypot

/**
 * Orvima's screen falls into the small black hole when it opens something by itself, without the permission to press
 * things. Over the next app if Orvima may show over other apps, and otherwise on its own screen just before leaving.
 */
object Leaving {
    private val main = Handler(Looper.getMainLooper())
    private var busy = false

    private var sitting: View? = null

    /** The home screen, which the app falls away to reveal before the next one opens. */
    private fun home(from: Activity) = try {
        from.startActivity(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
    }

    /**
     * [open] always runs, once, on the main thread: at once if there is nothing to show. [landed] runs once after it.
     * Without a [landed] of its own the sun stays, over the app that opened, until Orvima is back.
     */
    fun by(from: Activity, landed: (() -> Unit)? = null, open: () -> Unit) {
        back()
        val screen = from.window.decorView
        val wanted = from.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getBoolean("hole_on", true)
        if (busy || !wanted || ValueAnimator.getDurationScale() == 0f || screen.width <= 0 || screen.height <= 0) {
            open()
            landed?.invoke()
            return
        }
        busy = true
        var opened = false
        fun once() {
            if (opened) return
            opened = true
            open()
            landed?.invoke() ?: sit(from)
        }
        // Whatever goes wrong with the picture, what was asked for still opens.
        main.postDelayed({
            once()
            busy = false // or every later one would open without it
        }, 6500)
        // The keyboard would lie over the hole.
        val keys = from.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        val typing = keys.hideSoftInputFromWindow(screen.windowToken, 0)
        main.postDelayed({ take(from, screen, { opened }, ::once) }, if (typing) 280 else 0)
    }

    private fun take(from: Activity, screen: View, opened: () -> Boolean, once: () -> Unit) {
        val shot = Bitmap.createBitmap(screen.width, screen.height, Bitmap.Config.ARGB_8888)
        try {
            PixelCopy.request(from.window, shot, { how ->
                thread {
                    // Kept by the graphics chip, so that no frame of the fall has to carry it there.
                    val quick = if (how == PixelCopy.SUCCESS) shot.quick() else null
                    main.post {
                        if (quick == null || from.isFinishing || opened() || !(fallOver(from, quick, once) || fallInside(from, quick, once))) {
                            busy = false
                            once()
                        }
                    }
                }
            }, main)
        } catch (_: IllegalArgumentException) {
            busy = false
            once()
        }
    }

    fun Bitmap.quick(): Bitmap = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) copy(Bitmap.Config.HARDWARE, false) ?: this else this

    private fun hole(context: Context, shot: Bitmap, there: () -> Boolean, shown: () -> Unit, landed: () -> Unit): HoleView {
        val size = context.dp(76f)
        return HoleView(context, shot, shot.width / 2f, shot.height - size / 2f - context.dp(64f), size * SunBall.RADIUS, there, shown, landed)
    }

    private fun fallOver(from: Activity, shot: Bitmap, open: () -> Unit): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O || !Settings.canDrawOverlays(from)) return false
        val app = from.applicationContext
        val windows = app.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        lateinit var view: HoleView
        lateinit var at: LayoutParams
        view = hole(app, shot, { !OrvimaAccessibilityService.appInFront }, {
            home(from)
            still(from, 0, 0)
        }) {
            open()
            at.flags = at.flags or LayoutParams.FLAG_NOT_TOUCHABLE
            windows.updateViewLayout(view, at)
            view.animate().alpha(0f).setStartDelay(150).setDuration(250).withEndAction {
                windows.removeView(view)
                busy = false
            }.start()
        }
        at = LayoutParams(
            LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT, LayoutParams.TYPE_APPLICATION_OVERLAY,
            // Android makes a layer see-through when touches pass it. So it holds them for the two seconds that it is there.
            LayoutParams.FLAG_NOT_FOCUSABLE or LayoutParams.FLAG_LAYOUT_IN_SCREEN or LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT,
        ).apply {
            title = "Orvima makes room"
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) layoutInDisplayCutoutMode = LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        return try {
            windows.addView(view, at)
            true
        } catch (_: RuntimeException) {
            false
        }
    }

    /** The phone's own way of changing apps would move under the picture. */
    @Suppress("DEPRECATION")
    private fun still(from: Activity, coming: Int, going: Int) = from.overridePendingTransition(coming, going)

    private fun fallInside(from: Activity, shot: Bitmap, open: () -> Unit): Boolean {
        val screen = from.window.decorView as? ViewGroup ?: return false
        lateinit var view: HoleView
        view = hole(from, shot, { true }, {}) {
            home(from)
            still(from, android.R.anim.fade_in, android.R.anim.fade_out)
            main.postDelayed(open, 450)
            // The next app needs a moment to cover it.
            main.postDelayed({
                screen.removeView(view)
                busy = false
            }, 900)
        }
        view.setBackgroundColor(OrvimaColors.BG)
        view.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        screen.addView(view, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        return true
    }

    /** The sun the hole became. Tap it to come back to Orvima, drag it out of the way, or hold it to send it off. */
    @SuppressLint("ClickableViewAccessibility")
    private fun sit(from: Activity) {
        val wanted = from.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getBoolean("sun_on", true)
        // With the permission to press things, the other sun is already there.
        if (!wanted || sitting != null || OrvimaAccessibilityService.instance != null || Build.VERSION.SDK_INT < Build.VERSION_CODES.O || !Settings.canDrawOverlays(from)) return
        val app = from.applicationContext
        val windows = app.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val size = app.dp(76f)
        val at = LayoutParams(
            size, size, LayoutParams.TYPE_APPLICATION_OVERLAY,
            LayoutParams.FLAG_NOT_FOCUSABLE or LayoutParams.FLAG_LAYOUT_IN_SCREEN or LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL
            y = app.dp(64f)
            title = "Orvima's sun"
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) fitInsetsTypes = 0 // from the screen's own edge, where the hole was
        }
        val ball = SunBall(app)
        ball.contentDescription = "Orvima. Tap to go back to it, hold to hide it."
        ball.setOnClickListener {
            app.packageManager.getLaunchIntentForPackage(app.packageName)?.let { app.startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            back()
        }
        ball.setOnLongClickListener {
            back()
            true
        }
        val slop = ViewConfiguration.get(app).scaledTouchSlop
        var downX = 0f
        var downY = 0f
        var startX = 0
        var startY = 0
        var moving = false
        ball.setOnTouchListener { view, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX
                    downY = e.rawY
                    startX = at.x
                    startY = at.y
                    moving = false
                }
                MotionEvent.ACTION_MOVE -> {
                    if (!moving && hypot(e.rawX - downX, e.rawY - downY) > slop) {
                        moving = true
                        view.cancelLongPress()
                        view.isPressed = false
                    }
                    if (moving && view.isAttachedToWindow) {
                        at.x = startX + (e.rawX - downX).toInt()
                        at.y = startY - (e.rawY - downY).toInt()
                        windows.updateViewLayout(view, at)
                    }
                }
            }
            moving
        }
        try {
            windows.addView(ball, at)
            sitting = ball
        } catch (_: RuntimeException) {
        }
    }

    /** Orvima is in front again, or something else shows its sun now. */
    fun back() {
        val ball = sitting ?: return
        sitting = null
        (ball.context.getSystemService(Context.WINDOW_SERVICE) as WindowManager).removeView(ball)
    }
}
