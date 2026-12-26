package `in`.orvima.daemon

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.UiModeManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognizerIntent
import android.text.InputType
import android.text.TextUtils
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewTreeObserver
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.animation.PathInterpolator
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
import kotlin.math.max

/** Pictures of songs, small ones kept. */
internal object Art {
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

/** A song's picture as a small sun. Without a picture it is the sun itself. With [ringed], a ring shows how far the song has come. */
@SuppressLint("ViewConstructor")
class SongSun(context: Context, private val ringed: Boolean = false) : View(context) {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeWidth = context.dpF(3f)
    }
    private var picture: Bitmap? = null
    private var shownFor = ""

    var part = 0f
        set(value) {
            field = value
            if (ringed) invalidate()
        }

    fun show(song: Song?) {
        val id = song?.id.orEmpty()
        if (id == shownFor) return
        shownFor = id
        picture = null
        paint()
        if (song != null) Art.get(song.art, 160) {
            if (shownFor != id) return@get
            picture = it
            paint()
        }
    }

    private fun paint() {
        if (width == 0) return
        val c = width / 2f
        val image = picture
        fill.shader = if (image == null) {
            LinearGradient(0f, 0f, 0f, height.toFloat(), intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")), null, Shader.TileMode.CLAMP)
        } else {
            BitmapShader(image, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP).apply {
                val scale = width / minOf(image.width, image.height).toFloat()
                setLocalMatrix(Matrix().apply {
                    setScale(scale, scale)
                    postTranslate(c - image.width * scale / 2, c - image.height * scale / 2)
                })
            }
        }
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) = paint()

    override fun onDraw(canvas: Canvas) {
        val c = width / 2f
        val edge = if (ringed) ring.strokeWidth else 0f
        canvas.drawCircle(c, c, c - edge, fill)
        if (!ringed) return
        ring.color = OrvimaColors.HAIRLINE_STRONG
        canvas.drawCircle(c, c, c - edge / 2, ring)
        ring.color = OrvimaColors.SUN
        canvas.drawArc(edge / 2, edge / 2, width - edge / 2, width - edge / 2, -90f, 360f * part.coerceIn(0f, 1f), false, ring)
    }
}

/** One language's radio: its name in its own letters, over a small sunrise. */
@SuppressLint("ViewConstructor")
private class RadioTile(context: Context, private val own: String, private val name: String, private val sky: Int, private val sea: Int) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val round = Path()
    private val wave = Path()

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        round.rewind()
        round.addRoundRect(0f, 0f, w.toFloat(), h.toFloat(), context.dpF(26f), context.dpF(26f), Path.Direction.CW)
        wave.rewind()
        wave.moveTo(0f, h * .78f)
        wave.quadTo(w * .25f, h * .69f, w * .5f, h * .78f)
        wave.quadTo(w * .75f, h * .87f, w.toFloat(), h * .78f)
        wave.lineTo(w.toFloat(), h.toFloat())
        wave.lineTo(0f, h.toFloat())
        wave.close()
    }

    override fun onDraw(canvas: Canvas) {
        canvas.save()
        canvas.clipPath(round)
        canvas.drawColor(sky)
        paint.color = Color.argb(153, 255, 255, 255)
        canvas.drawCircle(width * .71f, height * .735f, width * .178f, paint)
        paint.color = sea
        canvas.drawPath(wave, paint)
        canvas.restore()
        paint.color = Color.parseColor("#06282C")
        val density = resources.displayMetrics
        val sp = { v: Float -> android.util.TypedValue.applyDimension(android.util.TypedValue.COMPLEX_UNIT_SP, v, density) }
        paint.typeface = context.face(600)
        paint.textSize = sp(21f)
        val room = width - context.dpF(26f)
        paint.measureText(own).let { if (it > room) paint.textSize *= room / it }
        canvas.drawText(own, context.dpF(14f), context.dpF(36f), paint)
        paint.typeface = context.face(400)
        paint.textSize = sp(14f)
        canvas.drawText(name, context.dpF(14f), context.dpF(58f), paint)
    }
}

/** What the small player grows into on its way to being the big one. */
private class Swell(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val box = RectF()
    private var round = 0f

    fun to(from: RectF, to: RectF, f: Float, seen: Float) {
        fun mix(a: Float, b: Float) = a + (b - a) * f
        box.set(mix(from.left, to.left), mix(from.top, to.top), mix(from.right, to.right), mix(from.bottom, to.bottom))
        round = context.dpF(30f) * (1f - f)
        alpha = seen
        invalidate()
    }

    /** One flat piece: so it can be see-through and still reach under the clock. */
    override fun hasOverlappingRendering() = false

    override fun onDraw(canvas: Canvas) {
        paint.color = OrvimaColors.BG
        canvas.drawRoundRect(box, round, round, paint)
    }
}

/**
 * Orvima's music: songs from Audius, live radio, and the person's own, in the same glass as the rest. The sun dances to
 * what plays, and a tap on it washes day into evening and back. The small player and the big one are the same thing.
 */
