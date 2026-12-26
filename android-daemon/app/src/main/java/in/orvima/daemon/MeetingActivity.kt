package `in`.orvima.daemon

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.Editable
import android.text.InputType
import android.text.SpannableString
import android.text.Spanned
import android.text.TextUtils
import android.text.TextWatcher
import android.text.style.ForegroundColorSpan
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private const val FILL = ViewGroup.LayoutParams.MATCH_PARENT
private const val WRAP = ViewGroup.LayoutParams.WRAP_CONTENT

/** A meeting with Nila. Everything on it comes from the owner's computer; when that is away, it says so. */
class MeetingActivity : Activity() {
    private object Night {
        val INK = Color.parseColor("#06282C")
        val TEAL = Color.parseColor("#0A6B72")
        val MIST = Color.parseColor("#EAF5F2")
        val MIST_LOW = Color.parseColor("#CFE4E1")
        val DOCK = Color.parseColor("#C3DCD9")
        val PAPER = Color.parseColor("#FDFEFC")
        val SOFT = Color.parseColor("#2A4E52")
        val LINE = Color.parseColor("#4D0A6B72")
        val SHINE = Color.parseColor("#FFDF6B")
        val SAID = Color.parseColor("#BFD8D8")
        val WHITE = Color.parseColor("#F4FCFA")
    }

    private val main = Handler(Looper.getMainLooper())
    private val session get() = Nila.session
    private val meeting get() = session?.meeting
    private val bigText get() = resources.configuration.fontScale > 1.25f

    private lateinit var root: LinearLayout
    private lateinit var head: FrameLayout
    private lateinit var sky: MoonSky
    private lateinit var headColumn: LinearLayout
    private lateinit var title: TextView
    private lateinit var clock: TextView
    private lateinit var stateRow: LinearLayout
    private lateinit var state: TextView
    private lateinit var hush: Button
    private lateinit var saidScroll: ScrollView
    private lateinit var said: LinearLayout
    private lateinit var trouble: LinearLayout
    private lateinit var troubleText: TextView
    private lateinit var troubleActs: ButtonRow
    private lateinit var sheet: ScrollView
    private lateinit var startPanel: LinearLayout
    private lateinit var nameField: EditText
    private lateinit var startButton: Button
    private lateinit var stayWords: TextView
    private lateinit var pastList: LinearLayout
    private lateinit var slidePanel: LinearLayout
    private lateinit var letter: LinearLayout
    private lateinit var letterState: TextView
    private lateinit var letterTurn: LinearLayout
    private lateinit var toRow: LinearLayout
    private lateinit var toField: EditText
    private lateinit var subjectName: TextView
    private lateinit var subjectField: EditText
    private lateinit var bodyField: EditText
    private lateinit var letterActs: ButtonRow
    private lateinit var letterNote: TextView
    private lateinit var notes: LinearLayout
    private lateinit var dock: LinearLayout
    private lateinit var slideRow: ButtonRow
    private lateinit var micRow: LinearLayout
    private lateinit var micButton: FrameLayout
    private lateinit var micIcon: FrameLayout
    private lateinit var micWords: TextView
    private lateinit var endButton: Button
    private lateinit var askRow: LinearLayout
    private lateinit var askField: EditText
    private lateinit var endedPanel: LinearLayout

    private var topInset = 0
    private var lowInset = 0
    private var typing = false
    private var starting = false
    private var opening = false
    private var drawnLines = ""
    private var drawnNotes = ""
    private var drawnSlide = ""
    private var drawnPast = ""
    private var drawnActs = ""
    private var drawnTrouble = ""
    private var micLook = ""
    private var openNote = ""
    private var changingNote = ""
    private var draftId = ""
    private var wantedTask = ""
    private var draftDirty = false
    private var filling = false
    private val savedAt = HashMap<String, String>()
    private val handedOver = HashSet<String>()

    // ---------------------------------------------------------- small parts --

    private fun words(text: String, size: Float, color: Int, weight: Int = 400) = TextView(this).apply {
        this.text = text
        textSize = size
        typeface = face(weight)
        setTextColor(color)
    }

