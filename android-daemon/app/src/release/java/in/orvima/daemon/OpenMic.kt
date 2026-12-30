package `in`.orvima.daemon

import android.content.Context

/** What a meeting hears: always the phone's own microphone. */
@Suppress("UNUSED_PARAMETER")
fun openMic(context: Context): SoundSource = PhoneMic()