class MusicActivity : Activity(), UnderSky {
    override var sky: Sky? = null
        private set
    private val main = Handler(Looper.getMainLooper())
    private var place = ""
    private var songs: List<Song> = emptyList()
    private var likes: Set<String> = emptySet()
    private var turn = 0
    private var evening = false
    private var opened = false
    private var note = Note("")
    private val chips = mutableMapOf<String, TextView>()
    private lateinit var root: FrameLayout
    private lateinit var stage: Stage
    private lateinit var page: LinearLayout
    private lateinit var playing: LinearLayout
    private lateinit var swell: Swell
    private lateinit var back: View
    private lateinit var title: TextView
    private lateinit var pageSun: DancingSun
    private lateinit var playSun: DancingSun
    private lateinit var search: EditText
    private lateinit var find: View
    private lateinit var told: TextView
    private lateinit var list: ListView
    private lateinit var shelf: View
    private lateinit var rows: Rows
    private lateinit var again: TextView
    private lateinit var empty: LinearLayout
    private lateinit var homeLead: LinearLayout
    private lateinit var radioLead: View
    private lateinit var hero: LinearLayout
    private lateinit var heroSun: SongSun
    private lateinit var heroTitle: TextView
    private lateinit var heroBy: TextView
    private lateinit var mini: LinearLayout
    private lateinit var miniSun: SongSun
    private lateinit var miniTitle: TextView
    private lateinit var miniBy: TextView
    private lateinit var miniPlay: VectorIconView
    private lateinit var down: View
    private lateinit var record: RecordView
    private lateinit var names: View
    private lateinit var bigTitle: TextView
    private lateinit var bigBy: TextView
    private lateinit var bigPlay: VectorIconView
    private lateinit var bigHeart: VectorIconView
    private lateinit var where: View
    private lateinit var bar: SeekBar
    private lateinit var gone: TextView
    private lateinit var whole: TextView
    private lateinit var keys: LinearLayout
    private var held = false
    private var scrub = 0f
    private var change: Play? = null
    private var wave: Play? = null
    private val watch: () -> Unit = { main.post { show() } }
    private val tick = object : Runnable {
        override fun run() {
            progress()
            main.postDelayed(this, 500)
        }
    }

