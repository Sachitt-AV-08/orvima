package `in`.orvima.daemon

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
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
import android.view.View
import android.view.WindowInsets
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

private data class MobileChatMsg(
    val id: String,
    val role: String,
    var content: String,
    var meta: String = "",
)

class MainActivity : Activity() {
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

    private val chatHistory = mutableListOf<MobileChatMsg>()
    private var chatStreaming = false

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
    private var chatScreenRef: View? = null
    private var voiceScreenRef: View? = null
    private var phoneScreenRef: View? = null
    private var settingsScreenRef: View? = null

    private val navPillRefs = mutableMapOf<String, FrameLayout>()
    private val navIconRefs = mutableMapOf<String, VectorIconView>()
    private val navLabelRefs = mutableMapOf<String, TextView>()

    // Chat Refs
    private var chatListRef: LinearLayout? = null
    private var chatScrollRef: ScrollView? = null
    private var chatInputRef: EditText? = null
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
    private var gateCardRef: LinearLayout? = null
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
                    setVoiceUi(VoiceOrbState.IDLE, "Voice Ready", "Tap the orb to speak", "Orvima", "Tap the orb or speak naturally.")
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
        activeTab = tab
        chatScreenRef?.visibility = if (tab == "chat") View.VISIBLE else View.GONE
        voiceScreenRef?.visibility = if (tab == "voice") View.VISIBLE else View.GONE
        phoneScreenRef?.visibility = if (tab == "phone") View.VISIBLE else View.GONE
        settingsScreenRef?.visibility = if (tab == "settings") View.VISIBLE else View.GONE

        for (key in listOf("chat", "voice", "phone", "settings")) {
            val active = key == tab
            navPillRefs[key]?.background = roundedBox(
                if (active) OrvimaColors.ACCENT_TONAL else Color.TRANSPARENT,
                radiusDp = 999f,
            )
            navIconRefs[key]?.iconColor = if (active) OrvimaColors.ACCENT_2 else OrvimaColors.TEXT_3
            navLabelRefs[key]?.setTextColor(if (active) OrvimaColors.TEXT else OrvimaColors.TEXT_3)
            navLabelRefs[key]?.setTypeface(null, if (active) Typeface.BOLD else Typeface.NORMAL)
        }

