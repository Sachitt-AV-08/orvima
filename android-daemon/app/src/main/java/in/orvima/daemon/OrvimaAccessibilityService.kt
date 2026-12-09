package `in`.orvima.daemon

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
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
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class OrvimaAccessibilityService : AccessibilityService() {

    private val client = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build()

    private val wsClient = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private val handler = Handler(Looper.getMainLooper())
    private var webSocket: WebSocket? = null
    private val running = AtomicBoolean(false)
    private val reconnectQueued = AtomicBoolean(false)
    private val brainStopRequested = AtomicBoolean(false)
    private val lastRefs = ConcurrentHashMap<String, Pair<Int, Int>>()
    private val screenshotLock = Any()
    @Volatile
    private var cachedScreenshotB64: String = ""
    @Volatile
    private var cachedScreenshotAt: Long = 0L

    private val stopBrainReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action == ACTION_STOP_BRAIN) {
                stopOnDeviceBrain()
            }
        }
    }

    companion object {
        const val ACTION_STOP_BRAIN = "in.orvima.daemon.ACTION_STOP_BRAIN"

        @Volatile
        var instance: OrvimaAccessibilityService? = null

        @Volatile
        var connectionState: String = "disconnected"

        @Volatile
        var lastBrainStatus: String = "idle"
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        val filter = IntentFilter(ACTION_STOP_BRAIN)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(stopBrainReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            registerReceiver(stopBrainReceiver, filter)
        }
        updateNotification("Ready for remote AnyDesk & Brain control (no Developer Mode)")
        running.set(true)
        connectSocket()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Snapshots pulled on demand for zero-idle battery overhead
    }

    override fun onInterrupt() {
        connectionState = "interrupted"
    }

    override fun onDestroy() {
        running.set(false)
        brainStopRequested.set(true)
        handler.removeCallbacksAndMessages(null)
        try {
            unregisterReceiver(stopBrainReceiver)
        } catch (_: Exception) {
        }
        webSocket?.close(1000, "service stopped")
        instance = null
        connectionState = "stopped"
        super.onDestroy()
    }

    fun reconnect() {
        webSocket?.cancel()
        connectSocket()
    }

    fun stopOnDeviceBrain() {
        brainStopRequested.set(true)
        lastBrainStatus = "stopped by user"
        updateNotification("Brain paused by user")
    }

    fun runGoalOnDevice(goal: String, brainUrl: String, brainKey: String, brainModel: String, maxSteps: Int = 8) {
        brainStopRequested.set(false)
        Thread {
            try {
                lastBrainStatus = "starting: $goal"
                updateNotification("Brain running: ${goal.take(40)}")
                val history = JSONArray()
                for (step in 1..maxSteps) {
                    if (brainStopRequested.get()) {
                        lastBrainStatus = "stopped at step $step"
                        return@Thread
                    }
                    val snap = captureSnapshot(false)
                    if (!snap.optBoolean("ok", false)) {
                        lastBrainStatus = "error: ${snap.optString("error")}"
                        return@Thread
                    }
                    val elements = snap.optJSONArray("elements") ?: JSONArray()
                    val compact = StringBuilder()
                    for (i in 0 until minOf(elements.length(), 35)) {
                        val el = elements.getJSONObject(i)
                        val c = el.getJSONArray("center")
                        val ref = el.getString("ref")
                        lastRefs[ref] = Pair(c.getInt(0), c.getInt(1))
                        compact.append("$ref [${el.optString("flags")}] ${el.optString("role")} '${el.optString("label")}' @(${c.getInt(0)},${c.getInt(1)})\n")
                    }

                    val prompt = buildString {
                        append("Goal: $goal\n")
                        append("Window: ${snap.optString("window")}\n")
                        append("Screen Elements:\n$compact\n")
                        if (history.length() > 0) append("Recent steps: $history\n")
                        append("Return ONLY JSON: {\"tool\":\"tap|type|key|open_app|swipe\",\"args\":{...}} or {\"done\":true,\"summary\":\"...\"}.")
                    }
                    val b64Shot = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && brainKey.isNotBlank()) {
                        captureScreenshot().optString("screenshot_b64", "")
                    } else ""

                    val decision = callBrainLlm(brainUrl, brainKey, brainModel, prompt, b64Shot)
                    if (decision.optBoolean("done", false)) {
                        val summary = decision.optString("summary", "done")
                        lastBrainStatus = "done ($step steps): $summary"
                        updateNotification("Done: ${summary.take(50)}")
                        return@Thread
                    }

                    val tool = decision.optString("tool", "")
                    val args = decision.optJSONObject("args") ?: JSONObject()
                    if (isRiskyAction(tool, args, compact.toString())) {
                        lastBrainStatus = "HELD by on-device guard before $tool $args"
                        updateNotification("Safety hold on $tool — review required")
                        return@Thread
                    }

                    val execRes = executeOnDeviceTool(tool, args)
                    history.put(JSONObject().put("step", step).put("tool", tool).put("ok", execRes.optBoolean("ok", false)))
                    lastBrainStatus = "step $step/$maxSteps: $tool -> ok=${execRes.optBoolean("ok", false)}"
                    updateNotification("Step $step: $tool")
                    Thread.sleep(900)
                }
                lastBrainStatus = "finished max steps ($maxSteps)"
                updateNotification("Finished $maxSteps steps")
            } catch (e: Exception) {
                lastBrainStatus = "brain error: ${e.message}"
                updateNotification("Error: ${(e.message ?: "").take(45)}")
            }
        }.start()
    }

    private fun isRiskyAction(tool: String, args: JSONObject, screenText: String): Boolean {
        val blob = "${tool.lowercase()} ${args.toString().lowercase()}"
        val riskyWords = listOf("pay", "transfer", "send money", "delete account", "uninstall", "erase", "factory reset", "place order")
        if (riskyWords.any { blob.contains(it) }) return true
        val targetRef = args.optString("target", "")
        if (targetRef.isNotBlank()) {
            val line = screenText.lines().firstOrNull { it.startsWith("$targetRef ") }?.lowercase() ?: ""
            if (riskyWords.any { line.contains(it) }) return true
        }
        return false
    }

    private fun executeOnDeviceTool(tool: String, args: JSONObject): JSONObject {
        return when (tool) {
            "tap", "android_tap" -> {
                val target = args.optString("target", "")
                val coords = lastRefs[target]
                if (coords != null) {
                    performTap(coords.first.toFloat(), coords.second.toFloat())
                } else if (args.has("x") && args.has("y")) {
                    performTap(args.getDouble("x").toFloat(), args.getDouble("y").toFloat())
                } else {
                    JSONObject().put("ok", false).put("error", "unknown target $target")
                }
            }
            "tap_xy", "android_tap_xy" -> performTap(args.getDouble("x").toFloat(), args.getDouble("y").toFloat())
            "type", "android_type" -> {
                val target = args.optString("target", "")
                if (target.isNotBlank()) {
                    lastRefs[target]?.let {
                        performTap(it.first.toFloat(), it.second.toFloat())
                        Thread.sleep(250)
                    }
                }
                performType(args.optString("text", ""), args.optBoolean("submit", false))
            }
            "key", "android_key" -> performKey(args.optString("key", "back"))
            "open_app", "android_open_app" -> openApp(args.optString("package_or_name", args.optString("app", "")))
            "swipe", "android_swipe" -> performSwipe(
                args.optDouble("x1", 540.0).toFloat(),
                args.optDouble("y1", 1600.0).toFloat(),
                args.optDouble("x2", 540.0).toFloat(),
                args.optDouble("y2", 600.0).toFloat(),
                args.optLong("duration_ms", 300L),
            )
            else -> JSONObject().put("ok", false).put("error", "unsupported tool $tool")
        }
    }

    private fun callBrainLlm(brainUrl: String, apiKey: String, model: String, prompt: String, screenshotB64: String): JSONObject {
        val sys = "You are Orvima's on-device Android Brain. Pick one JSON action from tools: tap(target='a1'), type(text, submit), key(key='back'|'home'), open_app(package_or_name), swipe(x1,y1,x2,y2), or return {\"done\":true,\"summary\":\"...\"}."
        val jsonType = "application/json; charset=utf-8".toMediaType()
        val key = apiKey.trim()

        val rawReply = when {
            key.startsWith("AIza") -> {
                val m = model.ifBlank { "gemini-2.5-flash" }
                val parts = JSONArray().put(JSONObject().put("text", "$sys\n\n$prompt"))
                if (screenshotB64.isNotEmpty()) {
                    parts.put(JSONObject().put("inline_data", JSONObject().put("mime_type", "image/png").put("data", screenshotB64)))
                }
                val body = JSONObject()
                    .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", parts)))
                    .put("generationConfig", JSONObject().put("temperature", 0).put("responseMimeType", "application/json"))
                val req = Request.Builder()
                    .url("https://generativelanguage.googleapis.com/v1beta/models/$m:generateContent?key=${URLEncoder.encode(key, "UTF-8")}")
                    .post(body.toString().toRequestBody(jsonType))
                    .build()
                client.newCall(req).execute().use { resp ->
                    val raw = resp.body?.string() ?: "{}"
                    if (!resp.isSuccessful) throw RuntimeException("Gemini HTTP ${resp.code}: ${raw.take(180)}")
                    val root = JSONObject(raw)
                    root.getJSONArray("candidates").getJSONObject(0).getJSONObject("content").getJSONArray("parts").getJSONObject(0).getString("text")
                }
            }
            key.startsWith("sk-ant-") -> {
                val m = model.ifBlank { "claude-sonnet-4-20250514" }
                val contentArr = JSONArray()
                if (screenshotB64.isNotEmpty()) {
                    contentArr.put(JSONObject().put("type", "image").put("source", JSONObject().put("type", "base64").put("media_type", "image/png").put("data", screenshotB64)))
                }
                contentArr.put(JSONObject().put("type", "text").put("text", prompt))
                val body = JSONObject()
                    .put("model", m)
                    .put("max_tokens", 512)
                    .put("system", sys)
                    .put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", contentArr)))
                val req = Request.Builder()
                    .url("https://api.anthropic.com/v1/messages")
                    .addHeader("x-api-key", key)
                    .addHeader("anthropic-version", "2023-06-01")
                    .post(body.toString().toRequestBody(jsonType))
                    .build()
                client.newCall(req).execute().use { resp ->
                    val raw = resp.body?.string() ?: "{}"
                    if (!resp.isSuccessful) throw RuntimeException("Claude HTTP ${resp.code}: ${raw.take(180)}")
                    val root = JSONObject(raw)
                    root.getJSONArray("content").getJSONObject(0).getString("text")
                }
            }
            else -> {
                val base = brainUrl.trim().trimEnd('/').ifEmpty { "http://192.168.31.32:8765/v1" }
                val m = model.ifBlank { if (key.isBlank()) "bhaasm-v2" else "gpt-4o-mini" }
                val msgs = JSONArray()
                    .put(JSONObject().put("role", "system").put("content", sys))
                    .put(JSONObject().put("role", "user").put("content", prompt))
                val body = JSONObject().put("model", m).put("temperature", 0).put("messages", msgs)
                val reqBuilder = Request.Builder().url("$base/chat/completions").post(body.toString().toRequestBody(jsonType))
                if (key.isNotEmpty()) reqBuilder.addHeader("Authorization", "Bearer $key")
                client.newCall(reqBuilder.build()).execute().use { resp ->
                    val raw = resp.body?.string() ?: "{}"
                    if (!resp.isSuccessful) throw RuntimeException("LLM HTTP ${resp.code}: ${raw.take(180)}")
                    val root = JSONObject(raw)
                    root.getJSONArray("choices").getJSONObject(0).getJSONObject("message").getString("content")
                }
            }
        }

        val clean = rawReply.trim().let {
            val s = it.indexOf('{')
            val e = it.lastIndexOf('}')
            if (s >= 0 && e > s) it.substring(s, e + 1) else it
        }
        return JSONObject(clean)
    }

    private fun updateNotification(text: String) {
        try {
            val channelId = "orvima_daemon"
            val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val ch = NotificationChannel(channelId, "Orvima AOD Daemon", NotificationManager.IMPORTANCE_LOW)
                mgr.createNotificationChannel(ch)
            }
            mgr.notify(4810, buildNotification(text))
        } catch (_: Exception) {
            // Do not crash AccessibilityService if notifications are denied on Android 13+
        }
    }

    private fun buildNotification(text: String): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, "orvima_daemon")
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val stopIntent = Intent(ACTION_STOP_BRAIN).setPackage(packageName)
        val stopPi = PendingIntent.getBroadcast(
            this,
            1,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return builder
            .setContentTitle("Orvima Phone Daemon")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Stop Brain", stopPi).build())
            .build()
    }

    private fun connectSocket() {
        if (!running.get()) return
        reconnectQueued.set(false)
        webSocket?.cancel()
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
        webSocket = wsClient.newWebSocket(req, object : WebSocketListener() {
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
        if (reconnectQueued.compareAndSet(false, true)) {
            handler.postDelayed({ connectSocket() }, 4000)
        }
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
        Thread.sleep(1200)
        return JSONObject().put("ok", true).put("package", match.activityInfo.packageName)
    }

    private fun captureScreenshot(): JSONObject {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return JSONObject().put("ok", false).put("error", "screenshot requires Android 11+ (API 30)")
        }
        // Android 11+ enforces ~1s cooldown between takeScreenshot() calls (error code 3).
        // Serving the cached PNG within 900ms keeps live AnyDesk polling smooth without hitting cooldown.
        synchronized(screenshotLock) {
            val now = System.currentTimeMillis()
            if (cachedScreenshotB64.isNotEmpty() && now - cachedScreenshotAt < 900L) {
                return JSONObject().put("ok", true).put("screenshot_b64", cachedScreenshotB64).put("cached", true)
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
            if (outB64.isNotEmpty()) {
                cachedScreenshotB64 = outB64
                cachedScreenshotAt = System.currentTimeMillis()
                return JSONObject().put("ok", true).put("screenshot_b64", outB64)
            }
            if (cachedScreenshotB64.isNotEmpty()) {
                return JSONObject().put("ok", true).put("screenshot_b64", cachedScreenshotB64).put("cached", true)
            }
            return JSONObject().put("ok", false).put("error", err.ifEmpty { "screenshot timeout" })
        }
    }
}
