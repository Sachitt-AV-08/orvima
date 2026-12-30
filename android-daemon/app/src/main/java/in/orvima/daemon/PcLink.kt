package `in`.orvima.daemon

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** How the link stands, and how that is told to the person. */
enum class LinkState(val words: String) {
    NONE("Not linked to a computer"),
    LOOKING("Looking for your computer"),
    LINKED("Linked to your computer. It can ring you here"),
    REFUSED("Your computer no longer knows this phone. Link it again"),
    STOPPED("You stopped the link"),
}

/** The address the phone links at, or null when none is set. Never a guess: whatever answers there may ask this phone things. */
fun linkAddress(typed: String, phone: String): String? {
    val at = typed.trim().trimEnd('/')
    if (at.isEmpty()) return null
    val base = when {
        at.startsWith("https://") -> "wss://" + at.removePrefix("https://")
        at.startsWith("http://") -> "ws://" + at.removePrefix("http://")
        at.startsWith("ws://") || at.startsWith("wss://") -> at
        else -> "ws://$at"
    }
    return "$base/ws/android/" + java.net.URLEncoder.encode(phone.trim().ifEmpty { "android-phone" }, "UTF-8").replace("+", "%20")
}

/** Quick at first, then once a minute, so a computer that is off all night doesn't empty the battery. */
fun linkWait(failures: Int): Long = longArrayOf(4_000, 4_000, 8_000, 15_000, 30_000).getOrElse(failures) { 60_000 }

/** What the phone can answer without the permission to see the screen. Everything else is refused, in plain words. */
val WITHOUT_SCREEN = setOf(
    "task_call", "task_call_sound", "task_call_cancel", "get_notifications", "dismiss_notification", "device_status", "open_url", "open_app",
)

const val SCREEN_OFF = "the phone is linked and can ring, but \"See the screen and press things\" is off on it, so it can't do that"

/**
 * The link to the owner's computer. It used to live inside the screen permission, and some phones switch that off by
 * themselves, which also stopped the computer from ringing. Now it only needs the internet.
 */
object PcLink {
    private const val STOPPED = "link_stopped"

    /** For opening the link only. Once it is open it may stay silent, but something else at the old address may be silent for ever. */
    private const val OPENING = 12L
    private val client by lazy {
        OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).readTimeout(0, TimeUnit.MILLISECONDS).callTimeout(OPENING, TimeUnit.SECONDS).build()
    }
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private var socket: WebSocket? = null
    private var number = 0
    private var failures = 0
    private var app: Context? = null

    @Volatile
    var state = LinkState.NONE
        private set

    /** Told on the main thread whenever the link changes. */
    var onChange: (() -> Unit)? = null
    internal var service: LinkService? = null

    private fun prefs(context: Context) = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)

    private fun address(context: Context): String? {
        Laptop.base(context)?.takeIf { Laptop.linked(context) }?.let { return linkAddress(it, Laptop.phoneId(context)) }
        val isEmu = Build.FINGERPRINT.contains("generic") || Build.HARDWARE.contains("ranchu") || Build.MODEL.contains("sdk_gphone")
        val saved = prefs(context)
        return linkAddress(
            saved.getString("server_url", if (isEmu) "ws://10.0.2.2:8301" else "").orEmpty(),
            saved.getString("device_id", Build.MODEL.replace(" ", "_")).orEmpty(),
        )
    }

    /** Link if there is a computer to link to and the person has not stopped it. Does nothing when it is already up. */
    fun start(context: Context) = main.post {
        val here = context.applicationContext
        app = here
        when {
            address(here) == null -> end(LinkState.NONE)
            prefs(here).getBoolean(STOPPED, false) -> end(LinkState.STOPPED)
            else -> {
                stay(here)
                if (socket == null) connect()
            }
        }
    }

    /** The person asked for it: also after they stopped it, and at once. */
    fun again(context: Context) {
        prefs(context).edit().putBoolean(STOPPED, false).apply()
        main.post {
            failures = 0
            drop()
        }
        start(context)
    }

    fun stop(context: Context) {
        prefs(context).edit().putBoolean(STOPPED, true).apply()
        main.post { end(LinkState.STOPPED) }
    }

    /** The network came back, so a long wait has no point any more. */
    internal fun networkBack() = main.post {
        if (state == LinkState.LOOKING && socket == null) {
            failures = 0
            connect()
        }
    }

    private fun end(how: LinkState) {
        drop()
        tell(how)
        service?.finish()
    }

    private fun drop() {
        number++
        main.removeCallbacks(retry)
        socket?.cancel()
        socket = null
    }

    private fun tell(now: LinkState) {
        if (state == now) return
        state = now
        service?.show()
        onChange?.invoke()
    }

    /** Android lets this start only while Orvima is open or just after. When it can't, the link still runs until the app is put away. */
    private fun stay(context: Context) {
        if (service != null) return
        try {
            val intent = Intent(context, LinkService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent) else context.startService(intent)
        } catch (_: IllegalStateException) {
        }
    }

    private val retry = Runnable { connect() }

    private fun connect() {
        val here = app ?: return
        val at = address(here) ?: return end(LinkState.NONE)
        drop()
        val mine = number
        val request = try {
            Request.Builder().url(at).apply {
                if (Laptop.linked(here)) header(Laptop.HEADER, Laptop.key(here))
                else prefs(here).getString("api_key", "").orEmpty().trim().takeIf { it.isNotEmpty() }?.let { header("X-API-Key", it) }
            }.build()
        } catch (_: IllegalArgumentException) {
            return tell(LinkState.LOOKING) // Not an address, or not a key. Nothing to try until it is changed.
        }
        if (state != LinkState.REFUSED) tell(LinkState.LOOKING)
        val with = if (Laptop.linked(here)) Laptop.client(here)?.newBuilder()?.pingInterval(20, TimeUnit.SECONDS)?.readTimeout(0, TimeUnit.MILLISECONDS)?.callTimeout(OPENING, TimeUnit.SECONDS)?.build() else null
        socket = (with ?: client).newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val screen = here.resources.displayMetrics
                webSocket.send(
                    JSONObject().put("type", "register").put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
                        .put("android_version", Build.VERSION.RELEASE ?: "").put("sdk", Build.VERSION.SDK_INT)
                        .put("screen_width", screen.widthPixels).put("screen_height", screen.heightPixels).toString(),
                )
                main.post {
                    if (mine != number) return@post
                    failures = 0
                    tell(LinkState.LINKED)
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val asked = try {
                    JSONObject(text)
                } catch (_: Exception) {
                    return
                }
                val id = asked.optString("id", "")
                val action = asked.optString("action", "")
                if (id.isEmpty() || action.isEmpty()) return
                // Its own thread: ringing waits until somebody answers.
                Thread {
                    val result = answer(here, action, asked.optJSONObject("params") ?: JSONObject())
                    webSocket.send(JSONObject().put("id", id).put("result", result).toString())
                }.start()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = lost(response?.code == 403 || response?.code == 401)
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = lost(code == 4401 || code == 4403)

            private fun lost(refused: Boolean) {
                main.post {
                    if (mine != number) return@post
                    socket = null
                    if (refused) failures = 99
                    tell(if (refused) LinkState.REFUSED else LinkState.LOOKING)
                    val wait = linkWait(failures++)
                    if (refused || !Laptop.linked(here)) return@post main.postDelayed(retry, wait).let {}
                    // Its address may have changed. If it says where it is now, there is nothing to wait for.
                    thread {
                        val moved = Laptop.lookAgain(here)
                        main.post { if (mine == number) main.postDelayed(retry, if (moved) 0 else wait) }
                    }
                }
            }
        })
    }

    internal fun answer(context: Context, action: String, params: JSONObject): JSONObject = try {
        val screen = OrvimaAccessibilityService.instance
        when {
            screen != null -> screen.handleAction(action, params)
            action !in WITHOUT_SCREEN -> no(SCREEN_OFF)
            action == "get_notifications" -> OrvimaNotificationService.snapshotJson()
            action == "dismiss_notification" -> {
                val key = params.optString("key", "")
                OrvimaNotificationService.instance?.cancelNotification(key)
                JSONObject().put("ok", true).put("key", key)
            }
            action == "device_status" -> status(context)
            action == "open_url" || action == "open_app" -> TapToOpen.show(context, action, params)
            else -> OrvimaCalls.handle(context, action, params)
        }
    } catch (e: Exception) {
        no(e.message ?: "action failed")
    }

    private fun no(why: String) = JSONObject().put("ok", false).put("error", why)

    private fun status(context: Context): JSONObject {
        val battery = context.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        return JSONObject().put("ok", true).put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
            .put("android_version", Build.VERSION.RELEASE ?: "")
            .put("battery_pct", battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY))
            .put("charging", battery.isCharging)
            .put("screen_on", (context.getSystemService(Context.POWER_SERVICE) as PowerManager).isInteractive)
            .put("accessibility_active", false)
            .put("notifications_active", OrvimaNotificationService.instance != null)
            .put("note", SCREEN_OFF)
    }
}

