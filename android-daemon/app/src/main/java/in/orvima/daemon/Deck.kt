package `in`.orvima.daemon

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sqrt

/** The sun with its headphones on. It is drawn round 0, 0, and the sun itself reaches 50 to every side. */
class SunFace {
    private val disc = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        shader = LinearGradient(0f, -50f, 0f, 50f, intArrayOf(Color.parseColor("#FFC64D"), Color.parseColor("#FF8A3D"), Color.parseColor("#FF5F38")), null, Shader.TileMode.CLAMP)
    }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val band = Path().apply {
        moveTo(-57f, 4f)
        cubicTo(-60f, -38f, -34f, -63f, 0f, -63f)
        cubicTo(34f, -63f, 60f, -38f, 57f, 4f)
    }
    private val shine = Path().apply {
        moveTo(-54f, -14f)
        cubicTo(-50f, -44f, -28f, -60f, 0f, -60f)
    }

    /** [lift] and [nod] are how far the headphones have come off and tipped. */
    fun draw(canvas: Canvas, lift: Float = 0f, nod: Float = 0f) {
        canvas.drawCircle(0f, 0f, 50f, disc)
        line.color = Color.argb(51, 255, 255, 255)
        line.strokeWidth = 1.5f
        for (i in 0..6) {
            val x = -38f + 12f * i
            val y = sqrt(2500f - x * x)
            canvas.drawLine(x, -y, x, y, line)
        }
        canvas.save()
        canvas.translate(0f, lift)
        canvas.rotate(nod, 0f, 30f)
        line.color = Color.parseColor("#0A5A61")
        line.strokeWidth = 10f
        canvas.drawPath(band, line)
        line.color = MINT
        line.strokeWidth = 3f
        canvas.drawPath(shine, line)
        for (side in 0..1) {
            canvas.save()
            if (side == 0) canvas.scale(-1f, 1f)
            fill.color = Color.parseColor("#06282C")
            canvas.drawRoundRect(42f, -15f, 55f, 27f, 6.5f, 6.5f, fill)
            fill.color = Color.parseColor("#0E7C82")
            canvas.drawRoundRect(50f, -19f, 71f, 31f, 10.5f, 10.5f, fill)
            fill.color = MINT
            canvas.drawRoundRect(54f, -13f, 58f, 13f, 2f, 2f, fill)
            fill.color = Color.parseColor("#FFDF6B")
            canvas.drawCircle(64f, 6f, 4f, fill)
            canvas.restore()
        }
        canvas.restore()
    }

    private companion object {
        val MINT = Color.parseColor("#6FD6D2")
    }
}

/** The sun in the corner. It dances to what is playing, and a tap turns day into evening and back. */
class DancingSun(context: Context, radiusDp: Float) : View(context) {
    val radius = context.dpF(radiusDp)
    private val face = SunFace()
    private var hop = 0f
    private var hit = 0f
    private var sway = 0f
    private var nod = 0f
    private var before = 0L

    /** Something is playing and this can be seen. */
    var going = false
        set(value) {
            if (field == value) return
            field = value
            before = 0L
            invalidate()
        }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) = setMeasuredDimension((radius * WIDE).toInt(), (radius * TALL).toInt())

    override fun onDraw(canvas: Canvas) {
        val now = SystemClock.uptimeMillis()
        val dance = going && isShown && Movement.on(context)
        val beat = Beat.now
        if (dance) beat.look(now)
        // Quick, but never a jump, and back to standing still when the music stops.
        val f = if (before == 0L) .3f else ((now - before) / 42f).coerceIn(0f, 1f)
        before = now
        hop += ((if (dance) beat.hop else 0f) - hop) * f
        hit += ((if (dance) beat.hit else 0f) - hit) * f
        sway += ((if (dance) beat.sway else 0f) - sway) * f
        nod += (sway - nod) * f * .5f
        canvas.save()
        canvas.translate(width / 2f, height * MIDDLE - hop * radius * .26f)
        canvas.rotate(sway * 7f, 0f, radius)
        canvas.scale(1f + hit * .07f, 1f - hit * .08f, 0f, radius) // it gives a little as it lands
        canvas.scale(radius / 50f, radius / 50f)
        face.draw(canvas, nod = nod * 3f)
        canvas.restore()
        if (dance || abs(hop) + abs(hit) + abs(sway) > .01f) postInvalidateOnAnimation()
    }

    companion object {
        private const val WIDE = 3.3f
        private const val TALL = 3f

        /** Where in its box the middle of the sun is: a little low, for the headphones and the hop need room above. */
        const val MIDDLE = .57f
    }
}

/**
 * The record in the middle of the player. The song's picture is its label, the arm comes nearer to the label as the
 * song goes on, and turning the record with a finger moves in the song.
 */
