package `in`.orvima.daemon

import android.app.Activity
import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.drawable.RippleDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.text.SpannableStringBuilder
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * The call screen: ringing, then talking. The same screen reads out a report that was missed, opened from its
 * notification; nothing is ringing then, so it is not a call and plays like any other sound.
 */
class CallActivity : Activity(), UnderSky {
    override var sky: Sky? = null
        private set

    private val main = Handler(Looper.getMainLooper())
    private lateinit var orb: VoiceOrbView
    private lateinit var status: TextView
    private lateinit var cardSpace: FrameLayout
    private lateinit var report: TextView
    private lateinit var buttons: LinearLayout
    private var speaker: CallButton? = null
    private var repeat: CallButton? = null
    private var nearEar: PowerManager.WakeLock? = null

    /** What is drawn now, so the buttons are only rebuilt when the call moves on. */
    private var drawn = ""
    private var saved: TaskReport? = null
    private var player: ReportPlayer? = null

    private val clock = object : Runnable {
        override fun run() {
            render()
            main.postDelayed(this, 500L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        build()
        open(intent, again = savedInstanceState != null)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        open(intent, again = false)
    }

    private fun open(intent: Intent, again: Boolean) {
        val text = intent.getStringExtra(TEXT).orEmpty()
        when (intent.action) {
            READ, PLAY -> if (OrvimaCalls.current == null) {
                val id = intent.data?.schemeSpecificPart.orEmpty()
                overLockScreen(false)
                player?.release()
                saved = TaskReport(id, intent.getStringExtra(HEADLINE).orEmpty(), text)
                player = ReportPlayer(applicationContext, text, OrvimaCalls.soundFor(this, id), likeACall = false) {
                    main.post { render() }
                }
                OrvimaCalls.reportRead(this, id)
                if (intent.action == PLAY && !again) player?.play()
            }
            else -> {
                overLockScreen(true)
                player?.release()
                player = null
                saved = null
                if (intent.action == ANSWER) OrvimaCalls.answer(this)
            }
        }
        render()
    }

    /** A call shows over the lock screen like any call. A report opened later waits for the phone to be unlocked. */
    @Suppress("DEPRECATION")
    private fun overLockScreen(on: Boolean) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(on)
            setTurnScreenOn(on)
        } else {
            val flags = WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
            if (on) window.addFlags(flags) else window.clearFlags(flags)
        }
        if (!on) {
            val lock = getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
            if (lock.isKeyguardLocked) lock.requestDismissKeyguard(this, null)
        }
    }

    override fun onStart() {
        super.onStart()
        OrvimaAccessibilityService.screenOpened()
        OrvimaCalls.onChange = { render() }
        main.post(clock)
    }

    override fun onStop() {
        OrvimaCalls.onChange = null
        main.removeCallbacks(clock)
        holdNearEar(false)
        super.onStop()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
    }

