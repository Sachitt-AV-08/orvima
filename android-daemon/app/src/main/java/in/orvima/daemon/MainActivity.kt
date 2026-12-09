package `in`.orvima.daemon

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#090A0F"))
            setPadding(48, 72, 48, 48)
        }

        val title = TextView(this).apply {
            text = "Orvima Phone Daemon (AnyDesk + Own Brain)"
            textSize = 20f
            setTextColor(Color.parseColor("#F2F4F8"))
        }
        val subtitle = TextView(this).apply {
            text = "Runs persistently via Accessibility (no Developer Mode). Supports remote AnyDesk control AND on-device AI."
            textSize = 13f
            setTextColor(Color.parseColor("#9AA3B4"))
            setPadding(0, 12, 0, 20)
        }
        val statusView = TextView(this).apply {
            text = "WS: ${OrvimaAccessibilityService.connectionState}\nBrain: ${OrvimaAccessibilityService.lastBrainStatus}"
            textSize = 12f
            setTextColor(Color.parseColor("#F5A524"))
            setPadding(0, 0, 0, 20)
        }

        val serverInput = EditText(this).apply {
            hint = "Remote AnyDesk WS: ws://192.168.31.133:8301"
            setText(prefs.getString("server_url", "ws://192.168.31.133:8301"))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val deviceInput = EditText(this).apply {
            hint = "Device ID (e.g. my-phone)"
            setText(prefs.getString("device_id", Build.MODEL.replace(" ", "_")))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val keyInput = EditText(this).apply {
            hint = "Orvima API key (orv_...) [optional]"
            setText(prefs.getString("api_key", ""))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }

        val brainUrlInput = EditText(this).apply {
            hint = "Brain URL (default Pi Bhaasm: http://192.168.31.32:8765/v1)"
            setText(prefs.getString("brain_url", "http://192.168.31.32:8765/v1"))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val brainKeyInput = EditText(this).apply {
            hint = "Brain Key (AIza... Gemini, sk-ant-... Claude, sk-... OpenAI, or blank for Pi)"
            setText(prefs.getString("brain_key", ""))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val brainGoalInput = EditText(this).apply {
            hint = "Goal for phone's own brain (e.g. Open Settings and tap Battery)"
            setText("Open Settings and read Battery")
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }

        val saveBtn = Button(this).apply {
            text = "Save & Reconnect AnyDesk Relay"
            setOnClickListener {
                prefs.edit()
                    .putString("server_url", serverInput.text.toString().trim())
                    .putString("device_id", deviceInput.text.toString().trim())
                    .putString("api_key", keyInput.text.toString().trim())
                    .putString("brain_url", brainUrlInput.text.toString().trim())
                    .putString("brain_key", brainKeyInput.text.toString().trim())
                    .apply()
                OrvimaAccessibilityService.instance?.reconnect()
                statusView.text = "WS: ${OrvimaAccessibilityService.connectionState}\nBrain: ${OrvimaAccessibilityService.lastBrainStatus}"
            }
        }
        val runBrainBtn = Button(this).apply {
            text = "Run Goal On Phone (Own Brain)"
            setOnClickListener {
                val svc = OrvimaAccessibilityService.instance
                if (svc == null) {
                    statusView.text = "Enable Orvima Accessibility Service first."
                } else {
                    svc.runGoalOnDevice(
                        brainGoalInput.text.toString(),
                        brainUrlInput.text.toString(),
                        brainKeyInput.text.toString(),
                        "",
                    )
                    statusView.text = "WS: ${OrvimaAccessibilityService.connectionState}\nBrain: ${OrvimaAccessibilityService.lastBrainStatus}"
                }
            }
        }
        val stopBrainBtn = Button(this).apply {
            text = "Stop On-Device Brain"
            setOnClickListener {
                OrvimaAccessibilityService.instance?.stopOnDeviceBrain()
                statusView.text = "WS: ${OrvimaAccessibilityService.connectionState}\nBrain: ${OrvimaAccessibilityService.lastBrainStatus}"
            }
        }
        val a11yBtn = Button(this).apply {
            text = "1. Enable Orvima Accessibility Service"
            setOnClickListener { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        }
        val batteryBtn = Button(this).apply {
            text = "2. Keep Daemon Alive (Ignore Battery Optimization)"
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                })
            }
        }

        root.addView(title)
        root.addView(subtitle)
        root.addView(statusView)
        root.addView(serverInput)
        root.addView(deviceInput)
        root.addView(keyInput)
        root.addView(saveBtn)
        root.addView(brainUrlInput)
        root.addView(brainKeyInput)
        root.addView(brainGoalInput)
        root.addView(runBrainBtn)
        root.addView(stopBrainBtn)
        root.addView(a11yBtn)
        root.addView(batteryBtn)

        setContentView(ScrollView(this).apply { addView(root) })
    }
}
