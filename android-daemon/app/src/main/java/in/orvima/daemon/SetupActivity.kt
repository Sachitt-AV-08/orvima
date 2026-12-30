package `in`.orvima.daemon

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.app.NotificationManagerCompat
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** The first few minutes with Orvima on a phone, as on the computer: an AI, the permissions, its voice, how it asks, a first job. */
class SetupActivity : Activity(), UnderSky {
    override var sky: Sky? = null
    private val main = Handler(Looper.getMainLooper())
    private val prefs by lazy { getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE) }
    private val http by lazy { OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(40, TimeUnit.SECONDS).build() }
    private var step = 0
    private var hello: MediaPlayer? = null
    private lateinit var body: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var where: TextView
    private lateinit var title: TextView
    private lateinit var back: Button
    private lateinit var next: Button
    private lateinit var skip: Button

    /** The rows that show whether something is allowed. Settings are changed outside, so they look again on the way back. */
    private val states = mutableListOf<() -> Unit>()

    private val titles = listOf(
        "Give it a mind", "Let it use this phone", "Hear it, and let it ring", "It asks before it matters", "What shall we do first?",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        OrvimaColors.use(isEvening())
        sky = Sky(this, isEvening()).apply { set(.45f, sunUp = true) }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        Arrive.quietly(this)
        step = savedInstanceState?.getInt("step") ?: intent.getIntExtra(STEP, 0)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = sky!!.drawable
        }
        where = words("", 16f, OrvimaColors.TEXT_2)
        title = words("", 34f, OrvimaColors.TEXT, 500).apply {
            letterSpacing = -.03f
            setPadding(0, dp(4f), dp(70f), dp(18f))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
        }
        body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        scroll = ScrollView(this).apply {
            isFillViewport = true
            addView(LinearLayout(this@SetupActivity).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(20f), dp(20f), dp(20f), dp(16f))
                addView(where)
                addView(title)
                addView(body)
            })
        }
        back = button("Back", strong = false) { go(step - 1) }
        next = button("Next", strong = true) { if (step < titles.size - 1) go(step + 1) else done(null) }
        skip = button("Skip the setup", strong = false) { done(null) }.apply { background = null }
        val foot = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20f), dp(6f), dp(20f), dp(10f))
            addView(LinearLayout(this@SetupActivity).apply {
                addView(back, LinearLayout.LayoutParams(0, dp(54f), 1f).apply { rightMargin = dp(10f) })
                addView(next, LinearLayout.LayoutParams(0, dp(54f), 1.6f))
            })
            addView(skip, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48f)))
        }
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        root.addView(foot)
        root.setOnApplyWindowInsetsListener { _, insets ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                root.setPadding(0, bars.top, 0, bars.bottom)
            } else {
                @Suppress("DEPRECATION")
                root.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
            }
            insets
        }
        root.viewTreeObserver.addOnScrollChangedListener { sky?.look() }
        root.viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        setContentView(root)
        go(step)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt("step", step)
    }

    override fun onStart() {
        super.onStart()
        OrvimaAccessibilityService.screenOpened()
        main.post(look)
    }

    override fun onStop() {
        main.removeCallbacks(look)
        hello?.release()
        hello = null
        super.onStop()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
    }

    private val look = object : Runnable {
        override fun run() {
            states.forEach { it() }
            main.postDelayed(this, 700L)
        }
    }

    @Deprecated("Deprecated in Java")
    @Suppress("DEPRECATION")
    override fun onBackPressed() = if (step > 0) go(step - 1) else super.onBackPressed()

    private fun go(to: Int) {
        OrvimaColors.use(isEvening()) // a call in between has its own, darker colours
        val side = to.compareTo(step) * 34f
        step = to.coerceIn(0, titles.size - 1)
        states.clear()
        body.removeAllViews()
        where.text = "Step ${step + 1} of ${titles.size}"
        title.text = titles[step]
        back.visibility = if (step > 0) View.VISIBLE else View.GONE
        skip.visibility = if (step < titles.size - 1) View.VISIBLE else View.GONE
        next.text = "Next"
        when (step) {
            0 -> mind()
            1 -> phone()
            2 -> voice()
            3 -> practice()
            else -> {
                next.text = "Start"
                first()
            }
        }
        scroll.scrollTo(0, 0)
        Arrive.row(body, side, if (side == 0f) 22f else 0f, 40f)
        Arrive.come(title, side, 0f)
    }

    /** [ask] is typed into the chat, ready to send. */
    private fun done(ask: String?) {
        prefs.edit().putBoolean(DONE, true).apply()
        if (ask != null) {
            startActivity(
                Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                    .putExtra("tab", "chat").putExtra("ask", ask).putExtra("pass", WaysIn.pass),
            )
        }
        finish()
    }

    // ------------------------------------------------------------------- steps --

    private fun mind() {
        body.addView(words("Orvima thinks with an AI service. One free key is enough, and it stays on this phone.", 17f, OrvimaColors.TEXT_2))
        val card = card()
        val field = EditText(this).apply {
            hint = "Paste your key here"
            setText(prefs.getString("brain_key", ""))
            textSize = 17f
            typeface = Typeface.MONOSPACE
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_3)
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
            setPadding(dp(16f), dp(14f), dp(16f), dp(14f))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        }
        val told = words("", 16f, OrvimaColors.TEXT).apply {
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            setPadding(dp(2f), dp(10f), 0, 0)
            visibility = View.GONE
        }
        fun tell(what: String) {
            told.text = what
            told.shown(true)
        }
        var check: Button? = null
        fun save() {
            val key = field.text.toString().trim()
            if (key.isEmpty()) return tell("Paste a key first.")
            val home = Brain.home(key) ?: return tell("I don't know this kind of key. Gemini, Claude, OpenRouter, NVIDIA and Groq keys work.")
            check?.isEnabled = false
            tell("Trying it with ${home.name}…")
            thread {
                val problem = try {
                    Brain.ask(http, key, "", "", "Answer with JSON only.", "Return {\"done\":true}", "")
                    null
                } catch (e: Exception) {
                    e
                }
                main.post {
                    if (isFinishing || isDestroyed) return@post
                    check?.isEnabled = true
                    val busy = problem is Brain.Refused && problem.code !in listOf(400, 401, 402, 403)
                    if (problem == null || busy) {
                        prefs.edit().putString("brain_key", key).apply()
                        next.text = "Next"
                    }
                    tell(
                        when {
                            problem == null -> "It works. ${home.name} is set."
                            busy -> "Saved. ${home.name} is busy right now, so I couldn't try it."
                            problem is Brain.Refused -> "${home.name} didn't accept this key. Copy it again, all of it."
                            else -> "I couldn't reach ${home.name}. Check your internet and try again."
                        },
                    )
                }
            }
        }
        card.addView(step("1", "Get a free key from Google", "Sign in and press “Create API key”") { web("https://aistudio.google.com/apikey") })
        card.addView(step("2", "Copy it and come back", "Then press here to paste it") {
            val copied = getSystemService(ClipboardManager::class.java).primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)
            if (copied.isNullOrBlank()) tell("There is nothing copied yet.") else {
                field.setText(copied.toString().trim())
                save()
            }
        })
        card.addView(field, wide(10f))
        check = button("Save and try it", strong = true) { save() }
        card.addView(check, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(54f)).apply { topMargin = dp(10f) })
        card.addView(told)
        body.addView(card)
        body.addView(words("Free services may keep what you send them, so leave out anything private.", 15f, OrvimaColors.TEXT_3).apply { setPadding(dp(4f), dp(12f), 0, 0) })
        if (!Brain.ready(prefs.getString("brain_key", "").orEmpty(), prefs.getString("brain_url", "").orEmpty())) next.text = "Do this later"
    }

    private fun phone() {
        body.addView(words("Android asks you for each of these. Turn on what you want. You can turn it off again at any time.", 17f, OrvimaColors.TEXT_2))
        val card = card()
        card.addView(allow("See the screen and press things", "To do jobs in your apps. Choose Orvima in the list", { OrvimaAccessibilityService.instance != null }) {
            open(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        })
        card.addView(allow("Show over other apps", "To circle what to press when you ask to be shown", { Settings.canDrawOverlays(this) }) {
            open(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
        })
        card.addView(allow("Read notifications", "To tell you what you missed", {
            packageName in NotificationManagerCompat.getEnabledListenerPackages(this)
        }) { open(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) })
        card.addView(allow("Keep running", "Or the phone may stop it to save battery", {
            getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)
        }) {
            @SuppressLint("BatteryLife")
            val ask = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))
            open(ask)
        })
        body.addView(card)
        if (Build.MANUFACTURER.lowercase() in setOf("oppo", "realme", "oneplus", "vivo", "xiaomi")) {
            body.addView(words("This phone switches Orvima off by itself unless you also allow auto launch and background use: Open App info, then Battery.", 15f, OrvimaColors.TEXT_2).apply {
                setPadding(dp(4f), dp(12f), 0, 0)
            })
        }
        body.addView(words("If the first one is greyed out: open App info, press the three dots at the top, and allow restricted settings.", 15f, OrvimaColors.TEXT_3).apply {
            setPadding(dp(4f), dp(12f), 0, dp(6f))
        })
        body.addView(button("Open App info", strong = false) {
            open(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(50f)))
    }

    private fun voice() {
        body.addView(words("You can type or talk. Ask Orvima to call you when a job ends, and it rings like a normal call.", 17f, OrvimaColors.TEXT_2))
        val card = card()
        card.addView(step("♪", "Hear Orvima", "A short hello") {
            hello?.release()
            hello = MediaPlayer.create(this, R.raw.hello)?.apply { start() }
        })
        card.addView(VoiceRow.make(this, http))
        card.addView(allow("Use the microphone", "So you can talk to it", { granted(Manifest.permission.RECORD_AUDIO) }) { ask(Manifest.permission.RECORD_AUDIO) })
        card.addView(allow("Show notifications", "For calls, and reports you missed", { NotificationManagerCompat.from(this).areNotificationsEnabled() }) {
            if (Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS) && !asked) {
                asked = true
                ask(Manifest.permission.POST_NOTIFICATIONS)
            } else {
                open(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
            }
        })
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            card.addView(allow("Call over the lock screen", "Without it, a call is only a banner", { OrvimaCalls.canFillScreen(this) }) {
                open(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName")))
            })
        }
        card.addView(step("☎", "Ring me now", "A test call") {
            hello?.release()
            hello = null
            OrvimaCalls.tryIt(this)
        })
        body.addView(card)
        val quiet = words("", 15f, OrvimaColors.TEXT_2).apply { setPadding(dp(4f), dp(12f), 0, 0) }
        states += {
            val ways = Ringer(this).ways()
            quiet.text = when {
                ways.sound -> "Your phone is set to ring, so a call makes a sound."
                ways.shake -> "Your phone is set to vibrate, so a call only vibrates."
                else -> "Your phone is on silent or Do Not Disturb, so a call makes no sound."
            }
        }
        body.addView(quiet)
        states.forEach { it() }
    }

    private var asked = false

    /** A practice question. Nothing real is behind it. */
    @SuppressLint("ClickableViewAccessibility")
    private fun practice() {
        body.addView(words("Before it sends, pays or deletes, Orvima stops and asks you like this. Try it. This one is only practice.", 17f, OrvimaColors.TEXT_2))
        val card = card()
        fun question() {
            card.removeAllViews()
            card.addView(words("May I send the invoice?", 21f, OrvimaColors.TEXT, 500))
            card.addView(words("Practice only: ₹4,500 to a made-up customer", 16f, OrvimaColors.TEXT_2).apply { setPadding(0, dp(4f), 0, dp(14f)) })
            fun answered(yes: Boolean) {
                card.removeAllViews()
                card.addView(words(if (yes) "That's a yes" else "That's a no", 21f, OrvimaColors.TEXT, 500))
                card.addView(words(
                    if (yes) "Holding for a moment means you can't agree by accident." else "Orvima leaves it undone and tells you where it stopped.",
                    16f, OrvimaColors.TEXT_2,
                ).apply { setPadding(0, dp(4f), 0, dp(14f)) })
                card.addView(button("Try again", strong = false) { question() }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(50f)))
            }
            val hold = button("Hold to say yes", strong = true) { }
            val yes = Runnable { answered(true) }
            hold.setOnTouchListener { view, e ->
                when (e.actionMasked) {
                    MotionEvent.ACTION_DOWN -> {
                        hold.text = "Keep holding"
                        main.postDelayed(yes, HOLD_MS)
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        main.removeCallbacks(yes)
                        hold.text = "Hold to say yes"
                        // A screen reader can't hold, so its press counts. A finger's short tap doesn't.
                        if (e.actionMasked == MotionEvent.ACTION_UP && SystemClock.uptimeMillis() - e.downTime >= HOLD_MS) view.performClick()
                    }
                }
                true
            }
            hold.setOnClickListener { answered(true) }
            card.addView(LinearLayout(this).apply {
                addView(button("Not now", strong = false) { answered(false) }, LinearLayout.LayoutParams(0, dp(54f), 1f).apply { rightMargin = dp(10f) })
                addView(hold, LinearLayout.LayoutParams(0, dp(54f), 1.4f))
            })
        }
        question()
        body.addView(card)
    }

    private fun first() {
        body.addView(words("Pick one and send it, or start and ask in your own words.", 17f, OrvimaColors.TEXT_2))
        val card = card()
        listOf(
            "Open YouTube and search for calm music", "Read my notifications and tell me what matters",
            "Show me how to change my wallpaper", "Check my battery and call me when you know",
        ).forEachIndexed { n, job -> card.addView(step("${n + 1}", job, "") { done(job) }) }
        body.addView(card)
        if (!Brain.ready(prefs.getString("brain_key", "").orEmpty(), prefs.getString("brain_url", "").orEmpty())) {
            body.addView(words("Without an AI key Orvima can only open apps for now, like “Open YouTube”.", 15f, OrvimaColors.TEXT_2).apply { setPadding(dp(4f), dp(12f), 0, 0) })
        }
    }

    // ------------------------------------------------------------------ pieces --

    private fun granted(what: String) = checkSelfPermission(what) == PackageManager.PERMISSION_GRANTED

    private fun ask(what: String) {
        val before = prefs.getBoolean("asked_$what", false)
        // After two noes Android shows nothing any more, so go to where it can be changed.
        if (before && !shouldShowRequestPermissionRationale(what) && !granted(what)) {
            return open(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }
        prefs.edit().putBoolean("asked_$what", true).apply()
        requestPermissions(arrayOf(what), 7)
    }

    private fun open(where: Intent) {
        try {
            startActivity(where)
        } catch (_: ActivityNotFoundException) {
            startActivity(Intent(Settings.ACTION_SETTINGS))
        }
    }

    private fun web(address: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)))
        } catch (_: ActivityNotFoundException) {
            // No browser on this phone. A key can still be pasted.
        }
    }

    private fun wide(top: Float) = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(top) }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 26f)
        setPadding(dp(16f), dp(14f), dp(16f), dp(16f))
        layoutParams = wide(18f)
    }

    private fun words(what: String, size: Float, color: Int, weight: Int = 400) = TextView(this).apply {
        text = what
        textSize = size
        typeface = face(weight)
        setTextColor(color)
    }

    private fun button(what: String, strong: Boolean, press: () -> Unit) = Button(this).apply {
        text = what
        textSize = 17f
        isAllCaps = false
        stateListAnimator = null
        typeface = face(500)
        setTextColor(if (strong) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
        background = if (strong) roundedBox(OrvimaColors.KEY, radiusDp = 18f) else roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
        setOnClickListener { press() }
    }

    private fun row(mark: View, what: String, why: String, press: () -> Unit) = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        minimumHeight = dp(62f)
        setPadding(0, dp(8f), 0, dp(8f))
        addView(LinearLayout(this@SetupActivity).apply {
            orientation = LinearLayout.VERTICAL
            addView(words(what, 18f, OrvimaColors.TEXT, 500))
            if (why.isNotEmpty()) addView(words(why, 15f, OrvimaColors.TEXT_2))
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        addView(mark)
        setOnClickListener { press() }
    }

    private fun step(sign: String, what: String, why: String, press: () -> Unit): View {
        val mark = VectorIconView(this, if (sign == "♪") "voice" else if (sign == "☎") "bell" else "next", OrvimaColors.ACCENT_2)
        mark.layoutParams = LinearLayout.LayoutParams(dp(22f), dp(22f)).apply { leftMargin = dp(12f) }
        return row(mark, what, why, press)
    }

    private fun allow(what: String, why: String, on: () -> Boolean, press: () -> Unit): View {
        val mark = words("", 15f, OrvimaColors.ACCENT_2, 500).apply { setPadding(dp(12f), dp(6f), dp(12f), dp(6f)) }
        var was: Boolean? = null
        val show = {
            val now = on()
            if (now != was) {
                was = now
                mark.text = if (now) "On" else "Turn on"
                mark.setTextColor(if (now) OrvimaColors.OK else OrvimaColors.ON_KEY)
                mark.background = roundedBox(if (now) OrvimaColors.OK_TONAL else OrvimaColors.KEY, Color.TRANSPARENT, 999f)
            }
        }
        show()
        states += show
        return row(mark, what, why, press)
    }

    companion object {
        const val DONE = "setup_done"
        const val STEP = "step"
        private const val HOLD_MS = 700L
    }
}
