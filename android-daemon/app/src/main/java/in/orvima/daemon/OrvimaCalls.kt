package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.telecom.PhoneAccount
import android.telecom.PhoneAccountHandle
import android.telecom.TelecomManager
import android.util.Base64
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.Person
import androidx.core.content.ContextCompat
import androidx.core.graphics.drawable.IconCompat
import org.json.JSONObject
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Calls from Orvima. The PC asks for one over the link; the phone rings; the owner hears the report.
 *
 * Android's own call system (Telecom) is told about the call, so it does not talk over a real one, moves the
 * sound to a headset, and works with the headset's buttons. The app shows and rings the call itself. If a phone
 * has no Telecom, the call still rings, without those extras.
 */
object OrvimaCalls {
    class Call(val report: TaskReport, val sound: File?) {
        val state = CallState()
        var connection: OrvimaConnection? = null
        var player: ReportPlayer? = null
        var answeredAt = 0L
        var shown = false
        var ringMillis = 0L
        var onSpeaker = false

        /** False on something with only one place to play, such as a tablet. */
        var canSwitch = true
    }

    private const val RINGING_ID = 4811
    const val ACTIVE_ID = 4812
    private const val REPORTS_ID = 4813
    private const val REPORT_TAG = "orvima_report"
    private const val RINGING_CHANNEL = "orvima_calls"
    /** The same, naming the ringtone itself, for a phone where "the default ringtone" cannot be opened. */
    private const val RINGING_DIRECT_CHANNEL = "orvima_calls_direct"
    private const val HUSHED_CHANNEL = "orvima_calls_hushed"

    /** For a call that Orvima rings by itself. */
    private const val QUIET_CHANNEL = "orvima_calls_own_ring"
    private const val ACTIVE_CHANNEL = "orvima_calls_active"
    private const val REPORT_CHANNEL = "orvima_reports"

    /** Telecom normally says to show the call at once. Past this it is not going to. */
    private const val TELECOM_MILLIS = 4000L
    /** Time to lift the phone to an ear, and for the sound to move to the earpiece. */
    private const val BEFORE_SPEAKING = 800L
    /** After the report, long enough to press Repeat. */
    private const val AFTER_SPEAKING = 25_000L

    private val main = Handler(Looper.getMainLooper())
    private val parts = SoundParts()
    private var ringer: Ringer? = null

    @Volatile
    var current: Call? = null
        private set

    /** The call screen, when it is open. */
    var onChange: (() -> Unit)? = null

    // ------------------------------------------------------------ from the PC --

    /** Runs on a worker thread. "task_call" returns once the call is answered, declined or missed. */
    fun handle(context: Context, action: String, params: JSONObject): JSONObject {
        val app = context.applicationContext
        val id = params.optString("call_id", "")
        if (!isCallId(id)) return failed("bad call id")
        return when (action) {
            "task_call_sound" -> {
                val problem = parts.add(
                    id, params.optInt("seq", -1), params.optInt("total", 0),
                    Base64.decode(params.optString("data", ""), Base64.DEFAULT),
                )
                if (problem == null) JSONObject().put("ok", true) else failed(problem)
            }
            "task_call_cancel" -> {
                main.post { current?.takeIf { it.report.callId == id }?.let { if (it.state.cancel()) end(app, it) } }
                JSONObject().put("ok", true)
            }
            else -> ring(
                app,
                TaskReport(id, params.optString("headline", "").ifBlank { "Report" }, params.optString("text", "")),
                parts.take(id, params.optInt("sound_parts", 0)),
                ringMillis(params.optInt("ring_seconds", 40)),
            )
        }
    }

    private fun failed(why: String) = JSONObject().put("ok", false).put("error", why)