    /** What the list has to say when it is empty. */
    private class Note(val text: String, val button: String = "", val press: () -> Unit = {})

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        evening = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) isEvening() else getSharedPreferences(KEPT, MODE_PRIVATE).getBoolean(EVENING, isEvening())
        Arrive.quietly(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) window.setDecorFitsSystemWindows(false)
        root = FrameLayout(this).apply {
            setOnApplyWindowInsetsListener { v, insets ->
                val pad = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                    intArrayOf(bars.left, bars.top, bars.right, bars.bottom)
                } else {
                    @Suppress("DEPRECATION")
                    intArrayOf(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
                }
                v.tag = pad
                stage.setPadding(pad[0], pad[1], pad[2], pad[3])
                insets
            }
            viewTreeObserver.addOnGlobalLayoutListener { sky?.look() }
        }
        build()
        setContentView(root)
        go(savedInstanceState?.getString(PLACE) ?: intent.getStringExtra(PLACE).orEmpty().ifEmpty { HOME })
        if (savedInstanceState?.getBoolean("open") == true) open(true, moving = false)
    }

    /** Makes the whole screen in the look that is on now, and puts it on top. */
    private fun build() {
        OrvimaColors.use(evening)
        val moment = Sky(this, evening)
        sky = moment
        chips.clear()
        rows = Rows() // the list that is washed away keeps its own colours
        stage = Stage(this).apply {
            background = moment.drawable
            clipChildren = false
            clipToPadding = false
            (root.tag as? IntArray)?.let { setPadding(it[0], it[1], it[2], it[3]) }
        }
        page = library()
        swell = Swell(this).apply { visibility = View.INVISIBLE }
        playing = nowPlaying()
        stage.addView(page)
        stage.addView(swell)
        stage.addView(playing)
        root.addView(stage, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        stand()
        lightBars()
        val here = stage
        soon(here) { if (here === stage) lamp(0f) }
    }

    /** The clock and the battery are dark by day and light in the evening. */
    private fun lightBars() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val both = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.decorView.windowInsetsController?.setSystemBarsAppearance(if (evening) 0 else both, both)
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = window.decorView.systemUiVisibility.let {
                if (evening) it and View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR.inv() else it or View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
            }
        }
    }

    private fun soon(view: View, then: () -> Unit) {
        view.viewTreeObserver.addOnPreDrawListener(object : ViewTreeObserver.OnPreDrawListener {
            override fun onPreDraw(): Boolean {
                val now = view.viewTreeObserver
                if (now.isAlive) now.removeOnPreDrawListener(this)
                then()
                return true
            }
        })
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(PLACE, place)
        outState.putBoolean("open", opened)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(PLACE)?.takeIf { it.isNotEmpty() }?.let {
            open(false, moving = false)
            go(it)
        }
    }

    override fun onStart() {
        super.onStart()
        OrvimaAccessibilityService.screenOpened()
        OrvimaColors.use(evening)
        MusicService.watchers += watch
        show()
        main.post(tick)
    }

    override fun onStop() {
        super.onStop()
        OrvimaAccessibilityService.screenClosed(isChangingConfigurations)
        wave?.finish()
        change?.finish()
        MusicService.watchers -= watch
        main.removeCallbacks(tick)
        stillness()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) OrvimaColors.use(isEvening())
    }

    private fun stillness() {
        Beat.now.watched = false
        record.going = false
        pageSun.going = false
        playSun.going = false
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            opened -> open(false)
            place != HOME -> go(HOME)
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    // ------------------------------------------------------ day and evening --

    /** The phone itself has gone to its evening look, or back. */
    override fun onConfigurationChanged(now: Configuration) {
        super.onConfigurationChanged(now)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || wave != null || isEvening() == evening) return
        change?.finish()
        evening = isEvening()
        val old = stage
        rebuild()
        root.removeView(old)
    }

    /** The same screen once more, in the look that is on now, with everything where it was. */
    private fun rebuild() {
        val at = list.firstVisiblePosition
        val top = list.getChildAt(0)?.top ?: 0
        val words = search.text.toString()
        val turned = record.rot
        stillness()
        build()
        search.setText(words)
        record.rot = turned
        label()
        fill()
        list.setSelectionFromTop(at, top)
        show()
    }

    /** The sun was tapped: a wave out of it washes the old look away. */
    private fun flip() {
        wave?.finish()
        change?.finish()
        evening = !evening
        val old = stage
        val oldSun = if (opened) playSun else pageSun
        val oldParts = parts()
        rebuild()
        if (!Movement.on(this)) {
            root.removeView(old)
            keepLook()
            return
        }
        val now = stage
        val sun = if (opened) playSun else pageSun
        now.only(0f, 0f, 0f)
        now.busy = true
        soon(now) {
            if (isFinishing || now !== stage) return@soon
            val at = middle(sun)
            val water = SunWave(this, at[0], at[1], sun.radius, now, oldParts, parts())
            root.addView(water, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
            soon(water) { // not before the water is there to draw the sun itself
                if (wave == null) return@soon
                oldSun.alpha = 0f
                sun.alpha = 0f
            }
            wave = Movement.play(this, SunWave.ALL_MS, {
                wave = null
                water.settle()
                sun.alpha = 1f
                now.busy = false
                root.removeView(water)
                root.removeView(old)
                keepLook()
                sky?.look()
            }) { water.step(it) }.takeIf { !it.over }
        }
    }

    /** What the water shoves. */
    private fun parts(): List<View> = if (opened) listOf(down, record, names, where) + (0 until keys.childCount).map { keys.getChildAt(it) } else listOf(back, title, find, shelf, mini)

    /** The rest of Orvima follows. Where the phone has the same look anyway, Orvima goes on following the phone. */
    private fun keepLook() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return getSharedPreferences(KEPT, MODE_PRIVATE).edit().putBoolean(EVENING, evening).apply()
        val looks = getSystemService(UiModeManager::class.java) ?: return
        val want = if (evening) UiModeManager.MODE_NIGHT_YES else UiModeManager.MODE_NIGHT_NO
        looks.setApplicationNightMode(if (looks.nightMode == want) UiModeManager.MODE_NIGHT_AUTO else want)
    }

    /** The middle of a sun, on this screen. */
    private fun middle(sun: View): FloatArray {
        val at = place(sun)
        return floatArrayOf(at.centerX(), at.top + at.height() * DancingSun.MIDDLE)
    }

    private fun place(view: View): RectF {
        val here = IntArray(2)
        val base = IntArray(2)
        view.getLocationInWindow(here)
        root.getLocationInWindow(base)
        val x = (here[0] - base[0]).toFloat()
        val y = (here[1] - base[1]).toFloat()
        return RectF(x, y, x + view.width, y + view.height)
    }

    /** The light in the sky goes where the sun is. */
    private fun lamp(ms: Float) {
        if (stage.width == 0) return
        val at = middle(if (opened) playSun else pageSun)
        sky?.under(at[0] / stage.width, at[1] / stage.height, if (opened) .06f else .3f, ms)
    }

    // ------------------------------------------------------------- pieces --

    private fun words(size: Float, weight: Int, color: Int, lines: Int = 1) = TextView(this).apply {
        textSize = size
        typeface = face(weight)
        setTextColor(color)
        maxLines = lines
        ellipsize = TextUtils.TruncateAt.END
    }

    private fun heading(text: String) = words(19f, 600, OrvimaColors.TEXT).apply {
        this.text = text
        setPadding(dp(4f), dp(22f), 0, dp(10f))
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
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

    private fun sun(radius: Float) = DancingSun(this, radius).apply {
        isClickable = true
        isFocusable = true
        contentDescription = "Change between day and evening"
        setOnClickListener { flip() }
    }

    /** See-through, but not glass: there are many of these, and they scroll. */
    private fun clear(vararg corners: Float): Drawable = GradientDrawable().apply {
        setColor(if (evening) Color.parseColor("#800A2C36") else Color.parseColor("#99FFFFFF"))
        cornerRadii = corners.flatMap { listOf(dpF(it), dpF(it)) }.toFloatArray()
    }

    private fun slab(at: Int, of: Int): Drawable {
        val top = if (at == 0) 26f else 0f
        val low = if (at == of - 1) 26f else 0f
        return clear(top, top, low, low)
    }

    private fun side(inside: LinearLayout) = HorizontalScrollView(this).apply {
        isHorizontalScrollBarEnabled = false
        addView(inside)
    }

    private fun size(w: Int, h: Int, weight: Float = 0f) = LinearLayout.LayoutParams(w, h, weight)

    private fun library() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        clipChildren = false
        setPadding(dp(14f), dp(2f), dp(14f), dp(10f))
        back = round("back", "Back") { @Suppress("DEPRECATION") onBackPressed() }.first.apply { background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f) }
        title = words(30f, 500, OrvimaColors.TEXT).apply {
            letterSpacing = -.03f
            setPadding(dp(14f), 0, 0, 0)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isAccessibilityHeading = true
        }
        pageSun = sun(34f)
        addView(LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            clipChildren = false
            addView(back, size(dp(48f), dp(48f)))
            addView(title, size(0, WRAP, 1f))
            addView(pageSun, size(WRAP, WRAP))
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
            background = null
            setPadding(dp(12f), 0, dp(4f), 0)
            setOnEditorActionListener { _, _, _ ->
                look(text.toString())
                true
            }
        }
        val (mic) = round("mic", "Say what to look for") { listen() }
        find = LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 27f)
            setPadding(dp(18f), 0, dp(4f), 0)
            addView(VectorIconView(context, "find", OrvimaColors.TEXT), size(dp(21f), dp(21f)))
            addView(search, size(0, MATCH, 1f))
            addView(mic, size(dp(48f), dp(48f)))
        }
        addView(find, size(MATCH, dp(54f)))

        told = words(17f, 400, OrvimaColors.TEXT_2, 6).apply { gravity = Gravity.CENTER }
        again = words(16f, 600, OrvimaColors.ON_KEY).apply {
            gravity = Gravity.CENTER
            background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
            setPadding(dp(24f), 0, dp(24f), 0)
        }
        empty = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            minimumHeight = dp(190f)
            background = clear(26f, 26f, 26f, 26f)
            setPadding(dp(26f), dp(20f), dp(26f), dp(20f))
            addView(told)
            addView(again, size(WRAP, dp(50f)).apply { topMargin = dp(18f) })
        }
        list = ListView(context).apply {
            divider = null
            isVerticalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            isVerticalFadingEdgeEnabled = true
            setFadingEdgeLength(dp(18f))
            setSelector(android.R.color.transparent)
            addHeaderView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                addView(home())
                addView(languages())
                addView(View(context), size(MATCH, dp(14f)))
            }, null, false)
            addFooterView(FrameLayout(context).apply { addView(empty) }, null, false)
            adapter = rows
            setOnItemClickListener { _, _, on, _ ->
                val at = on - headerViewsCount
                if (at in songs.indices) start(songs, at) else if (at >= songs.size) elsewhere(at - songs.size)
            }
        }
        shelf = FrameLayout(context).apply { addView(list) } // the list ends where the shelf does
        addView(shelf, size(MATCH, 0, 1f).apply { topMargin = dp(4f) })

        // What is on now.
        miniSun = SongSun(context, ringed = true)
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
            addView(miniSun, size(dp(46f), dp(46f)))
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(12f), 0, dp(6f), 0)
                addView(miniTitle)
                addView(miniBy)
            }, size(0, WRAP, 1f))
            addView(hold, size(dp(48f), dp(48f)))
            addView(skip, size(dp(48f), dp(48f)))
            setOnClickListener { open(true) }
        }
        addView(mini, size(MATCH, WRAP).apply { topMargin = dp(8f) })
    }

    /** What stands above the popular songs: the last song, radio by language, and moods. */
    private fun home() = LinearLayout(this).apply {
        homeLead = this
        orientation = LinearLayout.VERTICAL
        heroSun = SongSun(context)
        heroTitle = words(20f, 600, OrvimaColors.TEXT, 2)
        heroBy = words(15f, 400, OrvimaColors.TEXT_2)
        hero = LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = clear(30f, 30f, 30f, 30f)
            setPadding(dp(16f), dp(14f), dp(14f), dp(14f))
            contentDescription = "Carry on with the last song"
            setOnClickListener { Music.last(context)?.let { last -> start(listOf(last) + songs.filter { it.id != last.id }, 0) } }
            addView(heroSun, size(dp(96f), dp(96f)))
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(16f), 0, 0, 0)
                addView(heroTitle)
                addView(heroBy)
                addView(LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
                    setPadding(dp(16f), 0, dp(20f), 0)
                    addView(VectorIconView(context, "play", OrvimaColors.ON_KEY), size(dp(15f), dp(15f)).apply { rightMargin = dp(9f) })
                    addView(words(16f, 600, OrvimaColors.ON_KEY).apply { text = "Carry on" })
                }, size(WRAP, dp(44f)).apply { topMargin = dp(10f) })
            }, size(0, WRAP, 1f))
        }
        addView(hero, size(MATCH, WRAP).apply { topMargin = dp(12f) })
        addView(heading("Live radio"))
        addView(side(LinearLayout(context).apply {
            for (name in Music.radios) {
                val (own, sky, sea) = LANGUAGES[name] ?: Triple(name, "#FFC56B", "#FF8A4C")
                addView(RadioTile(context, own, if (own == name) "From India" else name, Color.parseColor(sky), Color.parseColor(sea)).apply {
                    contentDescription = "$name radio"
                    setOnClickListener {
                        Arrive.pop(this, .92f)
                        go("$name radio")
                    }
                }, size(dp(116f), dp(124f)).apply { rightMargin = dp(10f) })
            }
        }))
        addView(heading("For the moment"))
        addView(side(LinearLayout(context).apply {
            for (mood in MOODS) addView(chip(mood) { look(mood) }, size(WRAP, dp(46f)).apply { rightMargin = dp(8f) })
        }))
        addView(LinearLayout(context).apply {
            for ((icon, name) in listOf("heart" to LIKED, "phone" to MINE)) {
                addView(LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    background = clear(24f, 24f, 24f, 24f)
                    setPadding(dp(18f), 0, dp(10f), 0)
                    addView(VectorIconView(context, icon, OrvimaColors.TEXT), size(dp(22f), dp(22f)).apply { rightMargin = dp(12f) })
                    addView(words(17f, 500, OrvimaColors.TEXT).apply { text = name })
                    contentDescription = name
                    setOnClickListener { go(name) }
                }, size(0, dp(62f), 1f).apply { if (name == LIKED) rightMargin = dp(10f) })
            }
        }, size(MATCH, WRAP).apply { topMargin = dp(16f) })
        addView(heading("Popular now"))
    }

    private fun languages() = side(LinearLayout(this).apply {
        setPadding(0, dp(12f), 0, 0)
        for (name in Music.radios) {
            val chip = chip(LANGUAGES[name]?.first ?: name) { go("$name radio") }
            chip.contentDescription = "$name radio"
            chips["$name radio"] = chip
            addView(chip, size(WRAP, dp(46f)).apply { rightMargin = dp(8f) })
        }
    }).also { radioLead = it }

    private fun chip(name: String, press: () -> Unit) = words(16f, 500, OrvimaColors.TEXT).apply {
        text = name
        gravity = Gravity.CENTER
        background = clear(23f, 23f, 23f, 23f)
        setPadding(dp(18f), 0, dp(18f), 0)
        setOnClickListener {
            Arrive.pop(this, .9f)
            press()
        }
    }

    private fun nowPlaying() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        clipChildren = false
        clipToPadding = false
        setPadding(dp(14f), dp(4f), dp(14f), dp(18f))
        isClickable = true
        down = round("down", "Back to the list") { open(false) }.first.apply { background = roundedBox(OrvimaColors.SURFACE_LOW, OrvimaColors.HAIRLINE, 999f) }
        playSun = sun(21f)
        addView(LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            clipChildren = false
            addView(down, size(dp(48f), dp(48f)))
            addView(View(context), size(0, 1, 1f))
            addView(playSun, size(WRAP, WRAP))
        })
        record = RecordView(context) { seconds, done -> scrubbed(seconds, done) }
        addView(record, size(MATCH, 0, 1f))
        bigTitle = words(25f, 500, OrvimaColors.TEXT, 2).apply {
            gravity = Gravity.CENTER
            letterSpacing = -.02f
        }
        bigBy = words(16f, 400, OrvimaColors.TEXT_2).apply { gravity = Gravity.CENTER }
        val (like, heart) = round("heart", "Like", 52f) {
            MusicService.now?.let { Music.like(this@MusicActivity, it) }
            show()
            if (place == LIKED) go(LIKED)
        }
        bigHeart = heart
        names = LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(View(context), size(dp(48f), 1))
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                addView(bigTitle, size(MATCH, WRAP))
                addView(bigBy, size(MATCH, WRAP).apply { topMargin = dp(4f) })
            }, size(0, WRAP, 1f))
            addView(like, size(dp(48f), dp(48f)))
        }
        addView(names, size(MATCH, WRAP))
        bar = SeekBar(context).apply {
            max = 1000
            contentDescription = "Place in the song"
            progressTintList = ColorStateList.valueOf(OrvimaColors.SUN)
            thumbTintList = ColorStateList.valueOf(OrvimaColors.SUN)
            progressBackgroundTintList = ColorStateList.valueOf(OrvimaColors.TEXT)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(bar: SeekBar, value: Int, byPerson: Boolean) {
                    if (byPerson) gone.text = Music.time((MusicService.now?.seconds ?: 0) * value / 1000)
                }

                override fun onStartTrackingTouch(bar: SeekBar) {
                    held = true
                }

                override fun onStopTrackingTouch(bar: SeekBar) {
                    held = false
                    MusicService.now?.let { MusicService.player?.seekTo(it.seconds * 1000L * bar.progress / 1000) }
                }
            })
        }
        gone = words(14f, 500, OrvimaColors.TEXT)
        whole = words(14f, 500, OrvimaColors.TEXT)
        where = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar, size(MATCH, dp(46f)))
            addView(LinearLayout(context).apply {
                setPadding(dp(16f), 0, dp(16f), 0)
                addView(gone, size(0, WRAP, 1f))
                addView(whole)
            })
        }
        addView(where, size(MATCH, WRAP).apply { topMargin = dp(10f) })
        val (play, sign) = round("play", "Play or pause", 80f) { toggle() }
        play.background = roundedBox(OrvimaColors.KEY, radiusDp = 999f)
        sign.iconColor = OrvimaColors.ON_KEY
        bigPlay = sign
        keys = LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            clipChildren = false
            val all = listOf(
                round("mic", "Say what to play") { listen() }.first, round("before", "Previous", 56f) { MusicService.player?.seekToPrevious() }.first, play,
                round("skip", "Next", 56f) { MusicService.player?.seekToNextMediaItem() }.first,
                round("queue", "What comes next") {
                    go(NEXT)
                    open(false)
                }.first,
            )
            all.forEach { addView(FrameLayout(context).apply { addView(it, FrameLayout.LayoutParams(dp(if (it === play) 80f else 54f), dp(if (it === play) 80f else 54f), Gravity.CENTER)) }, size(0, dp(82f), if (it === play) 1.5f else 1f)) }
        }
        addView(keys, size(MATCH, WRAP).apply { topMargin = dp(12f) })
    }

    /** The record was turned by a finger. */
    private fun scrubbed(seconds: Float, done: Boolean) {
        val song = MusicService.now ?: return
        val player = MusicService.player ?: return
        if (song.seconds <= 0) return
        held = !done
        scrub += seconds
        val to = (player.currentPosition / 1000f + scrub).coerceIn(0f, song.seconds - 2f)
        if (done) {
            if (scrub != 0f) player.seekTo((to * 1000).toLong())
            scrub = 0f
            return
        }
        gone.text = Music.time(to.toInt())
        bar.progress = (to * 1000 / song.seconds).toInt()
        record.part = to / song.seconds
    }

    // --------------------------------------------------------------- list --

    private class Row(val whole: LinearLayout, val art: SongSun, val title: TextView, val by: TextView, val heart: VectorIconView, val press: FrameLayout)

    private inner class Rows : BaseAdapter() {
        /** After a search there are two more: the same words where nearly every famous song is. */
        override fun getCount() = songs.size + if (place.startsWith(FIND)) 2 else 0
        override fun getItem(at: Int) = songs.getOrNull(at)
        override fun getItemId(at: Int) = at.toLong()

        override fun getView(at: Int, old: View?, parent: ViewGroup): View {
            val view = old ?: made()
            val row = view.tag as Row
            val song = songs.getOrNull(at)
            row.whole.background = slab(at, count)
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
            val art = SongSun(this@MusicActivity)
            val title = words(17f, 500, OrvimaColors.TEXT)
            val by = words(14f, 400, OrvimaColors.TEXT_2)
            val heart = VectorIconView(this@MusicActivity, "heart", OrvimaColors.TEXT_2)
            val press = FrameLayout(this@MusicActivity).apply { addView(heart, FrameLayout.LayoutParams(dp(22f), dp(22f), Gravity.CENTER)) }
            return LinearLayout(this@MusicActivity).apply {
                gravity = Gravity.CENTER_VERTICAL
                descendantFocusability = ViewGroup.FOCUS_BLOCK_DESCENDANTS
                setPadding(dp(14f), dp(9f), dp(6f), dp(9f))
                minimumHeight = dp(68f)
                addView(art, LinearLayout.LayoutParams(dp(50f), dp(50f)))
                addView(LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(14f), 0, dp(6f), 0)
                    addView(title)
                    addView(by)
                }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
                addView(press, LinearLayout.LayoutParams(dp(48f), dp(48f)))
                tag = Row(this, art, title, by, heart, press)
            }
        }
    }

    /** What isn't in the library is a search away, in the app that has it. */
    private fun elsewhere(which: Int) {
        val words = java.net.URLEncoder.encode(place.removePrefix(FIND), "UTF-8").replace("+", "%20")
        MusicService.player?.pause()
        Leaving.by(this) { Apps.link(this, if (which == 0) "https://www.youtube.com/results?search_query=$words" else "https://open.spotify.com/search/$words") }
    }

    private fun start(what: List<Song>, at: Int) {
        MusicService.play(this, what, at)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2) // for the buttons on the lock screen
        }
    }

    private fun look(words: String) {
        val what = words.trim()
        if (what.isEmpty()) return
        (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(search.windowToken, 0)
        search.clearFocus()
        go("$FIND$what")
    }

    /** Asked for out loud, in the language Orvima is set to. */
    private fun listen() {
        val ask = Tongue.listen(this, Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM))
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(ask, HEARD)
        } catch (_: android.content.ActivityNotFoundException) {
            android.widget.Toast.makeText(this, "This phone has nothing that turns speech into words.", android.widget.Toast.LENGTH_LONG).show()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(code, result, data)
        if (code != HEARD || result != RESULT_OK) return
        val said = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim().orEmpty()
        if (said.isEmpty()) return
        open(false, moving = false)
        when (val tune = Tune.of(said)) {
            is Tune.Radio -> go("${tune.language} radio")
            is Tune.Find -> look(tune.words)
            Tune.Mine -> go(MINE)
            Tune.Liked -> go(LIKED)
            else -> look(said.replace(Regex("^(?:play|find|search for)\\s+", RegexOption.IGNORE_CASE), ""))
        }
    }

    private fun stand() {
        page.visibility = if (opened) View.INVISIBLE else View.VISIBLE
        playing.visibility = if (opened) View.VISIBLE else View.INVISIBLE // it keeps its place, so that the small one can grow into it
        swell.visibility = View.INVISIBLE
    }

    /** The name of the place, and what belongs above its list. */
    private fun label() {
        title.text = when {
            place == HOME -> "Music"
            place.startsWith(FIND) -> place.removePrefix(FIND).replaceFirstChar(Char::uppercase)
            else -> place
        }
        if (!place.startsWith(FIND) && search.text.isNotEmpty()) search.setText("")
        homeLead.visibility = if (place == HOME) View.VISIBLE else View.GONE
        radioLead.visibility = if (place in chips) View.VISIBLE else View.GONE
        chips.forEach { (name, chip) ->
            val on = name == place
            chip.setTextColor(if (on) OrvimaColors.ON_KEY else OrvimaColors.TEXT)
            chip.background = if (on) roundedBox(OrvimaColors.KEY, radiusDp = 999f) else clear(23f, 23f, 23f, 23f)
            if (on) chip.post { (radioLead as HorizontalScrollView).smoothScrollTo(max(0, chip.left - dp(60f)), 0) }
        }
    }

    private fun go(to: String) {
        place = to
        val now = ++turn
        label()
        songs = emptyList()
        note = Note("Looking for music…")
        if (to == MINE && !mayRead()) {
            note = Note("Your own songs stay on this phone. Android asks once whether Orvima may see them.", "Show my songs") { requestPermissions(arrayOf(READ), 1) }
            return fill()
        }
        fill()
        list.setSelection(0)
        val next = MusicService.coming
        thread {
            var found = emptyList<Song>()
            var trouble = false
            try {
                found = when {
                    to == LIKED -> Music.liked(this)
                    to == MINE -> Music.mine(this)
                    to == NEXT -> next
                    to.endsWith(" radio") && to.removeSuffix(" radio") in Music.radios -> Music.radio(to.removeSuffix(" radio"))
                    to.startsWith(FIND) -> Music.search(to.removePrefix(FIND))
                    else -> Music.trending()
                }
            } catch (_: Exception) {
                trouble = true
            }
            main.post {
                if (turn != now || isFinishing) return@post
                songs = found
                note = when {
                    trouble -> Note("I couldn't reach the music just now. Check the internet.", "Try again") { go(to) }
                    found.isNotEmpty() -> Note("")
                    to == LIKED -> Note("Songs you like show up here. Press the heart next to one.")
                    to == MINE -> Note("There are no songs saved on this phone.")
                    to == NEXT -> Note("Nothing is waiting to be played.")
                    else -> Note("Nothing found.")
                }
                fill()
                if (songs.isNotEmpty()) list.post { Arrive.row(list, 0f, 18f) }
            }
        }
    }

    /** Puts what is known into the list. */
    private fun fill() {
        rows.notifyDataSetChanged()
        empty.visibility = if (note.text.isEmpty()) View.GONE else View.VISIBLE
        told.text = note.text
        again.text = note.button
        again.visibility = if (note.button.isEmpty()) View.GONE else View.VISIBLE
        again.setOnClickListener { note.press() }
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

    /**
     * The small player swells until it is the whole screen: its picture grows into the record, and the sun shrinks into
     * the corner. Closing it is the same the other way round.
     */
    private fun open(yes: Boolean, moving: Boolean = true) {
        if (yes == opened || yes && MusicService.now == null) return
        wave?.finish()
        change?.finish()
        opened = yes
        show()
        if (!moving || !Movement.on(this) || !stage.isLaidOut || !mini.isShown && yes || record.discR < 1f) {
            stand()
            lamp(0f)
            return
        }
        page.visibility = View.VISIBLE
        playing.visibility = View.VISIBLE
        swell.visibility = View.VISIBLE
        val here = stage
        here.busy = true
        val small = place(mini)
        val full = RectF(0f, 0f, here.width.toFloat(), here.height.toFloat())
        val left = here.paddingLeft.toFloat()
        val top = here.paddingTop.toFloat()
        small.offset(-left, -top) // it is drawn inside the edges
        full.offset(-left, -top)
        swell.layoutParams = FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)
        val disc = place(miniSun)
        val big = place(record)
        val dx = disc.centerX() - big.left - record.discX
        val dy = disc.centerY() - big.top - record.discY
        val shrink = disc.width() / 2f / record.discR
        val from = middle(pageSun)
        val to = middle(playSun)
        val times = pageSun.radius / playSun.radius
        val late = listOf(down, names, where, keys)
        val curve = PathInterpolator(.4f, .1f, .15f, 1f)
        playSun.pivotX = playSun.width / 2f
        playSun.pivotY = playSun.height * DancingSun.MIDDLE
        pageSun.alpha = 0f
        miniSun.alpha = 0f
        lamp(SWELL_MS)
        change = Movement.play(this, SWELL_MS, {
            change = null
            here.busy = false
            pageSun.alpha = 1f
            miniSun.alpha = 1f
            page.alpha = 1f
            playSun.translationX = 0f
            playSun.translationY = 0f
            playSun.scaleX = 1f
            playSun.scaleY = 1f
            record.fly(0f, 0f, 1f, 1f)
            record.rest = 1f
            late.forEach { it.alpha = 1f }
            stand()
        }) { t ->
            val f = curve.getInterpolation(t).let { if (yes) it else 1f - it }
            swell.to(small, full, f, if (yes) .96f * (1f - ((t - .45f) / .5f).coerceIn(0f, 1f)) else .96f * (t / .25f).coerceIn(0f, 1f) * (1f - ((t - .86f) / .14f).coerceIn(0f, 1f)))
            page.alpha = if (yes) (1f - t * 2.4f).coerceIn(0f, 1f) else ((t - .2f) / .55f).coerceIn(0f, 1f)
            record.fly(dx * (1f - f), dy * (1f - f), shrink + (1f - shrink) * f, f)
            val seen = if (yes) ((t - .5f) / .4f).coerceIn(0f, 1f) else (1f - t * 4.5f).coerceIn(0f, 1f)
            record.rest = seen
            late.forEach { it.alpha = seen }
            playSun.translationX = (from[0] - to[0]) * (1f - f)
            playSun.translationY = (from[1] - to[1]) * (1f - f)
            playSun.scaleX = times + (1f - times) * f
            playSun.scaleY = playSun.scaleX
        }.takeIf { !it.over }
    }

    private fun show() {
        val song = MusicService.now
        val player = MusicService.player
        val on = player?.isPlaying == true || player?.playWhenReady == true && player.playbackState == Player.STATE_BUFFERING
        likes = Music.liked(this).map { it.id }.toSet()
        rows.notifyDataSetChanged()
        val sounds = player?.isPlaying == true
        Beat.now.watched = sounds
        pageSun.going = sounds && !opened
        playSun.going = sounds
        mini.shown(song != null)
        val last = if (song == null) Music.last(this) else null
        hero.visibility = if (last != null) View.VISIBLE else View.GONE
        if (last != null) {
            heroSun.show(last)
            heroTitle.text = last.title
            heroBy.text = last.by.ifBlank { last.from }
        }
        if (song == null) {
            record.going = false
            if (opened) open(false, moving = false)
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
        record.show(song)
        record.going = sounds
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
        if (held) return
        val at = (MusicService.player?.currentPosition ?: 0) / 1000f
        val part = if (song.seconds > 0) at / song.seconds else -1f
        record.part = part
        miniSun.part = part.coerceAtLeast(0f)
        bar.visibility = if (song.seconds > 0) View.VISIBLE else View.INVISIBLE
        whole.text = if (song.live) "Live" else Music.time(song.seconds)
        gone.text = Music.time(at.toInt())
        if (song.seconds > 0) bar.progress = (part * 1000).toInt()
    }

    companion object {
        const val PLACE = "place"
        const val MINE = "My songs"
        const val LIKED = "Liked"
        private const val HOME = "home"
        private const val NEXT = "Up next"
        private const val FIND = "find:"
        private const val KEPT = "orvima_music"
        private const val EVENING = "evening"
        private const val SWELL_MS = 780f
        private const val HEARD = 7
        private const val WRAP = LinearLayout.LayoutParams.WRAP_CONTENT
        private const val MATCH = LinearLayout.LayoutParams.MATCH_PARENT
        private val MOODS = listOf("Calm", "Lo-fi", "Devotional", "Workout", "Party", "Study", "Flute", "Sleep", "Jazz")
        private val LANGUAGES = mapOf(
            "Telugu" to Triple("తెలుగు", "#FFC56B", "#FF8A4C"), "Hindi" to Triple("हिन्दी", "#FFB3A3", "#F0705A"), "Tamil" to Triple("தமிழ்", "#BFE9A8", "#5FB58A"),
            "Kannada" to Triple("ಕನ್ನಡ", "#FFE486", "#F2B23C"), "Malayalam" to Triple("മലയാളം", "#A7E5E2", "#3FA9AD"), "Bengali" to Triple("বাংলা", "#D3C8F7", "#9385D8"),
            "Marathi" to Triple("मराठी", "#FFD0A8", "#F08C4E"), "Punjabi" to Triple("ਪੰਜਾਬੀ", "#FFC9DC", "#E56F9A"), "English" to Triple("English", "#C9E2FF", "#5F97D0"),
        )
        private val READ = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) Manifest.permission.READ_MEDIA_AUDIO else Manifest.permission.READ_EXTERNAL_STORAGE
    }
}
