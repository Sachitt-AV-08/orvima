package `in`.orvima.daemon

import android.animation.ValueAnimator
import android.app.Activity
import android.content.Context
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.PixelCopy
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.WindowManager.LayoutParams
import android.view.inputmethod.InputMethodManager
import kotlin.concurrent.thread

/**
 * Orvima's screen falls into the small black hole when it opens something by itself, without the permission to press
 * things. Over the next app if Orvima may show over other apps, and otherwise on its own screen just before leaving.
 */
object Leaving {
    private val main = Handler(Looper.getMainLooper())
    private var busy = false

    /** [open] always runs, once, on the main thread: at once if there is nothing to show. */
    fun by(from: Activity, open: () -> Unit) {
        val screen = from.window.decorView
        val wanted = from.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getBoolean("hole_on", true)
        if (busy || !wanted || ValueAnimator.getDurationScale() == 0f || screen.width <= 0 || screen.height <= 0) return open()
        busy = true
        var opened = false
        fun once() {
            if (opened) return
            opened = true
            open()
        }
        // Whatever goes wrong with the picture, what was asked for still opens.
        main.postDelayed({ once() }, 3500)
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
            open()
            still(from, 0, 0)
        }) {
            at.flags = at.flags or LayoutParams.FLAG_NOT_TOUCHABLE
            windows.updateViewLayout(view, at)
            view.animate().alpha(0f).setStartDelay(500).setDuration(400).withEndAction {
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
            open()
            still(from, android.R.anim.fade_in, android.R.anim.fade_out)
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
}
