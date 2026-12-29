package `in`.orvima.daemon

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewTreeObserver
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import androidx.core.app.NotificationManagerCompat
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** Music is a screen of its own: its place in the bar only opens it. */
private val TABS = listOf("chat", "voice", "music", "phone", "settings")

private data class MobileChatMsg(
    val id: String,
    val role: String,
    var content: String,
    var meta: String = "",
)

class MainActivity : Activity(), UnderSky {
    private companion object {
        /** Kept here so turning the phone, or going from day to evening, doesn't lose the talk. */
        val chatHistory = mutableListOf<MobileChatMsg>()

        /** The look this app last had, to know when it has changed. */
        var lastEvening: Boolean? = null
    }

    private val uiHandler = Handler(Looper.getMainLooper())
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    private lateinit var tts: OrvimaTts
    private var ttsEnabled = true
    private var handsFreeEnabled = true
    private var voiceStyle = "Natural"
    private var activeTab = "chat"

    private var chatStreaming = false
    override var sky: Sky? = null
        private set

    /** Whether what is typed is a job for this phone, or only a question. */
    private var onPhone = true
    private var whereRef: SlideBox? = null
    private var whereRefs: List<TextView> = emptyList()
    private var wasLinked: Boolean? = null
    private var opening = false
    private var lookChanged = false

    // Live Voice Call state
    private var speechRecognizer: SpeechRecognizer? = null
    private var voiceCallActive = false
    private var voiceMuted = false
    private var voiceListening = false
    private var wasTtsSpeaking = false
    private var callSeconds = 0
    private var visible = false

    // Shared View Refs
    private var topStatusDotRef: View? = null
    private var meetingBtnRef: View? = null
    private var chatScreenRef: View? = null
    private var voiceScreenRef: View? = null
    private var phoneScreenRef: View? = null
    private var settingsScreenRef: View? = null

    private var navRef: SlideBox? = null
    private val navIconRefs = mutableMapOf<String, VectorIconView>()
    private val navLabelRefs = mutableMapOf<String, TextView>()

    // Chat Refs
    private var chatListRef: LinearLayout? = null
    private var chatScrollRef: ScrollView? = null
    private var chatInputRef: EditText? = null

    /** The messages on the screen, by id, so an answer that grows doesn't have to be built again each time. */
    private val rows = LinkedHashMap<String, FlowText?>()
    private var arriving: List<Play> = emptyList()
    private val press = Press()
    private var moveSwitch: (() -> Unit)? = null
    private var liveBtnRef: LinearLayout? = null
    private var sendBtnRef: FrameLayout? = null

    // Voice Refs
    private var voiceOrbRef: VoiceOrbView? = null
    private var voiceTitleRef: TextView? = null
    private var voiceSubRef: TextView? = null
    private var voiceWhoRef: TextView? = null
    private var voiceLineRef: TextView? = null
    private var callTimerRef: TextView? = null
    private var muteBtnRef: FrameLayout? = null
    private var muteIconRef: VectorIconView? = null

    // Phone Refs
    private var deviceSubRef: TextView? = null
    private var deviceBadgeRef: TextView? = null
    private var gateCardRef: Slot? = null
    private var gateDetailRef: TextView? = null
    private var activityFeedRef: LinearLayout? = null
    private var volValRef: TextView? = null
    private var briValRef: TextView? = null

    // Settings: whether Orvima may ring
    private var callNoticesRef: TextView? = null
    private var callScreenRef: TextView? = null

    // Setup inputs
    private lateinit var chatApiInput: EditText
    private lateinit var brainUrlInput: EditText
    private lateinit var brainModelInput: EditText
    private lateinit var brainKeyInput: EditText
    private var keyShown = ""

    private val statusTicker = object : Runnable {
        override fun run() {
            if (voiceCallActive) {
                callSeconds++
                val m = callSeconds / 60
                val s = callSeconds % 60
                callTimerRef?.text = String.format(Locale.US, "%02d:%02d", m, s)
            }
            if (wasTtsSpeaking && !tts.speaking) {
                wasTtsSpeaking = false
                if (voiceCallActive && handsFreeEnabled && !voiceMuted && !chatStreaming) {
                    startVoiceListening()
                } else if (voiceCallActive) {
                    setVoiceUi(VoiceOrbState.IDLE, "Ready", "Tap the sun and talk", "Orvima", "I'm listening when you are.")
                }
            } else if (tts.speaking) {
                wasTtsSpeaking = true
            }
            // Reading the phone's state every second is only worth it while somebody is looking.
            if (visible) refreshUiState()
            uiHandler.postDelayed(this, 1000L)
        }
    }

    private fun selectTab(tab: String) {
        val side = TABS.indexOf(tab).compareTo(TABS.indexOf(activeTab)) * 26f
        val from = tabScreen(activeTab)
        val seen = from?.isLaidOut == true && from.visibility == View.VISIBLE
        activeTab = tab
        chatScreenRef?.visibility = if (tab == "chat") View.VISIBLE else View.GONE
        voiceScreenRef?.visibility = if (tab == "voice") View.VISIBLE else View.GONE
        phoneScreenRef?.visibility = if (tab == "phone") View.VISIBLE else View.GONE
        settingsScreenRef?.visibility = if (tab == "settings") View.VISIBLE else View.GONE

        navRef?.choose(TABS.indexOf(tab))
        if (side != 0f && seen) {
            navIconRefs[tab]?.let { Arrive.pop(it, .62f) }
            // The long lists come in piece by piece, the others whole.
            val inside = (tabScreen(tab) as? ScrollView)?.getChildAt(0) as? ViewGroup
            if (inside != null) Arrive.row(inside, side, 10f) else tabScreen(tab)?.let { Arrive.come(it, side, 0f, ms = MoveLogic.SLIDE_MS) }
        }

        meetingBtnRef?.visibility = if (tab == "chat") View.VISIBLE else View.GONE
        dimSky()
        if (tab == "voice") {
            startVoiceCallSession()
        } else if (voiceCallActive) {
            stopVoiceCallSession()
        }
    }

    private fun tabScreen(tab: String): View? = when (tab) {
        "chat" -> chatScreenRef
        "voice" -> voiceScreenRef
        "phone" -> phoneScreenRef
        else -> settingsScreenRef
    }

    /** The sun is brightest where there is little to read. */
    private fun dimSky() {
        val veil = when {
            activeTab == "voice" -> .1f
            activeTab == "chat" && chatHistory.isEmpty() -> 0f
            else -> .4f
        }
        when {
            opening -> sky?.open(veil)
            lookChanged && activeTab != "voice" -> sky?.turn(veil)
            else -> sky?.set(veil, sunUp = activeTab != "voice")
        }
        opening = false
        lookChanged = false
    }

    private fun setVoiceUi(state: VoiceOrbState, title: String, sub: String, who: String, line: String) {
        voiceOrbRef?.orbState = state
        voiceTitleRef?.text = title
        voiceSubRef?.text = sub
        voiceWhoRef?.text = who
        voiceLineRef?.text = line
    }

