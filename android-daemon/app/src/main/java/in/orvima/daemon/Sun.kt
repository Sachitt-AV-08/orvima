package `in`.orvima.daemon

import android.accessibilityservice.AccessibilityService
import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RadialGradient
import android.graphics.Rect
import android.graphics.Shader
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.view.WindowManager
import android.view.WindowManager.LayoutParams
import android.view.animation.DecelerateInterpolator
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.hypot
import kotlin.math.sin

enum class SunMood { IDLE, LISTENING, WORKING, WAITING }

/** The sun itself: still when idle, sea rolling over it while it works, rays while it listens or speaks. */
open class SunBall(context: Context) : View(context) {
    var mood = SunMood.IDLE
        set(value) {
            field = value
            invalidate()
        }
    var speaking: () -> Boolean = { false }
    private val halo = Paint(Paint.ANTI_ALIAS_FLAG)
    private val disc = Paint(Paint.ANTI_ALIAS_FLAG)
    private val sea = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        color = Color.WHITE
    }
    private val round = Path()
    private val wave = Path()

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        val c = w / 2f
        val r = w * RADIUS
        halo.shader = RadialGradient(c, c, c, intArrayOf(Color.parseColor("#B3FF9A4D"), Color.parseColor("#40FF8A3D"), Color.TRANSPARENT), floatArrayOf(.5f, .72f, 1f), Shader.TileMode.CLAMP)
        disc.shader = LinearGradient(0f, c - r, 0f, c + r, intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")), null, Shader.TileMode.CLAMP)
        round.reset()
        round.addCircle(c, c, r, Path.Direction.CW)
        ring.strokeWidth = w * .035f
    }

    override fun onDraw(canvas: Canvas) {
        val c = width / 2f
        val still = !Movement.on(context)
        val t = if (still) 0f else SystemClock.uptimeMillis() % 100_000L / 1000f
        val talking = speaking()
        val swell = when {
            talking -> 1f + .05f * sin(t * 11f) + .03f * sin(t * 17f)
            mood == SunMood.LISTENING -> 1f + .05f * sin(t * 5f)
            else -> 1f
        }
        canvas.drawCircle(c, c, c * swell.coerceAtMost(1f), halo)
        canvas.save()
        canvas.scale(swell, swell, c, c)
        canvas.drawPath(round, disc)
        if (mood == SunMood.WORKING) {
            val r = width * RADIUS
            canvas.save()
            canvas.clipPath(round)
            for (layer in 0..1) {
                val level = c + r * (.18f + layer * .22f) + r * .06f * sin(t * 1.3f)
                wave.reset()
                wave.moveTo(c - r, height.toFloat())
                for (i in 0..16) {
                    val x = c - r + 2 * r * i / 16
                    wave.lineTo(x, level + r * .09f * sin(i * .55f + t * (3f - layer) + layer * 2f))
                }
                wave.lineTo(c + r, height.toFloat())
                wave.close()
                sea.color = Color.parseColor(if (layer == 0) "#CC2FA3A6" else "#F20D5F68")
                canvas.drawPath(wave, sea)
            }
            canvas.restore()
        }
        canvas.restore()
        if (mood == SunMood.WAITING || mood == SunMood.LISTENING) canvas.drawCircle(c, c, width * (RADIUS + .045f), ring)
        if (!still && (talking || mood == SunMood.LISTENING || mood == SunMood.WORKING)) postInvalidateOnAnimation()
        else if (!still) postInvalidateDelayed(400)
    }

    companion object {
        const val RADIUS = .34f
    }
}

/**
 * Orvima out of the way: the app shrinks to a sun that sits over whatever is open. Tap it for the menu, hold it
 * to talk, drag it anywhere. When a task ends it says so and tucks itself into the edge of the screen.
 * Everything here runs on the main thread; the service posts to it.
 */
@SuppressLint("ClickableViewAccessibility")
class OrvimaSun(private val service: OrvimaAccessibilityService) {
    private val main = Handler(Looper.getMainLooper())
    private val windows = service.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    private val prefs = service.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
    private val size = service.dp(84f)
    private var ball: SunBall? = null
    private var spot: LayoutParams? = null
    private var bubble: View? = null
    private var menu: View? = null
    private var opening: Play? = null
    private var leaving: Play? = null
    private var unfolded = 0f
    private val press = Press()
    private var tucked = false
    private var glide: ValueAnimator? = null
    @Volatile
    private var falling: HoleView? = null