        if (tab == "voice") {
            startVoiceCallSession()
        } else if (voiceCallActive) {
            stopVoiceCallSession()
        }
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
            setVoiceUi(VoiceOrbState.IDLE, "Microphone Needed", "Allow microphone access to talk", "Orvima", "Grant microphone permission to start live voice.")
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
            setVoiceUi(VoiceOrbState.IDLE, "Speech Unavailable", "Use Chat tab on this device", "Orvima", "Android speech recognition is not installed on this device.")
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
                    setVoiceUi(VoiceOrbState.IDLE, "Tap Orb to Speak", "Waiting for your voice", "Orvima", "Tap the orb whenever you're ready.")
                }
            }
            override fun onResults(results: Bundle?) {
                voiceListening = false
                val spoken = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                if (spoken.isEmpty()) {
                    setVoiceUi(VoiceOrbState.IDLE, "Tap Orb to Speak", "Didn't catch that", "Orvima", "Tap the orb and try again.")
                    return
                }
                setVoiceUi(VoiceOrbState.THINKING, "Thinking", "Working on it", "You", "\"$spoken\"")
                sendMobileChat(spoken, chatApiInput.text.toString(), brainKeyInput.text.toString(), fromVoice = true)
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
        box.addView(sectionLabel("Calls From Orvima"))
        box.addView(TextView(this).apply {
            text = "Orvima can ring this phone when a task on your computer ends or needs you, and tell you what " +
                "happened. It is not a phone number and costs nothing. It needs the Desktop Link and the " +
                "Accessibility Service below."
            textSize = 12.5f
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
                textSize = 14f
                setTypeface(null, Typeface.BOLD)
                setTextColor(OrvimaColors.TEXT)
            })
            words.addView(TextView(this).apply {
                text = why
                textSize = 12f
                setTextColor(OrvimaColors.TEXT_3)
            })
            val state = TextView(this).apply {
                text = "Try"
                textSize = 12f
                setTypeface(null, Typeface.BOLD)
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
        visible = true
        OrvimaAccessibilityService.appInFront = true
        OrvimaAccessibilityService.instance?.sun?.appOpened()
        showAllowed(callNoticesRef, mayNotify())
        showAllowed(callScreenRef, OrvimaCalls.canFillScreen(this))
    }

    override fun onStop() {
        visible = false
        OrvimaAccessibilityService.appInFront = false
        if (!isChangingConfigurations) OrvimaAccessibilityService.instance?.sun?.appLeft()
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra("tab")?.let { selectTab(it) }
    }

    private fun showAllowed(label: TextView?, allowed: Boolean) {
        label?.text = if (allowed) "Allowed" else "Allow"
        label?.setTextColor(if (allowed) OrvimaColors.OK else OrvimaColors.ACCENT_2)
    }

    private fun renderChatMessages() {
        val list = chatListRef ?: return
        list.removeAllViews()

        if (chatHistory.isEmpty()) {
            val emptyBox = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                setPadding(dp(16f), dp(48f), dp(16f), dp(24f))
            }
            val mark = OrvimaMarkView(this).apply {
                layoutParams = LinearLayout.LayoutParams(dp(44f), dp(44f)).apply { bottomMargin = dp(14f) }
            }
            val title = TextView(this).apply {
                text = "How can I help?"
                textSize = 20f
                setTypeface(null, Typeface.BOLD)
                setTextColor(OrvimaColors.TEXT)
                gravity = Gravity.CENTER
            }
            val sub = TextView(this).apply {
                text = "Ask a question, start a Live voice call, or control your phone."
                textSize = 13.5f
                setTextColor(OrvimaColors.TEXT_2)
                gravity = Gravity.CENTER
                setPadding(0, dp(6f), 0, 0)
            }
            emptyBox.addView(mark)
            emptyBox.addView(title)
            emptyBox.addView(sub)
            list.addView(emptyBox)
            return
        }

        for (msg in chatHistory) {
            val isUser = msg.role == "user"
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
                    textSize = 14.5f
                    setTextColor(OrvimaColors.TEXT)
                    background = roundedBox(OrvimaColors.SURFACE_HIGH, OrvimaColors.HAIRLINE, 20f)
                    setPadding(dp(15f), dp(11f), dp(15f), dp(11f))
                    maxWidth = dp(296f)
                }
                row.addView(bubble)
                list.addView(row)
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
                    textSize = 13f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(OrvimaColors.TEXT)
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                val speakBtn = TextView(this).apply {
                    text = "Speak"
                    textSize = 11.5f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(OrvimaColors.ACCENT_2)
                    background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
                    setPadding(dp(10f), dp(4f), dp(10f), dp(4f))
                    setOnClickListener { tts.speak(msg.content, flush = true) }
                }
                head.addView(mark)
                head.addView(who)
                head.addView(speakBtn)

                val body = TextView(this).apply {
                    text = msg.content.ifEmpty { "Thinking..." }
                    textSize = 14.5f
                    setLineSpacing(dpF(4f), 1f)
                    setTextColor(Color.parseColor("#DDE3F0"))
                    setPadding(dp(26f), 0, 0, 0)
                }
                group.addView(head)
                group.addView(body)
                list.addView(group)
            }
        }
        chatScrollRef?.post { chatScrollRef?.fullScroll(View.FOCUS_DOWN) }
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
                http.newCall(reqBuilder.build()).execute().use { resp ->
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
                                    if (fromVoice && voiceCallActive) {
                                        voiceLineRef?.text = snap
                                    }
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
                    if (fromVoice && voiceCallActive) {
                        setVoiceUi(VoiceOrbState.SPEAKING, "Orvima", "Speaking · tap orb to interrupt", "Orvima", finalReply)
                    }
                    if (ttsEnabled || fromVoice) {
                        tts.speak(finalReply, flush = true)
                    }
                }
            } catch (exc: Exception) {
                uiHandler.post {
                    val errText = "Could not reach $base (${exc.message}). Check Settings or your internet."
                    asstMsg.content = errText
                    asstMsg.meta = "offline"
                    chatStreaming = false
                    renderChatMessages()
                    if (fromVoice && voiceCallActive) {
                        setVoiceUi(VoiceOrbState.IDLE, "Connection Issue", "Check Settings", "Orvima", errText)
                    }
                }
            }
        }
    }

    private fun refreshUiState() {
        val svc = OrvimaAccessibilityService.instance
        val a11yOk = svc != null
        topStatusDotRef?.background = roundedBox(if (a11yOk) OrvimaColors.OK else OrvimaColors.ACCENT, radiusDp = 999f)

        deviceBadgeRef?.text = if (a11yOk) "Active" else "Setup"
        deviceBadgeRef?.setTextColor(if (a11yOk) OrvimaColors.OK else OrvimaColors.ACCENT_2)
        deviceBadgeRef?.background = roundedBox(if (a11yOk) OrvimaColors.OK_TONAL else OrvimaColors.ACCENT_TONAL, radiusDp = 999f)

        deviceSubRef?.text = if (svc != null) {
            try {
                val ds = svc.getDeviceStatus()
                "Battery ${ds.optInt("battery_pct")}% · Vol ${ds.optInt("media_volume_pct")}% · ${ds.optString("foreground_app").ifEmpty { "Ready" }}"
            } catch (_: Exception) {
                "Screen & Touch Control ready"
            }
        } else {
            "Enable Accessibility in Settings for Phone control"
        }

        val gate = OrvimaAccessibilityService.pendingGate
        if (gate != null) {
            gateCardRef?.visibility = View.VISIBLE
            gateDetailRef?.text = "${gate.question}\n${gate.reason}"
        } else {
            gateCardRef?.visibility = View.GONE
        }

        val logs = OrvimaAccessibilityService.brainLogs
        val feed = activityFeedRef
        if (feed != null) {
            feed.removeAllViews()
            val items = if (logs.isEmpty()) listOf("No phone actions run yet.") else logs.take(6)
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
                    textSize = 13f
                    setTextColor(if (logs.isEmpty()) OrvimaColors.TEXT_3 else OrvimaColors.TEXT)
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                row.addView(txt)
                if (logs.isNotEmpty()) {
                    val tag = TextView(this).apply {
                        text = "Done"
                        textSize = 11.5f
                        setTypeface(null, Typeface.BOLD)
                        setTextColor(OrvimaColors.OK)
                    }
                    row.addView(tag)
                }
                feed.addView(row)
            }
        }
    }

    private fun sectionLabel(title: String): TextView {
        return TextView(this).apply {
            text = title
            textSize = 12.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.TEXT_2)
            setPadding(dp(4f), dp(10f), 0, dp(6f))
        }
    }

    private fun cleanInput(hintText: String, initial: String, password: Boolean = false): EditText {
        return EditText(this).apply {
            hint = hintText
            setText(initial)
            textSize = 13.5f
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_3)
            background = roundedBox(OrvimaColors.BG, OrvimaColors.HAIRLINE_STRONG, 14f)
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
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.TEXT)
        })
        textCol.addView(TextView(this).apply {
            text = subtitle
            textSize = 12f
            setTextColor(OrvimaColors.TEXT_3)
        })

        val track = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(48f), dp(28f))
        }
        val thumb = View(this).apply {
            layoutParams = FrameLayout.LayoutParams(dp(20f), dp(20f), Gravity.CENTER_VERTICAL)
        }
        fun renderSwitch() {
            track.background = roundedBox(
                if (isOn) OrvimaColors.ACCENT else OrvimaColors.SURFACE_HIGH,
                if (isOn) Color.TRANSPARENT else OrvimaColors.HAIRLINE_STRONG,
                999f,
            )
            thumb.background = roundedBox(if (isOn) Color.WHITE else OrvimaColors.TEXT_2, radiusDp = 999f)
            val lp = thumb.layoutParams as FrameLayout.LayoutParams
            lp.leftMargin = if (isOn) dp(24f) else dp(4f)
            thumb.layoutParams = lp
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
        tts.shutdown()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        ttsEnabled = prefs.getBoolean("tts_enabled", true)
        handsFreeEnabled = prefs.getBoolean("hands_free", true)
        voiceStyle = prefs.getString("voice_style", "Natural") ?: "Natural"

        tts = OrvimaTts(this) {
            tts.setRate(when (voiceStyle) { "Warm" -> 0.96f; "Concise" -> 1.15f; else -> 1.04f })
            uiHandler.post { refreshUiState() }
        }

        val defaultApi = "https://api.orvima.in"
        val savedChatApi = prefs.getString("chat_api_url", defaultApi) ?: defaultApi

        chatApiInput = cleanInput("Orvima API URL ($defaultApi)", savedChatApi)
        brainUrlInput = cleanInput(
            "On-Device Brain URL",
            prefs.getString("brain_url", "http://192.168.31.32:8765/v1") ?: "http://192.168.31.32:8765/v1",
        )
        brainModelInput = cleanInput("Model (blank = auto)", prefs.getString("brain_model", "") ?: "")
        brainKeyInput = cleanInput("API Key (optional)", prefs.getString("brain_key", "") ?: "", password = true)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(OrvimaColors.BG)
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
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            setPadding(dp(10f), dp(6f), dp(12f), dp(6f))
            setOnClickListener { selectTab("settings") }
        }
        val brandMark = OrvimaMarkView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(20f), dp(20f)).apply { rightMargin = dp(8f) }
        }
        val brandTxt = TextView(this).apply {
            text = "Orvima"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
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
            layoutParams = LinearLayout.LayoutParams(dp(38f), dp(38f))
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            addView(VectorIconView(this@MainActivity, "plus", OrvimaColors.TEXT_2).apply {
                layoutParams = FrameLayout.LayoutParams(dp(18f), dp(18f), Gravity.CENTER)
            })
            setOnClickListener {
                tts.stop()
                chatHistory.clear()
                renderChatMessages()
                selectTab("chat")
            }
        }
        topBar.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(dp(38f), 1) })
        topBar.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        topBar.addView(brandPill)
        topBar.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        topBar.addView(newChatBtn)

        // Global SentinelGate Approval Card
        val gateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.WARN_STROKE, 20f)
            setPadding(dp(16f), dp(14f), dp(16f), dp(14f))
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                leftMargin = dp(14f)
                rightMargin = dp(14f)
                bottomMargin = dp(8f)
            }
        }
        val gateTitle = TextView(this).apply {
            text = "Confirm Action"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.TEXT)
        }
        val gateDetail = TextView(this).apply {
            textSize = 12.5f
            setTextColor(OrvimaColors.TEXT_2)
            setPadding(0, dp(4f), 0, dp(10f))
        }
        val gateRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val denyBtn = Button(this).apply {
            text = "Deny"
            isAllCaps = false
            setTextColor(OrvimaColors.TEXT)
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 12f)
            layoutParams = LinearLayout.LayoutParams(0, dp(38f), 1f).apply { rightMargin = dp(8f) }
            setOnClickListener {
                OrvimaAccessibilityService.instance?.resolvePendingGate(false)
                refreshUiState()
            }
        }
        val allowBtn = Button(this).apply {
            text = "Allow"
            isAllCaps = false
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = roundedBox(OrvimaColors.ACCENT_PRIMARY, radiusDp = 12f)
            layoutParams = LinearLayout.LayoutParams(0, dp(38f), 1f)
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
        gateCardRef = gateCard
        gateDetailRef = gateDetail

        // TAB 1: CHAT
        val chatScreen = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val chatList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16f), dp(8f), dp(16f), dp(12f))
        }
        chatListRef = chatList
        val chatScroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
            addView(chatList)
        }
        chatScrollRef = chatScroll

        val chipStrip = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(14f), dp(4f), dp(14f), dp(8f))
        }
        for ((label, prompt) in listOf(
            "Focus music" to "Open Spotify and play focus music",
            "Do Not Disturb" to "Turn on Do Not Disturb",
            "Unread summary" to "Summarize my unread notifications",
        )) {
            val chip = TextView(this).apply {
                text = label
                textSize = 12f
                setTextColor(OrvimaColors.TEXT_2)
                background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
                setPadding(dp(12f), dp(6f), dp(12f), dp(6f))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = dp(8f) }
                setOnClickListener {
                    sendMobileChat(prompt, chatApiInput.text.toString(), brainKeyInput.text.toString())
                }
            }
            chipStrip.addView(chip)
        }

        val composer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 28f)
            setPadding(dp(14f), dp(6f), dp(6f), dp(6f))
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
            hint = "Ask Orvima anything"
            textSize = 14.5f
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_3)
            background = null
            setPadding(dp(4f), dp(8f), dp(8f), dp(8f))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        chatInputRef = chatInput

        val liveBtn = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.TEXT, radiusDp = 999f)
            setPadding(dp(12f), dp(8f), dp(13f), dp(8f))
            addView(VectorIconView(this@MainActivity, "voice", OrvimaColors.BG).apply {
                layoutParams = LinearLayout.LayoutParams(dp(15f), dp(15f)).apply { rightMargin = dp(5f) }
            })
            addView(TextView(this@MainActivity).apply {
                text = "Live"
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(OrvimaColors.BG)
            })
            setOnClickListener { selectTab("voice") }
        }
        liveBtnRef = liveBtn

        val sendBtn = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(38f), dp(38f))
            background = roundedBox(OrvimaColors.ACCENT_PRIMARY, radiusDp = 999f)
            visibility = View.GONE
            addView(VectorIconView(this@MainActivity, "send", Color.WHITE).apply {
                layoutParams = FrameLayout.LayoutParams(dp(18f), dp(18f), Gravity.CENTER)
            })
            setOnClickListener {
                val txt = chatInput.text.toString()
                if (txt.isNotBlank() && !chatStreaming) {
                    chatInput.setText("")
                    sendMobileChat(txt, chatApiInput.text.toString(), brainKeyInput.text.toString())
                }
            }
        }
        sendBtnRef = sendBtn

        chatInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                val hasText = !s.isNullOrBlank()
                liveBtn.visibility = if (hasText) View.GONE else View.VISIBLE
                sendBtn.visibility = if (hasText) View.VISIBLE else View.GONE
            }
            override fun afterTextChanged(s: Editable?) {}
        })

        composer.addView(chatInput)
        composer.addView(liveBtn)
        composer.addView(sendBtn)
        chatScreen.addView(chatScroll)
        chatScreen.addView(chipStrip)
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
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
            setPadding(dp(12f), dp(6f), dp(12f), dp(6f))
            addView(View(this@MainActivity).apply {
                layoutParams = LinearLayout.LayoutParams(dp(6f), dp(6f)).apply { rightMargin = dp(7f) }
                background = roundedBox(OrvimaColors.OK, radiusDp = 999f)
            })
            addView(TextView(this@MainActivity).apply {
                text = "Live Call  "
                textSize = 12f
                setTextColor(OrvimaColors.TEXT_2)
            })
        }
        val timerTxt = TextView(this).apply {
            text = "00:00"
            textSize = 12f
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
            textSize = 20f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.TEXT)
            gravity = Gravity.CENTER
        }
        val vSub = TextView(this).apply {
            text = "Speak naturally"
            textSize = 13f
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
            textSize = 11.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.ACCENT_2)
        }
        val vLine = TextView(this).apply {
            text = "\"Ask a question or tell me what to open on your phone.\""
            textSize = 14f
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
            addView(VectorIconView(this@MainActivity, "hangup", Color.WHITE).apply {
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
            text = Build.MODEL
            textSize = 15.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.TEXT)
        })
        val devSub = TextView(this).apply {
            text = "Screen & Touch Control ready"
            textSize = 12f
            setTextColor(OrvimaColors.TEXT_2)
        }
        deviceSubRef = devSub
        devTextCol.addView(devSub)
        val devBadge = TextView(this).apply {
            text = "Active"
            textSize = 11.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(dp(10f), dp(4f), dp(10f), dp(4f))
        }
        deviceBadgeRef = devBadge
        devBanner.addView(devTextCol)
        devBanner.addView(devBadge)
        phoneWrap.addView(devBanner)

        phoneWrap.addView(sectionLabel("Orvima's sun"))
        phoneWrap.addView(switchRow(0, 1, "Show the sun when I leave Orvima", "Tap it for the menu, hold it to talk, draw on any screen", prefs.getBoolean("sun_on", false)) { on ->
            prefs.edit().putBoolean("sun_on", on).apply()
            if (on && OrvimaAccessibilityService.instance == null) selectTab("settings")
        })

        // Volume & Brightness Sliders
        phoneWrap.addView(sectionLabel("Quick Controls"))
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
            text = "Media Volume"
            textSize = 13f
            setTextColor(OrvimaColors.TEXT)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        val volVal = TextView(this).apply {
            text = "$curVolPct%"
            textSize = 12.5f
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
            textSize = 13f
            setTextColor(OrvimaColors.TEXT)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        val briVal = TextView(this).apply {
            text = "55%"
            textSize = 12.5f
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
        phoneWrap.addView(sectionLabel("Run Phone Task"))
        val goalInput = cleanInput("Tell Orvima what to do on your phone...", "")
        phoneWrap.addView(goalInput)

        val shortcutRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8f) }
        }
        for ((idx, pair) in listOf(
            "Notifs" to "Read unread notifications and summarize them",
            "YouTube" to "Open YouTube and search for lofi beats",
            "Wi-Fi" to "Open Wi-Fi settings",
        ).withIndex()) {
            val btn = Button(this).apply {
                text = pair.first
                isAllCaps = false
                textSize = 12.5f
                setTextColor(OrvimaColors.TEXT)
                background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 14f)
                layoutParams = LinearLayout.LayoutParams(0, dp(38f), 1f).apply {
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
            text = "Run on Phone"
            isAllCaps = false
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = roundedBox(OrvimaColors.ACCENT_PRIMARY, radiusDp = 14f)
            layoutParams = LinearLayout.LayoutParams(0, dp(42f), 1.8f).apply { rightMargin = dp(8f) }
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
            setTextColor(Color.parseColor("#FCA5A5"))
            background = roundedBox(OrvimaColors.DANGER_TONAL, OrvimaColors.DANGER, 14f)
            layoutParams = LinearLayout.LayoutParams(0, dp(42f), 1f)
            setOnClickListener {
                OrvimaAccessibilityService.instance?.stopOnDeviceBrain()
                refreshUiState()
            }
        }
        runRow.addView(runBtn)
        runRow.addView(stopPhoneBtn)
        phoneWrap.addView(runRow)

        phoneWrap.addView(sectionLabel("Recent Activity"))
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

        settingsWrap.addView(sectionLabel("Voice Style"))
        val segBox = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 16f)
            setPadding(dp(4f), dp(4f), dp(4f), dp(4f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(10f) }
        }
        val segBtns = mutableListOf<Button>()
        for (styleName in listOf("Natural", "Warm", "Concise")) {
            val b = Button(this).apply {
                text = styleName
                isAllCaps = false
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                layoutParams = LinearLayout.LayoutParams(0, dp(36f), 1f)
                setOnClickListener {
                    voiceStyle = styleName
                    prefs.edit().putString("voice_style", styleName).apply()
                    tts.setRate(when (styleName) { "Warm" -> 0.96f; "Concise" -> 1.15f; else -> 1.04f })
                    segBtns.forEach { sb ->
                        val active = sb.text == voiceStyle
                        sb.background = roundedBox(if (active) OrvimaColors.SURFACE_HIGH else Color.TRANSPARENT, radiusDp = 12f)
                        sb.setTextColor(if (active) OrvimaColors.TEXT else OrvimaColors.TEXT_2)
                    }
                }
            }
            val active = styleName == voiceStyle
            b.background = roundedBox(if (active) OrvimaColors.SURFACE_HIGH else Color.TRANSPARENT, radiusDp = 12f)
            b.setTextColor(if (active) OrvimaColors.TEXT else OrvimaColors.TEXT_2)
            segBtns.add(b)
            segBox.addView(b)
        }
        settingsWrap.addView(segBox)

        settingsWrap.addView(switchRow(0, 2, "Hands-Free Conversation", "Listen automatically after replies", handsFreeEnabled) { on ->
            handsFreeEnabled = on
            prefs.edit().putBoolean("hands_free", on).apply()
        })
        settingsWrap.addView(switchRow(1, 2, "Spoken Responses", "Read replies aloud", ttsEnabled) { on ->
            ttsEnabled = on
            prefs.edit().putBoolean("tts_enabled", on).apply()
            if (!on) tts.stop()
        })

        settingsWrap.addView(callSettings())

        settingsWrap.addView(sectionLabel("Permissions"))
        val permItems = listOf(
            "Enable Accessibility Service" to { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
            "Enable Notification Reader" to { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
            "Keep Running in Background" to {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                })
            },
            "App Info (Restricted Settings)" to {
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
                textSize = 14f
                setTextColor(OrvimaColors.TEXT)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            row.addView(TextView(this).apply {
                text = "Open"
                textSize = 12f
                setTypeface(null, Typeface.BOLD)
                setTextColor(OrvimaColors.ACCENT_2)
            })
            settingsWrap.addView(row)
        }

        settingsWrap.addView(sectionLabel("Server & Keys"))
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
            text = "Save Settings"
            isAllCaps = false
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = roundedBox(OrvimaColors.ACCENT_PRIMARY, radiusDp = 12f)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(40f))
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
        val defaultWs = if (isEmu) "ws://10.0.2.2:8301" else "wss://api.orvima.in"
        val serverInput = cleanInput("Desktop Relay WS ($defaultWs)", prefs.getString("server_url", defaultWs) ?: defaultWs)
        val deviceInput = cleanInput("Device Name", prefs.getString("device_id", Build.MODEL.replace(" ", "_")) ?: "android-phone")
        // A phone on the network links with the owner's token (ORVIMA_API_TOKEN on the computer). There was
        // nowhere to type it, so only a phone the computer already trusted could link.
        val linkKeyInput = cleanInput("Link key (ORVIMA_API_TOKEN on your PC)", prefs.getString("api_key", "") ?: "", password = true)
        settingsWrap.addView(sectionLabel("Desktop Link"))
        val relayCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 20f)
            setPadding(dp(14f), dp(14f), dp(14f), dp(14f))
        }
        relayCard.addView(serverInput)
        relayCard.addView(deviceInput)
        relayCard.addView(linkKeyInput)
        relayCard.addView(Button(this).apply {
            text = "Reconnect Link"
            isAllCaps = false
            setTypeface(null, Typeface.BOLD)
            setTextColor(OrvimaColors.OK)
            background = roundedBox(OrvimaColors.OK_TONAL, radiusDp = 12f)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(40f))
            setOnClickListener {
                prefs.edit()
                    .putString("server_url", serverInput.text.toString().trim())
                    .putString("device_id", deviceInput.text.toString().trim())
                    .putString("api_key", linkKeyInput.text.toString().trim())
                    .apply()
                OrvimaAccessibilityService.instance?.reconnect()
                refreshUiState()
            }
        })
        settingsWrap.addView(relayCard)

        settingsScroll.addView(settingsWrap)
        settingsScreenRef = settingsScroll

        // Bottom Material 3 Navigation Bar
        val bottomNav = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(OrvimaColors.SURFACE_LOW)
            setPadding(dp(8f), dp(8f), dp(8f), dp(10f))
        }
        for ((key, label) in listOf(
            "chat" to "Chat",
            "voice" to "Voice",
            "phone" to "Phone",
            "settings" to "Settings",
        )) {
            val item = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener { selectTab(key) }
            }
            val pill = FrameLayout(this).apply {
                layoutParams = LinearLayout.LayoutParams(dp(56f), dp(28f)).apply { bottomMargin = dp(3f) }
            }
            val ico = VectorIconView(this, key, OrvimaColors.TEXT_3).apply {
                layoutParams = FrameLayout.LayoutParams(dp(19f), dp(19f), Gravity.CENTER)
            }
            pill.addView(ico)
            val txt = TextView(this).apply {
                text = label
                textSize = 11.5f
                gravity = Gravity.CENTER
            }
            navPillRefs[key] = pill
            navIconRefs[key] = ico
            navLabelRefs[key] = txt
            item.addView(pill)
            item.addView(txt)
            bottomNav.addView(item)
        }

        root.addView(topBar)
        root.addView(gateCard)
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
            bottomNav.setPadding(dp(8f), dp(8f), dp(8f), bottomInset + dp(8f))
            insets
        }

        setContentView(root)
        renderChatMessages()
        selectTab(intent?.getStringExtra("tab") ?: "chat")
        refreshUiState()
        uiHandler.postDelayed(statusTicker, 1000L)
    }
}
