package `in`.orvima.daemon

import android.content.Context
import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.RenderNode
import android.graphics.RuntimeShader
import android.graphics.drawable.Drawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.View
import android.view.animation.PathInterpolator
import androidx.annotation.RequiresApi
import java.util.Collections
import java.util.WeakHashMap

/** A screen with a sky behind it, so anything on it can be made of glass. */
interface UnderSky {
    val sky: Sky?
}

/**
 * The sky behind one screen, and every pane of glass in front of it. On Android 13 and later it is the website's
 * own shader, drawn by the graphics chip, and the glass bends and frosts it. Before that, a picture of the sky
 * and plain see-through panes.
 */
class Sky(private val context: Context, val evening: Boolean) {
    /** Can be turned off in Settings, for a slow phone or for anyone who would rather it kept still. */
    val live = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
        context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getBoolean("live_glass", true)
    private val still = if (live) null else SkyDrawable(context, evening)
    private val panes: MutableSet<Drawable> = Collections.newSetFromMap(WeakHashMap())
    private var moving: Play? = null
    private var goal: Triple<Float, Float, Float>? = null
    val drawable: Drawable = if (live && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) LiveSky(this) else still!!

    /** Where the sun is, from the top left, and how much of the sky is held back so words can be read. */
    var x = .84f
        private set
    var y = .17f
        private set
    var veil = 0f
        private set
    var disc = 1f
        private set

    /** How strong the sun's glow is, how dark the sky, and how dark the glass. They only change with the look. */
    var glow = 1f
        private set
    var night = if (evening) 1f else 0f
        private set
    var glass = night
        private set

    init {
        panes.add(drawable)
    }

    fun pane(context: Context, topRadius: Float, lowRadius: Float, clear: Boolean): Drawable? =
        if (live && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) LivePane(context, this, topRadius, lowRadius, clear).also { panes.add(it) } else null

    /** Counts how often the sky itself has changed, so that what is behind and in front knows whether to draw again. */
    var turns = 0
        private set
    val moves get() = moving?.over == false
    private val main = Handler(Looper.getMainLooper())
    private val settle = Runnable { panes.forEach { if (it !== drawable) it.invalidateSelf() } }

    /** Something moved, so what each pane sees may have changed. While it moves they follow a little behind, and then catch up. */
    fun look() {
        settle.run()
        if (!live) return drawable.invalidateSelf()
        main.removeCallbacks(settle)
        main.postDelayed(settle, 60)
    }

    private fun changed() {
        turns++
        drawable.invalidateSelf()
        look()
    }

    /** Where Orvima itself is the sun, the sky keeps only its glow, behind the middle. */
    fun set(veil: Float, sunUp: Boolean) {
        still?.sunUp = sunUp
        still?.veil = veil
        if (!live) return
        val toX = if (sunUp) .84f else .5f
        val toY = if (sunUp) .17f else .33f
        // Already there, or on the way: don't cut the sunrise short.
        if (goal == Triple(toX, toY, veil)) return
        glide(420f, x, toX, y, toY, veil, if (sunUp) 1f else 0f)
    }

    /** Where Orvima's own sun stands on the screen, the sky keeps only a breath of its light and its path on the water. */
    fun under(x: Float, y: Float, veil: Float, ms: Float) {
        still?.sunUp = false
        still?.veil = veil
        if (live && goal != Triple(x, y, veil)) glide(ms, this.x, x, this.y, y, veil, 0f, .3f)
    }

    /** By day the sun comes up out of the sea; in the evening it comes down to where it stays. */
    fun open(veil: Float) {
        if (live) glide(MoveLogic.TURN_MS, if (evening) .6f else .7f, .84f, if (evening) -.2f else .98f, .17f, veil, 1f)
    }

    /** The look has just changed: into the evening the sun sets, and into the day it rises. */
    fun turn(veil: Float) {
        if (!live) return set(veil, sunUp = true)
        moving?.drop()
        goal = Triple(SunTurn.X, SunTurn.Y, veil)
        moving = Movement.play(context, MoveLogic.TURN_MS) {
            val now = if (evening) SunTurn.set(it) else SunTurn.rise(it)
            x = now.x
            y = now.y
            disc = now.light
            glow = now.light
            night = now.night
            glass = now.glass
            this.veil = veil * MoveLogic.ease(.4f, 1f, it)
            changed()
        }
    }

    private fun glide(ms: Float, fromX: Float, toX: Float, fromY: Float, toY: Float, toVeil: Float, toDisc: Float, toGlow: Float = 1f) {
        moving?.drop()
        goal = Triple(toX, toY, toVeil)
        val veil0 = veil
        val disc0 = disc
        val glow0 = glow
        val night0 = night
        val glass0 = glass
        val dark = if (evening) 1f else 0f
        val curve = PathInterpolator(.22f, .8f, .2f, 1f)
        moving = Movement.play(context, ms) {
            val f = curve.getInterpolation(it)
            x = fromX + (toX - fromX) * f
            y = fromY + (toY - fromY) * f
            veil = veil0 + (toVeil - veil0) * f
            disc = disc0 + (toDisc - disc0) * f
            glow = glow0 + (toGlow - glow0) * f
            night = night0 + (dark - night0) * f
            glass = glass0 + (dark - glass0) * f
            changed()
        }
    }
}

