package `in`.orvima.daemon

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaDataSource
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import kotlin.concurrent.thread

/** Where 20 ms pieces of sound come from. */
interface SoundSource {
    /** Something to show when this is not the microphone. */
    val practice: String? get() = null

    /** Fills [frame]. False: there will be no more, because the microphone was lost. */
    fun read(frame: ShortArray): Boolean
    fun close()
}

/** The phone's microphone, or an exception when another app holds it. */
@SuppressLint("MissingPermission") // asked for on the meeting screen, just before
class PhoneMic : SoundSource {
    private val recorder: AudioRecord
    private val helpers = mutableListOf<android.media.audiofx.AudioEffect>()
    private var reads = 0

    init {
        val least = AudioRecord.getMinBufferSize(NILA_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        recorder = AudioRecord(
            MediaRecorder.AudioSource.MIC, NILA_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
            maxOf(least, NILA_RATE), // half a second
        )
        check(recorder.state == AudioRecord.STATE_INITIALIZED) { "no microphone" }
        if (AutomaticGainControl.isAvailable()) AutomaticGainControl.create(recorder.audioSessionId)?.let { helpers.add(it.apply { enabled = true }) }
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(recorder.audioSessionId)?.let { helpers.add(it.apply { enabled = true }) }
        recorder.startRecording()
        if (recorder.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
            close()
            error("the microphone did not start")
        }
    }

    override fun read(frame: ShortArray): Boolean {
        var got = 0
        while (got < frame.size) {
            val n = recorder.read(frame, got, frame.size - got)
            if (n <= 0) return false
            got += n
        }
        // Android gives an app only silence while another one, or a phone call, has the microphone.
        val asked = ++reads % 50 == 0 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
        return !(asked && recorder.activeRecordingConfiguration?.isClientSilenced == true)
    }

    override fun close() {
        helpers.forEach { it.release() }
        recorder.release()
    }
}

/** Plays Nila's voice files. */
private class PhoneMouth : NilaMouth {
    private var player: MediaPlayer? = null

    @Synchronized
    override fun play(wav: ByteArray, over: () -> Unit) {
        stop()
        val fresh = MediaPlayer()
        player = fresh
        try {
            fresh.setAudioAttributes(
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build(),
            )
            fresh.setDataSource(object : MediaDataSource() {
                override fun getSize() = wav.size.toLong()
                override fun close() {}
                override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
                    if (position >= wav.size) return -1
                    val n = minOf(size, wav.size - position.toInt())
                    wav.copyInto(buffer, offset, position.toInt(), position.toInt() + n)
                    return n
                }
            })
            fresh.setOnCompletionListener { over() }
            fresh.setOnErrorListener { _, _, _ -> over(); true }
            fresh.prepare()
            fresh.start()
        } catch (_: Exception) {
            stop()
            over()
        }
    }

    @Synchronized
    override fun stop() {
        player?.release()
        player = null
    }
}

/** The meeting that is open on this phone, its microphone and its voice. The screen comes and goes; this stays. */
object Nila {
    private const val PREFS = "orvima_daemon"
    private const val OPEN = "nila_meeting"
    const val LEFT = "Nila stopped listening when you left this screen. Allow Orvima's notifications, and Nila can go on with the screen off."

    private val main = Handler(Looper.getMainLooper())
    private var ears: Thread? = null

    @Volatile
    private var listen = 0

    var session: NilaSession? = null
        private set
    private var linkedTo = ""

    /** The meeting screen, when it is open. Called on the main thread. */
    var onChange: (() -> Unit)? = null

    /** Set in a test build that hears a sound file instead of the microphone. */
    @Volatile
    var practice: String? = null
        private set

    private val drawSoon = Runnable { onChange?.invoke() }

    private fun changed() {
        main.removeCallbacks(drawSoon)
        main.post(drawSoon)
    }

    /** The way to the linked computer. Null when none is linked: then nothing is asked of anybody. */
    fun connect(context: Context): NilaSession? {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val laptop = if (Laptop.linked(context)) Laptop.client(context) else null
        val base = if (laptop != null) Laptop.base(context) else pcAddress(prefs.getString("server_url", "").orEmpty())
        val key = if (laptop != null) Laptop.key(context) else prefs.getString("api_key", "").orEmpty().trim()
        val to = "$base $key"
        if (session != null && to == linkedTo) return session
        stopListening()
        session?.close()
        linkedTo = to
        session = base?.let { NilaSession(NilaLinkHttp(it, key, laptop), PhoneMouth(), changed = ::changed) }
        return session
    }