    private fun box(fill: Int, radius: Float, line: Int = Color.TRANSPARENT, lineDp: Float = 1f) = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dpF(radius)
        if (line != Color.TRANSPARENT) setStroke(dp(lineDp).coerceAtLeast(1), line)
    }

    private fun pressable(shape: GradientDrawable, ripple: Int = 0x330A6B72) = RippleDrawable(ColorStateList.valueOf(ripple), shape, shape.constantState?.newDrawable())

    private enum class Look { DARK, SHINE, LINE, PLAIN, LIGHT }

    private fun button(label: String, look: Look, said: String? = null, press: () -> Unit) = Button(this).apply {
        text = label
        isAllCaps = false
        stateListAnimator = null
        textSize = 17f
        typeface = face(500)
        minHeight = dp(50f)
        minimumHeight = dp(50f)
        minWidth = dp(64f)
        minimumWidth = dp(64f)
        setPadding(dp(14f), dp(8f), dp(14f), dp(8f))
        if (said != null) contentDescription = said
        setTextColor(if (look == Look.DARK) Night.WHITE else Night.INK)
        background = when (look) {
            Look.DARK -> pressable(box(Night.INK, 15f), 0x55FFFFFF)
            Look.SHINE -> pressable(box(Night.SHINE, 15f))
            Look.LIGHT -> pressable(box(Night.WHITE, 15f))
            Look.LINE -> pressable(box(0x40FFFFFF, 15f, 0xFF5B8488.toInt(), 1.4f))
            Look.PLAIN -> pressable(box(0x00FFFFFF, 15f))
        }
        setOnClickListener { press() }
    }

    private fun Button.able(on: Boolean) {
        isEnabled = on
        alpha = if (on) 1f else .45f
    }

    private fun column(pad: Float = 0f) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(pad), 0, dp(pad), 0)
    }

    private fun row() = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }

    private fun line() = View(this).apply {
        setBackgroundColor(Night.LINE)
        layoutParams = LinearLayout.LayoutParams(FILL, dp(1f))
    }

    private fun space(width: Int = WRAP, height: Int = WRAP, weight: Float = 0f, left: Float = 0f, top: Float = 0f, right: Float = 0f, low: Float = 0f) =
        LinearLayout.LayoutParams(width, height, weight).apply { setMargins(dp(left), dp(top), dp(right), dp(low)) }

    private fun field(hintText: String, size: Float = 17f) = EditText(this).apply {
        hint = hintText
        textSize = size
        setTextColor(Night.INK)
        setHintTextColor(0xFF4C6E71.toInt())
        minHeight = dp(50f)
        background = null
        setPadding(0, dp(10f), 0, dp(10f))
    }

    private fun flow(parent: ButtonRow, vararg buttons: View) {
        parent.removeAllViews()
        buttons.forEach { parent.addView(it, ViewGroup.LayoutParams(WRAP, WRAP)) }
    }

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    private fun hideKeyboard() {
        currentFocus?.let {
            getSystemService(InputMethodManager::class.java).hideSoftInputFromWindow(it.windowToken, 0)
            it.clearFocus()
        }
    }

    // ---------------------------------------------------------- the screen --

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        volumeControlStream = AudioManager.STREAM_MUSIC
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) window.isNavigationBarContrastEnforced = false
        root = column().apply { setBackgroundColor(Night.INK) }
        buildHead()
        buildTrouble()
        buildSheet()
        buildDock()
        // The keyboard must not jump up by itself.
        root.isFocusableInTouchMode = true
        setContentView(root)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = window.decorView.systemUiVisibility and View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR.inv() or
            View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR or
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN else 0
        root.setOnApplyWindowInsetsListener { _, insets ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                val keys = insets.getInsets(WindowInsets.Type.ime()).bottom
                topInset = bars.top
                lowInset = maxOf(bars.bottom, keys)
                typing = keys > bars.bottom
                root.setPadding(bars.left, 0, bars.right, 0)
            } else {
                @Suppress("DEPRECATION")
                topInset = insets.systemWindowInsetTop
                @Suppress("DEPRECATION")
                lowInset = insets.systemWindowInsetBottom
                typing = lowInset > dp(120f)
            }
            draw()
            insets
        }
        root.addOnLayoutChangeListener { _, l, t, r, b, ol, ot, or, ob -> if (r - l != or - ol || b - t != ob - ot) root.post { lay() } }
    }

    private fun buildHead() {
        head = FrameLayout(this)
        sky = MoonSky(this)
        sky.loud = {
            val s = session
            val curve = s?.loudness
            if (s == null || curve == null) 0f else curve.getOrElse(((System.currentTimeMillis() - s.spokeAt) / 50).toInt()) { 0f }
        }
        head.addView(sky, FrameLayout.LayoutParams(FILL, FILL))
        headColumn = column()
        val top = row().apply { setPadding(dp(4f), 0, dp(16f), 0) }
        top.addView(FrameLayout(this).apply {
            contentDescription = "Back"
            background = pressable(box(0x00FFFFFF, 26f), 0x55FFFFFF)
            addView(VectorIconView(this@MeetingActivity, "back", Night.WHITE), FrameLayout.LayoutParams(dp(24f), dp(24f), Gravity.CENTER))
            setOnClickListener { finish() }
        }, LinearLayout.LayoutParams(dp(52f), dp(52f)))
        title = words("", 18f, Night.WHITE, 500).apply {
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        top.addView(title, space(0, weight = 1f, left = 2f, right = 10f))
        clock = words("", 17f, Night.WHITE, 500).apply { fontFeatureSettings = "tnum" }
        top.addView(clock)
        headColumn.addView(top, LinearLayout.LayoutParams(FILL, WRAP))
        stateRow = LinearLayout(this).apply {
            gravity = if (bigText) Gravity.START else Gravity.CENTER_VERTICAL
            orientation = if (bigText) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            minimumHeight = dp(52f)
            setPadding(dp(18f), 0, 0, 0)
        }
        state = words("", 18f, Night.WHITE, 500).apply { setShadowLayer(dpF(6f), 0f, 0f, Color.BLACK) }
        stateRow.addView(state)
        hush = button("Hush", Look.LIGHT, "Hush. Stop Nila talking") { session?.hush() }
        stateRow.addView(hush, space(left = if (bigText) 0f else 14f, top = if (bigText) 4f else 0f))
        headColumn.addView(stateRow, LinearLayout.LayoutParams(FILL, WRAP))
        said = column(18f).apply {
            gravity = Gravity.BOTTOM
            setPadding(paddingLeft, dp(12f), paddingRight, dp(14f))
        }
        saidScroll = ScrollView(this).apply {
            isFillViewport = true
            isVerticalScrollBarEnabled = false
            isVerticalFadingEdgeEnabled = true
            setFadingEdgeLength(dp(34f))
            addView(said, FrameLayout.LayoutParams(FILL, WRAP))
        }
        headColumn.addView(saidScroll, LinearLayout.LayoutParams(FILL, 0, 1f))
        saidScroll.addOnLayoutChangeListener { _, _, t, _, b, _, ot, _, ob -> if (b - t != ob - ot) toNewestLine() }
        head.addView(headColumn, FrameLayout.LayoutParams(FILL, FILL))
        root.addView(head, LinearLayout.LayoutParams(FILL, dp(300f)))
        root.addView(View(this).apply {
            background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, intArrayOf(0xFF6FA3A8.toInt(), Night.WHITE))
        }, LinearLayout.LayoutParams(FILL, dp(4f)))
    }

    private fun buildTrouble() {
        trouble = column(18f).apply {
            setBackgroundColor(0xFFFFF0BF.toInt())
            setPadding(paddingLeft, dp(12f), paddingRight, dp(12f))
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        troubleText = words("", 17f, Night.INK, 500)
        troubleActs = ButtonRow(this)
        trouble.addView(troubleText)
        trouble.addView(troubleActs, space(FILL, top = 10f))
        root.addView(trouble, LinearLayout.LayoutParams(FILL, WRAP))
    }

    private fun buildSheet() {
        sheet = ScrollView(this).apply {
            isFillViewport = true
            background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, intArrayOf(Night.MIST, Night.MIST_LOW))
        }
        val all = column()

        startPanel = column(20f).apply { setPadding(paddingLeft, dp(18f), paddingRight, dp(24f)) }
        startPanel.addView(words("Name of the meeting", 16f, Night.SOFT))
        nameField = field("Team meeting", 21f).apply {
            isSingleLine = true
            imeOptions = EditorInfo.IME_ACTION_DONE
            contentDescription = "Name of the meeting"
        }
        startPanel.addView(nameField, LinearLayout.LayoutParams(FILL, WRAP))
        startPanel.addView(View(this).apply { setBackgroundColor(Night.INK) }, LinearLayout.LayoutParams(FILL, dp(1.5f)))
        startButton = button("Start listening", Look.DARK) { begin() }.apply { minHeight = dp(58f); minimumHeight = dp(58f) }
        startPanel.addView(startButton, space(FILL, top = 16f))
        startPanel.addView(
            words(
                "Tell everyone that Nila is listening. The sound goes to your own computer and is not kept. Your AI model reads the words to write the notes.",
                16f, Night.SOFT,
            ),
            space(FILL, top = 16f),
        )
        stayWords = words("", 16f, Night.SOFT)
        startPanel.addView(stayWords, space(FILL, top = 10f))
        pastList = column()
        startPanel.addView(pastList, space(FILL, top = 20f))
        all.addView(startPanel)

        slidePanel = column(20f).apply { setPadding(paddingLeft, dp(22f), paddingRight, dp(24f)) }
        all.addView(slidePanel)
        buildLetter()
        all.addView(letter, space(FILL, left = 12f, top = 14f, right = 12f))
        notes = column(20f).apply { setPadding(paddingLeft, dp(16f), paddingRight, dp(24f)) }
        all.addView(notes)
        sheet.addView(all, FrameLayout.LayoutParams(FILL, WRAP))
        root.addView(sheet, LinearLayout.LayoutParams(FILL, 0, 1f))
    }

    private fun buildDock() {
        dock = column(16f).apply { setBackgroundColor(Night.DOCK) }
        slideRow = ButtonRow(this)
        dock.addView(slideRow, space(FILL, top = 10f))

        micRow = row()
        micButton = FrameLayout(this).apply {
            background = pressable(box(Night.INK, 30f), 0x55FFFFFF)
            micIcon = this
            setOnClickListener { micPressed() }
        }
        micRow.addView(micButton, LinearLayout.LayoutParams(dp(58f), dp(58f)))
        micWords = words("", 16f, Night.SOFT)
        micRow.addView(micWords, space(0, weight = 1f, left = 12f, right = 10f))
        endButton = button("End the meeting", Look.LINE, "End the meeting") {
            hideKeyboard()
            flushDraft()
            Nila.stopListening()
            session?.end()
        }
        micRow.addView(endButton)
        dock.addView(micRow, space(FILL, top = 10f))

        askRow = row().apply {
            background = box(Night.PAPER, 16f, Night.TEAL, 1.6f)
            setPadding(dp(16f), 0, dp(4f), 0)
        }
        askField = field(if (bigText) "Ask Nila" else "Ask Nila or add a note").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            imeOptions = EditorInfo.IME_ACTION_SEND
            // Set after the kind of text, which would put them back: a long question wraps, and the field stays 50 dp high.
            maxLines = if (bigText) 2 else 3
            setHorizontallyScrolling(false)
            minHeight = dp(50f)
            contentDescription = "Ask Nila or add a note"
            setOnEditorActionListener { _, what, _ -> (what == EditorInfo.IME_ACTION_SEND).also { if (it) ask() } }
        }
        askRow.addView(askField, LinearLayout.LayoutParams(0, WRAP, 1f))
        askRow.addView(FrameLayout(this).apply {
            contentDescription = "Give this to Nila"
            background = pressable(box(0x00FFFFFF, 14f))
            addView(VectorIconView(this@MeetingActivity, "send", Night.TEAL), FrameLayout.LayoutParams(dp(24f), dp(24f), Gravity.CENTER))
            setOnClickListener { ask() }
        }, LinearLayout.LayoutParams(dp(50f), dp(50f)))
        dock.addView(askRow, space(FILL, top = 10f))

        endedPanel = column()
        endedPanel.addView(words("The meeting has ended. The notes are kept on your computer.", 16f, Night.SOFT))
        val acts = ButtonRow(this)
        flow(acts, button("Share the notes", Look.LINE) { shareNotes() }, button("New meeting", Look.DARK) {
            flushDraft()
            draftId = ""
            nameField.setText("")
            session?.leave()
            sheet.scrollTo(0, 0)
        })
        endedPanel.addView(acts, space(FILL, top = 10f))
        dock.addView(endedPanel, space(FILL, top = 12f))
        root.addView(dock, LinearLayout.LayoutParams(FILL, WRAP))
    }

    // ------------------------------------------------------------- drawing --

    private val ticker = object : Runnable {
        private var beats = 0

        override fun run() {
            meeting?.takeIf { !it.ended }?.let { m ->
                val t = session!!.seconds(m).toInt()
                val minutes = String.format(Locale.US, "%02d:%02d", t / 60 % 60, t % 60)
                clock.text = if (t >= 3600) "${t / 3600}:$minutes" else minutes
            }
            // On the first page nothing else looks for the computer.
            if (++beats % 6 == 0 && meeting == null && !starting && !opening && session?.trouble?.first == Trouble.GONE) session?.look()
            main.postDelayed(this, 500)
        }
    }

    private fun mode() = meeting.let { m ->
        when {
            m == null -> "start"
            m.slides != null && !m.ended -> "slides"
            m.shownDrafts.isNotEmpty() -> "letter"
            m.ended -> "ended"
            else -> "listen"
        }
    }

    private fun draw() {
        val s = session
        val m = meeting
        val mode = mode()
        val mood = s?.mood ?: NilaMood.START
        Nila.remember(this, m.takeIf { !opening } ?: if (opening) return drawTrouble() else null)
        sky.show(mood)
        sky.calm = typing
        title.text = m?.title.orEmpty()
        clock.visibility = if (m != null && !m.ended) View.VISIBLE else View.GONE
        stateRow.visibility = if (m == null) View.GONE else View.VISIBLE
        state.text = wordsFor(mood, m?.busy.orEmpty())
        hush.visibility = if (s?.talking == true) View.VISIBLE else View.GONE
        drawSaid(m)
        drawTrouble()

        startPanel.visibility = if (mode == "start") View.VISIBLE else View.GONE
        if (mode == "start") drawStart()
        slidePanel.visibility = if (mode == "slides") View.VISIBLE else View.GONE
        letter.visibility = if (mode == "letter") View.VISIBLE else View.GONE
        notes.visibility = if (mode in listOf("letter", "listen", "ended")) View.VISIBLE else View.GONE
        if (m != null) {
            drawSlides(m)
            drawLetter(m)
            drawNotes(m)
            drawMic(s!!)
        }

        val writingLetter = typing && !askField.hasFocus()
        val going = m != null && !m.ended
        dock.visibility = if (m == null || writingLetter) View.GONE else View.VISIBLE
        slideRow.visibility = if (mode == "slides") View.VISIBLE else View.GONE
        micRow.visibility = if (going && !typing) View.VISIBLE else View.GONE
        askRow.visibility = if (going && mode != "slides") View.VISIBLE else View.GONE
        endedPanel.visibility = if (m?.ended == true) View.VISIBLE else View.GONE
        dock.setPadding(dp(16f), 0, dp(16f), dp(12f) + lowInset)
        sheet.setPadding(0, 0, 0, if (dock.visibility == View.GONE) lowInset else 0)
        // With no notification there is no listening with the screen off, so the screen stays on.
        if (s?.micOn == true && !NilaService.staying) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        lay()
    }

    /** How high the sky is, and where the moon and the horizon are, for what is happening now. */
    private fun lay() {
        val w = root.width - root.paddingLeft - root.paddingRight
        val h = root.height
        if (w <= 0 || h <= 0) return
        headColumn.setPadding(0, topInset, 0, 0)
        val mode = mode()
        val tight = typing || mode == "slides" || mode == "letter"
        val part = when {
            typing -> 0f
            tight && bigText -> .2f
            tight -> .245f
            mode == "start" -> .38f
            mode == "ended" -> .32f
            else -> .40f
        }
        stateRow.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.AT_MOST), 0)
        val fixed = topInset + dp(52f) + if (mode == "start") 0 else stateRow.measuredHeight
        val lineHigh = (dp(23f) * resources.configuration.fontScale).toInt()
        val least = fixed + when {
            typing -> dp(8f)
            mode == "start" -> (lineHigh * 4.4f).toInt()
            tight -> dp(26f) + (lineHigh * if (h > dp(700f)) 2.8f else 1.9f).toInt()
            else -> dp(26f) + lineHigh * 2
        }
        val high = maxOf((h * part).toInt(), least).coerceAtMost((h * if (typing) .5f else .56f).toInt().coerceAtLeast(fixed))
        if (head.layoutParams.height != high) {
            head.layoutParams.height = high
            head.requestLayout()
            saidScroll.setFadingEdgeLength(dp(if (tight) 12f else 34f))
            toNewestLine()
        }
        if (mode == "start") {
            val r = minOf(w * .16f, high * .23f)
            sky.put(w * .76f, topInset + dp(30f) + r, r, high * .76f)
        } else {
            // Under a slide or a draft there is less sky, so the moon is smaller and stays clear of the words.
            val r = if (typing) dpF(20f) else if (tight) minOf(w * .08f, dpF(29f)) else minOf(w * .105f, dpF(46f))
            sky.put(w - r - dpF(22f), topInset + dpF(54f) + r, r, high * if (typing) .97f else if (tight) .84f else .72f)
            (stateRow.layoutParams as LinearLayout.LayoutParams).rightMargin = (r * 2 + dpF(34f)).toInt()
        }
    }

    private fun toNewestLine() = saidScroll.post { if (meeting?.ended == true) saidScroll.scrollTo(0, 0) else saidScroll.fullScroll(View.FOCUS_DOWN) }

    private fun drawSaid(m: NilaMeeting?) {
        val shown = m?.lines?.takeLast(30).orEmpty()
        val small = mode() in listOf("slides", "letter")
        val key = if (m == null) "start" else "${m.id} ${m.ended} ${m.summary.takeIf { _ -> m.ended }} ${shown.lastOrNull()?.id} ${shown.size} $small"
        if (key == drawnLines) return
        drawnLines = key
        said.removeAllViews()
        fun add(text: CharSequence, size: Float, color: Int, weight: Int, gap: Float) = said.addView(
            words("", size, color, weight).apply {
                this.text = text
                setShadowLayer(dpF(5f), 0f, 0f, Color.BLACK)
            },
            space(FILL, top = gap),
        )
        when {
            m == null -> add("Nila sits in\nyour meeting and\nwrites the notes.", 27f, Night.WHITE, 500, 0f)
            m.ended -> add(m.summary.ifEmpty { m.title }, if (small) 17f else 19f, Night.WHITE, 500, 0f)
            else -> shown.forEachIndexed { i, l ->
                val by = when (l.who) { "nila" -> "Nila  "; "typed" -> "Typed  "; "call" -> "On the call  "; else -> "" }
                val newest = i == shown.size - 1
                add(
                    SpannableString(by + l.text).apply { setSpan(ForegroundColorSpan(Night.SHINE), 0, by.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE) },
                    if (!newest) 16f else if (small) 17f else 19f, if (newest) Night.WHITE else Night.SAID, if (newest) 500 else 400, 7f,
                )
            }
        }
        toNewestLine()
    }

    private fun drawTrouble() {
        val now = session?.trouble ?: if (session == null) Trouble.NOT_LINKED to NilaSession.NOT_LINKED else null
        val key = now.toString() + bigText
        if (key == drawnTrouble) return
        drawnTrouble = key
        trouble.visibility = if (now == null) View.GONE else View.VISIBLE
        val (what, text) = now ?: return
        troubleText.text = text
        val settings = button("Open Settings", Look.DARK) {
            startActivity(Intent(this, MainActivity::class.java).putExtra("tab", "settings").addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        }
        val close = button("Close", Look.LINE) { session?.dismiss(what) }
        when (what) {
            Trouble.NOT_LINKED, Trouble.KEY -> flow(troubleActs, settings)
            Trouble.GONE -> flow(troubleActs, button("Try now", Look.DARK) { if (meeting == null) session?.look() else session?.nudge() }, button("Open Settings", Look.LINE) { settings.performClick() })
            Trouble.OLD -> flow(troubleActs, button("Try again", Look.DARK) { session?.look() })
            Trouble.MIC_REFUSED -> flow(
                troubleActs,
                button("Allow the microphone", Look.DARK) { allowMic() },
                close,
            )
            Trouble.LEFT -> flow(troubleActs, button("Listen again", Look.DARK) { micPressed() }, button("Allow notifications", Look.LINE) { allowNotices() }, close)
            Trouble.MIC_LOST -> flow(troubleActs, button("Listen again", Look.DARK) { micPressed() }, close)
            else -> flow(troubleActs, close)
        }
    }

    private fun drawStart() {
        startButton.text = if (starting) "Starting" else "Start listening"
        startButton.able(!starting && session != null)
        stayWords.text = if (Nila.mayStay(this)) {
            "Nila goes on listening with the screen off, and a notification says so the whole time."
        } else {
            "Nila listens only while this screen is open. With Orvima's notifications allowed, Nila can go on with the screen off."
        }
        val past = session?.past.orEmpty().take(4)
        val key = past.toString()
        if (key == drawnPast) return
        drawnPast = key
        pastList.removeAllViews()
        if (past.isEmpty()) return
        pastList.addView(words("Earlier meetings", 17f, Night.TEAL, 500), space(low = 4f))
        for (p in past) {
            pastList.addView(line())
            val day = SimpleDateFormat("d MMM, HH:mm", Locale.getDefault()).format(Date((p.started * 1000).toLong()))
            pastList.addView(column().apply {
                minimumHeight = dp(56f)
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(8f), 0, dp(8f))
                background = pressable(box(0x00FFFFFF, 8f))
                addView(words(p.title, 17f, Night.INK, 500))
                addView(words(if (p.open) "$day. Still open" else day, 15f, Night.SOFT))
                setOnClickListener { session?.open(p.id) }
            }, LinearLayout.LayoutParams(FILL, WRAP))
        }
    }

    private fun drawMic(s: NilaSession) {
        val on = s.micOn
        micWords.text = when {
            s.ending -> "Finishing the notes"
            !on -> if (bigText) "Mic off" else "Microphone off"
            Nila.practice != null -> Nila.practice
            s.talking -> "Waiting for Nila"
            s.writingDown -> "Writing that down"
            s.hearing -> "Hearing you"
            else -> "Listening"
        }
        endButton.able(!s.ending)
        endButton.text = if (s.ending) "Ending" else if (bigText) "End" else "End the meeting"
        val look = "$on ${on && s.hearing}"
        if (look == micLook) return
        micLook = look
        micButton.contentDescription = if (on) "Turn the microphone off" else "Turn the microphone on"
        micButton.background = pressable(
            if (on) box(Night.INK, 30f, if (s.hearing) Night.SHINE else Night.INK, 3f) else box(Night.PAPER, 30f, Night.INK, 2f), 0x55888888,
        )
        micIcon.removeAllViews()
        micIcon.addView(VectorIconView(this, if (on) "mic" else "micoff", if (on) Night.WHITE else Night.INK), FrameLayout.LayoutParams(dp(26f), dp(26f), Gravity.CENTER))
    }

    // --------------------------------------------------------------- notes --

    private fun drawNotes(m: NilaMeeting) {
        val key = "${m.id} ${m.ended} ${m.summary} ${m.lines.isEmpty()} ${m.decisions} ${m.tasks} ${m.questions} ${m.busy == "drafting"} " +
            "${m.drafts.map { it.taskId + it.state }} $openNote $changingNote"
        if (key == drawnNotes || (changingNote.isNotEmpty() && typing && changingNote in drawnNotes)) return
        drawnNotes = key
        notes.removeAllViews()
        if (!m.ended) {
            notes.addView(
                words(
                    m.summary.ifEmpty { if (m.lines.size > 1) "The notes will gather here as people talk." else "Just talk. Say “Nila” when you want an answer, some ideas, or a letter written." },
                    17f, Night.SOFT,
                ),
                space(FILL, low = 18f),
            )
        }
        section("Decided", if (m.ended) "Nothing decided" else "Nothing decided yet", m.decisions, false, m)
        section("To do", if (m.ended) "Nothing to do" else "Nothing to do yet", m.tasks, true, m)
        section("Still open", "No open questions", m.questions, false, m)
    }

    private fun section(name: String, empty: String, rows: List<NilaNote>, tasks: Boolean, m: NilaMeeting) {
        notes.addView(words(name, 18f, Night.TEAL, 600).apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true })
        notes.addView(line(), space(FILL, dp(1f), top = 6f))
        if (rows.isEmpty()) notes.addView(words(empty, 17f, Night.SOFT), space(FILL, top = 10f))
        rows.forEachIndexed { i, n ->
            if (i > 0) notes.addView(line())
            notes.addView(note(n, tasks, m), LinearLayout.LayoutParams(FILL, WRAP))
        }
        notes.addView(View(this), LinearLayout.LayoutParams(1, dp(20f)))
    }

    private fun note(n: NilaNote, task: Boolean, m: NilaMeeting): View {
        val whole = row().apply { gravity = Gravity.TOP }
        if (task) {
            whole.addView(FrameLayout(this).apply {
                contentDescription = if (n.done) "Done: ${n.text}. Press to undo" else "Mark as done: ${n.text}"
                addView(FrameLayout(this@MeetingActivity).apply {
                    background = if (n.done) box(Night.TEAL, 7f) else box(0x66FFFFFF, 7f, Night.TEAL, 2f)
                    if (n.done) addView(VectorIconView(this@MeetingActivity, "check", Night.WHITE), FrameLayout.LayoutParams(dp(20f), dp(20f), Gravity.CENTER))
                }, FrameLayout.LayoutParams(dp(28f), dp(28f), Gravity.CENTER_VERTICAL or Gravity.START))
                setOnClickListener { session?.tick(n.id) }
            }, LinearLayout.LayoutParams(dp(48f), dp(52f)))
        }
        val side = column()
        if (changingNote == n.id) {
            val edit = field("", 18f).apply {
                setText(n.text)
                contentDescription = "Change this note"
                background = box(Night.PAPER, 12f, Night.TEAL, 1.6f)
                setPadding(dp(12f), dp(10f), dp(12f), dp(10f))
            }
            side.addView(edit, space(FILL, top = 8f))
            val acts = ButtonRow(this)
            flow(acts, button("Save", Look.DARK) {
                val text = edit.text.toString().trim()
                if (text.isNotEmpty() && text != n.text) session?.edit(n.id, text)
                doneChanging()
            }, button("Cancel", Look.PLAIN) { doneChanging() })
            side.addView(acts, space(FILL, top = 8f, low = 10f))
            edit.post {
                edit.requestFocus()
                edit.setSelection(edit.text.length)
                getSystemService(InputMethodManager::class.java).showSoftInput(edit, 0)
            }
        } else {
            side.addView(words(n.text, 18f, if (n.done) Night.SOFT else Night.INK, 500).apply {
                minHeight = dp(if (task) 0f else 48f)
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(if (task) 12f else 10f), 0, dp(if (task) 2f else 10f))
                if (n.done) paintFlags = paintFlags or android.graphics.Paint.STRIKE_THRU_TEXT_FLAG
            })
            if (task) side.addView(words("${n.who.ifEmpty { "No name yet" }}   ${n.by.ifEmpty { "No date yet" }}", 16f, Night.SOFT), space(FILL, low = 10f))
            if (task && n.draftable && !n.done && m.shownDrafts.none { it.taskId == n.id }) {
                val writing = m.busy == "drafting"
                side.addView(button(if (writing) "Writing a draft" else "Write the draft", Look.LINE) {
                    wantedTask = n.id
                    session?.askDraft(n.id)
                }.apply { able(!writing) }, space(low = 12f))
            }
            if (openNote == n.id) {
                val acts = ButtonRow(this)
                flow(acts, button("Change", Look.LINE) {
                    changingNote = n.id
                    draw()
                }, button("Remove", Look.LINE) {
                    openNote = ""
                    session?.remove(n.id)
                })
                side.addView(acts, space(FILL, low = 12f))
            }
            side.isClickable = true
            side.contentDescription = listOf(n.text, n.who, n.by, "Press to change or remove").filter { it.isNotEmpty() }.joinToString(". ").replace("?.", "?")
            side.setOnClickListener {
                openNote = if (openNote == n.id) "" else n.id
                draw()
            }
        }
        whole.addView(side, LinearLayout.LayoutParams(0, WRAP, 1f))
        return whole
    }

    private fun doneChanging() {
        hideKeyboard()
        changingNote = ""
        openNote = ""
        draw()
    }

    // -------------------------------------------------------------- slides --

    private fun drawSlides(m: NilaMeeting) {
        val s = m.slides
        val key = if (s == null) "" else m.id + s.key
        if (key == drawnSlide) return
        drawnSlide = key
        if (s == null) return
        val now = s.now
        slidePanel.removeAllViews()
        slidePanel.addView(words("${s.at + 1} of ${s.items.size}   ${s.title}", 16f, Night.SOFT))
        slidePanel.addView(words(now.title, 32f, Night.INK, 600).apply {
            letterSpacing = -.02f
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
        }, space(FILL, top = 10f, low = 12f))
        now.points.forEachIndexed { i, p ->
            if (i > 0) slidePanel.addView(line())
            slidePanel.addView(words(p, 21f, Night.INK), space(FILL, top = 14f, low = 14f))
        }
        // What Nila says about it, for anyone who can't hear it.
        if (now.say.isNotEmpty()) slidePanel.addView(words(now.say, 17f, Night.SOFT), space(FILL, top = 14f))
        sheet.scrollTo(0, 0)
        flow(
            slideRow,
            button("Back", Look.LINE, "Slide before") { session?.turn(s.at - 1) }.apply { able(s.at > 0) },
            button("Next", Look.DARK, "Next slide") { session?.turn(s.at + 1) }.apply { able(s.at < s.items.size - 1) },
            button("Close slides", Look.PLAIN) { session?.closeSlides() },
        )
    }

    // -------------------------------------------------------------- drafts --

    private fun buildLetter() {
        letter = column(16f).apply {
            background = box(Night.PAPER, 18f, 0x330A6B72)
            setPadding(paddingLeft, dp(14f), paddingRight, dp(16f))
        }
        letterState = words("", 17f, Night.INK, 600)
        letter.addView(letterState)
        letterTurn = row()
        letter.addView(letterTurn, LinearLayout.LayoutParams(FILL, WRAP))
        fun named(name: TextView, field: EditText) = LinearLayout(this).apply {
            orientation = if (bigText) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(name, LinearLayout.LayoutParams(if (bigText) FILL else dp(76f), WRAP))
            addView(field, if (bigText) LinearLayout.LayoutParams(FILL, WRAP) else LinearLayout.LayoutParams(0, WRAP, 1f))
        }
        val watcher = object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                if (filling) return
                draftDirty = true
                meeting?.let { m -> m.shownDrafts.firstOrNull { it.id == draftId }?.let { drawActs(m, it) } }
            }
        }
        toField = field("No address yet").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
            minHeight = dp(50f)
            contentDescription = "To"
        }
        subjectName = words("Subject", 16f, Night.SOFT)
        subjectField = field("").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
        }
        bodyField = field("").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            gravity = Gravity.TOP
            contentDescription = "The text"
            setLineSpacing(dpF(3f), 1f)
        }
        toRow = named(words("To", 16f, Night.SOFT), toField)
        letter.addView(line(), space(FILL, dp(1f), top = 8f))
        letter.addView(toRow)
        letter.addView(line())
        letter.addView(named(subjectName, subjectField))
        letter.addView(line())
        letter.addView(bodyField, LinearLayout.LayoutParams(FILL, WRAP))
        letterActs = ButtonRow(this)
        letter.addView(letterActs, space(FILL, top = 8f))
        letterNote = words("", 16f, Night.SOFT)
        letter.addView(letterNote, space(FILL, top = 10f))
        for (f in listOf(toField, subjectField, bodyField)) {
            f.addTextChangedListener(watcher)
            f.setOnFocusChangeListener { _, on -> if (!on) flushDraft() }
        }
    }

    private fun drawLetter(m: NilaMeeting) {
        val all = m.shownDrafts
        if (all.isEmpty()) {
            draftId = ""
            return
        }
        all.firstOrNull { wantedTask.isNotEmpty() && it.taskId == wantedTask }?.let {
            wantedTask = ""
            show(it.id)
            sheet.scrollTo(0, 0)
        }
        // A new version has a new id. Follow it, but never put it under a finger that meant the old one.
        val d = all.firstOrNull { it.id == draftId }
            ?: m.drafts.firstOrNull { it.id == draftId }?.let { gone -> all.firstOrNull { it.taskId == gone.taskId } }
            ?: all.firstOrNull { it.state == "waiting" } ?: all.first()
        if (d.id != draftId) {
            draftId = d.id
            draftDirty = false
        }
        val mail = d.kind == "mail"
        if (!draftDirty) {
            filling = true
            for ((f, v) in listOf(toField to d.to, subjectField to d.subject, bodyField to d.body)) if (f.text.toString() != v) f.setText(v)
            filling = false
        }
        for (f in listOf(toField, subjectField, bodyField)) f.isEnabled = d.state != "sent"
        toRow.visibility = if (mail) View.VISIBLE else View.GONE
        subjectName.text = if (mail) "Subject" else "Title"
        subjectField.contentDescription = subjectName.text
        letterState.text = when {
            d.state == "sent" -> "Sent"
            d.state == "saved" -> if (mail) "Saved on your computer. It has not been sent." else "Saved on your computer."
            mail -> "A draft. Nothing has been sent yet."
            else -> "A draft. Nothing has been saved yet."
        }
        val at = all.indexOf(d)
        val turn = "$at ${all.size} ${all.map { it.id }}"
        if (letterTurn.tag != turn) {
            letterTurn.tag = turn
            letterTurn.removeAllViews()
            letterTurn.visibility = if (all.size > 1) View.VISIBLE else View.GONE
            fun side(icon: String, name: String, to: Int) = FrameLayout(this).apply {
                contentDescription = name
                background = pressable(box(0x00FFFFFF, 14f))
                isEnabled = to in all.indices
                alpha = if (isEnabled) 1f else .3f
                addView(VectorIconView(this@MeetingActivity, icon, Night.INK), FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER))
                setOnClickListener {
                    flushDraft()
                    show(all[to].id)
                    draw()
                }
            }
            letterTurn.addView(side("back", "Draft before", at - 1), LinearLayout.LayoutParams(dp(48f), dp(48f)))
            letterTurn.addView(words("Draft ${at + 1} of ${all.size}", 16f, Night.INK), space(left = 4f, right = 4f))
            letterTurn.addView(side("next", "Next draft", at + 1), LinearLayout.LayoutParams(dp(48f), dp(48f)))
        }
        drawActs(m, d)
    }

    private fun show(id: String) {
        draftId = id
        draftDirty = false
    }

    /** The buttons under a draft. The press on Send it here is the only thing in the app that sends one. */
    private fun drawActs(m: NilaMeeting, d: NilaDraft) {
        val s = session ?: return
        val to = toField.text.toString().trim()
        val way = wayOut(d.kind, d.state, to, m.canSend)
        val busy = s.busyDraft == d.id
        letterNote.text = when {
            d.note.isNotEmpty() -> d.note
            d.id in handedOver -> "Handed to your other app. It is not sent until you send it there."
            d.id in savedAt -> "Saved to ${savedAt[d.id]}"
            way == DraftWay.NONE -> "Sent to ${d.to}"
            way == DraftWay.SEND -> "It goes to $to only when you press Send it."
            way == DraftWay.SHARE -> ""
            m.canSend -> "Add an address and you can send it from here."
            else -> "You send it yourself, from your mail app."
        }
        letterNote.visibility = if (letterNote.text.isEmpty()) View.GONE else View.VISIBLE
        val key = "${d.id} $way $busy $bigText"
        if (key == drawnActs) return
        drawnActs = key
        val save = button("Save", Look.LINE, "Save on your computer") {
            hideKeyboard()
            s.saveDraft(d.id, toField.text.toString(), subjectField.text.toString(), bodyField.text.toString()) { reply ->
                main.post {
                    if (reply.fine) reply.body.optString("path").takeIf { it.isNotEmpty() }?.let { savedAt[d.id] = it }
                    draftDirty = draftDirty && !reply.fine
                    draw()
                }
            }
        }
        val drop = button("Not now", Look.PLAIN, "Put this draft away") {
            draftDirty = false
            hideKeyboard()
            s.dropDraft(d.id)
        }
        val out = when (way) {
            DraftWay.NONE -> null
            DraftWay.SEND -> button(if (busy) "Sending" else "Send it", Look.SHINE) {
                hideKeyboard()
                s.sendDraft(d.id, toField.text.toString(), subjectField.text.toString(), bodyField.text.toString()) { reply ->
                    main.post {
                        draftDirty = draftDirty && !reply.fine
                        draw()
                    }
                }
            }.apply { filterTouchesWhenObscured = true } // not through a window that another app put on top
            DraftWay.MAIL_APP -> button("Open in mail app", Look.SHINE) { handOver(d, mail = true) }
            DraftWay.SHARE -> button("Share", Look.SHINE) { handOver(d, mail = false) }
        }
        if (out == null) letterActs.removeAllViews() else flow(letterActs, out, save, drop)
        for (i in 0 until letterActs.childCount) (letterActs.getChildAt(i) as Button).able(!busy)
    }

    private fun flushDraft() {
        val d = meeting?.drafts?.firstOrNull { it.id == draftId } ?: return
        if (!draftDirty || d.state == "sent") return
        val now = listOf(toField, subjectField, bodyField).map { it.text.toString() }
        session?.editDraft(d.id, now[0], now[1], now[2]) { fine ->
            // What was typed since then is still to be kept.
            main.post { if (fine && d.id == draftId && now == listOf(toField, subjectField, bodyField).map { it.text.toString() }) draftDirty = false }
        }
    }

    /** Opens the phone's own mail app, or its share sheet, with the words filled in. The person sends it there. */
    private fun handOver(d: NilaDraft, mail: Boolean) {
        hideKeyboard()
        flushDraft()
        val to = toField.text.toString().trim()
        val subject = subjectField.text.toString()
        val body = bodyField.text.toString()
        val share = Intent.createChooser(
            Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, subject).putExtra(Intent.EXTRA_TEXT, body), null,
        )
        try {
            if (!mail) throw ActivityNotFoundException()
            startActivity(Intent(Intent.ACTION_SENDTO, Uri.parse(mailLink(to, subject, body))).putExtra(Intent.EXTRA_SUBJECT, subject).putExtra(Intent.EXTRA_TEXT, body))
        } catch (_: ActivityNotFoundException) {
            startActivity(share)
        }
        handedOver.add(d.id)
        draw()
    }

    private fun shareNotes() {
        val m = meeting ?: return
        startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, m.title).putExtra(Intent.EXTRA_TEXT, notesText(m)), null))
    }

    // ------------------------------------------------- start, mic, typing --

    /** First whether the computer is there, then the microphone, then the meeting. */
    private fun begin() {
        val s = session ?: return
        hideKeyboard()
        starting = true
        draw()
        s.look { there ->
            main.post {
                if (isDestroyed) return@post
                if (there && !Nila.mayHear(this)) askForMic() else if (there) start() else notStarted()
            }
        }
    }

    private fun notStarted() {
        starting = false
        draw()
    }

    private fun start() {
        val s = session ?: return notStarted()
        s.start(nameField.text.toString()) { fine ->
            main.post {
                starting = false
                if (fine && Nila.onChange != null) Nila.startListening(this) // still on this screen
                draw()
            }
        }
    }

    private fun askForMic() {
        val wanted = mutableListOf(Manifest.permission.RECORD_AUDIO)
        // The notification is what lets Nila go on with the screen off, so it is asked for together.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !Nila.mayStay(this)) wanted.add(Manifest.permission.POST_NOTIFICATIONS)
        requestPermissions(wanted.toTypedArray(), 411)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != 411) return
        if (Nila.mayHear(this)) {
            session?.tell(Trouble.MIC_REFUSED, null)
            if (starting) start() else if (meeting != null) Nila.startListening(this)
            return
        }
        session?.tell(
            Trouble.MIC_REFUSED,
            "Nila can't hear, because Orvima may not use the microphone." + if (meeting != null) " You can still type." else " Allow it, then start.",
        )
        notStarted()
    }

    /** Android shows its question only twice. After that the switch is in its settings. */
    private fun allowMic() {
        if (Nila.mayHear(this)) {
            session?.tell(Trouble.MIC_REFUSED, null)
        } else if (shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) {
            askForMic()
        } else {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
            toast("Press Permissions, then Microphone")
        }
    }

    private fun allowNotices() {
        val asks = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)
        if (asks) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 412)
        } else {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        }
    }

    private fun micPressed() {
        val s = session ?: return
        when {
            s.micOn -> Nila.stopListening()
            Nila.mayHear(this) -> Nila.startListening(this)
            else -> askForMic()
        }
        draw()
    }

    private fun ask() {
        val text = askField.text.toString().trim()
        if (text.isEmpty()) return
        askField.setText("")
        hideKeyboard()
        session?.say(text) { fine -> if (!fine) main.post { if (askField.text.isEmpty()) askField.setText(text) } }
    }

    // --------------------------------------------------------- coming, going --

    override fun onStart() {
        super.onStart()
        val before = session
        val s = Nila.connect(this)
        if (s !== before) drawnTrouble = ""
        Nila.onChange = { draw() }
        Nila.screenSeen()
        if (Nila.mayHear(this)) s?.tell(Trouble.MIC_REFUSED, null)
        if (s != null && s.meeting == null && !starting) {
            val id = Nila.openOne(this)
            if (id.isEmpty()) {
                s.look()
            } else {
                opening = true
                s.open(id) { main.post { opening = false; if (s.meeting?.ended == true) s.leave(); if (s.meeting == null) s.look(); draw() } }
            }
        }
        draw()
        ticker.run()
    }

    override fun onStop() {
        main.removeCallbacks(ticker)
        if (!isChangingConfigurations) {
            Nila.onChange = null
            Nila.screenLeft()
        }
        flushDraft()
        super.onStop()
    }
}

/** Buttons side by side, and on the next line where they don't fit. */
private class ButtonRow(context: android.content.Context) : ViewGroup(context) {
    private val gap = context.dp(8f)

    /** Puts every button in its place, or only counts, and says how high that is. */
    private fun place(width: Int, put: Boolean): Int {
        var x = 0
        var y = 0
        var high = 0
        for (i in 0 until childCount) {
            val b = getChildAt(i)
            if (x > 0 && x + b.measuredWidth > width) {
                x = 0
                y += high + gap
                high = 0
            }
            if (put) b.layout(x, y, x + b.measuredWidth, y + b.measuredHeight)
            x += b.measuredWidth + gap
            high = maxOf(high, b.measuredHeight)
        }
        return y + high
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        for (i in 0 until childCount) {
            getChildAt(i).measure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.AT_MOST), MeasureSpec.makeMeasureSpec(0, MeasureSpec.UNSPECIFIED))
        }
        setMeasuredDimension(width, place(width, false))
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        place(right - left, true)
    }
}
