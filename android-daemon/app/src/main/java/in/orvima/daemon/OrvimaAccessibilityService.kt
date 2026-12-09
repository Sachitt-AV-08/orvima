package `in`.orvima.daemon

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.util.DisplayMetrics
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.URLEncoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class OrvimaAccessibilityService : AccessibilityService() {

    private val client = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private val handler = Handler(Looper.getMainLooper())
    private var webSocket: WebSocket? = null
    private val running = AtomicBoolean(false)

    companion object {
        @Volatile
        var instance: OrvimaAccessibilityService? = null

        @Volatile
        var connectionState: String = "disconnected"
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        startForegroundNotification()
        running.set(true)
        connectSocket()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Live snapshots are pulled on demand via RPC to avoid spamming battery/network
    }

    override fun onInterrupt() {
        connectionState = "interrupted"
    }

    override fun onDestroy() {
        running.set(false)
        webSocket?.close(1000, "service stopped")
        instance = null
        connectionState = "stopped"
        super.onDestroy()
    }

    fun reconnect() {
        webSocket?.cancel()
        connectSocket()
    }

    private fun startForegroundNotification() {
        val channelId = "orvima_daemon"
        val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(channelId, "Orvima AOD Daemon", NotificationManager.IMPORTANCE_LOW)
            mgr.createNotificationChannel(ch)
        }
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, channelId)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val notif = builder
            .setContentTitle("Orvima Phone Daemon Active")
            .setContentText("Ready for agent control (no Developer Mode required)")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .build()
        startForeground(4810, notif)
    }

    private fun connectSocket() {
        if (!running.get()) return
        val prefs = getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        val rawServer = prefs.getString("server_url", "ws://192.168.31.133:8301")!!.trim().trimEnd('/')
        val wsBase = when {
            rawServer.startsWith("https://") -> "wss://" + rawServer.removePrefix("https://")
            rawServer.startsWith("http://") -> "ws://" + rawServer.removePrefix("http://")
            rawServer.startsWith("ws://") || rawServer.startsWith("wss://") -> rawServer
            else -> "ws://$rawServer"
        }
        val deviceId = prefs.getString("device_id", Build.MODEL.replace(" ", "_"))!!.trim().ifEmpty { "android-phone" }
        val apiKey = prefs.getString("api_key", "")!!.trim()
        val qs = if (apiKey.isNotEmpty()) "?api_key=" + URLEncoder.encode(apiKey, "UTF-8") else ""
        val url = "$wsBase/ws/android/$deviceId$qs"

        connectionState = "connecting..."
        val req = Request.Builder().url(url).build()
        webSocket = client.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                connectionState = "connected ($url)"
                val dm: DisplayMetrics = resources.displayMetrics
                val hello = JSONObject()
                    .put("type", "register")
                    .put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
                    .put("android_version", Build.VERSION.RELEASE ?: "")
                    .put("sdk", Build.VERSION.SDK_INT)
                    .put("screen_width", dm.widthPixels)
                    .put("screen_height", dm.heightPixels)
                ws.send(hello.toString())
            }

            override fun onMessage(ws: WebSocket, text: String) {
                try {
                    val msg = JSONObject(text)
                    val reqId = msg.optString("id", "")
                    val action = msg.optString("action", "")
                    val params = msg.optJSONObject("params") ?: JSONObject()
                    if (reqId.isNotEmpty() && action.isNotEmpty()) {
                        Thread {
                            val result = handleAction(action, params)
                            val reply = JSONObject().put("id", reqId).put("result", result)
                            ws.send(reply.toString())
                        }.start()
                    }
                } catch (_: Exception) {
                }
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                connectionState = "retrying: ${t.message ?: "error"}"
                scheduleReconnect()
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                connectionState = "closed ($code)"
                if (code != 4401) scheduleReconnect()
            }
        })
    }

    private fun scheduleReconnect() {
        if (!running.get()) return
        handler.postDelayed({ connectSocket() }, 4000)
    }

    private fun handleAction(action: String, params: JSONObject): JSONObject {
        return try {
            when (action) {
                "snapshot" -> captureSnapshot(params.optBoolean("tappable", false))
                "tap_xy" -> performTap(params.getDouble("x").toFloat(), params.getDouble("y").toFloat())
                "swipe" -> performSwipe(
                    params.getDouble("x1").toFloat(),
                    params.getDouble("y1").toFloat(),
                    params.getDouble("x2").toFloat(),
                    params.getDouble("y2").toFloat(),
                    params.optLong("duration_ms", 300L),
                )
                "type" -> performType(params.optString("text", ""), params.optBoolean("submit", false))
                "key" -> performKey(params.optString("key", "back"))
                "list_apps" -> listLaunchableApps(params.optString("query", ""))
                "open_app" -> openApp(params.optString("package_or_name", ""))
                "screenshot" -> captureScreenshot()
                else -> JSONObject().put("ok", false).put("error", "unknown daemon action: $action")
            }
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("error", e.message ?: "action failed")
        }
    }

    private fun captureSnapshot(tappableOnly: Boolean): JSONObject {
        val root = rootInActiveWindow
            ?: return JSONObject().put("ok", false).put("error", "no active window")
        val arr = JSONArray()
        var counter = 0

        fun walk(node: AccessibilityNodeInfo?) {
            if (node == null) return
            val rect = Rect()
            node.getBoundsInScreen(rect)
            val clickable = node.isClickable
            val editable = node.isEditable
            val focusable = node.isFocusable
            val enabled = node.isEnabled
            val text = (node.text?.toString() ?: "").trim()
            val desc = (node.contentDescription?.toString() ?: "").trim()
            val label = (if (text.isNotEmpty()) text else desc).replace("\n", " / ")
            val resId = (node.viewIdResourceName ?: "").substringAfterLast('/')
            val role = (node.className?.toString() ?: "node").substringAfterLast('.')

            if (rect.width() > 0 && rect.height() > 0 && (!tappableOnly || clickable || editable) && (label.isNotEmpty() || clickable || editable || resId.isNotEmpty())) {
                counter++
                val flags = buildString {
                    append(if (clickable) 'C' else '-')
                    append(if (focusable) 'F' else '-')
                    append(if (enabled) 'E' else 'x')
                    append(if (editable) 'I' else '-')
                }
                val item = JSONObject()
                    .put("ref", "a$counter")
                    .put("role", role)
                    .put("label", label.ifEmpty { resId.ifEmpty { "<$role>" } })
                    .put("resource_id", resId)
                    .put("flags", flags)
                    .put("clickable", clickable)
                    .put("editable", editable)
                    .put("bounds", JSONArray(listOf(rect.left, rect.top, rect.right, rect.bottom)))
                    .put("center", JSONArray(listOf(rect.centerX(), rect.centerY())))
                arr.put(item)
            }
            for (i in 0 until node.childCount) {
                walk(node.getChild(i))
            }
        }

        walk(root)
        return JSONObject()
            .put("ok", true)
            .put("window", root.packageName?.toString() ?: "")
            .put("elements", arr)
    }

    private fun performTap(x: Float, y: Float): JSONObject {
        val path = Path().apply { moveTo(x, y) }
        val stroke = GestureDescription.StrokeDescription(path, 0L, 60L)
        val ok = dispatchBlockingGesture(GestureDescription.Builder().addStroke(stroke).build())
        return JSONObject().put("ok", ok).put("x", x.toInt()).put("y", y.toInt())
    }

    private fun performSwipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long): JSONObject {
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs.coerceIn(50L, 2000L))
        val ok = dispatchBlockingGesture(GestureDescription.Builder().addStroke(stroke).build())
        return JSONObject().put("ok", ok)
    }

    private fun dispatchBlockingGesture(gesture: GestureDescription): Boolean {
        val latch = CountDownLatch(1)
        var success = false
        handler.post {
            val started = dispatchGesture(gesture, object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) {
                    success = true
                    latch.countDown()
                }
                override fun onCancelled(gestureDescription: GestureDescription?) {
                    success = false
                    latch.countDown()
                }
            }, null)
            if (!started) latch.countDown()
        }
        latch.await(3, TimeUnit.SECONDS)
        return success
    }

    private fun performType(text: String, submit: Boolean): JSONObject {
        val root = rootInActiveWindow ?: return JSONObject().put("ok", false).put("error", "no active window")
        fun findEditable(n: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (n == null) return null
            if (n.isEditable && (n.isFocused || n.isEnabled)) return n
            for (i in 0 until n.childCount) {
                val hit = findEditable(n.getChild(i))
                if (hit != null) return hit
            }
            return null
        }
        val target = findEditable(root) ?: return JSONObject().put("ok", false).put("error", "no editable field found")
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }
        val ok = target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
        if (ok && submit && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            target.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
        }
        return JSONObject().put("ok", ok).put("typed_len", text.length).put("submitted", submit)
    }

    private fun performKey(key: String): JSONObject {
        val action = when (key.lowercase()) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "notifications" -> GLOBAL_ACTION_NOTIFICATIONS
            "power", "lock" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) GLOBAL_ACTION_LOCK_SCREEN else GLOBAL_ACTION_POWER_DIALOG
            else -> GLOBAL_ACTION_BACK
        }
        return JSONObject().put("ok", performGlobalAction(action)).put("key", key)
    }

    private fun listLaunchableApps(query: String): JSONObject {
        val q = query.lowercase()
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val infos = packageManager.queryIntentActivities(intent, 0)
        val pkgs = JSONArray()
        infos.map { it.activityInfo.packageName }.distinct().sorted().forEach { pkg ->
            if (q.isEmpty() || pkg.lowercase().contains(q)) pkgs.put(pkg)
        }
        return JSONObject().put("ok", true).put("packages", pkgs)
    }

    private fun openApp(packageOrName: String): JSONObject {
        val q = packageOrName.trim()
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val infos = packageManager.queryIntentActivities(intent, 0)
        val match = infos.firstOrNull { it.activityInfo.packageName.equals(q, ignoreCase = true) }
            ?: infos.firstOrNull {
                val label = it.loadLabel(packageManager).toString()
                it.activityInfo.packageName.contains(q, ignoreCase = true) || label.contains(q, ignoreCase = true)
            }
            ?: return JSONObject().put("ok", false).put("error", "no launchable app matched '$q'")
        val launch = packageManager.getLaunchIntentForPackage(match.activityInfo.packageName)
            ?: return JSONObject().put("ok", false).put("error", "cannot build launch intent")
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        startActivity(launch)
        return JSONObject().put("ok", true).put("package", match.activityInfo.packageName)
    }

    private fun captureScreenshot(): JSONObject {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return JSONObject().put("ok", false).put("error", "screenshot requires Android 11+ (API 30)")
        }
        val latch = CountDownLatch(1)
        var outB64 = ""
        var err = ""
        takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
            override fun onSuccess(screenshot: ScreenshotResult) {
                try {
                    val bmp = Bitmap.wrapHardwareBuffer(screenshot.hardwareBuffer, screenshot.colorSpace)
                    val baos = ByteArrayOutputStream()
                    bmp?.compress(Bitmap.CompressFormat.PNG, 90, baos)
                    outB64 = Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
                    screenshot.hardwareBuffer.close()
                } catch (e: Exception) {
                    err = e.message ?: "encode failed"
                } finally {
                    latch.countDown()
                }
            }
            override fun onFailure(errorCode: Int) {
                err = "takeScreenshot failed ($errorCode)"
                latch.countDown()
            }
        })
        latch.await(5, TimeUnit.SECONDS)
        return if (outB64.isNotEmpty()) {
            JSONObject().put("ok", true).put("screenshot_b64", outB64)
        } else {
            JSONObject().put("ok", false).put("error", err.ifEmpty { "screenshot timeout" })
        }
    }
}
