package `in`.orvima.daemon

import android.content.Context

enum class VoiceOrbState {
    IDLE,
    LISTENING,
    THINKING,
    SPEAKING,
}

/** The same sun, large, for talking. */
class VoiceOrbView(context: Context) : SunBall(context) {
    var orbState: VoiceOrbState = VoiceOrbState.IDLE
        set(value) {
            field = value
            mood = when (value) {
                VoiceOrbState.LISTENING -> SunMood.LISTENING
                VoiceOrbState.THINKING -> SunMood.WORKING
                else -> SunMood.IDLE
            }
        }

    init {
        speaking = { orbState == VoiceOrbState.SPEAKING }
        contentDescription = "Tap to talk"
    }
}