/** What there is to see, before any glass: sky, sun and water. The same sums as sky.js on the website. */
private const val SCENE = """
uniform float2 s;uniform float4 u;uniform float n;uniform float veil;uniform float f;uniform float glow;
half3 scene(float2 p,float soft){
  float m=min(s.x,s.y*1.25);float2 q=p/s;float2 c=u.xy*s;float r=u.z*m;float d=length(p-c);
  float3 day=mix(float3(.90,.97,.96),float3(.60,.86,.865),smoothstep(-.1,1.05,q.y*.8+q.x*.32));
  float3 eve=mix(float3(.035,.15,.20),float3(.33,.27,.32),smoothstep(.0,.8,q.y));
  float3 k=mix(day,eve,n);
  float g=max(d-r*.55,0.)/(r*1.02);
  k=mix(k,mix(float3(1.,.86,.56),float3(.98,.47,.27),n),exp(-g*g)*mix(.86,.72,n)*glow);
  float3 sun=mix(float3(1.,.73,.20),float3(1.,.37,.19),smoothstep(c.y-r,c.y+r*.8,p.y));sun=mix(sun,sun*float3(1.,.86,.80),n);
  k=mix(k,sun,smoothstep(soft,-soft,d-r)*u.w);
  float x=q.x;float h=.845-.052*sin(x*3.1+.25)-.03*x+.03*n;
  float3 wa=mix(mix(float3(.40,.78,.78),float3(.16,.60,.63),smoothstep(h,1.,q.y)),mix(float3(.05,.27,.32),float3(.02,.12,.16),smoothstep(h,1.,q.y)),n);
  float e=(p.x-c.x)/(r*(.45+3.9*max(q.y-h,0.)));
  float lit=exp(-e*e)*(.55+.45*sin((q.y-h)*150.+sin(x*21.)*1.6)*clamp(8./soft,0.,1.));
  wa=mix(wa,mix(float3(1.,.80,.50),float3(1.,.50,.28),n),clamp(lit,0.,1.)*mix(.34,.62,n)*glow);
  k=mix(k,wa,smoothstep(-soft*.6,soft*.6,(q.y-h)*s.y));
  return half3(mix(k,mix(float3(.84,.94,.933),float3(.035,.14,.176),n),veil));}
float grain(float2 p){return (fract(sin(dot(p,float2(12.98,78.23)))*43758.5)-.5)/150.;}
"""

/** The sky, seen through ridged glass. */
private const val RIDGES = SCENE + """
half4 main(float2 p){
  float a=fract(p.x/f)*2.-1.;float bend=a*abs(a)*f*1.55-a*f*.45;half3 k=half3(0.);
  for(int i=0;i<3;i++){float o=(float(i)-1.)*.28;k+=scene(p+float2(bend+o*f*.35,0.),1.6);}k/=3.;
  k+=half3(.10,.10,.095)*smoothstep(-.62,-1.,a)*(1.-n*.62)*(1.-veil*.5);k-=half3(.050,.040,.036)*smoothstep(.55,1.,a)*(1.-veil*.5);
  return half4(k+grain(p),1.);}
"""

/** One pane: frosted in the middle, bending what is behind it at the edge, with light caught on the rim. */
private const val PANE = SCENE + """
uniform float2 o;uniform float2 z;uniform float2 rr;uniform float dp;uniform float clear;uniform float dark;
float box(float2 p){float2 c=p-z*.5;float r=c.y<0.?rr.x:rr.y;float2 q=abs(c)-z*.5+r;return length(max(q,0.))+min(max(q.x,q.y),0.)-r;}
half4 main(float2 p){
  float d=-box(p);if(d<0.)return half4(0.);
  float2 e=float2(1.,0.);float2 nn=float2(box(p+e.xy)-box(p-e.xy),box(p+e.yx)-box(p-e.yx));nn/=max(length(nn),.001);
  float edge=clamp(1.-d/(15.*dp),0.,1.);float2 at=p+o-nn*edge*edge*46.*dp;
  float soft=mix(26.,5.,edge)*dp;
  half3 k=scene(at,soft);
  float down=p.y/max(z.y,1.);
  half3 day=mix(k,half3(1.),mix(mix(.52,.34,down),mix(.72,.58,down),1.-clear)*(1.-edge*.45));
  half3 eve=k*mix(.50,.62,edge)+half3(.035,.055,.06)*(1.-down*.5)*mix(1.5,1.,clear);
  k=mix(day,eve,half(dark));
  float lamp=dot(nn,normalize(float2(-.55,-.83)));
  float rim=smoothstep(1.9*dp,.4*dp,d)*smoothstep(0.,.5*dp,d);
  k+=half3(rim*mix(.16,.85,abs(lamp)*abs(lamp))*mix(.9,.5,n));
  k+=half3(1.,.96,.9)*edge*edge*max(lamp,0.)*mix(.22,.10,n);
  k-=half3(edge*edge*max(-lamp,0.)*.05);
  return half4(half3(clamp(k+grain(p),0.,1.)),1.)*half(clamp(d,0.,1.));}
"""

