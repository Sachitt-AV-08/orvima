package `in`.orvima.daemon

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.ConnectionRequest
import android.telecom.ConnectionService
import android.telecom.DisconnectCause
import android.telecom.PhoneAccountHandle
import android.telecom.TelecomManager

/** What Android's call system talks to. It never dials: calls only come in, from the owner's computer. */
class OrvimaCallService : ConnectionService() {
    override fun onCreateIncomingConnection(account: PhoneAccountHandle?, request: ConnectionRequest?): Connection {
        val call = OrvimaCalls.current?.takeIf { it.state.phase != CallPhase.ENDED }
            ?: return Connection.createCanceledConnection()
        return OrvimaConnection(applicationContext).also { call.connection = it }
    }

    override fun onCreateIncomingConnectionFailed(account: PhoneAccountHandle?, request: ConnectionRequest?) {
        OrvimaCalls.refusedByTelecom(this)
    }
}

class OrvimaConnection(private val context: Context) : Connection() {
    init {
        connectionProperties = PROPERTY_SELF_MANAGED
        audioModeIsVoip = true
        setAddress(Uri.fromParts("orvima", "computer", null), TelecomManager.PRESENTATION_ALLOWED)
        setCallerDisplayName("Orvima", TelecomManager.PRESENTATION_ALLOWED)
        setRinging()
    }

    override fun onShowIncomingCallUi() = OrvimaCalls.showRinging(context)
    override fun onAnswer() = OrvimaCalls.answer(context)
    override fun onAnswer(videoState: Int) = OrvimaCalls.answer(context)
    override fun onReject() = OrvimaCalls.decline(context)
    override fun onAbort() = OrvimaCalls.refusedByTelecom(context)
    override fun onDisconnect() = OrvimaCalls.hangUp(context)
    override fun onSilence() = OrvimaCalls.hush(context)

    @Suppress("OVERRIDE_DEPRECATION")
    override fun onCallAudioStateChanged(state: CallAudioState) {
        @Suppress("DEPRECATION")
        val elsewhere = state.supportedRouteMask and CallAudioState.ROUTE_SPEAKER.inv()
        OrvimaCalls.soundMoved(state.route == CallAudioState.ROUTE_SPEAKER, canSwitch = elsewhere != 0)
    }

    @Suppress("DEPRECATION")
    fun speaker(on: Boolean) =
        setAudioRoute(if (on) CallAudioState.ROUTE_SPEAKER else CallAudioState.ROUTE_WIRED_OR_EARPIECE)

    fun over(outcome: CallOutcome?) {
        val cause = when (outcome) {
            CallOutcome.DECLINED -> DisconnectCause.REJECTED
            CallOutcome.MISSED -> DisconnectCause.MISSED
            CallOutcome.CANCELLED -> DisconnectCause.REMOTE
            else -> DisconnectCause.LOCAL
        }
        setDisconnected(DisconnectCause(cause))
        destroy()
    }
}

/** Keeps an answered call going when its screen is left. Android asks for this. */
class OngoingCallService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val notification = OrvimaCalls.active(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(OrvimaCalls.ACTIVE_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL)
        } else {
            startForeground(OrvimaCalls.ACTIVE_ID, notification)
        }
        running = this
        // Hung up before Android got round to starting this.
        if (OrvimaCalls.current?.state?.phase != CallPhase.ACTIVE) stop()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        running = null
        super.onDestroy()
    }

    companion object {
        private var running: OngoingCallService? = null

        fun stop() {
            running?.stopForeground(STOP_FOREGROUND_REMOVE)
            running?.stopSelf()
            running = null
        }
    }
}