/** Keeps the link up while Orvima is closed. Android asks for a notification that says so, and it holds the way to stop it. */
class LinkService : Service() {
    private var network: ConnectivityManager.NetworkCallback? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            // The lowest that is allowed: no sound, and folded away at the bottom.
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "Link to your computer", NotificationManager.IMPORTANCE_MIN).apply { setShowBadge(false) },
            )
        }
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                PcLink.networkBack()
            }
        }
        try {
            (getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager).registerDefaultNetworkCallback(callback)
            network = callback
        } catch (_: RuntimeException) {
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(ID, note(), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            startForeground(ID, note())
        }
        PcLink.service = this
        if (intent?.action == STOP) PcLink.stop(this) else PcLink.start(this)
        return START_STICKY
    }

    override fun onDestroy() {
        network?.let { (getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager).unregisterNetworkCallback(it) }
        if (PcLink.service === this) PcLink.service = null
        super.onDestroy()
    }

    fun show() = (getSystemService(NOTIFICATION_SERVICE) as NotificationManager).notify(ID, note())

    fun finish() {
        PcLink.service = null
        stopForeground(true)
        stopSelf()
    }

    private fun note(): Notification {
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val open = PendingIntent.getActivity(this, 31, Intent(this, MainActivity::class.java), flags)
        val stop = PendingIntent.getService(this, 32, Intent(this, LinkService::class.java).setAction(STOP), flags)
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this).setPriority(Notification.PRIORITY_MIN)
        }
        val now = PcLink.state.takeIf { it != LinkState.NONE } ?: LinkState.LOOKING
        return builder.setSmallIcon(R.drawable.ic_tile).setContentTitle("Orvima").setContentText(now.words)
            .setContentIntent(open).setOngoing(true).setShowWhen(false)
            .addAction(Notification.Action.Builder(null, "Stop the link", stop).build())
            .build()
    }

    companion object {
        private const val CHANNEL = "orvima_link"
        private const val ID = 4830
        private const val STOP = "in.orvima.daemon.STOP_LINK"
    }
}

/** After a restart, and after an update, so the computer can ring without the app being opened first. */
class LinkAfterRestart : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) PcLink.start(context)
    }
}