    /** Orvima's screen is still on its way into the hole. */
    val makingRoom get() = falling != null
    private var onlyForTask = false
    private var hearing: SpeechRecognizer? = null
    private var voice: OrvimaTts? = null
    val board = DrawLayer(service, this)

    val switchedOn get() = prefs.getBoolean("sun_on", false)
    val visible get() = ball != null
    val busy get() = service.taskRunning

    private val hideBubble = Runnable { dropBubble() }
    private val tuckAway = Runnable { tuck() }

    // The app calls these as it opens and closes.

    fun appLeft() {
        if (switchedOn) rise()
    }

    fun appOpened() {
        dropMenu()
        set()
    }

    // Showing and hiding.

    /** Orvima's screen, which looks like [shot], falls into a small black hole and the sun is left in its place. [shown] once it covers the screen. */
    fun swallow(shot: Bitmap, shown: () -> Unit) {
        if (ball != null || falling != null) return shown()
        val screen = screen()
        val x = if (low) screen.width() / 2f else if (prefs.getBoolean("sun_left", false)) size / 2f else screen.width() - size / 2f
        val y = if (low) lowY(screen) + size / 2f else screen.height() * prefs.getFloat("sun_height", .62f) + size / 2f
        val view = HoleView(service, shot, x, y, size * SunBall.RADIUS, { !OrvimaAccessibilityService.appInFront }, shown) { land() }
        val at = panel(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT).apply {
            flags = flags or LayoutParams.FLAG_NOT_TOUCHABLE
            title = "Orvima makes room"
        }
        onlyForTask = !switchedOn
        if (add(view, at)) {
            falling = view
        } else {
            shown()
            rise()
        }
    }

    /** The hole has become the sun, or, with [atOnce], something came up that must not be covered. */
    private fun land(atOnce: Boolean = false) {
        val view = falling ?: return
        falling = null
        rise(grow = false)
        if (atOnce) return drop(view)
        // The real sun needs a moment to be drawn, and without this there would be none for that moment.
        view.animate().alpha(0f).setStartDelay(250).setDuration(200).withEndAction { drop(view) }.start()
    }

    private val low get() = prefs.getBoolean("sun_low", true)

    private fun lowY(screen: Rect) = screen.height() - size - service.dp(64f)

    fun rise(greet: Boolean = false, grow: Boolean = true) {
        if (falling != null) return
        if (ball == null) {
            val screen = screen()
            val view = SunBall(service).apply {
                defaultFocusHighlightEnabled = false
                contentDescription = "Orvima. Tap for the menu, hold to talk"
                speaking = { voice?.speaking == true }
                setOnTouchListener(Touch())
                setOnClickListener { openMenu() }
            }
            val at = panel(size, size).apply {
                gravity = Gravity.TOP or Gravity.START
                x = if (low) (screen.width() - size) / 2 else if (prefs.getBoolean("sun_left", false)) 0 else screen.width() - size
                y = if (low) lowY(screen) else (screen.height() * prefs.getFloat("sun_height", .62f)).toInt()
                title = "Orvima's sun"
            }
            if (!add(view, at)) return
            ball = view
            spot = at
            if (grow) {
                view.scaleX = .2f
                view.scaleY = .2f
                view.animate().scaleX(1f).scaleY(1f).setDuration(380).setInterpolator(DecelerateInterpolator()).start()
            }
        }
        tucked = false
        main.removeCallbacks(tuckAway)
        ball?.alpha = 1f
        ball?.mood = if (busy) SunMood.WORKING else SunMood.IDLE
        settle()
        if (greet && !busy) say("I'm here. Tap me, or hold to talk.", aloud = false)
    }

    /** Off the screen altogether. */
    fun set() {
        main.removeCallbacks(tuckAway)
        glide?.cancel()
        falling?.let { drop(it) }
        falling = null
        onlyForTask = false
        dropBubble()
        hearing?.destroy()
        hearing = null
        ball?.let { drop(it) }
        ball = null
        spot = null
    }

    fun close() {
        set()
        dropMenu(atOnce = true)
        board.close()
        voice?.shutdown()
        voice = null
    }

    private fun tuck() {
        if (ball == null || busy) return
        if (onlyForTask) return set() // it was only here to show how the task went
        dropBubble()
        tucked = true
        ball?.animate()?.alpha(.8f)?.setDuration(300)?.start()
        settle()
    }