@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private abstract class Lit(private val sky: Sky, code: String) : Drawable() {
    protected val shader = ready.getOrPut(code) { RuntimeShader(code) } // reading the code takes a while, so only once
    private val kept = RenderNode("glass").apply { setUseCompositingLayer(true, null) }
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).also { it.shader = shader }
    private val area = RectF()

    protected fun paintOver(canvas: Canvas, width: Float, height: Float, wide: Float = width, high: Float = height) {
        shader.setFloatUniform("s", width, height)
        shader.setFloatUniform("u", sky.x, sky.y, .2f, sky.disc)
        shader.setFloatUniform("n", sky.night)
        shader.setFloatUniform("glow", sky.glow)
        shader.setFloatUniform("veil", sky.veil)
        shader.setFloatUniform("f", width / 24f)
        area.set(0f, 0f, wide, high)
        canvas.drawRect(area, paint)
    }

    protected fun hasKept(wide: Int, high: Int) = kept.hasDisplayList() && kept.width == wide && kept.height == high

    /** Draws the picture that the graphics chip has kept, after making a new one if it has to be drawn [again]. */
    protected fun keep(canvas: Canvas, wide: Int, high: Int, again: Boolean, draw: (Canvas) -> Unit) {
        if (wide <= 0 || high <= 0) return
        if (!canvas.isHardwareAccelerated) return draw(canvas)
        if (again || !hasKept(wide, high)) {
            kept.setPosition(0, 0, wide, high)
            val on = kept.beginRecording(wide, high)
            try {
                draw(on)
            } finally {
                kept.endRecording()
            }
        }
        canvas.drawRenderNode(kept)
    }

    override fun setAlpha(alpha: Int) {}
    override fun setColorFilter(colorFilter: ColorFilter?) {}

    @Deprecated("Deprecated in Java")
    override fun getOpacity() = PixelFormat.TRANSLUCENT

    private companion object {
        val ready = HashMap<String, RuntimeShader>()
    }
}

@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private class LiveSky(private val sky: Sky) : Lit(sky, RIDGES) {
    private var drawn = -1

    override fun draw(canvas: Canvas) {
        // While the sun moves, half as fine is enough, and four times less work.
        val part = if (sky.moves && canvas.isHardwareAccelerated) 2 else 1
        val wide = bounds.width() / part
        val high = bounds.height() / part
        val save = canvas.save()
        canvas.scale(bounds.width() / wide.coerceAtLeast(1).toFloat(), bounds.height() / high.coerceAtLeast(1).toFloat())
        keep(canvas, wide, high, drawn != sky.turns) { paintOver(it, wide.toFloat(), high.toFloat()) }
        canvas.restoreToCount(save)
        drawn = sky.turns
    }
}

@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private class LivePane(context: Context, private val sky: Sky, top: Float, low: Float, private val clear: Boolean) : Lit(sky, PANE) {
    private val topPx = context.dpF(top)
    private val lowPx = context.dpF(low)
    private val dp = context.dpF(1f)
    private val here = IntArray(2)
    private val root = IntArray(2)
    private var drawn = -1
    private var drawnX = 0
    private var drawnY = 0
    private var drawnAt = 0L

    override fun draw(canvas: Canvas) {
        var view: Drawable.Callback? = callback
        while (view is Drawable) view = view.callback
        val on = view as? View ?: return
        val back = on.rootView
        on.getLocationInWindow(here)
        back.getLocationInWindow(root)
        val x = here[0] - root[0]
        val y = here[1] - root[1]
        val wide = bounds.width()
        val high = bounds.height()
        val now = SystemClock.uptimeMillis()
        val other = drawn != sky.turns || x != drawnX || y != drawnY
        val away = y > back.height || y + high < 0
        // What is behind frosted glass may come a moment late. Nobody sees it, and scrolling stays smooth.
        val again = !hasKept(wide, high) || other && !away && now - drawnAt >= LATE_MS
        if (again) {
            drawn = sky.turns
            drawnX = x
            drawnY = y
            drawnAt = now
        }
        keep(canvas, wide, high, again) { glass(it, x, y, back) }
    }

    private fun glass(canvas: Canvas, x: Int, y: Int, back: View) {
        val most = minOf(bounds.width(), bounds.height()) / 2f
        shader.setFloatUniform("o", x.toFloat(), y.toFloat())
        shader.setFloatUniform("z", bounds.width().toFloat(), bounds.height().toFloat())
        shader.setFloatUniform("rr", minOf(topPx, most), minOf(lowPx, most))
        shader.setFloatUniform("dp", dp)
        shader.setFloatUniform("clear", if (clear) 1f else 0f)
        shader.setFloatUniform("dark", sky.glass)
        paintOver(canvas, back.width.toFloat(), back.height.toFloat(), bounds.width().toFloat(), bounds.height().toFloat())
    }

    private companion object {
        const val LATE_MS = 32L
    }
}
