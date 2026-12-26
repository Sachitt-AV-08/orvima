package `in`.orvima.daemon

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.text.TextUtils
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.BaseAdapter
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.SeekBar
import android.widget.TextView
import androidx.media3.common.Player
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.Executors
import kotlin.concurrent.thread
import kotlin.math.sin

/** Pictures of songs, small ones kept. */
private object Art {
    private val http = OkHttpClient()
    private val hands = Executors.newFixedThreadPool(3)
    private val main = Handler(Looper.getMainLooper())
    private val kept = object : LruCache<String, Bitmap>(24 * 1024) {
        override fun sizeOf(key: String, value: Bitmap) = value.byteCount / 1024
    }

    /** [then] gets the picture on the main thread, at once if it is here already, and nothing if there is none. */
    fun get(url: String, size: Int, then: (Bitmap) -> Unit) {
        if (url.isEmpty()) return
        val name = "$size $url"
        kept.get(name)?.let { return then(it) }
        hands.execute {
            val bitmap = try {
                http.newCall(Request.Builder().url(url).header("User-Agent", Music.AGENT).build()).execute().use { answer ->
                    val raw = answer.body?.takeIf { answer.isSuccessful && it.contentLength() < 6_000_000 }?.bytes() ?: return@execute
                    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                    BitmapFactory.decodeByteArray(raw, 0, raw.size, bounds)
                    var part = 1
                    while (minOf(bounds.outWidth, bounds.outHeight) / (part * 2) >= size) part *= 2
                    BitmapFactory.decodeByteArray(raw, 0, raw.size, BitmapFactory.Options().apply { inSampleSize = part })
                } ?: return@execute
            } catch (_: Exception) {
                return@execute
            } catch (_: OutOfMemoryError) {
                return@execute
            }
            kept.put(name, bitmap)
            main.post { then(bitmap) }
        }
    }
}

/** The song as Orvima's sun: its picture is the disc, the ring round it is how far it has come. Without a picture it is the sun itself. */
class SongSun(context: Context, private val large: Boolean) : View(context) {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val glow = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private var picture: Bitmap? = null
    private var turned = 0f
    private var before = 0L
    private var shownFor = ""
    var going = false
        set(value) {
            if (field == value) return
            field = value
            before = 0L
            invalidate()
        }

    /** From 0 to 1, or below 0 for live radio. */
    var part = -1f
        set(value) {
            field = value
            if (!going) invalidate()
        }

    fun show(song: Song?) {
        val id = song?.id.orEmpty()
        if (id == shownFor) return
        shownFor = id
        picture = null
        paint()
        if (song != null) Art.get(song.art, if (large) 480 else 120) {
            if (shownFor != id) return@get
            picture = it
            paint()
            if (large) Arrive.pop(this, .92f)
        }
    }

    private fun radius() = width * if (large) .36f else .5f