    override fun onDestroy() {
        player?.release()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ drawing --

    private fun build() {
        OrvimaColors.use(true)
        sky = Sky(this, true).apply { set(.2f, sunUp = false) }
        fun line(size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
            textSize = size
            setTextColor(color)
            gravity = Gravity.CENTER
            if (bold) typeface = face(500)
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = sky!!.drawable
        }
        root.addView(line(28f, OrvimaColors.TEXT, bold = true).apply { text = "Orvima" })
        status = line(15f, OrvimaColors.TEXT_2).apply { setPadding(0, dp(4f), 0, 0) }
        root.addView(status)
        orb = VoiceOrbView(this)
        root.addView(orb)
        report = TextView(this).apply {
            textSize = 16f
            setTextColor(OrvimaColors.TEXT)
            setLineSpacing(0f, 1.3f)
            setTextIsSelectable(true)
        }
        val card = ScrollView(this).apply {
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(18f), dp(16f), dp(18f), dp(16f))
            clipToPadding = false
            addView(report)
        }
        // As tall as the report, up to the space there is; then it scrolls.
        cardSpace = FrameLayout(this).apply {
            addView(card, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT))
        }
        root.addView(cardSpace, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f).apply {
            setMargins(dp(20f), dp(4f), dp(20f), dp(20f))
        })
        buttons = LinearLayout(this).apply { gravity = Gravity.CENTER }
        root.addView(buttons, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        root.setOnApplyWindowInsetsListener { _, insets ->
            val top: Int
            val bottom: Int
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                top = bars.top
                bottom = bars.bottom
            } else {
                @Suppress("DEPRECATION")
                top = insets.systemWindowInsetTop
                @Suppress("DEPRECATION")
                bottom = insets.systemWindowInsetBottom
            }
            root.setPadding(0, top + dp(40f), 0, bottom + dp(32f))
            insets
        }
        // The panes look again once they know where they are.
        root.viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        setContentView(root)
    }

    private fun render() {
        val call = OrvimaCalls.current
        val missed = saved
        when {
            missed != null -> drawReport(missed)
            call == null || call.state.phase == CallPhase.ENDED -> {
                holdNearEar(false)
                finishAndRemoveTask()
            }
            call.state.phase == CallPhase.RINGING -> drawRinging(call)
            else -> drawCall(call)
        }
    }

    private fun orbSize(size: Float, ringing: Boolean) {
        orb.layoutParams = LinearLayout.LayoutParams(dp(size), if (ringing) 0 else dp(size), if (ringing) 1f else 0f)
        cardSpace.visibility = if (ringing) View.GONE else View.VISIBLE
        buttons.removeAllViews()
        speaker = null
        repeat = null
    }

    private fun drawRinging(call: OrvimaCalls.Call) {
        if (drawn == "ringing") return
        drawn = "ringing"
        orbSize(260f, ringing = true)
        orb.orbState = VoiceOrbState.LISTENING
        val headline = call.report.headline
        status.text = SpannableStringBuilder("Incoming call\n").append(headline).apply {
            setSpan(ForegroundColorSpan(OrvimaColors.TEXT), length - headline.length, length, 0)
            setSpan(RelativeSizeSpan(1.2f), length - headline.length, length, 0)
        }
        addButton("Decline", R.drawable.ic_call_end, HANG_UP) { OrvimaCalls.decline(this) }
        addButton("Answer", R.drawable.ic_call, ANSWER_GREEN) { OrvimaCalls.answer(this) }
    }

    private fun drawCall(call: OrvimaCalls.Call) {
        if (drawn != "call") {
            drawn = "call"
            orbSize(132f, ringing = false)
            report.text = call.report.text
            repeat = addButton("Repeat", R.drawable.ic_replay, OrvimaColors.SURFACE_HIGH) { OrvimaCalls.repeat() }
            speaker = addButton("Speaker", R.drawable.ic_speaker, OrvimaColors.SURFACE_HIGH) {
                OrvimaCalls.setSpeaker(this, !call.onSpeaker)
            }
            addButton("Hang up", R.drawable.ic_call_end, HANG_UP) { OrvimaCalls.hangUp(this) }
        }
        val time = callClock((System.currentTimeMillis() - call.answeredAt) / 1000)
        drawVoice(call.player?.state, "$time · ${call.report.headline}")
        speaker?.on(call.onSpeaker)
        speaker?.visibility = if (call.canSwitch) View.VISIBLE else View.GONE
        holdNearEar(!call.onSpeaker)
    }

    private fun drawReport(missed: TaskReport) {
        if (drawn != missed.callId) {
            drawn = missed.callId
            orbSize(132f, ringing = false)
            report.text = missed.text
            repeat = addButton("Play", R.drawable.ic_replay, OrvimaColors.SURFACE_HIGH) { player?.play() }
            addButton("Close", R.drawable.ic_close, OrvimaColors.SURFACE_HIGH) { finishAndRemoveTask() }
        }
        drawVoice(player?.state, missed.headline)
    }

    private fun drawVoice(state: ReportPlayer.State?, line: String) {
        val speaking = state == ReportPlayer.State.SPEAKING
        val wanted = if (speaking) VoiceOrbState.SPEAKING else VoiceOrbState.IDLE
        if (orb.orbState != wanted) orb.orbState = wanted
        status.text = if (state == ReportPlayer.State.SILENT) "$line\nThis phone could not speak it. Here it is in words." else line
    }

    /** Dark screen and no accidental presses while the phone is at an ear. */
    private fun holdNearEar(on: Boolean) {
        val power = getSystemService(Context.POWER_SERVICE) as PowerManager
        if (on && nearEar == null && power.isWakeLockLevelSupported(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK)) {
            nearEar = power.newWakeLock(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK, "orvima:call")
                .apply { acquire(10 * 60 * 1000L) }
        } else if (!on) {
            nearEar?.takeIf { it.isHeld }?.release()
            nearEar = null
        }
    }

    private fun addButton(label: String, icon: Int, color: Int, onPress: () -> Unit): CallButton {
        val made = CallButton(this, label, icon, color, onPress)
        buttons.addView(made, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        return made
    }

    /** A round button with its name under it. */
    private class CallButton(context: Context, label: String, icon: Int, private val color: Int, press: () -> Unit) :
        LinearLayout(context) {
        private val round = FrameLayout(context)
        private val image = ImageView(context)

        init {
            orientation = VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            isClickable = true
            isFocusable = true
            contentDescription = label
            setOnClickListener { press() }
            image.setImageResource(icon)
            image.setColorFilter(Color.WHITE)
            round.addView(image, FrameLayout.LayoutParams(context.dp(30f), context.dp(30f), Gravity.CENTER))
            round.isDuplicateParentStateEnabled = true
            paint(color)
            addView(round, LayoutParams(context.dp(72f), context.dp(72f)))
            addView(TextView(context).apply {
                text = label
                textSize = 13.5f
                gravity = Gravity.CENTER
                setTextColor(OrvimaColors.TEXT_2)
                setPadding(0, context.dp(8f), 0, 0)
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            })
        }

        private fun paint(fill: Int) {
            round.background = RippleDrawable(
                ColorStateList.valueOf(Color.argb(60, 255, 255, 255)), context.roundedBox(fill, radiusDp = 999f), null,
            )
        }

        fun on(on: Boolean) {
            if (isSelected == on) return
            isSelected = on
            paint(if (on) OrvimaColors.TEXT else color)
            image.setColorFilter(if (on) OrvimaColors.BG else Color.WHITE)
        }
    }

    companion object {
        const val OPEN = "in.orvima.daemon.CALL_OPEN"
        const val ANSWER = "in.orvima.daemon.CALL_ANSWER"
        const val READ = "in.orvima.daemon.REPORT_READ"
        const val PLAY = "in.orvima.daemon.REPORT_PLAY"
        const val HEADLINE = "headline"
        const val TEXT = "text"

        /** Dark enough for a white handset to stand out on it. */
        private val HANG_UP = Color.parseColor("#C93A14")
        private val ANSWER_GREEN = Color.parseColor("#16A34A")
    }
}
