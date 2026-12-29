package `in`.orvima.daemon

import android.app.Activity
import android.graphics.Color
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import okhttp3.OkHttpClient

/** The line that fetches the voice made on this phone, once, and turns it on and off. */
object VoiceRow {
    fun make(activity: Activity, client: OkHttpClient): View = with(activity) {
        fun words(size: Float, color: Int, weight: Int = 400) = TextView(this).apply {
            textSize = size
            typeface = face(weight)
            setTextColor(color)
        }
        val why = words(15f, OrvimaColors.TEXT_2)
        val mark = words(15f, OrvimaColors.ON_KEY, 500).apply { setPadding(dp(12f), dp(6f), dp(12f), dp(6f)) }
        fun show() {
            val here = OwnVoice.ready(this)
            val coming = OwnVoice.coming
            val on = here && OwnVoice.wanted(this)
            mark.text = if (on) "On" else if (here) "Off" else if (coming >= 0) "$coming%" else "Get it"
            mark.setTextColor(if (on) OrvimaColors.OK else if (here) OrvimaColors.TEXT else OrvimaColors.ON_KEY)
            mark.background = roundedBox(if (on) OrvimaColors.OK_TONAL else if (here) OrvimaColors.SURFACE_LOW else OrvimaColors.KEY, Color.TRANSPARENT, 999f)
            why.text = when {
                here -> "Deeper, made on this phone. It starts a few seconds later"
                coming >= 0 -> "Fetching it. You can go on"
                OwnVoice.problem.isNotEmpty() -> OwnVoice.problem
                else -> "Deeper, for English and Hindi. 145 MB, once. It starts a few seconds later"
            }
        }
        val row = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(62f)
            setPadding(0, dp(8f), 0, dp(8f))
            addView(LinearLayout(activity).apply {
                orientation = LinearLayout.VERTICAL
                addView(words(18f, OrvimaColors.TEXT, 500).apply { text = "Studio voice" })
                addView(why)
            }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(mark)
        }
        val tick = object : Runnable {
            override fun run() {
                show()
                if (OwnVoice.coming >= 0) row.postDelayed(this, 400)
            }
        }
        row.setOnClickListener {
            if (OwnVoice.ready(this)) OwnVoice.want(this, !OwnVoice.wanted(this)) else {
                OwnVoice.want(this, true)
                OwnVoice.fetch(this, client)
            }
            tick.run()
        }
        row.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(v: View) = tick.run()
            override fun onViewDetachedFromWindow(v: View) = row.removeCallbacks(tick).let {}
        })
        show()
        row
    }
}