    private fun startVoiceCallSession() {
        if (!voiceCallActive) {
            voiceCallActive = true
            callSeconds = 0
            callTimerRef?.text = "00:00"
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 401)
            setVoiceUi(VoiceOrbState.IDLE, "I can't hear you yet", "Allow the microphone to talk", "Orvima", "Tap the sun and I'll ask for it again.")
            return
        }
        if (!voiceMuted && !tts.speaking && !chatStreaming) {
            startVoiceListening()
        }
    }

    private fun stopVoiceCallSession() {
        voiceCallActive = false
        voiceListening = false
        try {
            speechRecognizer?.cancel()
        } catch (_: Exception) {
        }
    }

    private fun startVoiceListening() {
        if (!voiceCallActive || voiceMuted || voiceListening) return
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 401)
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            setVoiceUi(VoiceOrbState.IDLE, "Talking doesn't work here", "Use Chat instead", "Orvima", "This phone has no speech recognition installed.")
            return
        }
        if (speechRecognizer == null) {
            speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this)
        }
        speechRecognizer?.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                voiceListening = true
                setVoiceUi(VoiceOrbState.LISTENING, "Listening", "Speak naturally", "You", "Listening...")
            }
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {
                voiceListening = false
            }
            override fun onError(error: Int) {
                voiceListening = false
                if (voiceCallActive && !voiceMuted && !chatStreaming && !tts.speaking) {
                    setVoiceUi(VoiceOrbState.IDLE, "Tap the sun to talk", "I'm waiting", "Orvima", "Tap whenever you're ready.")
                }
            }
            override fun onResults(results: Bundle?) {
                voiceListening = false
                val spoken = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                if (spoken.isEmpty()) {
                    setVoiceUi(VoiceOrbState.IDLE, "I didn't catch that", "Tap the sun and try again", "Orvima", "Say it once more?")
                    return
                }
                if (goOnIn(Tongue.asked(spoken))) return
                setVoiceUi(VoiceOrbState.THINKING, "Thinking", "Working on it", "You", "\"$spoken\"")
                understand(spoken, aloud = true) { asked, answer ->
                    if (answer != null) {
                        addSaid(spoken, answer)
                        sayAloud(answer)
                    } else if (asked != null && goOnIn(Tongue.asked(asked))) Unit else if (asked != null && Route.of(asked, OrvimaAccessibilityService.instance != null, cutOffBefore()) != Route.ANSWER) doByVoice(asked, spoken) else {
                        sendMobileChat(spoken, chatApiInput.text.toString(), brainKeyInput.text.toString(), fromVoice = true)
                    }
                }
            }
            override fun onPartialResults(partialResults: Bundle?) {
                val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                if (partial.isNotEmpty()) {
                    voiceLineRef?.text = "\"$partial\""
                }
            }
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            Tongue.listen(this@MainActivity, this)
        }
        try {
            speechRecognizer?.startListening(intent)
        } catch (_: Exception) {
            voiceListening = false
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 401 && grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED && activeTab == "voice") {
            startVoiceListening()
        }
        // Android asks only twice. After that the switch is in its settings.
        if (requestCode == 402 && grantResults.firstOrNull() != PackageManager.PERMISSION_GRANTED) openNotificationSettings()
        showAllowed(callNoticesRef, mayNotify())
    }

    private fun mayNotify() = NotificationManagerCompat.from(this).areNotificationsEnabled()

    private fun openNotificationSettings() {
        startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
    }

    private fun allowNotices() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !mayNotify()) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 402)
        } else {
            openNotificationSettings()
        }
    }

    private fun allowCallScreen() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startActivity(
                Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName")),
            )
        }
    }

    /** Calls from Orvima: what they need, why, and a way to try one. */
    private fun callSettings(): LinearLayout {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(sectionLabel("Calls from Orvima"))
        box.addView(TextView(this).apply {
            text = "Ask in your own words: “… and call me when it's done”, or “only call me if it fails”. Orvima rings this " +
                "phone then, and not otherwise. It is not a phone number and costs nothing. For tasks on your " +
                "computer, this phone has to be linked to it."
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_3)
            setPadding(dp(4f), 0, dp(4f), dp(8f))
        })
        val rows = listOf(
            Triple("Leave missed reports", "Notifications, so a call you miss is not lost") { allowNotices() },
            Triple("Show over the lock screen", "Without it a call is only a banner") { allowCallScreen() },
            Triple("Ring me now", "A test call, so you know how it looks") { OrvimaCalls.tryIt(this) },
        )
        rows.forEachIndexed { index, (title, why, press) ->
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = groupedRowBox(index, rows.size)
                setPadding(dp(15f), dp(12f), dp(15f), dp(12f))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = if (index < rows.size - 1) dp(3f) else dp(6f) }
                setOnClickListener { press() }
            }
            val words = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            words.addView(TextView(this).apply {
                text = title
                textSize = 17f
                typeface = face(500)
                setTextColor(OrvimaColors.TEXT)
            })
            words.addView(TextView(this).apply {
                text = why
                textSize = 15f
                setTextColor(OrvimaColors.TEXT_3)
            })
            val state = TextView(this).apply {
                text = "Try"
                textSize = 15f
                typeface = face(500)
                setTextColor(OrvimaColors.ACCENT_2)
                setPadding(dp(10f), 0, 0, 0)
            }
            if (index == 0) callNoticesRef = state
            if (index == 1) callScreenRef = state
            row.addView(words)
            row.addView(state)
            box.addView(row)
        }
        return box
    }

    override fun onStart() {
        super.onStart()
        OrvimaColors.use(isEvening())
        visible = true
        PcLink.start(this)
        laptopShown()
        OwnVoice.fetchQuietly(this, http)
        // The setup may have just saved a key.
        val key = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getString("brain_key", "").orEmpty()
        if (key != keyShown) {
            keyShown = key
            brainKeyInput.setText(key)
        }
        renderChatMessages(quiet = true)
        moveSwitch?.invoke()
        OrvimaAccessibilityService.screenOpened(this)
        Leaving.back()
        showAllowed(callNoticesRef, mayNotify())
        showAllowed(callScreenRef, OrvimaCalls.canFillScreen(this))
    }

    override fun onStop() {
        visible = false
        Movement.finishAll()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
        super.onStop()
    }

    override fun dispatchTouchEvent(e: MotionEvent): Boolean {
        val taken = super.dispatchTouchEvent(e)
        press.touched(window.decorView, e)
        return taken
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.hasExtra("tab")) openAsAsked(intent)
    }

    /** Android makes the screen again when the look changes or the phone is turned. "Answer" must not turn into "Do it" then. */
    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean("onPhone", onPhone)
        outState.putString("tab", activeTab)
        outState.putString("draft", chatInputRef?.text?.toString())
    }

    /** The screen this was opened for, or the one that was open before it was made again. */
    private fun openAsAsked(intent: Intent?, was: String? = null) {
        selectTab(WaysIn.back(was, intent?.getStringExtra("tab"), intent?.getStringExtra("pass")))
        // A shortcut's own extras are always text.
        intent?.getStringExtra("ask")?.takeIf { intent.getStringExtra("pass") == WaysIn.pass }?.let {
            intent.removeExtra("ask")
            setWhere(true)
            chatInputRef?.setText(it)
            chatInputRef?.setSelection(it.length)
        }
        val type = intent?.getBooleanExtra("type", false) == true || intent?.getStringExtra("type") == "true"
        val box = chatInputRef
        if (!type || activeTab != "chat" || box == null) return
        intent?.removeExtra("type") // once, not again when the phone is turned
        box.requestFocus()
        // The keyboard only comes to a window that is already in front.
        uiHandler.postDelayed({
            getSystemService(InputMethodManager::class.java).showSoftInput(box, InputMethodManager.SHOW_IMPLICIT)
        }, 250L)
    }

    private fun showAllowed(label: TextView?, allowed: Boolean) {
        label?.text = if (allowed) "Allowed" else "Allow"
        label?.setTextColor(if (allowed) OrvimaColors.OK else OrvimaColors.ACCENT_2)
    }

    /** Shows the talk as it is now. What is new moves into place, unless this is a [quiet] look at what was there. */
    private fun renderChatMessages(quiet: Boolean = false) {
        val list = chatListRef ?: return
        dimSky()

        if (chatHistory.isEmpty()) {
            val same = quiet && list.childCount > 0 && rows.isEmpty()
            rows.clear()
            list.removeAllViews()
            val hello = welcome()
            list.addView(hello)
            if (!same) Arrive.row(hello, first = if (list.isLaidOut) 0f else 120f)
            return
        }

        val moving = !quiet && list.isShown
        if (rows.isEmpty() || rows.keys.toList() != chatHistory.take(rows.size).map { it.id }) {
            rows.clear()
            list.removeAllViews()
        }
        val sent = ArrayList<View>()
        val answers = ArrayList<View>()
        for (msg in chatHistory) {
            val isUser = msg.role == "user"
            if (msg.id in rows) {
                rows[msg.id]?.say(msg.content.ifEmpty { FlowText.THINKING }, moving)
                continue
            }
            if (isUser) {
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.END
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = dp(14f) }
                }
                val bubble = TextView(this).apply {
                    text = msg.content
                    textSize = 17f
                    setTextColor(OrvimaColors.ON_KEY)
                    background = android.graphics.drawable.GradientDrawable().apply {
                        setColor(OrvimaColors.KEY)
                        val r = dpF(24f)
                        val tail = dpF(7f)
                        cornerRadii = floatArrayOf(r, r, r, r, tail, tail, r, r)
                    }
                    setPadding(dp(18f), dp(13f), dp(18f), dp(13f))
                    maxWidth = dp(296f)
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                }
                row.addView(bubble)
                list.addView(row)
                rows[msg.id] = null
                sent.add(row)
            } else {
                val group = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = dp(16f) }
                }
                val head = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(0, 0, 0, dp(6f))
                }
                val mark = OrvimaMarkView(this).apply {
                    layoutParams = LinearLayout.LayoutParams(dp(18f), dp(18f)).apply { rightMargin = dp(8f) }
                }
                val who = TextView(this).apply {
                    text = "Orvima"
                    textSize = 16f
                    typeface = face(500)
                    setTextColor(OrvimaColors.TEXT)
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                val speakBtn = TextView(this).apply {
                    text = "Listen"
                    textSize = 14f
                    typeface = face(500)
                    setTextColor(OrvimaColors.ACCENT_2)
                    background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
                    gravity = Gravity.CENTER
                    minimumHeight = dp(44f)
                    setPadding(dp(16f), 0, dp(16f), 0)
                    setOnClickListener { tts.speak(msg.content, flush = true) }
                }
                head.addView(mark)
                head.addView(who)
                head.addView(speakBtn)

                val body = FlowText(this).apply {
                    textSize = 17f
                    setLineSpacing(dpF(4f), 1f)
                    setTextColor(OrvimaColors.TEXT)
                    setPadding(0, 0, 0, 0)
                    say(msg.content.ifEmpty { FlowText.THINKING }, moving && msg.content.isNotEmpty())
                }
                group.addView(head)
                group.addView(body)
                list.addView(group)
                rows[msg.id] = body
                answers.add(group)
            }
        }
        if (moving && sent.size + answers.size > 0) arrive(sent, answers)
        chatScrollRef?.post {
            val scroll = chatScrollRef ?: return@post
            if (Movement.on(this)) scroll.fullScroll(View.FOCUS_DOWN) else scroll.scrollTo(0, list.height)
        }
    }

    /** What was sent lifts out of the typing box into its place, and the answer comes up under it. */
    private fun arrive(sent: List<View>, answers: List<View>) {
        arriving.forEach { it.finish() }
        arriving = emptyList()
        val scroll = chatScrollRef ?: return
        val list = chatListRef ?: return
        if (!Movement.on(this)) return
        // Where things will be is known once they have been laid out, just before they are first drawn.
        list.viewTreeObserver.addOnPreDrawListener(object : ViewTreeObserver.OnPreDrawListener {
            override fun onPreDraw(): Boolean {
                list.viewTreeObserver.removeOnPreDrawListener(this)
                val past = (list.height - scroll.height).coerceAtLeast(0)
                arriving = sent.map { row ->
                    val far = (scroll.height - (row.top - past)).toFloat().coerceAtLeast(dpF(40f))
                    Movement.play(this@MainActivity, MoveLogic.LIFT_MS) {
                        row.translationY = far * (1f - MoveLogic.out(it))
                        row.alpha = .3f + .7f * (it / .4f).coerceAtMost(1f)
                    }
                } + answers.map { row ->
                    Movement.play(this@MainActivity, MoveLogic.RISE_MS) {
                        val f = MoveLogic.out((it - .27f) / .73f)
                        row.translationY = dpF(12f) * (1f - f)
                        row.alpha = f
                    }
                }
                return true
            }
        })
    }

    /** What a new chat shows: the question, what is left to set up, and four things to try. */
    private fun welcome(): ViewGroup {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(TextView(this).apply {
            text = "What needs\ndoing?"
            textSize = 42f
            letterSpacing = -.045f
            setLineSpacing(0f, .95f)
            setTextColor(OrvimaColors.TEXT)
            setPadding(dp(6f), dp(26f), dp(110f), dp(26f))
        })
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        val linked = OrvimaAccessibilityService.instance != null
        if (!Brain.ready(prefs.getString("brain_key", "").orEmpty(), prefs.getString("brain_url", "").orEmpty())) {
            box.addView(offer("Give Orvima a mind", "One free AI key, and it can do jobs in your apps") { openSetup(0) })
        } else if (!linked) {
            box.addView(offer("Let Orvima use this phone", "It asks before it sends, pays or deletes") { openSetup(1) })
        } else if (!prefs.getBoolean("sun_on", false)) {
            box.addView(offer("Keep the sun on the screen", "Leave Orvima and it stays, to talk, show and draw") {
                prefs.edit().putBoolean("sun_on", true).apply()
                sunSwitchOn?.invoke()
                renderChatMessages()
            })
        }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 26f)
            setPadding(dp(18f), dp(4f), dp(18f), dp(4f))
        }
        val ideas = listOf(
            Triple("bell", "Tell me what I missed", "Read my notifications and tell me what matters"),
            Triple("pen", "Show me how to change my wallpaper", "Show me how to change my wallpaper"),
            Triple("voice", "Find calm music on YouTube", "Open YouTube and search for calm music"),
            Triple("chat", "Write a polite payment reminder", "Write a short, polite reminder for an unpaid invoice"),
        )
        ideas.forEachIndexed { index, (icon, label, prompt) ->
            if (index > 0) {
                card.addView(View(this).apply { setBackgroundColor(OrvimaColors.ACCENT_TONAL) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(1f)))
            }
            card.addView(LinearLayout(this).apply {
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(62f)
                contentDescription = label
                addView(VectorIconView(this@MainActivity, icon, OrvimaColors.ACCENT_2), LinearLayout.LayoutParams(dp(22f), dp(22f)).apply { rightMargin = dp(16f) })
                addView(TextView(this@MainActivity).apply {
                    text = label
                    textSize = 17f
                    typeface = face(500)
                    setTextColor(OrvimaColors.TEXT)
                })
                setOnClickListener {
                    setWhere(icon != "chat")
                    ask(prompt)
                }
            })
        }
        box.addView(card)
        return box
    }

    private var sunSwitchOn: (() -> Unit)? = null

    private fun offer(title: String, why: String, press: () -> Unit) = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 26f)
        setPadding(dp(8f), dp(10f), dp(18f), dp(10f))
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(12f) }
        addView(SunBall(this@MainActivity), LinearLayout.LayoutParams(dp(70f), dp(70f)).apply { rightMargin = dp(6f) })
        addView(LinearLayout(this@MainActivity).apply {
            orientation = LinearLayout.VERTICAL
            addView(TextView(this@MainActivity).apply {
                text = title
                textSize = 18f
                typeface = face(500)
                setTextColor(OrvimaColors.TEXT)
            })
            addView(TextView(this@MainActivity).apply {
                text = why
                textSize = 15f
                setTextColor(OrvimaColors.TEXT_2)
            })
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        setOnClickListener { press() }
    }

    private fun openSetup(step: Int) = startActivity(Intent(this, SetupActivity::class.java).putExtra(SetupActivity.STEP, step))

    private fun setWhere(phone: Boolean) {
        onPhone = phone
        whereRefs.forEachIndexed { index, choice -> choice.isSelected = (index == 0) == phone }
        whereRef?.choose(if (phone) 0 else 1)
    }

    /** The laptop's card, written again after linking and unlinking. */
    private var laptopShown: () -> Unit = {}

    private fun cutOffBefore() = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getBoolean("cut_off_before", false)

    /** What was typed, in whatever language. */
    private fun ask(typed: String) = understand(typed, aloud = false) { asked, answer ->
        if (answer != null) addSaid(typed, answer) else if (asked == null) sendMobileChat(typed, chatApiInput.text.toString(), brainKeyInput.text.toString()) else submit(asked, said = typed)
    }

    /** A question and its answer that came with it, put into the chat. */
    private fun addSaid(asked: String, answer: String) {
        val now = System.currentTimeMillis()
        chatHistory.add(MobileChatMsg("u-$now", "user", asked))
        chatHistory.add(MobileChatMsg("a-$now", "assistant", answer, "done"))
        renderChatMessages()
    }

    /** Gives [then], on the main thread, the request in English, or the answer when only words are wanted. Neither: the chat has to answer. */
    private fun understand(said: String, aloud: Boolean, then: (String?, String?) -> Unit) {
        if (!Tongue.foreign(said)) return then(said, null)
        Tongue.quick(said)?.let { return then(it, null) }
        val key = brainKeyInput.text.toString()
        val address = brainUrlInput.text.toString()
        val model = brainModelInput.text.toString()
        val before = chatHistory.takeLast(6).map { (if (it.role == "user") "Person" else "Orvima") to it.content }
        if (!Brain.ready(key, address)) return then(null, null)
        thread {
            val turn = try {
                Talk.ask(http, key, address, model, before, said, aloud)
            } catch (_: Exception) {
                Talk.Turn(null, null)
            }
            runOnUiThread { then(turn.job, turn.answer) }
        }
    }

    /** Sends what was typed to the phone, or to the chat. [said] is how the person put it. */
    private fun submit(text: String, aloud: Boolean = false, said: String = text) {
        val svc = OrvimaAccessibilityService.instance
        val route = Route.of(text, svc != null, cutOffBefore())
        if (route == Route.ANSWER || !onPhone && !aloud && !Doing.needsToday(text)) return sendMobileChat(said, chatApiInput.text.toString(), brainKeyInput.text.toString())
        if (chatStreaming) return
        val now = System.currentTimeMillis()
        chatHistory.add(MobileChatMsg("u-$now", "user", said))
        val answer = MobileChatMsg("a-$now", "assistant", "")
        chatHistory.add(answer)
        val direct = Route.link(text)
        val app = Brain.appToOpen(text)
        val pointing = route == Route.GUIDE
        val onLaptop = if (route == Route.LAPTOP) Laptop.jobFor(text) else null
        if (route == Route.MAKER) {
            answer.content = About.answer(text).orEmpty()
        } else if (route == Route.MUSIC) {
            music(Tune.of(text)!!, answer, said)
        } else if (onLaptop != null && Laptop.linked(this)) {
            answer.content = "Asking ${Laptop.name(this)}: $onLaptop"
            startActivity(LaptopActivity.job(this, onLaptop))
        } else if (onLaptop != null) {
            answer.content = "I can do that once your laptop is linked. Open Orvima on it, then Settings, then “Link my phone”, and scan the code here."
            startActivity(Intent(this, LaptopActivity::class.java))
        } else if (pointing && !Brain.ready(brainKeyInput.text.toString(), brainUrlInput.text.toString())) {
            answer.content = Brain.why(Brain.NotSet())
            openSetup(0)
        } else if (pointing && ScreenGuide.busy) {
            answer.content = "I'm already showing you something. Press Stop there first."
        } else if (pointing) {
            // Without the permission to press things, which some phones take away: Android shares the screen, and the person presses.
            answer.content = if (ScreenGuide.ready || svc != null) "I'll circle each thing to press. For that I send pictures of your screen to your AI service." else if (ScreenGuide.onlyWords) "I'll tell you each step, over the app. I don't see your screen for that." else "Pick how I should show you."
            ScreenGuide.onEnd = { ending ->
                answer.content = ending
                if (visible) renderChatMessages()
            }
            ScreenGuide.start(this, text, Doing.before(chatHistory.dropLast(2).map { it.role to it.content }))
        } else if (route == Route.LINK && direct != null) {
            // An ordinary link does it: quicker, and no permission or AI is needed.
            Leaving.by(this) {
                if (!Apps.link(this, direct.url, direct.app)) {
                    answer.content = "I couldn't open that on this phone."
                    renderChatMessages()
                }
            }
            val callAfter = svc == null && CallWish.of(text).let { it != null && it.at != CallWhen.NEVER }
            answer.content = when {
                callAfter -> "${direct.words} To read the result and call you about it, I need “See the screen and press things”, which is off on this phone now."
                direct.whole -> direct.words
                else -> "${direct.words} The rest needs “See the screen and press things”, which is off on this phone now."
            }
        } else if (route == Route.APP && app != null) {
            val there = Apps.find(this, app) != null
            if (there) Leaving.by(this) { Apps.open(this, app) }
            answer.content = if (there) "Opened $app." else "I couldn't find an app called $app on this phone."
        } else if (svc == null) {
            answer.content = (if (OrvimaAccessibilityService.cutOff) "Your phone's own security switched off my permission to use other apps. " else "") +
                "This job needs “See the screen and press things”. Without it I can still open apps, search in them, show the way and answer you."
            if (!OrvimaAccessibilityService.cutOff) openSetup(1)
        } else if (!Brain.ready(brainKeyInput.text.toString(), brainUrlInput.text.toString()) && app == null) {
            answer.content = Brain.why(Brain.NotSet())
            openSetup(0)
        } else if (svc.taskRunning) {
            answer.content = "I'm still on the last task. Stop it in the Phone tab first."
        } else {
            answer.content = "On it. You can watch."
            OrvimaAccessibilityService.onTaskEnd = { ending ->
                answer.content = ending.ifEmpty { "Finished." }
                if (visible) renderChatMessages()
            }
            svc.runGoalOnDevice(
                text, brainUrlInput.text.toString(), brainKeyInput.text.toString(), brainModelInput.text.toString(),
                showMe = Doing.wantsGuide(text),
                before = Doing.before(chatHistory.dropLast(2).map { it.role to it.content }),
            )
        }
        if (said != text) answer.content = Tongue.answer(Tongue.of(said), answer.content)
        renderChatMessages()
    }

    /** Music in Orvima itself. What takes a moment to find says so first. */
    private fun music(tune: Tune, answer: MobileChatMsg, said: String) {
        val player = MusicService.player
        fun find(words: String, look: () -> List<Song>) {
            answer.content = "Playing $words."
            thread {
                val songs = try {
                    look()
                } catch (_: Exception) {
                    emptyList()
                }
                runOnUiThread {
                    if (songs.isNotEmpty()) MusicService.play(this, songs, 0) else {
                        answer.content = "I couldn't find $words just now. Check the internet, or open Music and look there."
                        renderChatMessages()
                    }
                }
            }
        }
        when (tune) {
            is Tune.Radio -> find("${tune.language} radio") { Music.radio(tune.language) }
            is Tune.Find -> find(if (tune.words.endsWith("music")) tune.words else "${tune.words} music") { Music.search(tune.words) }
            Tune.Any -> Music.liked(this).shuffled().let { mine -> find(if (mine.isEmpty()) "what is popular on Audius" else "songs you liked") { mine.ifEmpty { Music.trending() } } }
            Tune.Liked -> Music.liked(this).let { mine ->
                if (mine.isEmpty()) answer.content = "You haven't liked any songs yet. Press the heart next to one in Music." else find("songs you liked") { mine }
            }
            Tune.Mine, Tune.Open -> {
                answer.content = "Opened Music."
                startActivity(Intent(this, MusicActivity::class.java).putExtra(MusicActivity.PLACE, if (tune == Tune.Mine) MusicActivity.MINE else ""))
            }
            else -> {
                if (player == null || player.currentMediaItem == null) answer.content = "No music is on. Say “play some music”." else when (tune) {
                    Tune.Pause -> player.pause().also { answer.content = "Paused." }
                    Tune.Resume -> player.play().also { answer.content = "Playing ${MusicService.now?.title.orEmpty()}." }
                    Tune.Next -> player.seekToNextMediaItem().also { answer.content = "Playing ${MusicService.now?.title.orEmpty()}." }
                    else -> player.seekToPreviousMediaItem().also { answer.content = "Playing ${MusicService.now?.title.orEmpty()}." }
                }
            }
        }
    }

    /** Something to do, said aloud. It is done like a typed job, and how it went is spoken. */
    private fun doByVoice(asked: String, spoken: String) {
        submit(asked, aloud = true, said = spoken)
        val said = chatHistory.lastOrNull()?.content.orEmpty()
        sayAloud(said)
    }

    /** Goes on in the language that was asked for, if one was. */
    private fun goOnIn(tongue: Tongue?): Boolean {
        if (tongue == null) return false
        Tongue.choose(this, tongue)
        showTongue()
        sayAloud(tongue.sample)
        return true
    }

    /** The words are shown when the voice begins to say them. When it can't, they are shown at once. */
    private fun sayAloud(text: String) {
        if (!tts.speak(text, flush = true)) showSaid(text)
    }

    private val showHeard: (String) -> Unit = { showSaid(it) }

    private fun showSaid(text: String) {
        if (voiceCallActive) setVoiceUi(VoiceOrbState.SPEAKING, "Orvima", "Tap the sun to interrupt", "Orvima", text)
    }

    private fun sendMobileChat(prompt: String, apiBase: String, providerKey: String, fromVoice: Boolean = false) {
        val clean = prompt.trim()
        if (clean.isEmpty() || chatStreaming) return
        chatStreaming = true

        chatHistory.add(MobileChatMsg("u-${System.currentTimeMillis()}", "user", clean))
        val asstMsg = MobileChatMsg("a-${System.currentTimeMillis()}", "assistant", "", "streaming")
        chatHistory.add(asstMsg)
        renderChatMessages()

        val base = apiBase.trim().trimEnd('/').ifEmpty { "https://api.orvima.in" }
        val msgsJson = JSONArray()
        for (m in chatHistory.dropLast(1).takeLast(12)) {
            msgsJson.put(JSONObject().put("role", m.role).put("content", m.content))
        }
        // With a key of one's own the question goes straight to that service, and nothing passes Orvima's server.
        val direct = base == "https://api.orvima.in" && Brain.home(providerKey) != null
        val maker = About.answer(clean)
        val payload = JSONObject()
            .put("messages", msgsJson)
            .put("provider", "auto")
            .put("stream", true)

        thread {
            val sb = StringBuilder()
            try {
                val reqBuilder = Request.Builder()
                    .url("$base/api/chat/stream")
                    .post(payload.toString().toRequestBody("application/json".toMediaType()))
                if (providerKey.isNotBlank()) {
                    reqBuilder.header("X-Provider-Key", providerKey.trim())
                }
                if (maker != null) {
                    sb.append(maker)
                } else if (direct) {
                    val before = (0 until msgsJson.length()).joinToString("\n") {
                        val said = msgsJson.getJSONObject(it)
                        (if (said.getString("role") == "user") "Person: " else "Orvima: ") + said.getString("content")
                    }
                    sb.append(
                        Brain.ask(
                            http, providerKey, "", brainModelInput.text.toString(),
                            "${About.FACT} ${Talk.MANNERS} Now it is ${java.text.SimpleDateFormat("EEEE d MMMM yyyy, HH:mm", Locale.US).format(java.util.Date())}. You are Orvima, " +
                                "a calm and capable assistant on the person's phone. Answer the person's last message in plain words, shortly, " +
                                "with no headings. This answer is only words: never say that you did, or will do, something on the phone. You can't look " +
                                "anything up: never guess a score, a price or news. Answer in the language of the last message" +
                                (if (fromVoice) ", written in that language's own letters, because it is read aloud." else " and the letters it was written in."),
                            before, "", asJson = false,
                        ).trim().removePrefix("Orvima:").trim(),
                    )
                } else http.newCall(reqBuilder.build()).execute().use { resp ->
                    if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                    val stream = resp.body?.byteStream() ?: throw IllegalStateException("Empty stream")
                    val reader = BufferedReader(InputStreamReader(stream))
                    var line: String?
                    var lastUiPush = 0L
                    while (reader.readLine().also { line = it } != null) {
                        val raw = line?.trim() ?: continue
                        if (!raw.startsWith("data:")) continue
                        val dataStr = raw.removePrefix("data:").trim()
                        if (dataStr == "[DONE]" || dataStr.isEmpty()) continue
                        val obj = try { JSONObject(dataStr) } catch (_: Exception) { null } ?: continue
                        val err = obj.optString("error", "")
                        if (err.isNotEmpty()) throw IllegalStateException(err)
                        val delta = obj.optString("delta", "")
                        if (delta.isNotEmpty()) {
                            sb.append(delta)
                            val now = System.currentTimeMillis()
                            if (now - lastUiPush > 90L) {
                                lastUiPush = now
                                val snap = sb.toString()
                                uiHandler.post {
                                    asstMsg.content = snap
                                    renderChatMessages()
                                }
                            }
                        }
                        if (obj.optBoolean("done", false)) {
                            val reply = obj.optString("reply", "")
                            if (reply.isNotEmpty() && sb.isEmpty()) sb.append(reply)
                        }
                    }
                }
                val finalReply = sb.toString().ifEmpty { "(No response)" }
                uiHandler.post {
                    asstMsg.content = finalReply
                    asstMsg.meta = "done"
                    chatStreaming = false
                    renderChatMessages()
                    if (fromVoice) sayAloud(finalReply) else if (ttsEnabled) tts.speak(finalReply, flush = true)
                }
            } catch (exc: Exception) {
                uiHandler.post {
                    val errText = if (direct) Brain.why(exc) else "I couldn't get an answer. Check your internet, or the address in Settings."
                    asstMsg.content = errText
                    asstMsg.meta = "offline"
                    chatStreaming = false
                    renderChatMessages()
                    if (fromVoice && voiceCallActive) {
                        setVoiceUi(VoiceOrbState.IDLE, "I couldn't get through", "Check Settings", "Orvima", errText)
                    }
                }
            }
        }
    }

    private var dressedAs: Boolean? = null
    private var toldNow = emptyList<String>()

    private fun isLaidOutNow() = chatScreenRef?.isLaidOut == true

    private fun refreshUiState() {
        val svc = OrvimaAccessibilityService.instance
        val a11yOk = svc != null
        if (wasLinked != a11yOk) {
            wasLinked = a11yOk
            if (chatHistory.isEmpty()) renderChatMessages()
        }
        deviceBadgeRef?.text = if (a11yOk) "On" else "Set up"
        deviceBadgeRef?.setTextColor(if (a11yOk) OrvimaColors.OK else OrvimaColors.ACCENT_2)
        if (dressedAs != a11yOk) {
            dressedAs = a11yOk
            topStatusDotRef?.background = roundedBox(if (a11yOk) OrvimaColors.OK else OrvimaColors.SUN, radiusDp = 999f)
            deviceBadgeRef?.background = roundedBox(if (a11yOk) OrvimaColors.OK_TONAL else OrvimaColors.ACCENT_TONAL, radiusDp = 999f)
        }

        deviceSubRef?.text = if (svc != null) {
            try {
                val ds = svc.getDeviceStatus()
                "Ready. Battery ${ds.optInt("battery_pct")}%"
            } catch (_: Exception) {
                "Ready"
            }
        } else {
            "Tap to let Orvima use this phone"
        }

        val gate = OrvimaAccessibilityService.pendingGate
        val asking = gate != null && !OrvimaAccessibilityService.askingOnTop
        if (gate != null && asking) gateDetailRef?.text = "${gate.question}\n${gate.reason}"
        gateCardRef?.show(asking)

        val logs = OrvimaAccessibilityService.brainLogs
        val feed = activityFeedRef
        if (feed != null) {
            val told = logs.filterNot { it.startsWith("Step ") || it.startsWith("  <-") }.map { it.replace("Goal: ", "You asked: ") }
            val items = if (told.isEmpty()) listOf("Nothing yet.") else told.take(1) + told.drop(1).takeLast(5)
            // This is asked every second. It is only drawn again when there is something new, or the screen would stutter.
            if (items == toldNow) return
            val first = toldNow.isEmpty()
            toldNow = items
            feed.removeAllViews()
            if (!first && feed.isShown) feed.post { feed.getChildAt(feed.childCount - 1)?.let { Arrive.come(it) } }
            items.forEachIndexed { idx, entry ->
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = groupedRowBox(idx, items.size)
                    setPadding(dp(14f), dp(11f), dp(14f), dp(11f))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = if (idx < items.size - 1) dp(3f) else 0 }
                }
                val txt = TextView(this).apply {
                    text = entry
                    textSize = 16f
                    setTextColor(if (logs.isEmpty()) OrvimaColors.TEXT_3 else OrvimaColors.TEXT)
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                row.addView(txt)
                feed.addView(row)
            }
        }
    }

    private fun sectionLabel(title: String): TextView {
        return TextView(this).apply {
            text = title
            textSize = 17f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT)
            setPadding(dp(6f), dp(20f), 0, dp(10f))
        }
    }

    private fun cleanInput(hintText: String, initial: String, password: Boolean = false): EditText {
        return EditText(this).apply {
            hint = hintText
            setText(initial)
            textSize = 16f
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_3)
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
            setPadding(dp(14f), dp(11f), dp(14f), dp(11f))
            if (password) {
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8f) }
        }
    }

    /** Which language the person speaks. Orvima answers in whatever language it is asked in, with or without this. */
    /** Marks the language that is chosen now. It can also be chosen by saying its name. */
    private var showTongue: () -> Unit = {}

    private fun tongueRow(): View {
        val row = LinearLayout(this).apply { setPadding(0, 0, 0, dp(10f)) }
        val all = listOf<Tongue?>(null) + Tongue.entries
        val chips = mutableListOf<TextView>()
        fun show() {
            val now = Tongue.chosen(this)
            chips.forEachIndexed { n, chip ->
                val on = all[n] == now
                chip.isSelected = on
                chip.setTextColor(if (on) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
                chip.background = roundedBox(if (on) OrvimaColors.KEY else OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            }
        }
        for (tongue in all) {
            val chip = TextView(this).apply {
                text = tongue?.own ?: "Find out itself"
                textSize = 16f
                typeface = face(500)
                gravity = Gravity.CENTER
                setPadding(dp(18f), 0, dp(18f), 0)
                isClickable = true
                setOnClickListener {
                    Tongue.choose(this@MainActivity, tongue)
                    show()
                    Arrive.pop(this, .9f)
                    if (ttsEnabled && tongue != null) tts.speak(tongue.sample, flush = true)
                }
            }
            chips += chip
            row.addView(chip, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(48f)).apply { rightMargin = dp(8f) })
        }
        show()
        showTongue = { show() }
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(TextView(this@MainActivity).apply {
                text = "The language you speak"
                textSize = 16f
                setTextColor(OrvimaColors.TEXT_2)
                setPadding(dp(4f), dp(4f), 0, dp(8f))
            })
            addView(android.widget.HorizontalScrollView(this@MainActivity).apply {
                isHorizontalScrollBarEnabled = false
                addView(row)
            })
        }
    }

    private fun switchRow(
        index: Int,
        total: Int,
        title: String,
        subtitle: String,
        initialOn: Boolean,
        onToggle: (Boolean) -> Unit,
    ): LinearLayout {
        var isOn = initialOn
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = groupedRowBox(index, total)
            setPadding(dp(15f), dp(12f), dp(15f), dp(12f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = if (index < total - 1) dp(3f) else 0 }
        }
        val textCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        textCol.addView(TextView(this).apply {
            text = title
            textSize = 17f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT)
        })
        textCol.addView(TextView(this).apply {
            text = subtitle
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_3)
        })

        val track = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(48f), dp(28f))
        }
        val thumb = View(this).apply {
            layoutParams = FrameLayout.LayoutParams(dp(20f), dp(20f), Gravity.CENTER_VERTICAL)
        }
        var slide: Play? = null
        fun renderSwitch() {
            track.background = roundedBox(
                if (isOn) OrvimaColors.KEY else OrvimaColors.ACCENT_TONAL,
                if (isOn) Color.TRANSPARENT else OrvimaColors.HAIRLINE_STRONG,
                999f,
            )
            thumb.background = roundedBox(if (isOn) OrvimaColors.ON_KEY else OrvimaColors.TEXT_2, radiusDp = 999f)
            slide?.drop()
            val from = thumb.translationX
            val to = if (isOn) dpF(24f) else dpF(4f)
            if (!track.isLaidOut) thumb.translationX = to
            else slide = Movement.play(this, MoveLogic.SLIDE_MS) { thumb.translationX = from + (to - from) * MoveLogic.out(it) }
        }
        track.addView(thumb)
        renderSwitch()
        row.setOnClickListener {
            isOn = !isOn
            renderSwitch()
            onToggle(isOn)
        }
        row.addView(textCol)
        row.addView(track)
        return row
    }

    override fun onDestroy() {
        uiHandler.removeCallbacks(statusTicker)
        stopVoiceCallSession()
        speechRecognizer?.destroy()
        if (OrvimaTts.heard === showHeard) OrvimaTts.heard = null
        tts.shutdown()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        OrvimaColors.use(isEvening())
        sky = Sky(this, isEvening())
        if (savedInstanceState == null) Arrive.fromStart(this)
        opening = savedInstanceState == null
        lookChanged = !opening && lastEvening != null && lastEvening != isEvening()
        lastEvening = isEvening()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) window.isNavigationBarContrastEnforced = false
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        ttsEnabled = prefs.getBoolean("tts_enabled", true)
        handsFreeEnabled = prefs.getBoolean("hands_free", true)
        voiceStyle = prefs.getString("voice_style", "Natural") ?: "Natural"

        OrvimaTts.heard = showHeard
        tts = OrvimaTts(this) {
            tts.setRate(when (voiceStyle) { "Warm" -> 0.96f; "Concise" -> 1.15f; else -> 1.04f })
            uiHandler.post { refreshUiState() }
        }

        val defaultApi = "https://api.orvima.in"
        val savedChatApi = prefs.getString("chat_api_url", defaultApi) ?: defaultApi

        chatApiInput = cleanInput("Address for chat ($defaultApi)", savedChatApi)
        brainUrlInput = cleanInput("Address of your own AI (blank if you use a key)", prefs.getString("brain_url", "") ?: "")
        brainModelInput = cleanInput("Model (blank picks one)", prefs.getString("brain_model", "") ?: "")
        brainKeyInput = cleanInput("Your AI key", prefs.getString("brain_key", "") ?: "", password = true)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = sky!!.drawable
        }

        // Top Bar
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14f), dp(12f), dp(14f), dp(8f))
        }
        val brandPill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6f), dp(6f), dp(12f), dp(6f))
            setOnClickListener { selectTab("settings") }
        }
        val brandMark = OrvimaMarkView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(28f), dp(28f)).apply { rightMargin = dp(10f) }
        }
        val brandTxt = TextView(this).apply {
            text = "Orvima"
            textSize = 21f
            typeface = face(600)
            setTextColor(OrvimaColors.TEXT)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                rightMargin = dp(8f)
            }
        }
        val dot = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(7f), dp(7f))
            background = roundedBox(OrvimaColors.OK, radiusDp = 999f)
        }
        topStatusDotRef = dot
        brandPill.addView(brandMark)
        brandPill.addView(brandTxt)
        brandPill.addView(dot)

        val newChatBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(48f), dp(48f))
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            contentDescription = "New chat"
            addView(VectorIconView(this@MainActivity, "plus", OrvimaColors.TEXT).apply {
                layoutParams = FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER)
            })
            setOnClickListener {
                tts.stop()
                chatHistory.clear()
                Arrive.pop(this, .8f)
                selectTab("chat")
                chatListRef?.let { Arrive.leave(it) { renderChatMessages() } }
            }
        }
        topBar.addView(brandPill)
        topBar.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        val meetingBtn = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            minimumHeight = dp(48f)
            setPadding(dp(14f), 0, dp(17f), 0)
            contentDescription = "Meeting with Nila"
            addView(VectorIconView(this@MainActivity, "moon", OrvimaColors.TEXT), LinearLayout.LayoutParams(dp(21f), dp(21f)).apply { rightMargin = dp(8f) })
            addView(TextView(this@MainActivity).apply {
                text = "Meeting"
                textSize = 17f
                typeface = face(500)
                maxLines = 1
                setTextColor(OrvimaColors.TEXT)
            })
            setOnClickListener {
                tts.stop() // or Nila would write it down
                startActivity(Intent(this@MainActivity, MeetingActivity::class.java))
            }
        }
        meetingBtnRef = meetingBtn
        // On a narrow phone or with large text there is no room for the name beside it. The logo stays.
        if (resources.configuration.screenWidthDp / resources.configuration.fontScale < 375) brandTxt.visibility = View.GONE
        topBar.addView(meetingBtn, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = dp(8f) })
        topBar.addView(newChatBtn)

        // Global SentinelGate Approval Card
        val gateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.SUN, 24f, 2f)
            setPadding(dp(16f), dp(14f), dp(16f), dp(14f))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                leftMargin = dp(14f)
                rightMargin = dp(14f)
                bottomMargin = dp(8f)
            }
        }
        val gateTitle = TextView(this).apply {
            text = "Waiting for your yes"
            textSize = 17f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT)
        }
        val gateDetail = TextView(this).apply {
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_2)
            setPadding(0, dp(4f), 0, dp(10f))
        }
        val gateRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val denyBtn = Button(this).apply {
            text = "Not now"
            isAllCaps = false
            stateListAnimator = null
            setTextColor(OrvimaColors.TEXT)
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 18f)
            layoutParams = LinearLayout.LayoutParams(0, dp(50f), 1f).apply { rightMargin = dp(8f) }
            setOnClickListener {
                OrvimaAccessibilityService.instance?.resolvePendingGate(false)
                refreshUiState()
            }
        }
        val allowBtn = Button(this).apply {
            text = "Allow"
            isAllCaps = false
            stateListAnimator = null
            typeface = face(500)
            setTextColor(OrvimaColors.ON_KEY)
            background = roundedBox(OrvimaColors.KEY, radiusDp = 18f)
            layoutParams = LinearLayout.LayoutParams(0, dp(50f), 1f)
            setOnClickListener {
                OrvimaAccessibilityService.instance?.resolvePendingGate(true)
                refreshUiState()
            }
        }
        gateRow.addView(denyBtn)
        gateRow.addView(allowBtn)
        gateCard.addView(gateTitle)
        gateCard.addView(gateDetail)
        gateCard.addView(gateRow)
        val gateSlot = Slot(this).apply { addView(gateCard) }
        gateCardRef = gateSlot
        gateDetailRef = gateDetail

        // TAB 1: CHAT
        val chatScreen = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val chatList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16f), dp(8f), dp(16f), dp(12f))
            clipToPadding = false
        }
        chatListRef = chatList
        val chatScroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
            addView(chatList)
            clipChildren = false // a sent message comes from below a list that is still short
        }
        chatScrollRef = chatScroll

        val composer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 28f)
            setPadding(dp(10f), dp(6f), dp(8f), dp(8f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                leftMargin = dp(14f)
                rightMargin = dp(14f)
                bottomMargin = dp(10f)
            }
        }
        val chatInput = EditText(this).apply {
            hint = "Ask or tell me anything"
            textSize = 17f
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_3)
            background = null
            maxLines = 5
            setPadding(dp(10f), dp(10f), dp(10f), dp(10f))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        }
        chatInputRef = chatInput

        val liveBtn = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
            minimumHeight = dp(48f)
            setPadding(dp(16f), 0, dp(18f), 0)
            addView(VectorIconView(this@MainActivity, "voice", OrvimaColors.ON_KEY).apply {
                layoutParams = LinearLayout.LayoutParams(dp(20f), dp(20f)).apply { rightMargin = dp(8f) }
            })
            addView(TextView(this@MainActivity).apply {
                text = "Talk"
                textSize = 17f
                typeface = face(500)
                setTextColor(OrvimaColors.ON_KEY)
            })
            setOnClickListener { selectTab("voice") }
        }
        liveBtnRef = liveBtn

        val sendBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(48f), dp(48f))
            contentDescription = "Send"
            background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
            visibility = View.GONE
            addView(VectorIconView(this@MainActivity, "send", OrvimaColors.ON_KEY).apply {
                layoutParams = FrameLayout.LayoutParams(dp(18f), dp(18f), Gravity.CENTER)
            })
            setOnClickListener {
                val txt = chatInput.text.toString()
                if (txt.isNotBlank() && !chatStreaming) {
                    chatInput.setText("")
                    ask(txt)
                }
            }
        }
        sendBtnRef = sendBtn

        chatInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                val hasText = !s.isNullOrBlank()
                if (hasText == (sendBtn.visibility == View.VISIBLE)) return
                liveBtn.visibility = if (hasText) View.GONE else View.VISIBLE
                sendBtn.visibility = if (hasText) View.VISIBLE else View.GONE
                if (isLaidOutNow()) Arrive.pop(if (hasText) sendBtn else liveBtn)
            }
            override fun afterTextChanged(s: Editable?) {}
        })

        val where = SlideBox(this, OrvimaColors.KEY, 18f) { index, lit ->
            whereRefs.getOrNull(index)?.setTextColor(blend(OrvimaColors.TEXT, OrvimaColors.ON_KEY, lit))
        }.apply { background = roundedBox(OrvimaColors.ACCENT_TONAL, radiusDp = 18f) }
        whereRef = where
        whereRefs = listOf("Do it" to "Do it on this phone", "Answer" to "Only answer, and touch nothing").mapIndexed { index, (label, meaning) ->
            TextView(this).apply {
                text = label
                contentDescription = meaning
                textSize = 16f
                typeface = face(500)
                gravity = Gravity.CENTER
                minimumHeight = dp(48f)
                setPadding(dp(16f), 0, dp(16f), 0)
                setOnClickListener { setWhere(index == 0) }
                where.addView(this)
            }
        }
        setWhere(onPhone)
        composer.addView(chatInput)
        composer.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(where)
            addView(View(this@MainActivity), LinearLayout.LayoutParams(0, 1, 1f))
            addView(liveBtn)
            addView(sendBtn)
        })
        chatScreen.addView(chatScroll)
        chatScreen.addView(composer)
        chatScreenRef = chatScreen

        // TAB 2: VOICE LIVE
        val voiceScreen = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            visibility = View.GONE
            setPadding(dp(20f), dp(12f), dp(20f), dp(22f))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val callBadge = LinearLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            setPadding(dp(12f), dp(6f), dp(12f), dp(6f))
            addView(View(this@MainActivity).apply {
                layoutParams = LinearLayout.LayoutParams(dp(6f), dp(6f)).apply { rightMargin = dp(7f) }
                background = roundedBox(OrvimaColors.OK, radiusDp = 999f)
            })
            addView(TextView(this@MainActivity).apply {
                text = "Talking  "
                textSize = 15f
                setTextColor(OrvimaColors.TEXT_2)
            })
        }
        val timerTxt = TextView(this).apply {
            text = "00:00"
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_3)
        }
        callTimerRef = timerTxt
        callBadge.addView(timerTxt)

        val orb = VoiceOrbView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(230f), dp(230f)).apply { topMargin = dp(18f) }
            setOnClickListener {
                if (tts.speaking) {
                    tts.stop()
                }
                startVoiceListening()
            }
        }
        voiceOrbRef = orb

        val vTitle = TextView(this).apply {
            text = "Listening"
            textSize = 30f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT)
            gravity = Gravity.CENTER
        }
        val vSub = TextView(this).apply {
            text = "Speak naturally"
            textSize = 16f
            setTextColor(OrvimaColors.TEXT_2)
            gravity = Gravity.CENTER
            setPadding(0, dp(4f), 0, dp(14f))
        }
        voiceTitleRef = vTitle
        voiceSubRef = vSub

        val subCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 18f)
            setPadding(dp(16f), dp(12f), dp(16f), dp(12f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        val vWho = TextView(this).apply {
            text = "Orvima"
            gravity = Gravity.CENTER
            textSize = 15f
            typeface = face(500)
            setTextColor(OrvimaColors.ACCENT_2)
        }
        val vLine = TextView(this).apply {
            text = "Ask me anything."
            textSize = 17f
            setTextColor(OrvimaColors.TEXT)
            gravity = Gravity.CENTER
            setPadding(0, dp(4f), 0, 0)
        }
        voiceWhoRef = vWho
        voiceLineRef = vLine
        subCard.addView(vWho)
        subCard.addView(vLine)

        val dock = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        val muteIcon = VectorIconView(this, "mic", OrvimaColors.TEXT)
        muteIconRef = muteIcon
        val muteBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(54f), dp(54f)).apply { rightMargin = dp(18f) }
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 999f)
            addView(muteIcon.apply { layoutParams = FrameLayout.LayoutParams(dp(20f), dp(20f), Gravity.CENTER) })
            setOnClickListener {
                voiceMuted = !voiceMuted
                background = roundedBox(
                    if (voiceMuted) OrvimaColors.DANGER_TONAL else OrvimaColors.SURFACE,
                    if (voiceMuted) OrvimaColors.DANGER else OrvimaColors.HAIRLINE_STRONG,
                    999f,
                )
                muteIcon.iconColor = if (voiceMuted) OrvimaColors.DANGER else OrvimaColors.TEXT
                if (voiceMuted) {
                    try { speechRecognizer?.cancel() } catch (_: Exception) {}
                    setVoiceUi(VoiceOrbState.IDLE, "Muted", "Tap mic to unmute", "Orvima", "Microphone is muted.")
                } else {
                    startVoiceListening()
                }
            }
        }
        muteBtnRef = muteBtn

        val phoneShortcutBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(54f), dp(54f)).apply { rightMargin = dp(18f) }
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 999f)
            addView(VectorIconView(this@MainActivity, "phone", OrvimaColors.TEXT).apply {
                layoutParams = FrameLayout.LayoutParams(dp(20f), dp(20f), Gravity.CENTER)
            })
            setOnClickListener { selectTab("phone") }
        }
        val endBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(68f), dp(54f))
            background = roundedBox(OrvimaColors.DANGER, radiusDp = 999f)
            addView(VectorIconView(this@MainActivity, "hangup", OrvimaColors.ON_DANGER).apply {
                layoutParams = FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER)
            })
            setOnClickListener {
                tts.stop()
                selectTab("chat")
            }
        }
        dock.addView(muteBtn)
        dock.addView(phoneShortcutBtn)
        dock.addView(endBtn)

        voiceScreen.addView(callBadge)
        voiceScreen.addView(orb)
        voiceScreen.addView(vTitle)
        voiceScreen.addView(vSub)
        voiceScreen.addView(subCard)
        voiceScreen.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(1, 0, 1f) })
        voiceScreen.addView(dock)
        voiceScreenRef = voiceScreen

        // TAB 3: PHONE CONTROL
        val phoneScroll = ScrollView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val phoneWrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16f), dp(6f), dp(16f), dp(20f))
        }
        val devBanner = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(16f), dp(14f), dp(16f), dp(14f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(10f) }
        }
        val devTextCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        devTextCol.addView(TextView(this).apply {
            text = "This phone"
            textSize = 19f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT)
        })
        val devSub = TextView(this).apply {
            text = "Ready"
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_2)
        }
        deviceSubRef = devSub
        devTextCol.addView(devSub)
        val devBadge = TextView(this).apply {
            text = "Active"
            textSize = 14f
            typeface = face(500)
            setPadding(dp(10f), dp(4f), dp(10f), dp(4f))
        }
        deviceBadgeRef = devBadge
        devBanner.addView(devTextCol)
        devBanner.addView(devBadge)
        devBanner.setOnClickListener { if (OrvimaAccessibilityService.instance == null) selectTab("settings") }
        phoneWrap.addView(devBanner)

        phoneWrap.addView(sectionLabel("Your laptop"))
        val laptopSays = TextView(this).apply {
            textSize = 16f
            typeface = face(400)
            setTextColor(OrvimaColors.TEXT_2)
        }
        val laptopOpen = Button(this).apply {
            isAllCaps = false
            stateListAnimator = null
            textSize = 17f
            typeface = face(500)
            setTextColor(OrvimaColors.ON_KEY)
            background = roundedBox(OrvimaColors.KEY, radiusDp = 18f)
            setOnClickListener { startActivity(Intent(this@MainActivity, LaptopActivity::class.java)) }
        }
        laptopShown = {
            val linked = Laptop.linked(this)
            laptopSays.text = if (linked) "${Laptop.name(this)}. ${PcLink.state.words}." else "See and use your laptop from here, and let it ring you."
            laptopOpen.text = if (linked) "Open my laptop" else "Link to my computer"
        }
        laptopShown()
        phoneWrap.addView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(16f), dp(14f), dp(16f), dp(16f))
            addView(laptopSays)
            addView(laptopOpen, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(52f)).apply { topMargin = dp(12f) })
        })

        phoneWrap.addView(sectionLabel("Orvima's sun"))
        val sunPlace = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun sunRow() {
            sunPlace.removeAllViews()
            sunPlace.addView(switchRow(0, 2, "Show the sun when I leave Orvima", "Tap it for the menu, hold it to talk, draw on any screen", prefs.getBoolean("sun_on", false)) { on ->
                prefs.edit().putBoolean("sun_on", on).apply()
                renderChatMessages()
                if (on && OrvimaAccessibilityService.instance == null) selectTab("settings")
            })
            sunPlace.addView(switchRow(1, 2, "Black hole", "When a task opens an app, Orvima falls into a small one and becomes the sun", prefs.getBoolean("hole_on", true)) { on ->
                prefs.edit().putBoolean("hole_on", on).apply()
            })
        }
        sunRow()
        sunSwitchOn = { sunRow() }
        phoneWrap.addView(sunPlace)

        phoneWrap.addView(sectionLabel("Reach Orvima from any app"))
        phoneWrap.addView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = groupedRowBox(0, 1)
            setPadding(dp(15f), dp(12f), dp(15f), dp(12f))
            val about = TextView(context).apply {
                text = "A button in the panel you pull down from the top. It opens the chat, ready to type."
                textSize = 15f
                setTextColor(OrvimaColors.TEXT_2)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            addView(about)
            addView(Button(context).apply {
                text = "Add"
                isAllCaps = false
                stateListAnimator = null
                typeface = face(500)
                setTextColor(OrvimaColors.ON_KEY)
                background = roundedBox(OrvimaColors.KEY, radiusDp = 18f)
                contentDescription = "Add the Orvima button to the pull-down panel"
                layoutParams = LinearLayout.LayoutParams(dp(84f), dp(48f)).apply { marginStart = dp(12f) }
                setOnClickListener {
                    if (!WaysIn.offerTile(this@MainActivity)) {
                        about.text = "Pull the panel down twice, press the pencil, and drag Orvima up to the other buttons."
                    }
                }
            })
        })

        // Volume & Brightness Sliders
        phoneWrap.addView(sectionLabel("Volume and brightness"))
        val audioMgr = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val maxVol = audioMgr.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        val curVolPct = (audioMgr.getStreamVolume(AudioManager.STREAM_MUSIC) * 100) / maxVol

        val volCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = groupedRowBox(0, 2)
            setPadding(dp(14f), dp(11f), dp(14f), dp(11f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(3f) }
        }
        val volTop = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        volTop.addView(TextView(this).apply {
            text = "Volume"
            textSize = 16f
            setTextColor(OrvimaColors.TEXT)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        val volVal = TextView(this).apply {
            text = "$curVolPct%"
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_2)
        }
        volValRef = volVal
        volTop.addView(volVal)
        val volSeek = SeekBar(this).apply {
            max = 100
            progress = curVolPct
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, p: Int, fromUser: Boolean) {
                    volVal.text = "$p%"
                    if (fromUser) {
                        audioMgr.setStreamVolume(AudioManager.STREAM_MUSIC, (p * maxVol) / 100, 0)
                    }
                }
                override fun onStartTrackingTouch(sb: SeekBar?) {}
                override fun onStopTrackingTouch(sb: SeekBar?) {}
            })
        }
        volCard.addView(volTop)
        volCard.addView(volSeek)

        val briCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = groupedRowBox(1, 2)
            setPadding(dp(14f), dp(11f), dp(14f), dp(11f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8f) }
        }
        val briTop = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        briTop.addView(TextView(this).apply {
            text = "Brightness"
            textSize = 16f
            setTextColor(OrvimaColors.TEXT)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        val briVal = TextView(this).apply {
            text = "55%"
            textSize = 15f
            setTextColor(OrvimaColors.TEXT_2)
        }
        briValRef = briVal
        briTop.addView(briVal)
        val briSeek = SeekBar(this).apply {
            max = 100
            progress = 55
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, p: Int, fromUser: Boolean) {
                    briVal.text = "$p%"
                    if (fromUser) {
                        val lp = window.attributes
                        lp.screenBrightness = (p / 100f).coerceIn(0.05f, 1f)
                        window.attributes = lp
                    }
                }
                override fun onStartTrackingTouch(sb: SeekBar?) {}
                override fun onStopTrackingTouch(sb: SeekBar?) {}
            })
        }
        briCard.addView(briTop)
        briCard.addView(briSeek)
        phoneWrap.addView(volCard)
        phoneWrap.addView(briCard)

        // Custom Phone Goal + Shortcuts
        phoneWrap.addView(sectionLabel("Do something on this phone"))
        val goalInput = cleanInput("What needs doing?", "")
        phoneWrap.addView(goalInput)

        val shortcutRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8f) }
        }
        for ((idx, pair) in listOf(
            "Notices" to "Read unread notifications and summarize them",
            "YouTube" to "Open YouTube and search for lofi beats",
            "Wi-Fi" to "Open Wi-Fi settings",
        ).withIndex()) {
            val btn = Button(this).apply {
                text = pair.first
                isAllCaps = false
            stateListAnimator = null
                textSize = 15f
                setTextColor(OrvimaColors.TEXT)
                background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 18f)
                layoutParams = LinearLayout.LayoutParams(0, dp(50f), 1f).apply {
                    if (idx < 2) rightMargin = dp(8f)
                }
                setOnClickListener { goalInput.setText(pair.second) }
            }
            shortcutRow.addView(btn)
        }
        phoneWrap.addView(shortcutRow)

        val runRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(10f) }
        }
        val runBtn = Button(this).apply {
            text = "Do it"
            isAllCaps = false
            stateListAnimator = null
            typeface = face(500)
            setTextColor(OrvimaColors.ON_KEY)
            background = roundedBox(OrvimaColors.KEY, radiusDp = 18f)
            layoutParams = LinearLayout.LayoutParams(0, dp(54f), 1.8f).apply { rightMargin = dp(8f) }
            setOnClickListener {
                val svc = OrvimaAccessibilityService.instance
                val goal = goalInput.text.toString().trim().ifEmpty { "Read unread notifications and check device status" }
                if (svc == null) {
                    selectTab("settings")
                } else {
                    svc.runGoalOnDevice(
                        goal,
                        brainUrlInput.text.toString(),
                        brainKeyInput.text.toString(),
                        brainModelInput.text.toString(),
                    )
                    refreshUiState()
                }
            }
        }
        val stopPhoneBtn = Button(this).apply {
            text = "Stop"
            isAllCaps = false
            stateListAnimator = null
            setTextColor(OrvimaColors.DANGER)
            background = roundedBox(OrvimaColors.DANGER_TONAL, OrvimaColors.DANGER, 18f)
            layoutParams = LinearLayout.LayoutParams(0, dp(54f), 1f)
            setOnClickListener {
                OrvimaAccessibilityService.instance?.stopOnDeviceBrain()
                refreshUiState()
            }
        }
        runRow.addView(runBtn)
        runRow.addView(stopPhoneBtn)
        phoneWrap.addView(runRow)

        phoneWrap.addView(sectionLabel("What it did"))
        val activityFeed = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        activityFeedRef = activityFeed
        phoneWrap.addView(activityFeed)

        phoneScroll.addView(phoneWrap)
        phoneScreenRef = phoneScroll

        // TAB 4: SETTINGS
        val settingsScroll = ScrollView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val settingsWrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16f), dp(6f), dp(16f), dp(20f))
        }

        settingsWrap.addView(sectionLabel("Voice"))
        val segBtns = mutableListOf<Button>()
        val segBox = SlideBox(this, OrvimaColors.KEY, 18f) { index, lit ->
            segBtns.getOrNull(index)?.setTextColor(blend(OrvimaColors.TEXT_2, OrvimaColors.ON_KEY, lit))
        }.apply {
            orientation = LinearLayout.HORIZONTAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 16f)
            setPadding(dp(4f), dp(4f), dp(4f), dp(4f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(10f) }
        }
        val styles = listOf("Natural", "Warm", "Concise")
        for (styleName in styles) {
            val b = Button(this).apply {
                text = styleName
                isAllCaps = false
            stateListAnimator = null
                textSize = 15f
                typeface = face(500)
                layoutParams = LinearLayout.LayoutParams(0, dp(46f), 1f)
                setOnClickListener {
                    voiceStyle = styleName
                    prefs.edit().putString("voice_style", styleName).apply()
                    tts.setRate(when (styleName) { "Warm" -> 0.96f; "Concise" -> 1.15f; else -> 1.04f })
                    segBox.choose(styles.indexOf(styleName))
                }
            }
            b.background = roundedBox(Color.TRANSPARENT, radiusDp = 18f)
            segBtns.add(b)
            segBox.addView(b)
        }
        segBox.choose(styles.indexOf(voiceStyle).coerceAtLeast(0))
        settingsWrap.addView(segBox)

        settingsWrap.addView(tongueRow())
        settingsWrap.addView(VoiceRow.make(this, http))
        settingsWrap.addView(switchRow(0, 2, "Keep listening", "After each answer, without a tap", handsFreeEnabled) { on ->
            handsFreeEnabled = on
            prefs.edit().putBoolean("hands_free", on).apply()
        })
        settingsWrap.addView(switchRow(1, 2, "Speak out loud", "Answers, questions and what it is doing", ttsEnabled) { on ->
            ttsEnabled = on
            prefs.edit().putBoolean("tts_enabled", on).apply()
            if (!on) tts.stop()
        })

        settingsWrap.addView(sectionLabel("Look"))
        val looks = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) 2 else 1
        if (looks == 2) {
            settingsWrap.addView(switchRow(0, 2, "Live glass", "The sun rises and the glass bends what is behind it", prefs.getBoolean("live_glass", true)) { on ->
                prefs.edit().putBoolean("live_glass", on).apply()
                recreate()
            })
        }
        val movePlace = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        settingsWrap.addView(movePlace)
        var shownOn: Boolean? = null
        // Until the person chooses, it shows what the phone itself asks for, and that can change while Orvima is away.
        moveSwitch = {
            val now = Movement.on(this)
            if (now != shownOn) {
                shownOn = now
                movePlace.removeAllViews()
                movePlace.addView(switchRow(looks - 1, looks, "Movement in the app", "Things slide and settle. Off, they just appear", now) { on ->
                    prefs.edit().putBoolean(MoveLogic.KEY, on).apply()
                    shownOn = on
                    if (!on) Movement.finishAll()
                })
            }
        }
        moveSwitch?.invoke()

        settingsWrap.addView(callSettings())

        settingsWrap.addView(sectionLabel("What Orvima may do"))
        val permItems = listOf(
            "See the screen and press things" to { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
            "Read notifications" to { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
            "Keep running in the background" to {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                })
            },
            "App info, if a switch is greyed out" to {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                    data = Uri.parse("package:$packageName")
                })
            },
        )
        permItems.forEachIndexed { idx, pair ->
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = groupedRowBox(idx, permItems.size)
                setPadding(dp(15f), dp(13f), dp(15f), dp(13f))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = if (idx < permItems.size - 1) dp(3f) else dp(6f) }
                setOnClickListener { pair.second() }
            }
            row.addView(TextView(this).apply {
                text = pair.first
                textSize = 17f
                setTextColor(OrvimaColors.TEXT)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            row.addView(TextView(this).apply {
                text = "Open"
                textSize = 15f
                typeface = face(500)
                setTextColor(OrvimaColors.ACCENT_2)
            })
            settingsWrap.addView(row)
        }

        settingsWrap.addView(sectionLabel("The setup"))
        settingsWrap.addView(offer("Go through the setup again", "The AI key, permissions, voice and a test call") { openSetup(0) })
        settingsWrap.addView(sectionLabel("The AI it uses"))
        val serverCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(14f), dp(14f), dp(14f), dp(14f))
        }
        serverCard.addView(chatApiInput)
        serverCard.addView(brainUrlInput)
        serverCard.addView(brainModelInput)
        serverCard.addView(brainKeyInput)
        serverCard.addView(Button(this).apply {
            text = "Save"
            isAllCaps = false
            stateListAnimator = null
            typeface = face(500)
            setTextColor(OrvimaColors.ON_KEY)
            background = roundedBox(OrvimaColors.KEY, radiusDp = 18f)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(52f))
            setOnClickListener {
                prefs.edit()
                    .putString("chat_api_url", chatApiInput.text.toString().trim())
                    .putString("brain_url", brainUrlInput.text.toString().trim())
                    .putString("brain_model", brainModelInput.text.toString().trim())
                    .putString("brain_key", brainKeyInput.text.toString().trim())
                    .apply()
                if (ttsEnabled) tts.speak("Settings saved.", flush = true)
                refreshUiState()
            }
        })
        settingsWrap.addView(serverCard)

        val isEmu = Build.FINGERPRINT.contains("generic") || Build.HARDWARE.contains("ranchu") || Build.MODEL.contains("sdk_gphone")
        val defaultWs = if (isEmu) "ws://10.0.2.2:8301" else ""
        val serverInput = cleanInput("Your computer's address, like 192.168.1.20:8301", prefs.getString("server_url", defaultWs) ?: defaultWs)
        val deviceInput = cleanInput("This phone's name", prefs.getString("device_id", Build.MODEL.replace(" ", "_")) ?: "android-phone")
        // A phone on the network links with the owner's token (ORVIMA_API_TOKEN on the computer). There was
        // nowhere to type it, so only a phone the computer already trusted could link.
        val linkKeyInput = cleanInput("Link key (ORVIMA_API_TOKEN on the computer)", prefs.getString("api_key", "") ?: "", password = true)
        settingsWrap.addView(sectionLabel("Link by address, without a code"))
        val relayCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(14f), dp(14f), dp(14f), dp(14f))
        }
        val linkSays = TextView(this).apply {
            text = PcLink.state.words
            textSize = 14f
            typeface = face(500)
            setTextColor(OrvimaColors.TEXT_2)
            setPadding(dp(4f), 0, dp(4f), dp(10f))
        }
        PcLink.onChange = {
            linkSays.text = PcLink.state.words
            laptopShown()
        }
        relayCard.addView(linkSays)
        relayCard.addView(serverInput)
        relayCard.addView(deviceInput)
        relayCard.addView(linkKeyInput)
        relayCard.addView(Button(this).apply {
            text = "Connect again"
            isAllCaps = false
            stateListAnimator = null
            typeface = face(500)
            setTextColor(OrvimaColors.OK)
            background = roundedBox(OrvimaColors.OK_TONAL, radiusDp = 18f)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(52f))
            setOnClickListener {
                prefs.edit()
                    .putString("server_url", serverInput.text.toString().trim())
                    .putString("device_id", deviceInput.text.toString().trim())
                    .putString("api_key", linkKeyInput.text.toString().trim())
                    .apply()
                PcLink.again(this@MainActivity)
                refreshUiState()
            }
        })
        settingsWrap.addView(relayCard)

        settingsScroll.addView(settingsWrap)
        settingsScreenRef = settingsScroll

        // Bottom Material 3 Navigation Bar
        val bottomNav = SlideBox(this, OrvimaColors.ACCENT_TONAL, 25f) { index, lit ->
            val color = blend(OrvimaColors.TEXT_2, OrvimaColors.TEXT, lit)
            navIconRefs[TABS[index]]?.let { if (it.iconColor != color) it.iconColor = color }
            navLabelRefs[TABS[index]]?.setTextColor(color)
        }.apply {
            orientation = LinearLayout.HORIZONTAL
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 30f)
            setPadding(dp(5f), dp(5f), dp(5f), dp(5f))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                setMargins(dp(12f), dp(6f), dp(12f), dp(10f))
            }
        }
        for ((key, label) in listOf(
            "chat" to "Chat",
            "voice" to "Voice",
            "music" to "Music",
            "phone" to "Phone",
            "settings" to "Settings",
        )) {
            val item = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                layoutParams = LinearLayout.LayoutParams(0, dp(62f), 1f)
                contentDescription = label
                setOnClickListener {
                    if (key != "music") selectTab(key) else {
                        navIconRefs[key]?.let { Arrive.pop(it, .62f) }
                        startActivity(Intent(this@MainActivity, MusicActivity::class.java))
                    }
                }
            }
            val pill = FrameLayout(this).apply {
                layoutParams = LinearLayout.LayoutParams(dp(26f), dp(24f)).apply { bottomMargin = dp(3f) }
            }
            val ico = VectorIconView(this, key, OrvimaColors.TEXT_3).apply {
                layoutParams = FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER)
            }
            pill.addView(ico)
            val txt = TextView(this).apply {
                text = label
                textSize = 13f
                maxLines = 1
                gravity = Gravity.CENTER
            }
            navIconRefs[key] = ico
            navLabelRefs[key] = txt
            item.addView(pill)
            item.addView(txt)
            bottomNav.addView(item)
        }

        navRef = bottomNav

        root.addView(topBar)
        root.addView(gateSlot, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        root.addView(chatScreen)
        root.addView(voiceScreen)
        root.addView(phoneScroll)
        root.addView(settingsScroll)
        root.addView(bottomNav)

        root.setOnApplyWindowInsetsListener { _, insets ->
            val topInset: Int
            val bottomInset: Int
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val sys = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                topInset = sys.top
                bottomInset = sys.bottom
            } else {
                @Suppress("DEPRECATION")
                topInset = insets.systemWindowInsetTop
                @Suppress("DEPRECATION")
                bottomInset = insets.systemWindowInsetBottom
            }
            topBar.setPadding(dp(14f), topInset + dp(8f), dp(14f), dp(8f))
            // With the keyboard up there is no room for the tabs.
            val typing = bottomInset > dp(120f)
            bottomNav.visibility = if (typing) View.GONE else View.VISIBLE
            root.setPadding(0, 0, 0, if (typing) bottomInset else maxOf(bottomInset - dp(6f), 0))
            insets
        }

        Arrive.withKeyboard(root, listOf(chatScreen, voiceScreen, phoneScroll, settingsScroll, bottomNav))
        root.viewTreeObserver.addOnScrollChangedListener { sky?.look() }
        root.viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        setContentView(root)
        if (savedInstanceState == null && !prefs.getBoolean(SetupActivity.DONE, false)) startActivity(Intent(this, SetupActivity::class.java))
        savedInstanceState?.let { was ->
            setWhere(was.getBoolean("onPhone", true))
            chatInput.setText(was.getString("draft", ""))
            chatInput.setSelection(chatInput.length())
        }
        val was = savedInstanceState?.getString("tab")
        // Known before the sky is first set, or the chat's sky cuts the sunset short.
        activeTab = WaysIn.back(was, intent?.getStringExtra("tab"), intent?.getStringExtra("pass"))
        renderChatMessages(quiet = true)
        openAsAsked(intent, was)
        refreshUiState()
        uiHandler.postDelayed(statusTicker, 1000L)
    }
}