    private fun ring(app: Context, report: TaskReport, wav: ByteArray?, millis: Long): JSONObject {
        if (report.text.isBlank()) return failed("the report is empty")
        val call = Call(report, wav?.let { keepSound(app, report.callId, it) })
        synchronized(this) {
            if (current != null) return failed("the phone is already on a call from Orvima")
            current = call
        }
        main.post { start(app, call, millis) }
        val outcome = call.state.await(millis + 15_000L)
        val reply = JSONObject().put("ok", true).put("outcome", (outcome ?: CallOutcome.MISSED).wire)
        val left = outcome == CallOutcome.DECLINED || outcome == CallOutcome.MISSED
        if (left && !NotificationManagerCompat.from(app).areNotificationsEnabled()) {
            reply.put("note", "notifications are off for the Orvima app, so the report could not be left on the phone")
        }
        return reply
    }

    /** A task on this phone has ended, and the person asked to be called about it. */
    fun ringHere(context: Context, report: TaskReport) {
        val app = context.applicationContext
        Thread { ringReady(app, report) }.start()
    }

    /** Rings once its words can be heard: a call that is silent at first seems broken. */
    private fun ringReady(app: Context, report: TaskReport) {
        val made = CountDownLatch(1)
        Thread {
            OrvimaTts.prepare(app, report.text) { made.countDown() }
            made.countDown()
        }.start()
        made.await(9, TimeUnit.SECONDS)
        ring(app, report, null, ringMillis(40))
    }

    /** Rings with a made-up report, from the app's settings. */
    fun tryIt(context: Context) {
        val app = context.applicationContext
        val report = TaskReport(
            "try-${System.currentTimeMillis()}", "Test call",
            "This is a test call from Orvima. When you ask me to call about a task, I will ring like this " +
                "and tell you what happened. Nothing is waiting for you.",
        )
        Thread { ringReady(app, report) }.start()
    }

    /** The last few are kept, so a missed report can still be played. */
    private fun keepSound(app: Context, id: String, wav: ByteArray): File? = try {
        val folder = File(app.filesDir, "calls").apply { mkdirs() }
        folder.listFiles()?.sortedByDescending { it.lastModified() }?.drop(4)?.forEach { it.delete() }
        File(folder, "$id.wav").apply { writeBytes(wav) }
    } catch (_: Exception) {
        null
    }

    fun soundFor(context: Context, id: String): File? =
        File(File(context.filesDir, "calls"), "$id.wav").takeIf { isCallId(id) && it.exists() }

    // ---------------------------------------------------------------- the call --

    private fun start(app: Context, call: Call, millis: Long) {
        call.ringMillis = millis
        if (!tellTelecom(app)) {
            showRinging(app)
            return
        }
        // showRinging does nothing if the call is already shown, answered or over.
        main.postDelayed({ showRinging(app) }, TELECOM_MILLIS)
    }

    private fun account(app: Context) =
        PhoneAccountHandle(ComponentName(app, OrvimaCallService::class.java), "orvima")

