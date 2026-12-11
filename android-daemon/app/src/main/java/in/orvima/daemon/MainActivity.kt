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
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    private val uiHandler = Handler(Looper.getMainLooper())
    private var statusBadgeRef: TextView? = null
    private var statusDetailRef: TextView? = null
    private var logViewRef: TextView? = null
    private var gateCardRef: LinearLayout? = null
    private var gateDetailRef: TextView? = null

    private val statusTicker = object : Runnable {
        override fun run() {
            refreshUiState()
            uiHandler.postDelayed(this, 1200L)
        }
    }

    private fun cardDrawable(fillHex: String = "#10131C", strokeHex: String = "#1F2638", radiusPx: Float = 28f): GradientDrawable {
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
            background = cardDrawable(bgHex, bgHex, 20f)
            setPadding(24, 16, 24, 16)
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
            background = cardDrawable("#08090F", "#23293A", 18f)
            setPadding(26, 22, 26, 22)
            if (password) {
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 16 }
        }
    }

    private fun sectionCard(): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = cardDrawable("#10131C", "#1E2434", 28f)
            setPadding(32, 28, 32, 28)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 24 }
        }
    }

    private fun sectionHeading(title: String, colorHex: String = "#F2F4F8"): TextView {
        return TextView(this).apply {
            text = title
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor(colorHex))
            setPadding(0, 0, 0, 14)
        }
    }

    private fun refreshUiState() {
        val svc = OrvimaAccessibilityService.instance
        val a11yOk = svc != null
        val notifOk = OrvimaNotificationService.instance != null
        statusBadgeRef?.text = if (a11yOk) "DAEMON ACTIVE" else "ACCESSIBILITY OFF"
        statusBadgeRef?.setTextColor(Color.parseColor(if (a11yOk) "#4EC9A0" else "#F5A524"))

        val devExtra = if (svc != null) {
            try {
                val ds = svc.getDeviceStatus()
                "Battery: ${ds.optInt("battery_pct")}% | Vol: ${ds.optInt("media_volume_pct")}% | FG: ${ds.optString("foreground_app").ifEmpty { "-" }}"
            } catch (_: Exception) {
                "Device state ready"
            }
        } else {
            "Enable Accessibility below to unlock full control."
        }
        statusDetailRef?.text =
            "Notifications: ${if (notifOk) "ACTIVE" else "OFF"} | WS: ${OrvimaAccessibilityService.connectionState}\n" +
                "$devExtra\n" +
                "Brain: ${OrvimaAccessibilityService.lastBrainStatus}"

        val gate = OrvimaAccessibilityService.pendingGate
        if (gate != null) {
            gateCardRef?.visibility = View.VISIBLE
            gateDetailRef?.text = "Tool: ${gate.tool}\nArgs: ${gate.argsSummary}\nReason: ${gate.reason}"
        } else {
            gateCardRef?.visibility = View.GONE
        }

        val logs = OrvimaAccessibilityService.brainLogs
        logViewRef?.text = if (logs.isEmpty()) "No AI steps run yet." else logs.joinToString("\n")
    }

    override fun onDestroy() {
        uiHandler.removeCallbacks(statusTicker)
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#07080D"))
            setPadding(36, 56, 36, 48)
        }

        // 1. Header Card
        val headerCard = sectionCard().apply {
            val topRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
            }
            val titleTxt = TextView(this@MainActivity).apply {
                text = "Orvima Phone Brain"
                textSize = 20f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.parseColor("#F5F7FA"))
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val badge = TextView(this@MainActivity).apply {
                text = "CHECKING"
                textSize = 11f
                setTypeface(Typeface.MONOSPACE, Typeface.BOLD)
                setPadding(16, 8, 16, 8)
                background = cardDrawable("#0D1C19", "#1E4239", 14f)
            }
            statusBadgeRef = badge
            topRow.addView(titleTxt)
            topRow.addView(badge)

            val subTxt = TextView(this@MainActivity).apply {
                text = "AI full-device operator + AnyDesk relay without Developer Mode."
                textSize = 12f
                setTextColor(Color.parseColor("#8A94A8"))
                setPadding(0, 8, 0, 14)
            }
            val statusDetail = TextView(this@MainActivity).apply {
                textSize = 11f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor("#CBD3E1"))
            }
            statusDetailRef = statusDetail

            addView(topRow)
            addView(subTxt)
            addView(statusDetail)
        }

        // 2. SentinelGate Interactive Approval Card (only visible when held)
        val gateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = cardDrawable("#19130E", "#F5A524", 28f)
            setPadding(32, 26, 32, 26)
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = 24 }
        }
        val gateTitle = sectionHeading("SentinelGate Approval Required", "#F5A524")
        val gateDetail = TextView(this).apply {
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor("#F4F6FA"))
            setPadding(0, 0, 0, 18)
        }
        val gateActions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            val denyBtn = pillButton("Deny", "#2B1518", "#F0645C") {
                OrvimaAccessibilityService.instance?.resolvePendingGate(false)
                refreshUiState()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 12 }
            }
            val allowBtn = pillButton("Approve Step", "#122B26", "#4EC9A0") {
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

        // 3. On-Device AI Brain Card
        val brainUrlInput = styledInput(
            "Brain Endpoint (PC RTX 5070 / Pi Bhaasm)",
            prefs.getString("brain_url", "http://192.168.31.133:11434/v1") ?: "http://192.168.31.133:11434/v1",
        )
        val brainModelInput = styledInput(
            "Model (blank = auto, or bhaasm:v2.1 / gemini-3.5-flash-lite)",
            prefs.getString("brain_model", "") ?: "",
        )
        val brainKeyInput = styledInput(
            "API Key (AIza.../AQ... Gemini, sk-ant-... Claude, sk-... or blank)",
            prefs.getString("brain_key", "") ?: "",
            password = true,
        )
        val brainGoalInput = styledInput(
            "Enter AI goal (e.g. Open YouTube and play Rick Roll)...",
            "",
        )

        val brainCard = sectionCard().apply {
            addView(sectionHeading("On-Device AI Controller"))

            // Quick endpoint presets
            val presetsRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = 16 }
                val pcBtn = pillButton("PC RTX 5070", "#171C29", "#4EC9A0") {
                    brainUrlInput.setText("http://192.168.31.133:11434/v1")
                    brainModelInput.setText("bhaasm:v2.1")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val piBtn = pillButton("Pi Bhaasm", "#171C29", "#CBD3E1") {
                    brainUrlInput.setText("http://192.168.31.32:8765/v1")
                    brainModelInput.setText("bhaasm-v2")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val gemBtn = pillButton("Gemini", "#171C29", "#F5A524") {
                    brainModelInput.setText("gemini-3.5-flash-lite")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f) }
                addView(pcBtn)
                addView(piBtn)
                addView(gemBtn)
            }
            addView(presetsRow)
            addView(brainUrlInput)
            addView(brainModelInput)
            addView(brainKeyInput)
            addView(brainGoalInput)

            // Quick goal chips
            val quickRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = 16 }
                val q1 = pillButton("Notifs", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Read unread notifications and summarize them")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val q2 = pillButton("YouTube", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Open YouTube and play Never Gonna Give You Up by Rick Astley")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val q3 = pillButton("Vol 30%", "#151926", "#9AA4B8") {
                    brainGoalInput.setText("Set media volume to 30% and confirm")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = 8 } }
                val q4 = pillButton("Clear", "#1A1416", "#F0645C") {
                    brainGoalInput.setText("")
                }.apply { layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 0.8f) }
                addView(q1)
                addView(q2)
                addView(q3)
                addView(q4)
            }
            addView(quickRow)

            val runRow = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                val runBtn = pillButton("Run AI on Device", "#F5A524", "#07080D") {
                    prefs.edit()
                        .putString("brain_url", brainUrlInput.text.toString().trim())
                        .putString("brain_model", brainModelInput.text.toString().trim())
                        .putString("brain_key", brainKeyInput.text.toString().trim())
                        .apply()
                    val svc = OrvimaAccessibilityService.instance
                    val goal = brainGoalInput.text.toString().trim().ifEmpty {
                        "Read unread notifications and check device status"
                    }
                    if (svc == null) {
                        statusDetailRef?.text = "Enable Orvima Accessibility Service below first."
                    } else {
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
                setPadding(24, 18, 24, 18)
                text = "No AI steps run yet."
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = 16 }
            }
            logViewRef = logBox
            addView(logBox)
        }

        // 4. Permissions & Onboarding Card
        val permCard = sectionCard().apply {
            addView(sectionHeading("Permissions & Setup (Zero Developer Mode)"))
            val addPermBtn = { label: String, onClick: () -> Unit ->
                addView(
                    pillButton(label, "#161B28", "#E4E8F0", onClick).apply {
                        layoutParams = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT,
                        ).apply { bottomMargin = 12 }
                    }
                )
            }
            addPermBtn("1. Enable Orvima Accessibility Service") {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
            addPermBtn("2. Enable Notification Reader (OTPs & Alerts)") {
                startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
            }
            addPermBtn("3. Keep Alive (Ignore Battery Optimization)") {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                })
            }
            addPermBtn("4. App Info (Android 13+ Allow Restricted Settings)") {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                    data = Uri.parse("package:$packageName")
                })
            }
            addView(
                TextView(this@MainActivity).apply {
                    text = "Android 13+ sideload tip: tap (4) App Info -> top-right menu -> Allow restricted settings -> then enable Accessibility."
                    textSize = 11f
                    setTextColor(Color.parseColor("#7C869B"))
                }
            )
        }

        // 5. Remote AnyDesk Relay Card
        val isEmu = Build.FINGERPRINT.contains("generic") || Build.HARDWARE.contains("ranchu") || Build.MODEL.contains("sdk_gphone")
        val defaultWs = if (isEmu) "ws://10.0.2.2:8301" else "ws://192.168.31.133:8301"
        val serverInput = styledInput(
            "Orvima Server WS ($defaultWs)",
            prefs.getString("server_url", defaultWs) ?: defaultWs,
        )
        val deviceInput = styledInput(
            "Device ID (e.g. my-phone)",
            prefs.getString("device_id", Build.MODEL.replace(" ", "_")) ?: "android-phone",
        )
        val keyInput = styledInput(
            "Orvima API Key (orv_...) [optional]",
            prefs.getString("api_key", "") ?: "",
            password = true,
        )
        val relayCard = sectionCard().apply {
            addView(sectionHeading("Remote AnyDesk Relay"))
            addView(serverInput)
            addView(deviceInput)
            addView(keyInput)
            addView(
                pillButton("Save & Reconnect Relay", "#1A2030", "#4EC9A0") {
                    prefs.edit()
                        .putString("server_url", serverInput.text.toString().trim())
                        .putString("device_id", deviceInput.text.toString().trim())
                        .putString("api_key", keyInput.text.toString().trim())
                        .apply()
                    OrvimaAccessibilityService.instance?.reconnect()
                    refreshUiState()
                }
            )
        }

        root.addView(headerCard)
        root.addView(gateCard)
        root.addView(brainCard)
        root.addView(permCard)
        root.addView(relayCard)

        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#07080D"))
            addView(root)
        })

        refreshUiState()
        uiHandler.postDelayed(statusTicker, 1200L)
    }
}
