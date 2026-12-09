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
            text = "Orvima Phone Daemon (No Developer Mode)"
            textSize = 20f
            setTextColor(Color.parseColor("#F2F4F8"))
        }
        val subtitle = TextView(this).apply {
            text = "Accessibility-powered always-on daemon. Connects outbound to Orvima with zero USB debugging."
            textSize = 13f
            setTextColor(Color.parseColor("#9AA3B4"))
            setPadding(0, 12, 0, 28)
        }
        val statusView = TextView(this).apply {
            text = "Status: ${OrvimaAccessibilityService.connectionState}"
            textSize = 13f
            setTextColor(Color.parseColor("#F5A524"))
            setPadding(0, 0, 0, 24)
        }

        val serverInput = EditText(this).apply {
            hint = "ws://192.168.31.133:8301 or wss://your-orvima-host"
            setText(prefs.getString("server_url", "ws://192.168.31.133:8301"))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val deviceInput = EditText(this).apply {
            hint = "Device ID (e.g. my-pixel)"
            setText(prefs.getString("device_id", Build.MODEL.replace(" ", "_")))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        val keyInput = EditText(this).apply {
            hint = "Optional API key (orv_...)"
            setText(prefs.getString("api_key", ""))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }

        val saveBtn = Button(this).apply {
            text = "Save & Reconnect Daemon"
            setOnClickListener {
                prefs.edit()
                    .putString("server_url", serverInput.text.toString().trim())
                    .putString("device_id", deviceInput.text.toString().trim())
                    .putString("api_key", keyInput.text.toString().trim())
                    .apply()
                OrvimaAccessibilityService.instance?.reconnect()
                statusView.text = "Status: ${OrvimaAccessibilityService.connectionState}"
            }
        }
        val a11yBtn = Button(this).apply {
            text = "1. Enable Orvima Accessibility Service"
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
        }
        val batteryBtn = Button(this).apply {
            text = "2. Keep Daemon Alive (Ignore Battery Optimization)"
            setOnClickListener {
                val i = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                }
                startActivity(i)
            }
        }

        root.addView(title)
        root.addView(subtitle)
        root.addView(statusView)
        root.addView(serverInput)
        root.addView(deviceInput)
        root.addView(keyInput)
        root.addView(saveBtn)
        root.addView(a11yBtn)
        root.addView(batteryBtn)

        val scroll = ScrollView(this).apply { addView(root) }
        setContentView(scroll)
    }
}