@SuppressLint("ViewConstructor")
class RecordView(context: Context, private val turned: (seconds: Float, done: Boolean) -> Unit) : View(context) {
    private val dp = context.dpF(1f)
    private val face = Paint(Paint.FILTER_BITMAP_FLAG)
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val label = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val rod = Path().apply {
        moveTo(-16f, 0f)
        lineTo(88f, 0f)
        lineTo(100f, 7f)
    }
    private val head = Path().apply {
        moveTo(92f, 0f)
        lineTo(107f, 8.5f)
        lineTo(103f, 16f)
        lineTo(88f, 7.5f)
        close()
    }
    private var plate: Bitmap? = null
    private var picture: Bitmap? = null
    private var shownFor = ""
    private var spin = 0f
    private var arm = REST
    private var before = 0L
    private var held = false
    private var angle = 0f

    var discX = 0f
        private set
    var discY = 0f
        private set
    var discR = 0f
        private set

    var rot = 0f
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
            if (abs(field - value) < .0005f) return
            field = value
            invalidate()
        }

    // On its way out of the small player and back into it.
    private var atX = 0f
    private var atY = 0f
    private var size = 1f
    private var ready = 1f

    /** [ready] from 0, where it is the small player's round picture, to 1, where it is the whole record. */
    fun fly(x: Float, y: Float, size: Float, ready: Float) {
        atX = x
        atY = y
        this.size = size
        this.ready = ready
        invalidate()
    }

    /** How much of the ring and the arm can be seen. */
    var rest = 1f
        set(value) {
            field = value
            invalidate()
        }

    init {
        contentDescription = "The record. Turn it with a finger to move in the song"
    }

    fun show(song: Song?) {
        val id = song?.id.orEmpty()
        if (id == shownFor) return
        shownFor = id
        picture = null
        dress()
        if (song != null) Art.get(song.art, 480) {
            if (shownFor != id) return@get
            picture = it
            dress()
        }
    }

    private fun dress() {
        val image = picture
        // In a circle of 1, so that it can be drawn at any size.
        label.shader = if (image == null) {
            LinearGradient(0f, -1f, 0f, 1f, intArrayOf(Color.parseColor("#FFD98A"), Color.parseColor("#FF7A48")), null, Shader.TileMode.CLAMP)
        } else {
            BitmapShader(image, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP).apply {
                val scale = 2f / min(image.width, image.height)
                setLocalMatrix(Matrix().apply {
                    setScale(scale, scale)
                    postTranslate(-image.width * scale / 2, -image.height * scale / 2)
                })
            }
        }
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        discR = min(w * .345f, h * .375f)
        discX = w / 2f - discR * .03f
        discY = h / 2f + discR * .04f
        if (discR < 8) return
        dress()
        // The grooves look the same however far it has turned, so they are drawn once.
        val side = (discR * 2.3f).toInt()
        plate = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888).also { made ->
            val on = Canvas(made)
            on.translate(side / 2f, side / 2f)
            on.scale(discR / 100f, discR / 100f)
            val p = Paint(Paint.ANTI_ALIAS_FLAG)
            p.shader = RadialGradient(0f, 9f, 106f, intArrayOf(Color.argb(120, 0, 21, 26), Color.argb(90, 0, 21, 26), Color.TRANSPARENT), floatArrayOf(0f, .88f, 1f), Shader.TileMode.CLAMP)
            on.drawCircle(0f, 9f, 106f, p)
            p.shader = null
            p.color = Color.parseColor("#0B1416")
            on.drawCircle(0f, 0f, 100f, p)
            p.style = Paint.Style.STROKE
            p.strokeWidth = .8f
            for (i in 0..16) {
                p.color = Color.argb(if (i % 3 == 0) 33 else 18, 255, 255, 255)
                on.drawCircle(0f, 0f, 96f - i * 3.1f - (if (i > 5) 1.6f else 0f) - (if (i > 11) 1.6f else 0f), p)
            }
            p.style = Paint.Style.FILL
            p.shader = LinearGradient(-62f, 0f, 62f, 0f, intArrayOf(Color.TRANSPARENT, Color.argb(76, 255, 255, 255), Color.TRANSPARENT), null, Shader.TileMode.CLAMP)
            val out = RectF(-99f, -99f, 99f, 99f)
            val inn = RectF(-43f, -43f, 43f, 43f)
            for (from in floatArrayOf(231.2f, 51.2f)) { // light on it, from two sides
                on.drawPath(Path().apply {
                    arcTo(out, from, 27.2f, true)
                    arcTo(inn, from + 26.6f, -25.2f)
                    close()
                }, p)
            }
        }
    }

    private fun armTo(): Float {
        if (!going && !held) return REST
        val far = .93f - .44f * (if (part < 0f) .3f else part.coerceIn(0f, 1f)) // from the outermost groove to the label
        return 139.7f - acos((L * L + D * D - far * far) / (2 * L * D)) * 180f / PI.toFloat()
    }

    override fun onDraw(canvas: Canvas) {
        val plate = plate ?: return
        val now = SystemClock.uptimeMillis()
        val moves = Movement.on(context)
        val dt = if (before == 0L) 0f else (now - before).coerceAtMost(60) / 1000f
        before = now
        val to = armTo()
        if (moves) {
            spin += ((if (going) 1f else 0f) - spin) * min(1f, dt * 3f)
            if (!held) rot = (rot + dt * 110f * spin) % 360f
            arm += (to - arm) * min(1f, dt * 4f)
        } else {
            arm = to
        }
        val ink = OrvimaColors.TEXT
        if (rest > 0f) {
            val out = discR + 11 * dp
            line.strokeWidth = 5 * dp
            line.color = Color.argb((41 * rest).toInt(), Color.red(ink), Color.green(ink), Color.blue(ink))
            canvas.drawCircle(discX, discY, out, line)
            line.color = Color.argb((255 * rest).toInt(), 255, 116, 64)
            canvas.drawArc(discX - out, discY - out, discX + out, discY + out, -90f, 360f * (if (part < 0f) .2f else part.coerceIn(0f, 1f)), false, line)
        }
        canvas.save()
        canvas.translate(discX + atX, discY + atY)
        canvas.scale(size, size)
        canvas.drawBitmap(plate, -plate.width / 2f, -plate.height / 2f, face)
        canvas.rotate(rot)
        val round = discR * (1f - .62f * ready)
        fill.color = Color.parseColor("#FF7440")
        canvas.drawCircle(0f, 0f, round + discR * .03f * ready, fill)
        canvas.save()
        canvas.scale(round, round)
        canvas.drawCircle(0f, 0f, 1f, label)
        canvas.restore()
        val k = discR / 100f
        if (ready > .5f) {
            line.strokeWidth = 2.5f * k
            line.color = Color.argb(204, 255, 223, 107)
            canvas.drawLine(0f, -94f * k, 0f, -84f * k, line)
            fill.color = Color.parseColor("#0B1416")
            canvas.drawCircle(0f, 0f, 4.5f * k, fill)
            fill.color = Color.parseColor("#CFE6E4")
            canvas.drawCircle(0f, 0f, 2.2f * k, fill)
        }
        canvas.restore()
        if (rest > 0f) drawArm(canvas)
        if (moves && isShown && (going || spin > .004f || abs(to - arm) > .05f)) postInvalidateOnAnimation()
    }

    private fun drawArm(canvas: Canvas) {
        fun see(color: Int, part: Float = 1f) = Color.argb((255 * part * rest).toInt(), Color.red(color), Color.green(color), Color.blue(color))
        canvas.save()
        canvas.translate(discX + discR * 1.12f, discY - discR * .95f)
        canvas.rotate(arm)
        val k = discR * L / 107f
        canvas.scale(k, k)
        canvas.save()
        canvas.translate(0f, 3f)
        line.strokeWidth = 5f
        line.color = see(Color.parseColor("#00151A"), .35f)
        canvas.drawPath(rod, line)
        canvas.restore()
        line.strokeWidth = 4.5f
        line.color = see(Color.parseColor("#DCEBEA"))
        canvas.drawPath(rod, line)
        fill.color = see(Color.parseColor("#0E7C82"))
        canvas.drawRoundRect(-29f, -7f, -14f, 7f, 4f, 4f, fill)
        fill.color = see(Color.parseColor("#FF7440"))
        canvas.drawPath(head, fill)
        for ((r, color) in listOf(12f to "#06282C", 8f to "#0E7C82", 3f to "#FFDF6B")) {
            fill.color = see(Color.parseColor(color))
            canvas.drawCircle(0f, 0f, r, fill)
        }
        canvas.restore()
    }

    @SuppressLint("ClickableViewAccessibility") // the bar under it does the same for anyone who can't turn it
    override fun onTouchEvent(e: MotionEvent): Boolean {
        val x = e.x - discX
        val y = e.y - discY
        val at = atan2(y, x) * 180f / PI.toFloat()
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (hypot(x, y) > discR) return false
                parent?.requestDisallowInterceptTouchEvent(true)
                held = true
                angle = at
            }
            MotionEvent.ACTION_MOVE -> {
                val by = ((at - angle + 540f) % 360f) - 180f
                angle = at
                rot += by
                turned(by / 18f, false) // once round is twenty seconds
                invalidate()
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                held = false
                turned(0f, true)
                invalidate()
            }
        }
        return true
    }

    private companion object {
        /** Beside the record. */
        const val REST = 78f

        /** How long the arm is and how far from the middle it stands, where the record reaches 1. */
        const val L = 1.25f
        const val D = 1.469f
    }
}
