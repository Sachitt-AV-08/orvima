package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONObject
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/** The laptop's question, in the words a person would use. */
object LaptopAsks {
    private const val ASKS = "Needs your OK: "

    fun starts(line: String) = line.startsWith(ASKS)

    /** "Needs your OK: Open Mail. this starts Mail, which…" asks "Open Mail?" */
    fun what(line: String, note: String): String {
        val step = line.removePrefix(ASKS).removeSuffix(note).trim().trimEnd('.', ' ')
        return if (!starts(line) || step.isEmpty()) "May it go on?" else step.take(160) + "?"
    }

    fun why(note: String): String {
        val window = Regex("Window: (.+)$").find(note)?.groupValues?.get(1)?.let { " It is in the window “${it.take(60)}”." }.orEmpty()
        return when {
            note.contains("irreversible") || note.contains("financial") -> "It may not be possible to undo this, or it may cost money.$window"
            else -> note.replaceFirstChar { it.uppercase() }.trimEnd('.').let { if (it.isEmpty()) "" else "$it." }
        }
    }
}

/** The owner's computer, seen and used from the phone. Before it is linked, this is where it gets linked. */
class LaptopActivity : Activity(), UnderSky {
    override var sky: Sky? = null
        private set
    private val main = Handler(Looper.getMainLooper())
    private val prefs by lazy { getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE) }

    /** What is pressed and typed goes one after the other, in the order it was done. */
    private val hands = Executors.newSingleThreadExecutor()
    private lateinit var body: LinearLayout
    private var screen: LaptopScreenView? = null
    private var told: TextView? = null
    private var question: LinearLayout? = null
    private var stop: Button? = null
    private var voice: OrvimaTts? = null
    private var size = ""
    private var run = ""
    private var askedAbout = ""
    private var looking = 0
    private var linking = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        OrvimaColors.use(isEvening())
        sky = Sky(this, isEvening()).apply { set(.45f, sunUp = false) }
        Arrive.quietly(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON or WindowManager.LayoutParams.FLAG_SECURE) // the computer's screen is not for other apps' pictures
        body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = sky!!.drawable
            setOnApplyWindowInsetsListener { v, insets ->
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                    v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                } else {
                    @Suppress("DEPRECATION")
                    v.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
                }
                insets
            }
            viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        }
        setContentView(body)
        run = savedInstanceState?.getString("run").orEmpty()
        draw()
        if (savedInstanceState == null) opened(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        opened(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("run", run)
    }

    /** By a code that the phone's camera read, or with a job from the chat. Another app can bring a code, so the person is asked. */
    private fun opened(with: Intent) {
        with.data?.toString()?.let { return offer(it) }
        val job = with.getStringExtra("job").orEmpty()
        if (job.isNotEmpty() && with.getStringExtra("pass") == WaysIn.pass && Laptop.linked(this)) start(job)
    }

    override fun onStart() {
        super.onStart()
        OrvimaAccessibilityService.screenOpened()
        front = true
        watch()
    }

    override fun onStop() {
        front = false
        looking++
        super.onStop()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
    }

    override fun onDestroy() {
        hands.shutdown()
        voice?.shutdown()
        super.onDestroy()
    }

    // ------------------------------------------------------------- pieces --

    private fun words(what: String, size: Float, color: Int, weight: Int = 400) = TextView(this).apply {
        text = what
        textSize = size
        typeface = face(weight)
        setTextColor(color)
    }

    private fun button(what: String, strong: Boolean = false, press: () -> Unit) = Button(this).apply {
        text = what
        textSize = 16f
        isAllCaps = false
        stateListAnimator = null
        typeface = face(500)
        minWidth = 0
        minimumWidth = 0
        setPadding(dp(16f), 0, dp(16f), 0)
        setTextColor(if (strong) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
        background = if (strong) roundedBox(OrvimaColors.KEY, radiusDp = 18f) else roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
        setOnClickListener { press() }
    }

    private fun field(hintWords: String, done: (EditText) -> Unit) = EditText(this).apply {
        hint = hintWords
        textSize = 17f
        typeface = face(400)
        isSingleLine = true
        imeOptions = EditorInfo.IME_ACTION_SEND
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        setTextColor(OrvimaColors.TEXT)
        setHintTextColor(OrvimaColors.TEXT_3)
        background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
        setPadding(dp(16f), 0, dp(16f), 0)
        setOnEditorActionListener { _, _, _ ->
            done(this)
            true
        }
    }

    private fun wide(top: Float = 0f, high: Int = LinearLayout.LayoutParams.WRAP_CONTENT) =
        LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, high).apply { topMargin = dp(top) }

    private fun draw() {
        body.removeAllViews()
        screen = null
        if (Laptop.linked(this)) drawLaptop() else drawLinking()
        (((body.getChildAt(0) as? ScrollView)?.getChildAt(0) as? ViewGroup) ?: body).let { Arrive.row(it) }
    }

    // ------------------------------------------------------------ linking --

    private fun drawLinking() {
        val inside = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20f), dp(24f), dp(20f), dp(24f))
        }
        inside.addView(words("Link your laptop", 34f, OrvimaColors.TEXT, 500).apply {
            letterSpacing = -.03f
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
        })
        inside.addView(words("Then you can see and use it from here, and it can ring this phone and speak in Orvima's own voice.", 17f, OrvimaColors.TEXT_2), wide(8f))
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 26f)
            setPadding(dp(18f), dp(16f), dp(18f), dp(18f))
        }
        for ((n, step) in listOf(
            "Open Orvima on your laptop, then Settings, and press “Link my phone”.", "Put both on the same Wi-Fi.", "Scan the code it shows.",
        ).withIndex()) card.addView(words("${n + 1}.  $step", 17f, OrvimaColors.TEXT), wide(if (n == 0) 0f else 8f))
        card.addView(button("Scan the code", strong = true) { scan() }, wide(16f, dp(54f)))
        inside.addView(card, wide(18f))
        told = words("", 16f, OrvimaColors.TEXT, 500).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        inside.addView(told, wide(16f))
        inside.addView(words("No camera? Type it instead", 17f, OrvimaColors.TEXT, 500), wide(18f))
        val code = field("The code, like ABCD-EFGH-JKMN") {}.apply { inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS }
        val at = field("Its address, only if it isn't found") {}.apply { inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS }
        inside.addView(code, wide(8f, dp(54f)))
        inside.addView(at, wide(8f, dp(54f)))
        inside.addView(button("Link") {
            val typed = at.text.toString().trim()
            val made = LinkCode.of(code.text.toString(), typed.substringBefore(':'), typed.substringAfter(':', "8331"), "")
            if (made == null) say("That code isn't complete. It has 12 letters and numbers.") else link(made)
        }, wide(8f, dp(54f)))
        body.addView(ScrollView(this).apply { addView(inside) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
    }

    private fun scan() {
        val how = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).enableAutoZoom().build()
        GmsBarcodeScanning.getClient(this, how).startScan()
            .addOnSuccessListener { offer(it.rawValue.orEmpty(), scanned = true) }
            .addOnFailureListener { say("The scanner didn't open. Use your phone's own camera on the code, or type it below.") }
    }

    private fun offer(text: String, scanned: Boolean = false) {
        val code = LinkCode.read(text) ?: return say("That isn't a code from Orvima on your laptop.")
        if (scanned) return link(code)
        AlertDialog.Builder(this).setTitle("Link this phone to ${code.name}?")
            .setMessage("Only do this if the code is on your own laptop now. It will be able to ring this phone, and to use it where you allow that.")
            .setPositiveButton("Link") { _, _ -> link(code) }.setNegativeButton("No", null).show()
    }

    private fun link(code: LinkCode) {
        if (linking) return
        linking = true
        say("Linking to ${code.name}…")
        val app = applicationContext
        thread {
            val problem = try {
                Laptop.link(app, code)
                null
            } catch (e: Exception) {
                e.message ?: "It didn't work. Show a new code and try again."
            }
            main.post {
                linking = false
                if (problem == null) PcLink.again(app)
                if (isFinishing || isDestroyed) return@post
                if (problem != null) return@post say(problem)
                draw()
                watch()
                say("Linked to ${Laptop.name(this)}.")
            }
        }
    }

    private fun say(what: String) {
        told?.text = what
        told?.shown(what.isNotEmpty(), 8f)
    }

    // --------------------------------------------------------- the laptop --

    private fun drawLaptop() {
        body.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18f), dp(10f), dp(12f), dp(8f))
            addView(words(Laptop.name(this@LaptopActivity), 22f, OrvimaColors.TEXT, 500).apply { maxLines = 1 }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(button("Unlink") { unlink() }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(48f)))
        })
        val view = LaptopScreenView(this, { what, at -> point(what, at) }, { lines, at -> point("scroll", at, lines) }).apply {
            contentDescription = "Your laptop's screen. Tap to click, hold for the right button, two fingers to make it larger."
        }
        screen = view
        body.addView(view, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        val low = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14f), dp(8f), dp(14f), dp(10f))
        }
        told = words("", 16f, OrvimaColors.TEXT, 500).apply {
            maxLines = 4
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            setPadding(dp(4f), 0, dp(4f), dp(8f))
        }
        low.addView(told)
        question = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        low.addView(question)
        val keys = LinearLayout(this)
        val moves = button("Scroll") {}
        moves.setOnClickListener {
            view.scrolling = !view.scrolling
            moves.setTextColor(if (view.scrolling) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
            moves.background = if (view.scrolling) roundedBox(OrvimaColors.KEY, radiusDp = 18f) else roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
            moves.contentDescription = if (view.scrolling) "Scroll, on" else "Scroll, off"
        }
        val row = listOf(moves, button("Type") { type() }) +
            listOf("Enter" to "enter", "Back" to "backspace", "Esc" to "esc", "Start" to "win", "Copy" to "ctrl+c", "Paste" to "ctrl+v", "Undo" to "ctrl+z")
                .map { (name, key) -> button(name) { hand(JSONObject().put("action", "hotkey").put("params", JSONObject().put("keys", key))) } }
        row.forEach { keys.addView(it, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(48f)).apply { rightMargin = dp(8f) }) }
        low.addView(HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(keys)
        })
        fun send(from: EditText) {
            val job = from.text.toString().trim()
            if (job.isEmpty()) return
            from.setText("")
            from.clearFocus()
            (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(from.windowToken, 0)
            start(job)
        }
        val job = field("Tell your laptop what to do", ::send)
        stop = button("Stop") { steer("stop") }.apply { visibility = View.GONE }
        low.addView(LinearLayout(this).apply {
            addView(job, LinearLayout.LayoutParams(0, dp(54f), 1f))
            addView(button("Send", strong = true) { send(job) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(54f)).apply { leftMargin = dp(8f) })
            addView(stop, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(54f)).apply { leftMargin = dp(8f) })
        }, wide(8f))
        body.addView(low)
    }

    private fun unlink() = AlertDialog.Builder(this).setTitle("Unlink ${Laptop.name(this)}?")
        .setMessage("This phone forgets it. To make your laptop forget this phone too, remove it there, in Settings.")
        .setPositiveButton("Unlink") { _, _ ->
            Laptop.forget(this)
            PcLink.again(this)
            run = ""
            looking++
            draw()
        }.setNegativeButton("Keep", null).show().let {}

    /** Pictures one after the other: the next is asked for when the last has come, so a slow network is never flooded. */
    private fun watch() {
        val mine = ++looking
        if (!Laptop.linked(this)) return
        val app = applicationContext
        // Kept by the graphics chip from the start, so that no picture holds up a frame on its way there.
        val onChip = BitmapFactory.Options().apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) inPreferredConfig = Bitmap.Config.HARDWARE }
        thread {
            var misses = 0
            while (looking == mine) {
                val wide = resources.displayMetrics.let { maxOf(it.widthPixels, it.heightPixels) }.coerceIn(960, 1600)
                val got = Laptop.ask(app, "/api/remote/frame/local:desktop?quality=60&max_width=$wide")
                val picture = if (got.ok) BitmapFactory.decodeByteArray(got.bytes, 0, got.bytes.size, onChip) else null
                main.post {
                    if (looking != mine || isDestroyed) return@post
                    if (picture != null) {
                        size = got.screen
                        screen?.show(picture)
                        screen?.alpha = 1f
                        if (misses > 0) say("")
                        misses = 0
                    } else if (got.code == 401) {
                        // Removed there. The old key is worth nothing now, so it isn't tried over and over.
                        looking++
                        run = ""
                        ask("", "")
                        Laptop.forget(this)
                        PcLink.again(this)
                        draw()
                        say("Your laptop no longer knows this phone. Link it again to go on.")
                    } else if (++misses >= 2) {
                        screen?.alpha = .35f // an old picture must not look like the laptop now
                        say(got.why(Laptop.name(this)))
                    }
                }
                Thread.sleep(if (picture != null) 180 else 2500)
            }
        }
        thread {
            while (looking == mine) {
                follow(app, mine)
                Thread.sleep(900)
            }
        }
    }

    private fun point(what: String, at: Pair<Float, Float>, lines: Int = 0) {
        val (x, y) = ScreenPlace.point(size, at) ?: return say("Update Orvima on your laptop to press things from here.")
        hand(JSONObject().put("action", what).put("params", JSONObject().put("x", x).put("y", y).apply { if (what == "scroll") put("delta", lines) }))
    }

    private fun hand(body: JSONObject) {
        val app = applicationContext
        hands.execute {
            val got = Laptop.ask(app, "/api/remote/input/local:desktop", body)
            val problem = if (!got.ok) got.why(Laptop.name(app)) else if (!got.json.optBoolean("ok", true)) got.json.optString("error") else ""
            if (problem.isNotEmpty()) main.post { if (!isDestroyed) say(problem) }
        }
    }

    private fun type() {
        val text = EditText(this).apply { hint = "Words to type" }
        AlertDialog.Builder(this).setTitle("Type on your laptop").setView(text)
            .setPositiveButton("Type it") { _, _ -> hand(JSONObject().put("action", "type").put("params", JSONObject().put("text", text.text.toString()))) }
            .setNeutralButton("And press Enter") { _, _ -> hand(JSONObject().put("action", "type").put("params", JSONObject().put("text", text.text.toString()).put("submit", true))) }
            .setNegativeButton("Cancel", null).show()
        text.requestFocus()
    }

    // --------------------------------------------------------------- jobs --

    private fun start(job: String) {
        say("Asking ${Laptop.name(this)}…")
        val app = applicationContext
        val more = run
        thread {
            // A job that is still going on hears it as the next thing said to it.
            var got = if (more.isNotEmpty()) Laptop.ask(app, "/api/live/$more/say", JSONObject().put("text", job).put("spoken", false)) else null
            if (got == null || !got.ok) got = Laptop.ask(app, "/api/live", JSONObject().put("text", job))
            val answer = got
            main.post {
                if (isDestroyed) return@post
                val id = answer.json.optJSONObject("run")?.optString("id").orEmpty()
                if (!answer.ok) return@post say(answer.why(Laptop.name(this)))
                if (id.isNotEmpty()) run = id
                ended = ""
                say("On it: $job")
            }
        }
    }

    private var ended = ""

    private fun follow(app: Context, mine: Int) {
        val id = run
        if (id.isEmpty()) return
        val got = Laptop.ask(app, "/api/live/$id")
        if (!got.ok) {
            if (got.code == 404) main.post { if (run == id) run = "" }
            return
        }
        val now = got.json.optJSONObject("run") ?: return
        main.post {
            if (looking != mine || isDestroyed || run != id) return@post
            val state = now.optString("status")
            val going = state in setOf("waiting", "working", "paused", "needs_ok")
            stop?.visibility = if (going) View.VISIBLE else View.GONE
            val note = now.optString("note").trim()
            if (state == "needs_ok") {
                val log = now.optJSONArray("log")
                val last = (0 until (log?.length() ?: 0)).mapNotNull { log?.optJSONObject(it)?.optString("text") }.lastOrNull { LaptopAsks.starts(it) }
                ask(now.optString("approval_id"), LaptopAsks.what(last.orEmpty(), note), LaptopAsks.why(note))
            } else {
                ask("", "")
            }
            if (going) {
                if (state != "needs_ok") say(note.ifEmpty { "Working on it" })
            } else if (ended != id) {
                ended = id
                run = ""
                val how = note.ifEmpty { if (state == "done") "It is done." else "It did not finish." }
                say(how)
                aloud(how)
            }
        }
    }

    private fun steer(how: String) {
        val id = run.ifEmpty { return }
        val app = applicationContext
        thread { Laptop.ask(app, "/api/live/$id/$how", JSONObject()) }
    }

    /** A yes takes a held press by a finger. While it is asked, nothing but a person may press on this phone. */
    @SuppressLint("ClickableViewAccessibility")
    private fun ask(id: String, what: String, why: String = "") {
        if (askedAbout == id) return
        askedAbout = id
        asking = id.isNotEmpty()
        val box = question ?: return
        box.removeAllViews()
        box.shown(id.isNotEmpty(), 26f)
        if (id.isEmpty()) return
        say("")
        box.background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE_STRONG, 22f)
        box.setPadding(dp(16f), dp(14f), dp(16f), dp(14f))
        box.addView(words("Your laptop asks first", 15f, OrvimaColors.ACCENT_2, 500))
        box.addView(words(what.ifEmpty { "May it go on?" }, 18f, OrvimaColors.TEXT, 500), wide(4f))
        if (why.isNotEmpty()) box.addView(words(why, 16f, OrvimaColors.TEXT_2), wide(4f))
        val hold = button("Hold to say yes", strong = true) {}
        val yes = Runnable { answer(id, true) }
        hold.setOnTouchListener { _, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    hold.text = "Keep holding"
                    main.postDelayed(yes, HOLD_MS)
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    if (SystemClock.uptimeMillis() - e.downTime < HOLD_MS) main.removeCallbacks(yes)
                    hold.text = "Hold to say yes"
                }
            }
            true
        }
        box.addView(LinearLayout(this).apply {
            addView(button("No") { answer(id, false) }, LinearLayout.LayoutParams(0, dp(54f), 1f).apply { rightMargin = dp(10f) })
            addView(hold, LinearLayout.LayoutParams(0, dp(54f), 1.6f))
        }, wide(12f))
        box.addView(View(this), wide(0f, dp(10f)))
    }

    private fun answer(id: String, yes: Boolean) {
        ask("", "")
        askedAbout = id // not asked again while the answer is on its way
        say(if (yes) "You said yes" else "You said no")
        val app = applicationContext
        thread {
            val got = Laptop.ask(app, "/api/device/approvals/$id", JSONObject().put("approved", yes))
            if (!got.ok) main.post { if (!isDestroyed) say(got.why(Laptop.name(this))) }
        }
    }

    private fun aloud(text: String) {
        if (!prefs.getBoolean("tts_enabled", true)) return
        voice?.let {
            it.speak(text)
            return
        }
        var waiting: String? = text
        voice = OrvimaTts(this) {
            main.post {
                val first = waiting
                if (first != null && voice?.ready == true) {
                    waiting = null
                    voice?.speak(first)
                }
            }
        }
    }

    companion object {
        private const val HOLD_MS = 700L

        @Volatile
        private var front = false

        @Volatile
        private var asking = false

        /** The laptop's question is on this phone now. An AI that also works on the phone must not answer it. */
        val onlyPeople get() = front && asking

        fun job(from: Context, what: String) = Intent(from, LaptopActivity::class.java).putExtra("job", what).putExtra("pass", WaysIn.pass)
    }
}