    fun openOne(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(OPEN, "").orEmpty()

    /** Kept, so that the meeting is found again when Android has closed the app. */
    fun remember(context: Context, meeting: NilaMeeting?) {
        val id = meeting?.takeIf { !it.ended }?.id.orEmpty()
        if (id != openOne(context)) context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(OPEN, id).apply()
    }

    fun mayHear(context: Context) = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** Whether Nila can go on with the screen off. Only when a notification can say so the whole time. */
    fun mayStay(context: Context): Boolean {
        val notices = NotificationManagerCompat.from(context)
        val channel = notices.getNotificationChannel(NilaService.CHANNEL)
        return notices.areNotificationsEnabled() && channel?.importance != NotificationManager.IMPORTANCE_NONE
    }

    /** Call this only while the screen is open and the permission is there. */
    fun startListening(context: Context) {
        val s = session ?: return
        val app = context.applicationContext
        if (s.micOn || !mayHear(app) || s.meeting?.ended != false) return
        val me = ++listen
        s.micOn()
        if (mayStay(app)) NilaService.start(app)
        val before = ears
        ears = thread(name = "nila-ear") {
            before?.join(1000)
            var source: SoundSource? = null
            try {
                source = openMic(app)
                practice = source.practice
                while (listen == me) {
                    val frame = ShortArray(NILA_FRAME) // the cutter keeps it
                    if (!source.read(frame)) {
                        lost(me)
                        break
                    }
                    s.ear(frame, covered = OrvimaCalls.current != null)
                    if (s.hearing != heard) {
                        heard = s.hearing
                        changed()
                    }
                }
            } catch (_: RuntimeException) {
                lost(me)
            } finally {
                source?.close()
            }
        }
    }

    private var heard = false

    private fun lost(me: Int) = main.post {
        if (listen != me) return@post
        stopListening()
        session?.tell(Trouble.MIC_LOST, "Another app or a phone call is using the microphone. Try again when it is done.")
    }

    fun stopListening(why: String? = null) {
        listen++
        NilaService.stop()
        val s = session ?: return
        val was = s.micOn
        s.micOff()
        if (was && why != null) s.tell(Trouble.LEFT, why)
        if (!seen) s.watch(false)
    }

    private var seen = false

    fun screenSeen() {
        seen = true
        session?.watch(true)
    }

    /** The meeting screen is no longer seen. */
    fun screenLeft() {
        seen = false
        if (NilaService.staying) return
        stopListening(LEFT)
    }
}

/** Keeps the microphone open with the screen off, and says so the whole time. */
class NilaService : Service() {
    private var awake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) {
            Nila.stopListening()
            return START_NOT_STICKY
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                startForeground(ID, notice(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
            } else {
                startForeground(ID, notice(this))
            }
        } catch (_: RuntimeException) { // Android says no: then Nila listens only while the screen is open
            staying = false
            stopSelf()
            return START_NOT_STICKY
        }
        running = this
        if (!staying) return START_NOT_STICKY.also { over() } // switched off before Android got here
        if (awake == null) {
            awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "orvima:nila")
                .apply { acquire(LONGEST) }
        }
        return START_NOT_STICKY
    }

    /** The app was swiped away. That should end the listening too. */
    override fun onTaskRemoved(rootIntent: Intent?) = Nila.stopListening()

    private fun over() {
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
        running = null
    }

    override fun onDestroy() {
        awake?.takeIf { it.isHeld }?.release()
        running = null
        if (staying) Nila.stopListening()
        super.onDestroy()
    }

    companion object {
        const val CHANNEL = "nila_listening"
        private const val ID = 4207
        private const val STOP = "in.orvima.daemon.NILA_STOP"
        private const val LONGEST = 6 * 60 * 60 * 1000L
        private var running: NilaService? = null

        /** Whether Nila goes on when the screen is left. */
        @Volatile
        var staying = false
            private set

        fun start(context: Context) {
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CHANNEL, "Nila is listening", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "Shown the whole time the microphone is on in a meeting"
                },
            )
            staying = true
            try {
                context.startForegroundService(Intent(context, NilaService::class.java))
            } catch (_: IllegalStateException) {
                staying = false
            }
        }

        fun stop() {
            staying = false
            running?.over()
        }

        private fun notice(context: Context) = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_moon)
            .setColor(0xFF0A6B72.toInt())
            .setContentTitle("Nila is listening")
            .setContentText("The microphone is on for your meeting")
            .setOngoing(true)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setContentIntent(
                PendingIntent.getActivity(
                    context, 0, Intent(context, MeetingActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                ),
            )
            .addAction(
                0, "Turn the microphone off",
                PendingIntent.getService(
                    context, 1, Intent(context, NilaService::class.java).setAction(STOP),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                ),
            )
            .build()
    }
}