    private fun tellTelecom(app: Context): Boolean = try {
        val telecom = app.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
        telecom.registerPhoneAccount(
            PhoneAccount.builder(account(app), "Orvima").setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED).build(),
        )
        telecom.addNewIncomingCall(
            account(app),
            Bundle().apply {
                putParcelable(TelecomManager.EXTRA_INCOMING_CALL_ADDRESS, Uri.fromParts("orvima", "computer", null))
            },
        )
        true
    } catch (_: Exception) {
        false
    }

    /** Telecom will not take the call, for example during an emergency call. It counts as missed. */
    fun refusedByTelecom(context: Context) {
        val call = current ?: return
        if (call.state.miss()) end(context.applicationContext, call)
    }

    fun showRinging(context: Context) {
        val call = current ?: return
        if (call.shown || call.state.phase != CallPhase.RINGING) return
        call.shown = true
        // Counted from here: a slow phone would otherwise have hardly rung when the time was up.
        val app = context.applicationContext
        call.player = ReportPlayer(app, call.report.text, call.sound, likeACall = true) { spoke(app, call) }.apply { warm() }
        main.postDelayed({ if (call.state.miss()) end(app, call) }, call.ringMillis)
        makeChannels(app)
        // The notification itself stays quiet when Orvima does the ringing, or it would ring twice.
        val own = Ringer(app).takeIf { it.ways().shake }
        notify(app, RINGING_ID, ringing(app, call, if (own == null) ringingChannel else QUIET_CHANNEL))
        ringer = own?.apply { start() }
        if (!popsUp(app)) openScreen(app)
    }

    /** Whether the notification comes to the front by itself. Some phones lower it for apps not from a store. */
    private fun popsUp(app: Context): Boolean {
        val manager = app.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = manager.getNotificationChannel(QUIET_CHANNEL) ?: return false
        return channel.importance >= NotificationManager.IMPORTANCE_HIGH && canFillScreen(app)
    }

    /** Allowed from the background for an app that may use the screen; otherwise only while Orvima is open. */
    private fun openScreen(app: Context) {
        try {
            (OrvimaAccessibilityService.instance ?: app).startActivity(
                Intent(app, CallActivity::class.java).setAction(CallActivity.OPEN)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_USER_ACTION),
            )
        } catch (_: Exception) {
            // It still rings, and the notification is there.
        }
    }

    private fun stopRinging() {
        ringer?.stop()
        ringer = null
    }

    /** A volume key was pressed: keep showing the call, stop the noise. */
    fun hush(context: Context) {
        val call = current?.takeIf { it.state.phase == CallPhase.RINGING } ?: return
        stopRinging()
        notify(context.applicationContext, RINGING_ID, ringing(context.applicationContext, call, HUSHED_CHANNEL))
    }

    fun answer(context: Context) {
        val app = context.applicationContext
        val call = current ?: return
        if (!call.state.answer()) return
        stopRinging()
        call.answeredAt = System.currentTimeMillis()
        call.connection?.setActive()
        if (call.connection == null) speakerWithoutTelecom(app, false)
        try {
            ContextCompat.startForegroundService(app, Intent(app, OngoingCallService::class.java))
        } catch (_: Exception) {
            // The report still plays while the call screen is open.
        }
        NotificationManagerCompat.from(app).cancel(RINGING_ID)
        if (call.player == null) call.player = ReportPlayer(app, call.report.text, call.sound, likeACall = true) { spoke(app, call) }
        main.postDelayed({ if (call.state.phase == CallPhase.ACTIVE) call.player?.play() }, BEFORE_SPEAKING)
        changed()
    }

    private fun spoke(app: Context, call: Call) {
        main.removeCallbacks(hangUpLater)
        if (call.player?.state == ReportPlayer.State.DONE) {
            hangUpLater = Runnable { if (current === call) hangUp(app) }
            main.postDelayed(hangUpLater, AFTER_SPEAKING)
        }
        changed()
    }

    private var hangUpLater = Runnable {}

    fun decline(context: Context) {
        val call = current ?: return
        if (call.state.decline()) end(context.applicationContext, call)
    }

    fun hangUp(context: Context) {
        val call = current ?: return
        if (call.state.hangUp()) end(context.applicationContext, call)
    }

    fun repeat() {
        current?.takeIf { it.state.phase == CallPhase.ACTIVE }?.player?.play()
    }

    fun setSpeaker(context: Context, on: Boolean) {
        val call = current ?: return
        val connection = call.connection
        if (connection != null) connection.speaker(on) else speakerWithoutTelecom(context, on)
        call.onSpeaker = on
        changed()
    }

    /** Telecom says where the sound goes now, for example after a headset is plugged in. */
    fun soundMoved(toSpeaker: Boolean, canSwitch: Boolean) {
        current?.onSpeaker = toSpeaker
        current?.canSwitch = canSwitch
        changed()
    }

    @Suppress("DEPRECATION")
    private fun speakerWithoutTelecom(context: Context, on: Boolean) {
        val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        audio.isSpeakerphoneOn = on
    }

    @Suppress("DEPRECATION")
    private fun end(app: Context, call: Call) {
        stopRinging()
        main.removeCallbacks(hangUpLater)
        call.player?.release()
        val outcome = call.state.outcome
        call.connection?.over(outcome)
        if (call.connection == null && outcome == CallOutcome.ANSWERED) {
            val audio = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            audio.isSpeakerphoneOn = false
            audio.mode = AudioManager.MODE_NORMAL
        }
        NotificationManagerCompat.from(app).cancel(RINGING_ID)
        OngoingCallService.stop()
        if (outcome == CallOutcome.DECLINED || outcome == CallOutcome.MISSED) leaveReport(app, call, outcome)
        if (current === call) current = null
        changed()
    }

    private fun changed() {
        main.post { onChange?.invoke() }
    }

    // ----------------------------------------------------------- notifications --

    fun makeChannels(context: Context) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val direct = !opens(context, Settings.System.DEFAULT_RINGTONE_URI)
        ringingChannel = if (direct) RINGING_DIRECT_CHANNEL else RINGING_CHANNEL
        manager.deleteNotificationChannel(if (direct) RINGING_CHANNEL else RINGING_DIRECT_CHANNEL)
        val sound = if (direct) {
            RingtoneManager.getActualDefaultRingtoneUri(context, RingtoneManager.TYPE_RINGTONE)
        } else {
            Settings.System.DEFAULT_RINGTONE_URI
        }
        val ringtone = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        // Android plays the sound, so silent mode, vibrate and Do Not Disturb are obeyed like for any call.
        manager.createNotificationChannels(
            listOf(
                NotificationChannel(ringingChannel, "Calls from Orvima", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "Rings about a task when you asked to be called"
                    setSound(sound, ringtone)
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0, 1000, 1000, 1000, 1000)
                    lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                },
                NotificationChannel(QUIET_CHANNEL, "Calls Orvima rings itself", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "Orvima plays the ringtone and vibrates"
                    setSound(null, null)
                    enableVibration(false)
                    lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                },
                NotificationChannel(HUSHED_CHANNEL, "Calls you have hushed", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "A ringing call after a volume key was pressed"
                    setSound(null, null)
                    enableVibration(false)
                },
                NotificationChannel(ACTIVE_CHANNEL, "Call in progress", NotificationManager.IMPORTANCE_LOW),
                NotificationChannel(REPORT_CHANNEL, "Reports you missed", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "The report from a call you declined or missed"
                    setSound(null, null)
                },
            ),
        )
    }

    private var ringingChannel = RINGING_CHANNEL

    private fun opens(context: Context, sound: Uri) = try {
        context.contentResolver.openAssetFileDescriptor(sound, "r")?.use { it.length != 0L } ?: false
    } catch (_: Exception) {
        false
    }

    // For Android 13 and later: a call notification needs no permission in an app that has told Telecom about
    // the call. The report left afterwards does, and the reply to the PC says so when it is missing.
    @SuppressLint("MissingPermission")
    private fun notify(app: Context, id: Int, notification: Notification, tag: String? = null) {
        makeChannels(app)
        try {
            NotificationManagerCompat.from(app).notify(tag, id, notification)
        } catch (_: Exception) {
        }
    }

    private fun orvima(app: Context) = Person.Builder()
        .setName("Orvima")
        .setIcon(IconCompat.createWithResource(app, R.drawable.orvima_mark))
        .setImportant(true)
        .build()

    private fun screen(app: Context, code: Int, action: String, report: TaskReport? = null): PendingIntent {
        val intent = Intent(app, CallActivity::class.java).setAction(action)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_USER_ACTION)
        if (report != null) {
            // Each report has its own address, or a second one would replace the first.
            intent.data = Uri.fromParts("orvima", report.callId, action)
            intent.putExtra(CallActivity.HEADLINE, report.headline).putExtra(CallActivity.TEXT, report.text)
        }
        return PendingIntent.getActivity(app, code, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun button(app: Context, code: Int, action: String) = PendingIntent.getBroadcast(
        app, code, Intent(app, CallButtons::class.java).setAction(action),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun ringing(app: Context, call: Call, channel: String): Notification {
        val open = screen(app, 1, CallActivity.OPEN)
        return NotificationCompat.Builder(app, channel)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Orvima")
            .setContentText(call.report.headline)
            .setStyle(
                NotificationCompat.CallStyle.forIncomingCall(
                    orvima(app), button(app, 2, CallButtons.DECLINE), screen(app, 3, CallActivity.ANSWER),
                ),
            )
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setContentIntent(open)
            .setFullScreenIntent(open, true)
            .setOngoing(true)
            .build()
            // Keeps ringing until the call is over, not just once.
            .apply { if (channel != HUSHED_CHANNEL && channel != QUIET_CHANNEL) flags = flags or Notification.FLAG_INSISTENT }
    }

    fun active(app: Context): Notification {
        makeChannels(app)
        return NotificationCompat.Builder(app, ACTIVE_CHANNEL)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Orvima")
            .setContentText(current?.report?.headline ?: "Call ended")
            .setStyle(NotificationCompat.CallStyle.forOngoingCall(orvima(app), button(app, 4, CallButtons.HANG_UP)))
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setContentIntent(screen(app, 1, CallActivity.OPEN))
            .setWhen(current?.answeredAt ?: System.currentTimeMillis())
            .setUsesChronometer(true)
            .setOngoing(true)
            .build()
    }

    private fun leaveReport(app: Context, call: Call, outcome: CallOutcome) {
        val missed = outcome == CallOutcome.MISSED
        val title = if (missed) "Missed call from Orvima" else "Orvima called"
        val report = call.report
        val locked = NotificationCompat.Builder(app, REPORT_CHANNEL)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(title)
            .setContentText(report.headline)
            .build()
        val notification = NotificationCompat.Builder(app, REPORT_CHANNEL)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle("$title: ${report.headline}")
            .setContentText(report.text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(report.text))
            .setCategory(if (missed) NotificationCompat.CATEGORY_MISSED_CALL else NotificationCompat.CATEGORY_STATUS)
            // On a lock screen that hides private things, only the headline shows.
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(locked)
            .setContentIntent(screen(app, 5, CallActivity.READ, report))
            .addAction(R.drawable.ic_replay, "Play it", screen(app, 6, CallActivity.PLAY, report))
            .setAutoCancel(true)
            .setGroup(REPORT_TAG)
            .build()
        notify(app, 0, notification, "$REPORT_TAG:${report.callId}")
        // Two or more are shown as one. Left to Android, a tap on that opens the app and drops every report;
        // this one opens the newest and leaves the rest.
        val together = NotificationCompat.Builder(app, REPORT_CHANNEL)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Reports from Orvima")
            .setContentIntent(screen(app, 5, CallActivity.READ, report))
            .setGroup(REPORT_TAG)
            .setGroupSummary(true)
            .setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .build()
        notify(app, REPORTS_ID, together)
    }

    fun reportRead(context: Context, callId: String) {
        val mine = "$REPORT_TAG:$callId"
        val shown = NotificationManagerCompat.from(context)
        shown.cancel(mine, 0)
        // Taking one away is not instant, so the one just read may still be listed.
        val left = shown.activeNotifications.any { it.tag?.startsWith("$REPORT_TAG:") == true && it.tag != mine }
        if (!left) shown.cancel(REPORTS_ID)
    }

    /** Whether Android will put a call over the lock screen. If not, it is a banner. */
    fun canFillScreen(context: Context): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE ||
            (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).canUseFullScreenIntent()
}

/** The Decline and Hang up buttons on a call notification. */
class CallButtons : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            DECLINE -> OrvimaCalls.decline(context)
            HANG_UP -> OrvimaCalls.hangUp(context)
        }
    }

    companion object {
        const val DECLINE = "in.orvima.daemon.CALL_DECLINE"
        const val HANG_UP = "in.orvima.daemon.CALL_HANG_UP"
    }
}