    private fun paint() {
        if (width == 0) return
        val c = width / 2f
        val r = radius()
        val image = picture
        fill.shader = if (image == null) {
            LinearGradient(0f, c - r, 0f, c + r, intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")), null, Shader.TileMode.CLAMP)
        } else {
            BitmapShader(image, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP).apply {
                val scale = 2 * r / minOf(image.width, image.height)
                setLocalMatrix(Matrix().apply {
                    setScale(scale, scale)
                    postTranslate(c - image.width * scale / 2, c - image.height * scale / 2)
                })
            }
        }
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        val c = w / 2f
        glow.shader = RadialGradient(c, c, c, intArrayOf(Color.parseColor("#99FF9A4D"), Color.parseColor("#33FF8A3D"), Color.TRANSPARENT), floatArrayOf(.68f, .82f, 1f), Shader.TileMode.CLAMP)
        paint()
    }

    override fun onDraw(canvas: Canvas) {
        val c = width / 2f
        val r = radius()
        val moving = going && Movement.on(context)
        val now = SystemClock.uptimeMillis()
        if (moving) {
            if (before != 0L) turned = (turned + (now - before).coerceAtMost(60) * .012f) % 360f
            before = now
        }
        if (large) {
            val breath = if (moving) 1f + .025f * sin(now % 6283 / 1000f * 2f) else 1f
            canvas.save()
            canvas.scale(breath, breath, c, c)
            canvas.drawCircle(c, c, c, glow)
            canvas.restore()
        }
        canvas.save()
        if (picture != null && large) canvas.rotate(turned, c, c)
        canvas.drawCircle(c, c, r, fill)
        canvas.restore()
        if (large) {
            val out = r + width * .035f
            ring.strokeWidth = width * .012f
            ring.color = OrvimaColors.HAIRLINE_STRONG
            canvas.drawCircle(c, c, out, ring)
            ring.color = OrvimaColors.SUN
            if (part >= 0f) canvas.drawArc(c - out, c - out, c + out, c + out, -90f, 360f * part.coerceIn(0f, 1f), false, ring)
            else if (going) canvas.drawArc(c - out, c - out, c + out, c + out, if (moving) now % 6000 * .06f else -90f, 70f, false, ring) // live: no end to come to
        }
        if (moving && large) postInvalidateOnAnimation()
    }
}

/** Orvima's music: songs from Audius, live radio, and the person's own, in the same glass as the rest. */
class MusicActivity : Activity(), UnderSky {
    override var sky: Sky? = null
        private set
    private val main = Handler(Looper.getMainLooper())
    private val places = listOf(FOR_YOU) + Music.radios.map { "$it radio" } + listOf(MINE, LIKED)
    private var place = ""
    private var songs: List<Song> = emptyList()
    private var likes: Set<String> = emptySet()
    private var turn = 0
    private val chips = mutableMapOf<String, TextView>()
    private lateinit var page: LinearLayout
    private lateinit var playing: LinearLayout
    private lateinit var search: EditText
    private lateinit var told: TextView
    private lateinit var list: ListView
    private lateinit var again: TextView
    private lateinit var empty: LinearLayout
    private lateinit var mini: LinearLayout
    private lateinit var miniSun: SongSun
    private lateinit var miniTitle: TextView
    private lateinit var miniBy: TextView
    private lateinit var miniPlay: VectorIconView
    private lateinit var bigSun: SongSun
    private lateinit var bigTitle: TextView
    private lateinit var bigBy: TextView
    private lateinit var bigPlay: VectorIconView
    private lateinit var bigHeart: VectorIconView
    private lateinit var bar: SeekBar
    private lateinit var gone: TextView
    private lateinit var whole: TextView
    private var dragging = false
    private val watch: () -> Unit = { main.post { show() } }
    private val tick = object : Runnable {
        override fun run() {
            progress()
            main.postDelayed(this, 500)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        OrvimaColors.use(isEvening())
        sky = Sky(this, isEvening()).apply { set(.45f, sunUp = false) }
        Arrive.quietly(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        page = library()
        playing = nowPlaying().apply { visibility = View.GONE }
        val root = FrameLayout(this).apply {
            background = sky!!.drawable
            addView(page)
            addView(playing)
            setOnApplyWindowInsetsListener { v, insets ->
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                    v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                } else {
                    @Suppress("DEPRECATION")
                    v.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
                }
                insets
            }
            viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        }
        setContentView(root)
        go(savedInstanceState?.getString(PLACE) ?: intent.getStringExtra(PLACE).orEmpty().ifEmpty { FOR_YOU })
        if (savedInstanceState?.getBoolean("open") == true) open(true)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(PLACE, place)
        outState.putBoolean("open", playing.visibility == View.VISIBLE)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(PLACE)?.takeIf { it.isNotEmpty() }?.let { go(it) }
    }

    override fun onStart() {
        super.onStart()
        OrvimaAccessibilityService.screenOpened()
        MusicService.watchers += watch
        show()
        main.post(tick)
    }

    override fun onStop() {
        super.onStop()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
        MusicService.watchers -= watch
        main.removeCallbacks(tick)
        bigSun.going = false
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (playing.visibility == View.VISIBLE) open(false) else @Suppress("DEPRECATION") super.onBackPressed()
    }

    // ------------------------------------------------------------- pieces --

    private fun words(size: Float, weight: Int, color: Int, lines: Int = 1) = TextView(this).apply {
        textSize = size
        typeface = face(weight)
        setTextColor(color)
        maxLines = lines
        ellipsize = TextUtils.TruncateAt.END
    }

    private fun round(icon: String, about: String, size: Float = 48f, press: () -> Unit): Pair<FrameLayout, VectorIconView> {
        val sign = VectorIconView(this, icon, OrvimaColors.TEXT)
        val box = FrameLayout(this).apply {
            contentDescription = about
            isClickable = true
            isFocusable = true
            addView(sign, FrameLayout.LayoutParams(dp(size * .46f), dp(size * .46f), Gravity.CENTER))
            setOnClickListener {
                Arrive.pop(sign, .7f)
                press()
            }
        }
        return box to sign
    }

    private fun library() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(14f), dp(8f), dp(14f), dp(10f))
        val (back) = round("back", "Back") { finish() }
        back.background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
        addView(LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(back, LinearLayout.LayoutParams(dp(48f), dp(48f)))
            addView(words(30f, 500, OrvimaColors.TEXT).apply {
                text = "Music"
                letterSpacing = -.03f
                setPadding(dp(14f), 0, 0, 0)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
            })
        })
        search = EditText(context).apply {
            hint = "Songs, artists or a mood"
            textSize = 17f
            typeface = face(400)
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            setTextColor(OrvimaColors.TEXT)
            setHintTextColor(OrvimaColors.TEXT_2)
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 26f)
            setPadding(dp(20f), 0, dp(20f), 0)
            setOnEditorActionListener { _, _, _ ->
                val what = text.toString().trim()
                if (what.isNotEmpty()) {
                    (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(windowToken, 0)
                    clearFocus()
                    go("$FIND$what")
                }
                true
            }
        }
        addView(search, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(52f)).apply { topMargin = dp(12f) })
        addView(HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            addView(LinearLayout(context).apply {
                for (name in places) {
                    val chip = words(16f, 500, OrvimaColors.TEXT).apply {
                        text = name
                        gravity = Gravity.CENTER
                        setPadding(dp(18f), 0, dp(18f), 0)
                        setOnClickListener {
                            Arrive.pop(this, .9f)
                            search.setText("")
                            go(name)
                        }
                    }
                    chips[name] = chip
                    addView(chip, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(44f)).apply { rightMargin = dp(8f) })
                }
            })
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12f) })

        told = words(17f, 400, OrvimaColors.TEXT_2, 6).apply { gravity = Gravity.CENTER }
        again = words(16f, 600, OrvimaColors.ON_KEY).apply {
            gravity = Gravity.CENTER
            background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
            setPadding(dp(24f), 0, dp(24f), 0)
        }
        empty = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(26f), 0, dp(26f), 0)
            addView(told)
            addView(again, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(50f)).apply { topMargin = dp(18f) })
        }
        list = ListView(context).apply {
            divider = null
            isVerticalScrollBarEnabled = false
            clipToPadding = false
            setPadding(0, dp(6f), 0, dp(6f))
            setSelector(android.R.color.transparent)
            adapter = rows
            setOnItemClickListener { _, _, at, _ ->
                if (at < songs.size) {
                    MusicService.play(this@MusicActivity, songs, at)
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2) // for the buttons on the lock screen
                    }
                } else elsewhere(at - songs.size)
            }
        }
        addView(FrameLayout(context).apply {
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 26f)
            clipToOutline = false
            addView(empty)
            addView(list)
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f).apply { topMargin = dp(12f) })

        // What is on now.
        miniSun = SongSun(context, large = false)
        miniTitle = words(16f, 600, OrvimaColors.TEXT)
        miniBy = words(14f, 400, OrvimaColors.TEXT_2)
        val (hold, sign) = round("play", "Play or pause") { toggle() }
        miniPlay = sign
        val (skip) = round("skip", "Next") { MusicService.player?.seekToNextMediaItem() }
        mini = LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE, OrvimaColors.HAIRLINE_STRONG, 30f)
            setPadding(dp(10f), dp(8f), dp(6f), dp(8f))
            visibility = View.GONE
            contentDescription = "What is playing"
            addView(miniSun, LinearLayout.LayoutParams(dp(46f), dp(46f)))
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(12f), 0, dp(6f), 0)
                addView(miniTitle)
                addView(miniBy)
            }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(hold, LinearLayout.LayoutParams(dp(48f), dp(48f)))
            addView(skip, LinearLayout.LayoutParams(dp(48f), dp(48f)))
            setOnClickListener { open(true) }
        }
        addView(mini, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(10f) })
    }

    private fun nowPlaying() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        setPadding(dp(22f), dp(8f), dp(22f), dp(18f))
        isClickable = true
        val (down) = round("down", "Back to the list") { open(false) }
        down.background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
        val (like, heart) = round("heart", "Like") {
            MusicService.now?.let { Music.like(this@MusicActivity, it) }
            show()
            if (place == LIKED) go(LIKED)
        }
        like.background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
        bigHeart = heart
        addView(LinearLayout(context).apply {
            addView(down, LinearLayout.LayoutParams(dp(48f), dp(48f)))
            addView(View(context), LinearLayout.LayoutParams(0, 1, 1f))
            addView(like, LinearLayout.LayoutParams(dp(48f), dp(48f)))
        })
        bigSun = SongSun(context, large = true)
        addView(FrameLayout(context).apply {
            val side = minOf(resources.displayMetrics.widthPixels - dp(20f), (resources.displayMetrics.heightPixels * .46f).toInt())
            addView(bigSun, FrameLayout.LayoutParams(side, side, Gravity.CENTER))
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        bigTitle = words(26f, 500, OrvimaColors.TEXT, 2).apply {
            gravity = Gravity.CENTER
            letterSpacing = -.02f
        }
        bigBy = words(17f, 400, OrvimaColors.TEXT_2).apply { gravity = Gravity.CENTER }
        addView(bigTitle)
        addView(bigBy, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(4f) })
        bar = SeekBar(context).apply {
            max = 1000
            contentDescription = "Place in the song"
            progressTintList = android.content.res.ColorStateList.valueOf(OrvimaColors.SUN)
            thumbTintList = android.content.res.ColorStateList.valueOf(OrvimaColors.SUN)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(bar: SeekBar, value: Int, byPerson: Boolean) {
                    if (byPerson) gone.text = Music.time(((MusicService.now?.seconds ?: 0) * value / 1000))
                }

                override fun onStartTrackingTouch(bar: SeekBar) {
                    dragging = true
                }

                override fun onStopTrackingTouch(bar: SeekBar) {
                    dragging = false
                    MusicService.now?.let { MusicService.player?.seekTo(it.seconds * 1000L * bar.progress / 1000) }
                }
            })
        }
        addView(bar, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48f)).apply { topMargin = dp(12f) })
        gone = words(14f, 500, OrvimaColors.TEXT_2)
        whole = words(14f, 500, OrvimaColors.TEXT_2)
        addView(LinearLayout(context).apply {
            setPadding(dp(14f), 0, dp(14f), 0)
            addView(gone, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(whole)
        })
        val (before) = round("before", "Previous", 64f) { MusicService.player?.seekToPrevious() }
        val (play, sign) = round("play", "Play or pause", 82f) { toggle() }
        val (skip) = round("skip", "Next", 64f) { MusicService.player?.seekToNextMediaItem() }
        play.background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
        sign.iconColor = OrvimaColors.ON_KEY
        bigPlay = sign
        addView(LinearLayout(context).apply {
            gravity = Gravity.CENTER
            addView(before, LinearLayout.LayoutParams(dp(64f), dp(64f)))
            addView(play, LinearLayout.LayoutParams(dp(82f), dp(82f)).apply { setMargins(dp(22f), 0, dp(22f), 0) })
            addView(skip, LinearLayout.LayoutParams(dp(64f), dp(64f)))
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(14f) })
    }

    // --------------------------------------------------------------- list --

    private class Row(val art: SongSun, val title: TextView, val by: TextView, val heart: VectorIconView, val press: FrameLayout)

    private val rows = object : BaseAdapter() {
        /** After a search there are two more: the same words where nearly every famous song is. */
        override fun getCount() = songs.size + if (place.startsWith(FIND)) 2 else 0
        override fun getItem(at: Int) = songs.getOrNull(at)
        override fun getItemId(at: Int) = at.toLong()

        override fun getView(at: Int, old: View?, parent: ViewGroup): View {
            val view = old ?: made()
            val row = view.tag as Row
            val song = songs.getOrNull(at)
            row.press.visibility = if (song == null) View.INVISIBLE else View.VISIBLE
            row.art.show(song)
            if (song == null) {
                row.title.text = if (at == songs.size) "Look on YouTube" else "Look on Spotify"
                row.title.setTextColor(OrvimaColors.TEXT)
                row.by.text = "“${place.removePrefix(FIND)}”"
                return view
            }
            row.title.text = song.title
            row.title.setTextColor(if (MusicService.now?.id == song.id) OrvimaColors.ACCENT else OrvimaColors.TEXT)
            row.by.text = listOf(song.by, if (song.live) "Live" else Music.time(song.seconds)).filter { it.isNotBlank() }.joinToString("  ·  ")
            val liked = song.id in likes
            row.heart.kind = if (liked) "hearton" else "heart"
            row.heart.iconColor = if (liked) OrvimaColors.SUN else OrvimaColors.TEXT_2
            row.press.contentDescription = if (liked) "Liked. Press to take it back" else "Like ${song.title}"
            row.press.setOnClickListener {
                Music.like(this@MusicActivity, song)
                Arrive.pop(row.heart, .5f)
                show()
            }
            return view
        }

        private fun made(): View {
            val art = SongSun(this@MusicActivity, large = false)
            val title = words(17f, 500, OrvimaColors.TEXT)
            val by = words(14f, 400, OrvimaColors.TEXT_2)
            val heart = VectorIconView(this@MusicActivity, "heart", OrvimaColors.TEXT_2)
            val press = FrameLayout(this@MusicActivity).apply { addView(heart, FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER)) }
            return LinearLayout(this@MusicActivity).apply {
                gravity = Gravity.CENTER_VERTICAL
                descendantFocusability = ViewGroup.FOCUS_BLOCK_DESCENDANTS
                setPadding(dp(14f), dp(8f), dp(6f), dp(8f))
                addView(art, LinearLayout.LayoutParams(dp(50f), dp(50f)))
                addView(LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(14f), 0, dp(6f), 0)
                    addView(title)
                    addView(by)
                }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
                addView(press, LinearLayout.LayoutParams(dp(48f), dp(48f)))
                tag = Row(art, title, by, heart, press)
            }
        }
    }

    /** What isn't in the library is a search away, in the app that has it. */
    private fun elsewhere(which: Int) {
        val words = java.net.URLEncoder.encode(place.removePrefix(FIND), "UTF-8").replace("+", "%20")
        MusicService.player?.pause()
        Leaving.by(this) { Apps.link(this, if (which == 0) "https://www.youtube.com/results?search_query=$words" else "https://open.spotify.com/search/$words") }
    }

    private fun go(to: String) {
        place = to
        val now = ++turn
        chips.forEach { (name, chip) ->
            val on = name == to
            chip.setTextColor(if (on) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
            chip.background = roundedBox(if (on) OrvimaColors.KEY else OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f)
        }
        songs = emptyList()
        rows.notifyDataSetChanged()
        list.visibility = View.GONE
        empty.visibility = View.VISIBLE
        tell("Looking for music…")
        if (to == MINE && !mayRead()) {
            tell("Your own songs stay on this phone. Android asks once whether Orvima may see them.", "Show my songs") { requestPermissions(arrayOf(READ), 1) }
            return
        }
        thread {
            var found = emptyList<Song>()
            var trouble = false
            try {
                found = when {
                    to == LIKED -> Music.liked(this)
                    to == MINE -> Music.mine(this)
                    to.endsWith(" radio") && to in places -> Music.radio(to.removeSuffix(" radio"))
                    to.startsWith(FIND) -> Music.search(to.removePrefix(FIND))
                    else -> Music.trending()
                }
            } catch (_: Exception) {
                trouble = true
            }
            main.post {
                if (turn != now || isFinishing) return@post
                songs = found
                rows.notifyDataSetChanged()
                list.setSelection(0)
                list.visibility = if (rows.count > 0 && !trouble) View.VISIBLE else View.GONE
                when {
                    trouble -> tell("I couldn't reach the music just now. Check the internet.", "Try again") { go(to) }
                    found.isEmpty() -> tell(
                        when (to) {
                            LIKED -> "Songs you like show up here. Press the heart next to one."
                            MINE -> "There are no songs saved on this phone."
                            else -> "Nothing found."
                        },
                    )
                }
                empty.visibility = if (list.visibility == View.VISIBLE) View.GONE else View.VISIBLE
                if (list.visibility == View.VISIBLE) list.post { Arrive.row(list, 0f, 18f) }
            }
        }
    }

    private fun tell(text: String, button: String = "", press: () -> Unit = {}) {
        told.text = text
        again.text = button
        again.visibility = if (button.isEmpty()) View.GONE else View.VISIBLE
        again.setOnClickListener { press() }
    }

    private fun mayRead() = checkSelfPermission(READ) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code == 1 && mayRead()) go(MINE)
    }

    // ------------------------------------------------------------ playing --

    private fun toggle() {
        val player = MusicService.player ?: return
        if (player.isPlaying) player.pause() else {
            if (player.playbackState == Player.STATE_IDLE) player.prepare()
            player.play()
        }
    }

    private fun open(yes: Boolean) {
        if (yes && MusicService.now == null) return
        playing.visibility = if (yes) View.VISIBLE else View.GONE
        page.visibility = if (yes) View.INVISIBLE else View.VISIBLE
        Arrive.come(if (yes) playing else page, 0f, if (yes) 40f else -20f)
        show()
    }

    private fun show() {
        val song = MusicService.now
        val player = MusicService.player
        val on = player?.isPlaying == true || player?.playWhenReady == true && player.playbackState == Player.STATE_BUFFERING
        likes = Music.liked(this).map { it.id }.toSet()
        rows.notifyDataSetChanged()
        mini.shown(song != null)
        if (song == null) {
            if (playing.visibility == View.VISIBLE) open(false)
            return
        }
        val by = when {
            MusicService.broken -> "This one isn't playing just now"
            player?.playbackState == Player.STATE_BUFFERING -> "Starting…"
            else -> listOf(song.by, song.from).filter { it.isNotBlank() }.joinToString("  ·  ")
        }
        miniTitle.text = song.title
        miniBy.text = by
        miniSun.show(song)
        bigTitle.text = song.title
        bigBy.text = by
        bigSun.show(song)
        bigSun.going = player?.isPlaying == true && playing.visibility == View.VISIBLE
        val sign = if (on) "pause" else "play"
        miniPlay.kind = sign
        bigPlay.kind = sign
        val liked = song.id in likes
        bigHeart.kind = if (liked) "hearton" else "heart"
        bigHeart.iconColor = if (liked) OrvimaColors.SUN else OrvimaColors.TEXT
        progress()
    }

    private fun progress() {
        val song = MusicService.now ?: return
        if (playing.visibility != View.VISIBLE) return
        val at = ((MusicService.player?.currentPosition ?: 0) / 1000).toInt()
        bar.visibility = if (song.seconds > 0) View.VISIBLE else View.INVISIBLE
        bigSun.part = if (song.seconds > 0) at.toFloat() / song.seconds else -1f
        whole.text = if (song.live) "Live" else Music.time(song.seconds)
        if (dragging) return
        gone.text = Music.time(at)
        if (song.seconds > 0) bar.progress = at * 1000 / song.seconds
    }

    companion object {
        const val PLACE = "place"
        const val FOR_YOU = "Popular"
        const val MINE = "My songs"
        const val LIKED = "Liked"
        private const val FIND = "find:"
        private val READ = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) Manifest.permission.READ_MEDIA_AUDIO else Manifest.permission.READ_EXTERNAL_STORAGE
    }
}
