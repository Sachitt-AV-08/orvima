package `in`.orvima.daemon

import android.app.Activity
import android.os.Build
import android.view.View
import android.view.ViewGroup
import android.view.ViewTreeObserver
import android.view.WindowInsets
import android.view.WindowInsetsAnimation
import androidx.annotation.RequiresApi

/** How things come onto a screen: the same few ways everywhere. All of it goes through [Movement], so it can be switched off. */
object Arrive {
    private val playing = HashMap<View, Play>()

    /** Runs [step] on [view], after ending whatever still moved it. Ends with the view exactly in its place. */
    private fun move(view: View, ms: Float, wait: Float = 0f, step: (Float) -> Unit) {
        playing[view]?.finish()
        val all = ms + wait
        keep(view, Movement.play(view.context, all, { settle(view) }) { step(((it * all - wait) / ms).coerceIn(0f, 1f)) })
    }

    private fun keep(view: View, play: Play) {
        if (!play.over) playing[view] = play
    }

    private fun settle(view: View) {
        playing.remove(view) // it holds the view
        view.translationX = 0f
        view.translationY = 0f
        view.scaleX = 1f
        view.scaleY = 1f
        view.alpha = 1f
        view.setLayerType(View.LAYER_TYPE_NONE, null)
        (view.context as? UnderSky)?.sky?.look()
    }

    /** Fades in from a little to one side and below. While it does, the graphics chip only moves a ready picture of it. */
    fun come(view: View, sideDp: Float = 0f, belowDp: Float = 14f, wait: Float = 0f, ms: Float = MoveLogic.RISE_MS) {
        if (!Movement.on(view.context)) return
        view.setLayerType(View.LAYER_TYPE_HARDWARE, null)
        val side = view.context.dpF(sideDp)
        val below = view.context.dpF(belowDp)
        move(view, ms, wait) {
            val f = MoveLogic.out(it)
            view.translationX = side * (1f - f)
            view.translationY = below * (1f - f)
            view.alpha = (it * 2.4f).coerceAtMost(1f)
        }
    }

    /** What is in [group] comes in one after the other. What lies below the screen is simply there. */
    fun row(group: ViewGroup, sideDp: Float = 0f, belowDp: Float = 22f, first: Float = 0f) {
        if (!Movement.on(group.context)) return
        soon(group) {
            val high = group.rootView.height
            val at = IntArray(2)
            var n = 0
            for (i in 0 until group.childCount) {
                val child = group.getChildAt(i)
                if (child.visibility != View.VISIBLE || child.height == 0) continue
                child.getLocationInWindow(at)
                if (at[1] > high || n >= MOST) break
                if (at[1] + child.height > 0) come(child, sideDp, belowDp, first + MoveLogic.after(n++))
            }
        }
    }

    /** A small jump, for a button or an icon that has just been chosen or has just appeared. */
    fun pop(view: View, from: Float = .7f) {
        if (!Movement.on(view.context)) return
        move(view, MoveLogic.SLIDE_MS) {
            view.scaleX = from + (1f - from) * MoveLogic.spring(it)
            view.scaleY = view.scaleX
        }
    }

    /** Fades [view] up and away, and then does [then], which has to run whatever happens. */
    fun leave(view: View, then: () -> Unit) {
        if (!Movement.on(view.context) || !view.isShown) return then()
        playing[view]?.finish()
        view.setLayerType(View.LAYER_TYPE_HARDWARE, null)
        keep(view, Movement.play(view.context, MoveLogic.CLOSE_MS, {
            settle(view)
            then()
        }) {
            view.alpha = 1f - it
            view.translationY = -view.context.dpF(18f) * it * it
        })
    }

    /** Runs [then] once the new places are known, just before they are first drawn. */
    private fun soon(view: View, then: () -> Unit) {
        view.viewTreeObserver.addOnPreDrawListener(object : ViewTreeObserver.OnPreDrawListener {
            override fun onPreDraw(): Boolean {
                val now = view.viewTreeObserver
                if (now.isAlive) now.removeOnPreDrawListener(this)
                then()
                return true
            }
        })
    }

    /** The screen goes up and down together with the keyboard, rather than jump to where it will be. */
    fun withKeyboard(root: View, movers: List<View>) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) root.setWindowInsetsAnimationCallback(Glide(root, movers))
    }

    @RequiresApi(Build.VERSION_CODES.R)
    private class Glide(private val root: View, private val movers: List<View>) : WindowInsetsAnimation.Callback(DISPATCH_MODE_STOP) {
        private var was = 0
        private var gap = 0f

        private fun low() = root.height - root.paddingBottom

        override fun onPrepare(animation: WindowInsetsAnimation) {
            was = low()
        }

        override fun onStart(animation: WindowInsetsAnimation, bounds: WindowInsetsAnimation.Bounds): WindowInsetsAnimation.Bounds {
            gap = if (Movement.on(root.context)) (was - low()).toFloat() else 0f
            return bounds
        }

        override fun onProgress(insets: WindowInsets, running: MutableList<WindowInsetsAnimation>): WindowInsets {
            val keys = running.firstOrNull { it.typeMask and WindowInsets.Type.ime() != 0 } ?: return insets
            movers.forEach { it.translationY = gap * (1f - keys.interpolatedFraction) }
            return insets
        }

        override fun onEnd(animation: WindowInsetsAnimation) {
            movers.forEach { it.translationY = 0f }
            (root.context as? UnderSky)?.sky?.look()
        }
    }

    /** With movement off in Orvima, its screens change at once, whatever the phone does. */
    @Suppress("DEPRECATION")
    fun quietly(screen: Activity) {
        if (Movement.on(screen)) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            screen.overrideActivityTransition(Activity.OVERRIDE_TRANSITION_OPEN, 0, 0)
            screen.overrideActivityTransition(Activity.OVERRIDE_TRANSITION_CLOSE, 0, 0)
        } else {
            screen.overridePendingTransition(0, 0)
        }
    }

    /** The sign that Android shows while Orvima starts grows and clears, and the screen is behind it. */
    fun fromStart(screen: Activity) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || !Movement.on(screen)) return
        screen.splashScreen.setOnExitAnimationListener { start ->
            Movement.play(screen, MoveLogic.OPEN_MS, { start.remove() }) {
                start.alpha = 1f - MoveLogic.ease(.1f, 1f, it)
                start.iconView?.apply {
                    scaleX = 1f + .5f * it * it
                    scaleY = scaleX
                }
            }
        }
    }

    private const val MOST = 9
}

/** Shows or hides it. What has just appeared comes in, and what was there already stays as it is. */
fun View.shown(yes: Boolean, belowDp: Float = 14f) {
    val new = yes && visibility != View.VISIBLE
    visibility = if (yes) View.VISIBLE else View.GONE
    if (new && (parent as? View)?.isLaidOut == true) Arrive.come(this, belowDp = belowDp)
}
