package `in`.orvima.daemon

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import kotlin.concurrent.thread

/**
 * Plays on with Orvima closed, and shows on the lock screen and in the notification with the phone's own buttons. The
 * player is Android's open-source Media3 (Apache 2.0). Everything here is on the main thread.
 */
@OptIn(UnstableApi::class)
class MusicService : MediaSessionService() {
    private var session: MediaSession? = null

    override fun onCreate() {
        super.onCreate()
        val web = DefaultHttpDataSource.Factory().setUserAgent(Music.AGENT).setAllowCrossProtocolRedirects(true).setConnectTimeoutMs(10_000)
        // The sun dances to what goes to the speaker.
        val heard = object : DefaultRenderersFactory(this) {
            override fun buildAudioSink(context: Context, enableFloatOutput: Boolean, enableAudioTrackPlaybackParams: Boolean): AudioSink =
                DefaultAudioSink.Builder(context).setEnableAudioTrackPlaybackParams(enableAudioTrackPlaybackParams).setAudioProcessors(arrayOf(Beat.tee())).build()
        }
        val made = ExoPlayer.Builder(this, heard).setMediaSourceFactory(DefaultMediaSourceFactory(DefaultDataSource.Factory(this, web)))
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(), true)
            .setHandleAudioBecomingNoisy(true) // the earphones were pulled out
            .setWakeMode(C.WAKE_MODE_NETWORK).build()
        made.addListener(object : Player.Listener {
            override fun onEvents(player: Player, events: Player.Events) {
                watchers.toList().forEach { it() }
            }

            override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                failures = 0.takeIf { reason != Player.MEDIA_ITEM_TRANSITION_REASON_SEEK } ?: failures
                now?.let { song -> thread {
                    Music.remember(this@MusicService, song)
                    Music.played(song)
                } }
            }

            // A station can be off the air. The next one is tried, but not all of them.
            override fun onPlayerError(error: PlaybackException) {
                if (++failures > 3 || !made.hasNextMediaItem()) return
                made.seekToNextMediaItem()
                made.prepare()
                made.play()
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                if (isPlaying) failures = 0
                SystemClock.uptimeMillis().let { if (isPlaying) Beat.now.goOn(it) else Beat.now.hold(it) }
            }
        })
        player = made
        val open = PendingIntent.getActivity(this, 61, Intent(this, MusicActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        session = MediaSession.Builder(this, made).setSessionActivity(open).build().also { addSession(it) }
        waiting?.invoke(made)
        waiting = null
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo) = session

    /** Orvima was swiped away. Music that plays goes on; a paused player has no reason to stay. */
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (player?.isPlaying != true) stopSelf()
    }

    override fun onDestroy() {
        session?.release()
        session = null
        player?.release()
        player = null
        queue = emptyList()
        watchers.toList().forEach { it() }
        super.onDestroy()
    }

    companion object {
        var player: Player? = null
            private set
        private var waiting: ((Player) -> Unit)? = null
        private var failures = 0
        private var queue: List<Song> = emptyList()

        /** Told whenever something about the playing changes. */
        val watchers = mutableSetOf<() -> Unit>()

        val now: Song? get() = player?.currentMediaItem?.mediaId?.let { id -> queue.firstOrNull { it.id == id } }

        /** What is on now and what comes after it. */
        val coming: List<Song> get() = now?.let { queue.drop(queue.indexOf(it)) }.orEmpty()

        /** Something went wrong and it isn't trying any more. */
        val broken get() = player?.playerError != null

        fun play(context: Context, songs: List<Song>, from: Int) {
            if (songs.isEmpty()) return
            // Android passes the list between processes, so it must not be endless.
            val first = (from - 50).coerceAtLeast(0)
            val some = songs.drop(first).take(150)
            val start = { p: Player ->
                failures = 0
                queue = some
                p.volume = 1f
                p.setMediaItems(some.map { it.item() }, from - first, C.TIME_UNSET)
                p.prepare()
                p.play()
            }
            val there = player
            if (there != null) return start(there)
            waiting = start
            context.startService(Intent(context, MusicService::class.java))
        }

        private fun Song.item() = MediaItem.Builder().setMediaId(id).setUri(url).setMediaMetadata(
            MediaMetadata.Builder().setTitle(title).setArtist(by.ifEmpty { from }).apply { if (art.isNotEmpty()) setArtworkUri(Uri.parse(art)) }.build(),
        ).build()

        /** While Orvima speaks, the music steps back. */
        fun quieter(yes: Boolean) {
            player?.volume = if (yes) .18f else 1f
        }
    }
}
