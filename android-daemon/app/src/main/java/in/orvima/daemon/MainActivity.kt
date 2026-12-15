package `in`.orvima.daemon

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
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
    private var activeTab = "chat"

    private val chatHistory = mutableListOf<MobileChatMsg>()
    private var chatStreaming = false

    private var statusBadgeRef: TextView? = null
    private var statusDetailRef: TextView? = null
    private var ttsToggleBtnRef: Button? = null
    private var stopSpeakBtnRef: Button? = null

    private var chatTabViewRef: LinearLayout? = null
    private var phoneTabViewRef: LinearLayout? = null
    private var setupTabViewRef: LinearLayout? = null
    private var tabChatBtnRef: Button? = null
    private var tabPhoneBtnRef: Button? = null
    private var tabSetupBtnRef: Button? = null

    private var chatListRef: LinearLayout? = null
    private var chatScrollRef: ScrollView? = null
    private var sendBtnRef: Button? = null

    private var gateCardRef: LinearLayout? = null
    private var gateDetailRef: TextView? = null
    private var logViewRef: TextView? = null

    private val statusTicker = object : Runnable {
        override fun run() {
            refreshUiState()
            uiHandler.postDelayed(this, 1200L)
        }
    }

    private fun cardDrawable(
        fillHex: String = "#10131C",
        strokeHex: String = "#1F2638",
        radiusPx: Float = 28f,
    ): GradientDrawable {
        return GradientDrawable().apply {
            setColor(Color.parseColor(fillHex))
            setStroke(2, Color.parseColor(strokeHex))
            cornerRadius = radiusPx
        }
    }

    private fun pillButton(label: String, bgHex: String, fgHex: String, onClick: () -> Unit): Button {
        return Button(this).apply {
            text = label
            textSize = 12f
            isAllCaps = false
            setTextColor(Color.parseColor(fgHex))
            background = cardDrawable(bgHex, bgHex, 24f)
            setPadding(24, 14, 24, 14)
            setOnClickListener { onClick() }
        }
    }

    private fun styledInput(hintText: String, initial: String, password: Boolean = false): EditText {
        return EditText(this).apply {
            hint = hintText
            setText(initial)
            textSize = 13f
            setTextColor(Color.parseColor("#EEF2F7"))
            setHintTextColor(Color.parseColor("#646F85"))
            background = cardDrawable("#08090F", "#23293A", 20f)
            setPadding(26, 20, 26, 20)
            if (password) {
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 14 }
        }
    }

    private fun sectionCard(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = cardDrawable("#10131C", "#1E2434", 28f)
            setPadding(28, 24, 28, 24)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 18 }
        }
    }

    private fun sectionHeading(title: String, colorHex: String = "#F2F4F8"): TextView {
        return TextView(this).apply {
            text = title
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor(colorHex))
            setPadding(0, 0, 0, 12)
        }
    }

    private fun selectTab(tab: String) {
        activeTab = tab
        chatTabViewRef?.visibility = if (tab == "chat") View.VISIBLE else View.GONE
        phoneTabViewRef?.visibility = if (tab == "phone") View.VISIBLE else View.GONE
        setupTabViewRef?.visibility = if (tab == "setup") View.VISIBLE else View.GONE

        val styleTab = { btn: Button?, on: Boolean ->
            btn?.background = cardDrawable(
                if (on) "#18243E" else "#0E111A",
                if (on) "#3B82F6" else "#1E2434",
                24f,
            )
            btn?.setTextColor(Color.parseColor(if (on) "#F4F6FA" else "#8A94A8"))
        }
        styleTab(tabChatBtnRef, tab == "chat")
        styleTab(tabPhoneBtnRef, tab == "phone")
        styleTab(tabSetupBtnRef, tab == "setup")
    }

    private fun renderChatMessages() {
        val list = chatListRef ?: return
        list.removeAllViews()

        if (chatHistory.isEmpty()) {
            list.addView(
                TextView(this).apply {
                    text = "Ask Orvima anything or tap Voice ON to hear replies spoken aloud."
                    textSize = 13f
                    setTextColor(Color.parseColor("#8A94A8"))
                    setPadding(8, 24, 8, 24)
                }
            )
            return
        }

        for (msg in chatHistory) {
            val isUser = msg.role == "user"
            val wrapper = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = if (isUser) Gravity.END else Gravity.START
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = 14 }
            }

            val bubble = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = cardDrawable(
                    if (isUser) "#101B33" else "#0D1018",
                    if (isUser) "#3B82F6" else "#23293A",
                    24f,
                )
                setPadding(24, 18, 24, 18)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                )
            }

            if (!isUser) {
                val headRow = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(0, 0, 0, 8)
                }
                val who = TextView(this).apply {
                    text = if (msg.meta.isNotEmpty()) "Orvima · ${msg.meta}" else "Orvima"
                    textSize = 11f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(Color.parseColor("#A3E635"))
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                val speakBtn = pillButton("Speak", "#151D2E", "#93C5FD") {
                    tts.speak(msg.content, flush = true)
                }.apply {
                    textSize = 10f
                    setPadding(16, 6, 16, 6)
                }
                headRow.addView(who)
                headRow.addView(speakBtn)
                bubble.addView(headRow)
            }

            val body = TextView(this).apply {
                text = msg.content.ifEmpty { "Thinking..." }
                textSize = 14f
                setTextColor(Color.parseColor("#F0F2F6"))
            }
            bubble.addView(body)
            wrapper.addView(bubble)
            list.addView(wrapper)
        }

        chatScrollRef?.post { chatScrollRef?.fullScroll(View.FOCUS_DOWN) }
    }

    private fun sendMobileChat(prompt: String, apiBase: String, providerKey: String) {
        val clean = prompt.trim()
        if (clean.isEmpty() || chatStreaming) return
        chatStreaming = true
        sendBtnRef?.text = "..."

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
                    if (!resp.isSuccessful) {
                        throw IllegalStateException("HTTP ${resp.code}")
                    }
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
                            val lat = obj.optLong("latency_ms", 0L)
                            asstMsg.meta = if (lat > 0) "${"%.1f".format(lat / 1000.0)}s" else "done"
                        }
                    }
                }
                val finalReply = sb.toString().ifEmpty { "(No response)" }
                uiHandler.post {
                    asstMsg.content = finalReply
                    if (asstMsg.meta == "streaming") asstMsg.meta = "done"
                    chatStreaming = false
                    sendBtnRef?.text = "Send"
                    renderChatMessages()
                    if (ttsEnabled) {
                        tts.speak(finalReply, flush = true)
                    }
                }
            } catch (exc: Exception) {
                uiHandler.post {
                    asstMsg.content = "Could not reach $base (${exc.message}). Check Setup or your internet."
                    asstMsg.meta = "offline"
                    chatStreaming = false
                    sendBtnRef?.text = "Send"
                    renderChatMessages()
                }
            }
        }
    }

    private fun refreshUiState() {
        val svc = OrvimaAccessibilityService.instance
        val a11yOk = svc != null
        val notifOk = OrvimaNotificationService.instance != null
        statusBadgeRef?.text = if (a11yOk) "ACTIVE" else "SETUP"
        statusBadgeRef?.setTextColor(Color.parseColor(if (a11yOk) "#A3E635" else "#3B82F6"))

        val devExtra = if (svc != null) {
            try {
                val ds = svc.getDeviceStatus()
                "Battery ${ds.optInt("battery_pct")}% · Vol ${ds.optInt("media_volume_pct")}% · ${ds.optString("foreground_app").ifEmpty { "Home" }}"
            } catch (_: Exception) {
                "Phone control ready"
            }
        } else {
            "Chat & TTS ready · Enable Accessibility in Setup for Phone control"
        }
        statusDetailRef?.text =
            "TTS: ${if (!tts.ready) "Loading" else if (ttsEnabled) "ON" else "OFF"} · Notifs: ${if (notifOk) "ON" else "OFF"} · $devExtra"

        ttsToggleBtnRef?.text = if (ttsEnabled) "Voice ON" else "Voice OFF"
        ttsToggleBtnRef?.setTextColor(Color.parseColor(if (ttsEnabled) "#A3E635" else "#8A94A8"))
        stopSpeakBtnRef?.visibility = if (tts.speaking) View.VISIBLE else View.GONE

        val gate = OrvimaAccessibilityService.pendingGate
        if (gate != null) {
            gateCardRef?.visibility = View.VISIBLE
            gateDetailRef?.text = "Action: ${gate.tool}\nDetails: ${gate.argsSummary}\nReason: ${gate.reason}"
        } else {
            gateCardRef?.visibility = View.GONE
        }

        val logs = OrvimaAccessibilityService.brainLogs
        logViewRef?.text = if (logs.isEmpty()) "No phone actions run yet." else logs.joinToString("\n")
    }

    override fun onDestroy() {
        uiHandler.removeCallbacks(statusTicker)
        tts.shutdown()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        ttsEnabled = prefs.getBoolean("tts_enabled", true)
        tts = OrvimaTts(this) { uiHandler.post { refreshUiState() } }

        val defaultApi = "https://api.orvima.in"
        val savedChatApi = prefs.getString("chat_api_url", defaultApi) ?: defaultApi

        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#090A0F"))
            setPadding(28, 44, 28, 24)
        }

        // 1. Header Card
        val headerCard = sectionCard().apply {
            val topRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val titleTxt = TextView(this@MainActivity).apply {
                text = "Orvima"
                textSize = 20f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.parseColor("#F5F7FA"))
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val ttsBtn = pillButton("Voice ON", "#121B14", "#A3E635") {
                ttsEnabled = !ttsEnabled
                prefs.edit().putBoolean("tts_enabled", ttsEnabled).apply()
                if (!ttsEnabled) tts.stop()
                refreshUiState()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = 8 }
            }
            ttsToggleBtnRef = ttsBtn

            val stopSpeakBtn = pillButton("Mute", "#2B1518", "#F0645C") {
                tts.stop()
            }.apply {
                visibility = View.GONE
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = 8 }
            }
            stopSpeakBtnRef = stopSpeakBtn

            val badge = TextView(this@MainActivity).apply {
                text = "ACTIVE"
                textSize = 11f
                setTypeface(null, Typeface.BOLD)
                setPadding(16, 8, 16, 8)
                background = cardDrawable("#0D1524", "#243554", 16f)
            }
            statusBadgeRef = badge
            topRow.addView(titleTxt)
            topRow.addView(ttsBtn)
            topRow.addView(stopSpeakBtn)
            topRow.addView(badge)

            val statusDetail = TextView(this@MainActivity).apply {
                textSize = 11f
                setTextColor(Color.parseColor("#9AA3B2"))
                setPadding(0, 10, 0, 0)
            }
            statusDetailRef = statusDetail

            addView(topRow)
            addView(statusDetail)
        }

        // 2. Navigation Tabs (Chat | Phone | Setup)
        val tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 16 }
        }
        val tChat = pillButton("Chat & Voice", "#18243E", "#F4F6FA") { selectTab("chat") }.apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 }
        }
        val tPhone = pillButton("Phone Control", "#0E111A", "#8A94A8") { selectTab("phone") }.apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 }
        }
        val tSetup = pillButton("Setup", "#0E111A", "#8A94A8") { selectTab("setup") }.apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 0.8f)
        }
        tabChatBtnRef = tChat
        tabPhoneBtnRef = tPhone
        tabSetupBtnRef = tSetup
        tabBar.addView(tChat)
        tabBar.addView(tPhone)
        tabBar.addView(tSetup)

        // 3. SentinelGate Interactive Approval Card (visible whenever held)
        val gateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = cardDrawable("#14192E", "#3B82F6", 28f)
            setPadding(28, 22, 28, 22)
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 16 }
        }
        val gateTitle = sectionHeading("Safety Approval Needed", "#A3E635")
        val gateDetail = TextView(this).apply {
            textSize = 12f
            setTextColor(Color.parseColor("#F4F6FA"))
            setPadding(0, 0, 0, 14)
        }
        val gateActions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            val denyBtn = pillButton("Deny", "#2B1518", "#F0645C") {
                OrvimaAccessibilityService.instance?.resolvePendingGate(false)
                refreshUiState()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 12 }
            }
            val allowBtn = pillButton("Approve", "#3B82F6", "#F8FAFC") {
                OrvimaAccessibilityService.instance?.resolvePendingGate(true)
                refreshUiState()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.4f)
            }
            addView(denyBtn)
            addView(allowBtn)
        }
        gateCard.addView(gateTitle)
        gateCard.addView(gateDetail)
        gateCard.addView(gateActions)
        gateCardRef = gateCard
        gateDetailRef = gateDetail

        // Shared Setup Inputs (used by Chat, Phone, and Setup tabs)
        val chatApiInput = styledInput("Orvima API URL (https://api.orvima.in)", savedChatApi)
        val brainUrlInput = styledInput(
            "On-Device Brain URL (Pi / PC Ollama)",
            prefs.getString("brain_url", "http://192.168.31.32:8765/v1") ?: "http://192.168.31.32:8765/v1",
        )
        val brainModelInput = styledInput(
            "Model (blank = auto)",
            prefs.getString("brain_model", "") ?: "",
        )
        val brainKeyInput = styledInput(
            "API Key (optional Gemini / Claude / OpenAI)",
            prefs.getString("brain_key", "") ?: "",
            password = true,
        )

        // TAB 1: Chat & Voice (TTS)
        val chatView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
        }
        val chatList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(4, 4, 4, 16)
        }
        chatListRef = chatList
        val chatScroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
            addView(chatList)
        }
        chatScrollRef = chatScroll

        val composerBox = sectionCard().apply {
            setPadding(20, 16, 20, 16)
            val chatInput = styledInput("Ask Orvima anything...", "").apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = 10 }
            }
            val composerRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                val clearChatBtn = pillButton("New Chat", "#141824", "#9AA3B2") {
                    tts.stop()
                    chatHistory.clear()
                    renderChatMessages()
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { rightMargin = 8 }
                }
                val spacer = View(this@MainActivity).apply {
                    layoutParams = LinearLayout.LayoutParams(0, 1, 1f)
                }
                val sendBtn = pillButton("Send", "#3B82F6", "#F8FAFC") {
                    val txt = chatInput.text.toString()
                    if (txt.isNotBlank() && !chatStreaming) {
                        chatInput.setText("")
                        sendMobileChat(txt, chatApiInput.text.toString(), brainKeyInput.text.toString())
                    }
                }.apply {
                    setTypeface(null, Typeface.BOLD)
                }
                sendBtnRef = sendBtn
                addView(clearChatBtn)
                addView(spacer)
                addView(sendBtn)
            }
            addView(chatInput)
            addView(composerRow)
        }
        chatView.addView(chatScroll)
        chatView.addView(composerBox)
        chatTabViewRef = chatView

        // TAB 2: Phone Control
        val phoneScroll = ScrollView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
        }
        val phoneWrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val brainGoalInput = styledInput("Tell Orvima what to do on your phone...", "")
        val phoneCard = sectionCard().apply {
            addView(sectionHeading("Phone Assistant"))
            addView(brainGoalInput)

            val quickRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = 14 }
                val q1 = pillButton("Notifs", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Read unread notifications and summarize them")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val q2 = pillButton("YouTube", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Open YouTube and search for lofi beats")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val q3 = pillButton("Vol 30%", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Set media volume to 30% and confirm")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f) }
                addView(q1)
                addView(q2)
                addView(q3)
            }
            addView(quickRow)

            val runRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                val runBtn = pillButton("Run on Phone", "#3B82F6", "#F8FAFC") {
                    val svc = OrvimaAccessibilityService.instance
                    val goal = brainGoalInput.text.toString().trim().ifEmpty {
                        "Read unread notifications and check device status"
                    }
                    if (svc == null) {
                        statusDetailRef?.text = "Enable Orvima Accessibility in the Setup tab first."
                        selectTab("setup")
                    } else {
                        if (ttsEnabled) tts.speak("Starting on your phone.", flush = true)
                        svc.runGoalOnDevice(
                            goal,
                            brainUrlInput.text.toString(),
                            brainKeyInput.text.toString(),
                            brainModelInput.text.toString(),
                        )
                        refreshUiState()
                    }
                }.apply {
                    setTypeface(null, Typeface.BOLD)
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.8f).apply { rightMargin = 10 }
                }
                val stopBtn = pillButton("Stop", "#241317", "#F0645C") {
                    OrvimaAccessibilityService.instance?.stopOnDeviceBrain()
                    refreshUiState()
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                addView(runBtn)
                addView(stopBtn)
            }
            addView(runRow)

            val logBox = TextView(this@MainActivity).apply {
                textSize = 11f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor("#9AA4B8"))
                background = cardDrawable("#08090F", "#1B202E", 18f)
                setPadding(22, 16, 22, 16)
                text = "No phone actions run yet."
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = 14 }
            }
            logViewRef = logBox
            addView(logBox)
        }
        phoneWrap.addView(phoneCard)
        phoneScroll.addView(phoneWrap)
        phoneTabViewRef = phoneScroll

        // TAB 3: Setup & Permissions
        val setupScroll = ScrollView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f,
            )
        }
        val setupWrap = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        val serverCard = sectionCard().apply {
            addView(sectionHeading("Server & Voice Settings"))
            addView(chatApiInput)
            addView(brainUrlInput)
            addView(brainModelInput)
            addView(brainKeyInput)
            addView(
                pillButton("Save Settings", "#3B82F6", "#F8FAFC") {
                    prefs.edit()
                        .putString("chat_api_url", chatApiInput.text.toString().trim())
                        .putString("brain_url", brainUrlInput.text.toString().trim())
                        .putString("brain_model", brainModelInput.text.toString().trim())
                        .putString("brain_key", brainKeyInput.text.toString().trim())
                        .apply()
                    if (ttsEnabled) tts.speak("Settings saved.", flush = true)
                    refreshUiState()
                }
            )
        }

        val permCard = sectionCard().apply {
            addView(sectionHeading("Phone Permissions (No Cables Needed)"))
            val addPermBtn = { label: String, onClick: () -> Unit ->
                addView(
                    pillButton(label, "#161B28", "#E4E8F0", onClick).apply {
                        layoutParams = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT,
                        ).apply { bottomMargin = 10 }
                    }
                )
            }
            addPermBtn("1. Enable Orvima Accessibility Service") {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
            addPermBtn("2. Enable Notification Reader (2FA & Alerts)") {
                startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
            }
            addPermBtn("3. Keep Running in Background") {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                })
            }
            addPermBtn("4. App Info (Android 13+ Allow Restricted Settings)") {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                    data = Uri.parse("package:$packageName")
                })
            }
        }

        val isEmu = Build.FINGERPRINT.contains("generic") || Build.HARDWARE.contains("ranchu") || Build.MODEL.contains("sdk_gphone")
        val defaultWs = if (isEmu) "ws://10.0.2.2:8301" else "wss://api.orvima.in"
        val serverInput = styledInput(
            "Desktop Relay WS ($defaultWs)",
            prefs.getString("server_url", defaultWs) ?: defaultWs,
        )
        val deviceInput = styledInput(
            "Device Name",
            prefs.getString("device_id", Build.MODEL.replace(" ", "_")) ?: "android-phone",
        )
        val relayCard = sectionCard().apply {
            addView(sectionHeading("Desktop Link"))
            addView(serverInput)
            addView(deviceInput)
            addView(
                pillButton("Reconnect Link", "#1A2030", "#4EC9A0") {
                    prefs.edit()
                        .putString("server_url", serverInput.text.toString().trim())
                        .putString("device_id", deviceInput.text.toString().trim())
                        .apply()
                    OrvimaAccessibilityService.instance?.reconnect()
                    refreshUiState()
                }
            )
        }

        setupWrap.addView(serverCard)
        setupWrap.addView(permCard)
        setupWrap.addView(relayCard)
        setupScroll.addView(setupWrap)
        setupTabViewRef = setupScroll

        tChat.setOnClickListener { selectTab("chat") }
        tPhone.setOnClickListener { selectTab("phone") }
        tSetup.setOnClickListener { selectTab("setup") }

        outer.addView(headerCard)
        outer.addView(tabBar)
        outer.addView(gateCard)
        outer.addView(chatView)
        outer.addView(phoneScroll)
        outer.addView(setupScroll)

        setContentView(outer)
        renderChatMessages()
        selectTab("chat")
        refreshUiState()
        uiHandler.postDelayed(statusTicker, 1200L)
    }
}