    /** Glides to the middle of the bottom or the nearer side; tucked, most of it is past the edge. */
    private fun settle(dragged: Boolean = false) {
        val at = spot ?: return
        val screen = screen()
        val middle = at.x + size / 2
        val left = middle < screen.width() / 2
        val low = if (dragged) at.y + size / 2 > screen.height() * .78f && kotlin.math.abs(middle - screen.width() / 2) < screen.width() * .2f else low
        val past = if (tucked) (size * .52f).toInt() else (size * .1f).toInt()
        val toX = if (low) (screen.width() - size) / 2 else if (left) -past else screen.width() - size + past
        val toY = when {
            low && tucked -> screen.height() - size + past
            low -> lowY(screen)
            else -> at.y.coerceIn(service.dp(36f), lowY(screen))
        }
        prefs.edit().putBoolean("sun_low", low).apply()
        if (!low) prefs.edit().putBoolean("sun_left", left).putFloat("sun_height", toY / screen.height().toFloat()).apply()
        val fromX = at.x
        val fromY = at.y
        glide?.cancel()
        glide = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 260
            interpolator = DecelerateInterpolator()
            addUpdateListener {
                val f = it.animatedValue as Float
                move(fromX + ((toX - fromX) * f).toInt(), fromY + ((toY - fromY) * f).toInt())
            }
            start()
        }
    }

    private fun move(x: Int, y: Int) {
        val at = spot ?: return
        at.x = x
        at.y = y
        ball?.let { update(it, at) }
    }

    fun screenTurned() {
        if (ball != null) settle()
    }

    private inner class Touch : View.OnTouchListener {
        private var downX = 0f
        private var downY = 0f
        private var fromX = 0
        private var fromY = 0
        private var dragging = false
        private var talking = false
        private val hold = Runnable {
            talking = true
            ball?.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            listen()
        }

        override fun onTouch(v: View, e: MotionEvent): Boolean {
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    glide?.cancel()
                    downX = e.rawX
                    downY = e.rawY
                    fromX = spot?.x ?: 0
                    fromY = spot?.y ?: 0
                    dragging = false
                    talking = false
                    main.postDelayed(hold, ViewConfiguration.getLongPressTimeout().toLong())
                }
                MotionEvent.ACTION_MOVE -> {
                    if (!dragging && !talking && hypot(e.rawX - downX, e.rawY - downY) > ViewConfiguration.get(service).scaledTouchSlop) {
                        dragging = true
                        main.removeCallbacks(hold)
                        main.removeCallbacks(tuckAway)
                        dropBubble()
                        tucked = false
                        ball?.alpha = 1f
                    }
                    if (dragging) move(fromX + (e.rawX - downX).toInt(), fromY + (e.rawY - downY).toInt())
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    main.removeCallbacks(hold)
                    when {
                        dragging -> settle(dragged = true)
                        talking -> hearing?.stopListening()
                        e.actionMasked == MotionEvent.ACTION_UP -> v.performClick()
                    }
                }
            }
            return true
        }
    }

    // What it says.

    /** Words beside the sun, and out loud if the person has left speaking on. */
    fun say(text: String, aloud: Boolean = true, forMs: Long = 6000) {
        if (aloud) speak(text)
        val at = spot ?: return
        dropBubble()
        val left = at.x + size / 2 < screen().width() / 2
        val words = TextView(service).apply {
            this.text = text
            textSize = 16f
            typeface = service.face(500)
            setTextColor(Glass.INK)
            setPadding(service.dp(16f), service.dp(12f), service.dp(16f), service.dp(12f))
            maxWidth = minOf(service.dp(280f), screen().width() - size - service.dp(20f))
            maxLines = 6
            background = Glass.pane(service, 20f)
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        val place = panel(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            flags = flags or LayoutParams.FLAG_NOT_TOUCHABLE
            if (low) { // above it, or a long line would run off the side
                words.measure(View.MeasureSpec.makeMeasureSpec(words.maxWidth, View.MeasureSpec.AT_MOST), View.MeasureSpec.UNSPECIFIED)
                gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
                y = at.y - words.measuredHeight + service.dp(4f)
            } else {
                gravity = Gravity.TOP or if (left) Gravity.START else Gravity.END
                x = (size * .92f).toInt()
                y = at.y + service.dp(14f)
            }
            title = "Orvima says"
        }
        if (add(words, place)) bubble = words
        main.removeCallbacks(hideBubble)
        main.postDelayed(hideBubble, forMs)
    }

    fun speak(text: String) {
        if (!prefs.getBoolean("tts_enabled", true)) return
        val ready = voice
        if (ready != null) {
            ready.speak(text)
        } else {
            var waiting: String? = text
            voice = OrvimaTts(service) {
                main.post {
                    ball?.invalidate()
                    val first = waiting
                    if (first != null && voice?.ready == true) {
                        waiting = null
                        voice?.speak(first)
                    }
                }
            }
        }
    }

    fun hush() = voice?.stop()

    // What the service tells it about a task.

    fun taskStarted(goal: String) {
        main.removeCallbacks(tuckAway)
        if (switchedOn && !OrvimaAccessibilityService.appInFront) rise()
        ball?.mood = SunMood.WORKING
        say("On it: ${goal.take(80)}", aloud = false) // they know what they asked
    }

    fun taskStep(words: String) {
        ball?.mood = SunMood.WORKING
        if (words.isNotEmpty()) say(words, aloud = false)
    }

    fun taskWaits() {
        land(atOnce = true)
        dropBubble()
        dropMenu(atOnce = true)
        ball?.mood = SunMood.WAITING
    }

    /** Says how it went, then gets out of the way. */
    /** Not [aloud] when a call is about to say it. */
    fun taskEnded(words: String, aloud: Boolean = true) {
        ball?.mood = SunMood.IDLE
        if (words.isNotEmpty()) say(words, aloud, TUCK_MS)
        main.removeCallbacks(tuckAway)
        main.postDelayed(tuckAway, TUCK_MS)
    }

    // Listening.

    private fun listen() {
        hush()
        dropMenu()
        if (service.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED ||
            !SpeechRecognizer.isRecognitionAvailable(service)
        ) {
            openApp("voice")
            return
        }
        tucked = false
        main.removeCallbacks(tuckAway)
        ball?.alpha = 1f
        ball?.mood = SunMood.LISTENING
        say("Listening. Let go when you're done.", aloud = false, forMs = 15000)
        hearing?.destroy()
        hearing = SpeechRecognizer.createSpeechRecognizer(service).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
                override fun onPartialResults(partialResults: Bundle?) {}
                override fun onError(error: Int) {
                    ball?.mood = if (busy) SunMood.WORKING else SunMood.IDLE
                    if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) openApp("voice")
                    else say("I didn't catch that. Hold me and try again.", aloud = false)
                }
                override fun onResults(results: Bundle?) {
                    ball?.mood = if (busy) SunMood.WORKING else SunMood.IDLE
                    val said = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                    if (said.isEmpty()) say("I didn't catch that. Hold me and try again.", aloud = false) else ask(said, false)
                }
            })
            startListening(
                Tongue.listen(
                    service,
                    Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM),
                ),
            )
        }
    }

    private fun ask(goal: String, showMe: Boolean) {
        if (busy) {
            say("I'm still on the last task. Tap me to stop it.")
            return
        }
        service.runGoalOnDevice(
            goal,
            prefs.getString("brain_url", "") ?: "",
            prefs.getString("brain_key", "") ?: "",
            prefs.getString("brain_model", "") ?: "",
            showMe = showMe || Doing.wantsGuide(goal),
        )
    }

    private fun openApp(tab: String) {
        service.startActivity(WaysIn.open(service, tab))
    }

    // The menu.

    fun openMenu() {
        if (menu != null) return dropMenu()
        if (OrvimaAccessibilityService.pendingGate != null) return
        main.removeCallbacks(tuckAway)
        leaving?.finish()
        dropBubble()
        tucked = false
        ball?.alpha = 1f
        settle()
        val box = LinearLayout(service).apply {
            orientation = LinearLayout.VERTICAL
            background = Glass.pane(service, 28f)
            elevation = service.dpF(12f)
            setPadding(service.dp(14f), service.dp(14f), service.dp(14f), service.dp(10f))
        }
        if (busy) {
            box.addView(TextView(service).apply {
                text = OrvimaAccessibilityService.brainLogs.firstOrNull()?.removePrefix("Goal: ") ?: "Working"
                textSize = 17f
                typeface = service.face(500)
                setTextColor(Glass.INK)
                setPadding(service.dp(6f), service.dp(4f), service.dp(6f), service.dp(12f))
                maxLines = 2
            })
            box.addView(Glass.button(service, "Stop the task", sun = true) {
                dropMenu()
                service.stopOnDeviceBrain()
            }, LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, service.dp(52f)))
        } else {
            val field = EditText(service).apply {
                hint = "What should I do here?"
                textSize = 17f
                typeface = service.face(400)
                setTextColor(Glass.INK)
                setHintTextColor(Glass.SOFT)
                background = service.roundedBox(Color.parseColor("#24FFFFFF"), radiusDp = 18f)
                setPadding(service.dp(16f), service.dp(14f), service.dp(16f), service.dp(14f))
                setSingleLine()
                imeOptions = EditorInfo.IME_ACTION_GO
            }
            fun go(showMe: Boolean) {
                val goal = field.text.toString().trim()
                if (goal.isEmpty()) {
                    field.requestFocus()
                    field.hint = "Type it here, or hold the sun to talk"
                    return
                }
                dropMenu()
                // Let the keyboard and the menu leave the screen, so the first look sees the app.
                main.postDelayed({ ask(goal, showMe) }, 450)
            }
            field.setOnEditorActionListener { _, _, _ ->
                go(false)
                true
            }
            box.addView(field)
            box.addView(LinearLayout(service).apply {
                setPadding(0, service.dp(10f), 0, service.dp(6f))
                addView(Glass.button(service, "Do it", sun = true) { go(false) }, LinearLayout.LayoutParams(0, service.dp(52f), 1f).apply { rightMargin = service.dp(10f) })
                addView(Glass.button(service, "Show me how") { go(true) }, LinearLayout.LayoutParams(0, service.dp(52f), 1f))
            })
        }
        box.addView(row("pen", "Draw on the screen") { board.open(false) })
        box.addView(row("board", "Use it as a whiteboard") { board.open(true) })
        if (board.hasMarks) box.addView(row("close", "Clear the drawing") { board.clear() })
        box.addView(row("chat", "Open Orvima") { openApp("chat") })
        box.addView(row("down", "Put the sun away") { set() })

        val at = panel(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
            // It takes the keyboard, and a touch anywhere else closes it.
            flags = LayoutParams.FLAG_NOT_TOUCH_MODAL or LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH or LayoutParams.FLAG_LAYOUT_NO_LIMITS or LayoutParams.FLAG_LAYOUT_IN_SCREEN
            gravity = Gravity.TOP
            y = service.dp(52f)
            title = "Orvima's menu"
        }
        val frame = object : LinearLayout(service) {
            override fun dispatchTouchEvent(e: MotionEvent) = super.dispatchTouchEvent(e).also { press.touched(this, e) }

            override fun dispatchKeyEvent(event: android.view.KeyEvent): Boolean {
                if (event.keyCode == android.view.KeyEvent.KEYCODE_BACK) {
                    if (event.action == android.view.KeyEvent.ACTION_UP) dropMenu()
                    return true
                }
                return super.dispatchKeyEvent(event)
            }
        }.apply {
            setPadding(service.dp(12f), 0, service.dp(12f), service.dp(16f))
            addView(box, LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
            setOnTouchListener { _, e ->
                if (e.action == MotionEvent.ACTION_OUTSIDE) dropMenu()
                false
            }
        }
        if (add(frame, at)) {
            menu = frame
            opening = Movement.play(service, MoveLogic.OPEN_MS) { unfold(box, MoveLogic.spring(it)) }
        }
    }

    private fun row(icon: String, label: String, press: () -> Unit) = LinearLayout(service).apply {
        gravity = Gravity.CENTER_VERTICAL
        minimumHeight = service.dp(50f)
        setPadding(service.dp(8f), 0, service.dp(8f), 0)
        addView(VectorIconView(service, icon, Glass.INK), LinearLayout.LayoutParams(service.dp(22f), service.dp(22f)).apply { rightMargin = service.dp(14f) })
        addView(TextView(service).apply {
            text = label
            textSize = 17f
            typeface = service.face(400)
            setTextColor(Glass.INK)
        })
        isClickable = true
        contentDescription = label
        setOnClickListener {
            dropMenu()
            press()
        }
    }

    // Windows.

    /** Lets Orvima's own taps reach the app when the sun or a drawing is in the way. Returns what puts it back. */
    fun stepAside(aside: Boolean) {
        val at = spot
        val view = ball
        if (at != null && view != null) {
            at.flags = if (aside) at.flags or LayoutParams.FLAG_NOT_TOUCHABLE else at.flags and LayoutParams.FLAG_NOT_TOUCHABLE.inv()
            update(view, at)
        }
        board.stepAside(aside)
    }

    /** Keeps the sun and the marks out of the pictures Orvima takes of the screen. */
    fun unseen(hide: Boolean) {
        val to = if (hide) 0f else 1f
        ball?.alpha = if (hide) 0f else if (tucked) .8f else 1f
        falling?.alpha = to
        if (hide) leaving?.finish()
        bubble?.alpha = to
        board.unseen(hide)
    }

    private fun dropBubble() {
        main.removeCallbacks(hideBubble)
        bubble?.let { drop(it) }
        bubble = null
    }

    /** [atOnce] when something is coming up in its place. */
    fun dropMenu(atOnce: Boolean = false) {
        if (atOnce) leaving?.finish()
        val old = menu ?: return
        menu = null
        opening?.drop()
        if (atOnce || !Movement.on(service)) {
            drop(old)
            return
        }
        // It lets every touch and key through from now on; only its picture is still leaving.
        (old.layoutParams as? LayoutParams)?.let {
            it.flags = it.flags or LayoutParams.FLAG_NOT_TOUCHABLE or LayoutParams.FLAG_NOT_FOCUSABLE
            update(old, it)
        }
        val box = (old as ViewGroup).getChildAt(0)
        val from = unfolded
        leaving = Movement.play(service, MoveLogic.CLOSE_MS, { drop(old) }) { unfold(box, from * (1f - it * it)) }
    }

    private fun unfold(box: View, open: Float) {
        unfolded = open
        box.alpha = open.coerceIn(0f, 1f)
        box.translationY = -service.dpF(16f) * (1f - open)
        box.scaleX = .94f + .06f * open
        box.scaleY = box.scaleX
    }

    fun screen(): Rect = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
        windows.maximumWindowMetrics.bounds
    } else {
        val d = android.util.DisplayMetrics()
        @Suppress("DEPRECATION")
        windows.defaultDisplay.getRealMetrics(d)
        Rect(0, 0, d.widthPixels, d.heightPixels)
    }

    fun panel(w: Int, h: Int) = LayoutParams(
        w, h, LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
        LayoutParams.FLAG_NOT_FOCUSABLE or LayoutParams.FLAG_NOT_TOUCH_MODAL or LayoutParams.FLAG_LAYOUT_NO_LIMITS or LayoutParams.FLAG_LAYOUT_IN_SCREEN,
        PixelFormat.TRANSLUCENT,
    ).apply {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.P) {
            layoutInDisplayCutoutMode = LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
    }

    fun add(view: View, at: LayoutParams) = try {
        windows.addView(view, at)
        true
    } catch (_: Exception) {
        false
    }

    fun update(view: View, at: LayoutParams) = try {
        windows.updateViewLayout(view, at)
    } catch (_: Exception) {
    }

    fun drop(view: View) = try {
        windows.removeViewImmediate(view)
    } catch (_: Exception) {
    }

    companion object {
        const val TUCK_MS = 7000L
    }
}

/** The dark glass everything that floats over other apps is made of, so it reads on any screen. */
object Glass {
    val INK = Color.parseColor("#EEFAF7")
    val SOFT = Color.parseColor("#B9D6D5")
    val ON_SUN = Color.parseColor("#260B01")

    fun pane(context: Context, radius: Float) = GradientDrawable(
        GradientDrawable.Orientation.TL_BR,
        intArrayOf(Color.parseColor("#FF0D3F47"), Color.parseColor("#FF062429")),
    ).apply {
        cornerRadius = context.dpF(radius)
        setStroke(context.dp(1f), Color.parseColor("#59FFFFFF"))
    }

    fun button(context: Context, label: String, sun: Boolean = false, press: () -> Unit) = TextView(context).apply {
        text = label
        textSize = 17f
        typeface = context.face(500)
        gravity = Gravity.CENTER
        setTextColor(if (sun) ON_SUN else INK)
        background = context.roundedBox(Color.parseColor(if (sun) "#FF7F45" else "#33FFFFFF"), radiusDp = 18f)
        isClickable = true
        isFocusable = true
        setOnClickListener { press() }
    }
}
