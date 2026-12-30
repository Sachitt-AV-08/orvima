package `in`.orvima.daemon

import android.content.Context
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RuntimeShader
import android.graphics.Shader
import android.os.Build
import android.provider.Settings
import android.view.View
import androidx.annotation.RequiresApi
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.sin

/**
 * Night over the sea, with Nila as the moon: a thin crescent while she listens, filling while she thinks, full and
 * glowing while she speaks. The same picture as the page on the computer. Before Android 13 it is a simpler one.
 */
class MoonSky(context: Context) : View(context) {
    private val shader = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) NightShader() else null
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val still = Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f

    /** Where the moon and the horizon are, in pixels. */
    private val place = floatArrayOf(0f, 0f, 0f, 0f)
    private val placeGoal = floatArrayOf(0f, 0f, 0f, 0f)
    private var lit = .8f
    private var glow = 0f
    private var voice = 0f
    private var dawn = 0f
    private var goal = moonFor(NilaMood.START)
    private var mood = NilaMood.START
    private var last = 0L
    private val born = System.nanoTime()

    /** How loud Nila is at this moment, from 0 to 1. */
    var loud: () -> Float = { 0f }

    /** The water stands still while someone types, so that the keys always come first. */
    var calm = false
        set(on) {
            if (field == on) return
            field = on
            invalidate()
        }

    init {
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO // the words beside it say the same
    }

    fun show(next: NilaMood) {
        if (next == mood) return
        mood = next
        goal = moonFor(next)
        invalidate()
    }

    fun put(x: Float, y: Float, r: Float, horizon: Float) {
        val first = placeGoal[2] == 0f
        placeGoal[0] = x
        placeGoal[1] = y
        placeGoal[2] = r
        placeGoal[3] = horizon
        if (first || still) placeGoal.copyInto(place)
        invalidate()
    }

    private val again = Runnable { invalidate() }

    override fun onDetachedFromWindow() {
        removeCallbacks(again)
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        val t = System.nanoTime()
        val dt = ((t - last) / 1e9f).coerceIn(0f, .1f)
        last = t
        val seconds = if (still) 4f else ((t - born) / 1e9f) % 3600f
        // Thinking, it fills and falls back a little, like breathing.
        val wantLit = goal.lit + if (mood == NilaMood.THINKING && !still) .10f * sin(seconds / .7f) else 0f
        val wantVoice = if (mood == NilaMood.SPEAKING && !still) loud() else 0f
        val wantDawn = if (mood == NilaMood.ENDED) 1f else 0f
        fun ease(from: Float, to: Float, speed: Float) = if (still) to else from + (to - from) * (1f - exp(-dt * speed))
        lit = ease(lit, wantLit, 2.6f)
        glow = ease(glow, goal.glow, 2.6f)
        dawn = ease(dawn, wantDawn, 2.6f)
        voice = ease(voice, wantVoice, if (wantVoice > voice) 18f else 7f)
        var moving = abs(lit - wantLit) > .004f || abs(glow - goal.glow) > .004f || abs(dawn - wantDawn) > .004f
        for (i in place.indices) {
            place[i] = ease(place[i], placeGoal[i], 6f)
            if (abs(place[i] - placeGoal[i]) > .5f) moving = true
        }
        if (shader != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            shader.set(width.toFloat(), height.toFloat(), place, lit, glow, voice, dawn, seconds)
            paint.shader = shader
            canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), paint)
        } else {
            plain(canvas)
        }
        if (still) return
        // Quick while something changes. Otherwise only the water moves, and that can be slow, to spare the battery.
        removeCallbacks(again)
        if (calm && !moving) return
        postDelayed(again, if (moving || mood == NilaMood.SPEAKING || mood == NilaMood.THINKING) 33L else 125L)
    }

    /** For a phone that has no shaders of its own. */
    private fun plain(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        val (x, y, r, sea) = place
        paint.reset()
        paint.isAntiAlias = true
        paint.shader = LinearGradient(0f, 0f, 0f, sea, TOP, LOW, Shader.TileMode.CLAMP)
        canvas.drawRect(0f, 0f, w, sea, paint)
        paint.shader = LinearGradient(0f, sea, 0f, h, WATER, DEEP, Shader.TileMode.CLAMP)
        canvas.drawRect(0f, sea, w, h, paint)
        paint.shader = null
        for (i in 0 until 26) {
            paint.color = Color.argb(60 + i * 37 % 120, 205, 238, 255)
            canvas.drawCircle((i * 127 % 101) / 101f * w, (i * 61 % 53) / 53f * sea * .8f, 1.2f + i % 3 * .5f, paint)
        }
        val halo = r * (1.7f + .9f * glow + .5f * voice)
        paint.shader = RadialGradient(
            x, y, halo, intArrayOf(Color.argb((60 + 130 * glow).toInt(), 214, 236, 226), Color.TRANSPARENT), floatArrayOf(r / halo * .8f, 1f), Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(x, y, halo, paint)
        paint.shader = null
        paint.color = DARK_SIDE
        canvas.drawCircle(x, y, r, paint)
        canvas.save()
        canvas.rotate(-26f, x, y)
        // The lit side: half the edge, and back along the line between day and night.
        val k = cos(PI.toFloat() * lit)
        val half = Path().apply {
            addArc(x - r, y - r, x + r, y + r, -90f, 180f)
            arcTo(x - abs(k) * r, y - r, x + abs(k) * r, y + r, 90f, if (k > 0) -180f else 180f, false)
        }
        paint.color = MOON
        paint.maskFilter = if (glow > .3f) BlurMaskFilter(r * .04f, BlurMaskFilter.Blur.SOLID) else null
        canvas.drawPath(half, paint)
        paint.maskFilter = null
        canvas.restore()
        for (i in 0 until 16) {
            val down = i / 16f
            val wide = r * (.3f + 1.9f * down) * (1f + voice) * (.55f + .45f * sin(i * 2.4f + (System.nanoTime() / 9e8f % 1000f)))
            paint.color = Color.argb(((.10f + .35f * lit + .3f * glow) * (1f - down * .7f) * 255).toInt().coerceIn(0, 255), 205, 230, 222)
            val at = sea + (h - sea) * (down * .92f + .04f)
            canvas.drawRoundRect(x - wide, at, x + wide, at + 2f + down * 3f, 3f, 3f, paint)
        }
    }

    private companion object {
        val TOP = Color.parseColor("#020A13")
        val LOW = Color.parseColor("#0C3A47")
        val WATER = Color.parseColor("#0B3A44")
        val DEEP = Color.parseColor("#031219")
        val DARK_SIDE = Color.parseColor("#12323C")
        val MOON = Color.parseColor("#F2F3E4")
    }
}

/** The night of the page on the computer, in Android's words. */
@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private class NightShader : RuntimeShader(NIGHT) {
    fun set(w: Float, h: Float, place: FloatArray, lit: Float, glow: Float, voice: Float, dawn: Float, time: Float) {
        setFloatUniform("s", w, h)
        setFloatUniform("m", place[0], place[1], place[2], place[3])
        setFloatUniform("n", lit, glow, voice, dawn)
        setFloatUniform("t", time, w / 20f)
    }
}

private const val NIGHT = """
uniform float2 s;uniform float4 m;uniform float4 n;uniform float2 t;
float hs(float2 c){return fract(sin(dot(c,float2(127.1,311.7)))*43758.5453);}
float ns(float2 p){float2 i=floor(p);float2 f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hs(i),hs(i+float2(1.,0.)),f.x),mix(hs(i+float2(0.,1.)),hs(i+float2(1.,1.)),f.x),f.y);}
float3 scene(float2 p){
  float2 c=m.xy;float r=m.z;float h=m.w;float d=length(p-c);float up=clamp(p.y/h,0.,1.);float T=t.x;float lit=n.x;float v=n.z;
  float3 k=mix(float3(.008,.040,.075),float3(.045,.215,.270),pow(up,1.7));
  k+=float3(.10,.17,.18)*exp(-max(h-p.y,0.)/(s.y*.085));
  k+=n.w*(float3(.46,.22,.125)*exp(-max(h-p.y,0.)/(s.y*.075))+float3(.10,.07,.05)*pow(up,3.))*(.55+.45*smoothstep(s.x,0.,p.x));
  float cell=max(26.,s.x*.062);float2 cs=p/cell;float2 ci=floor(cs);float hh=hs(ci);
  if(hh>.80&&d>r){float2 at=float2(hs(ci+3.1),hs(ci+7.7))*.7+.15;k+=float3(.80,.93,1.)*smoothstep(2.6+hh*1.4,.2,length(fract(cs)-at)*cell)*(.2+.7*hs(ci+1.7))*(.8+.2*sin(T*1.7+hh*90.))*smoothstep(.95,.35,up)*(1.-n.w*.7);}
  float g=n.y;
  k+=float3(.46,.63,.67)*(.10+.30*lit+.24*g)*exp(-pow(max(d-r*.7,0.)/(r*(1.0+.55*g+.35*v)),1.25));
  k+=float3(.92,.93,.80)*g*(.14+.30*v)*exp(-max(d-r,0.)/(r*.30));
  if(d<r+2.){float2 q=(p-c)/r;float z=sqrt(max(0.,1.-dot(q,q)));float3 N=float3(q.x,q.y,z);
    float a=3.14159*(1.-lit);float3 L=float3(sin(a)*.86/.957,sin(a)*.42/.957,cos(a));float li=smoothstep(-.05,.20+.25*lit,dot(N,L));
    float2 w=q*1.7/(1.+.35*z)+float2(3.1,1.4);float sea=smoothstep(.36,.74,ns(w*1.55+ns(w*3.7)*.55)*.55+ns(w*3.9+7.)*.28+ns(w*8.3)*.17);float fine=ns(w*9.)*.45+ns(w*19.)*.3+ns(w*41.)*.25;
    float3 mo=mix(float3(.985,.985,.945),float3(.70,.785,.79),sea*.62)*(.93+.10*fine);mo*=.86+.14*z;mo=mix(mo,float3(1.,.985,.90),g*.35);
    float3 dark=k*.62+float3(.045,.095,.115)*(.8+.4*z);
    k=mix(k,mix(dark,mo,li),smoothstep(1.,-1.,d-r));}
  if(p.y>h-1.5){float y=max(p.y-h,0.)/s.y;
    float3 wa=mix(float3(.040,.205,.250),float3(.006,.060,.090),smoothstep(0.,.30,y));wa+=n.w*float3(.34,.17,.10)*exp(-y*14.);
    float per=1./(y+.030);float w1=sin(per*2.6+T*1.1+p.x/s.y*3.);float w2=ns(float2(p.x/s.y*(5.+per*.55),per*3.2+T*.55));float w3=ns(float2(p.x/s.y*(16.+per*1.3)+T*.12,per*7.-T*.8));
    wa+=float3(.030,.075,.085)*(w2-.45)*smoothstep(0.,.04,y);wa+=float3(.02,.05,.055)*w1*.4*smoothstep(.0,.05,y);
    float sway=(w2-.5)*r*(.5+2.8*y+1.3*v);float wide=r*(.40+2.1*y)*(1.+1.15*v*(.5+w1*.5));
    float path=exp(-pow(abs((p.x-c.x+sway)/wide),2.));float gl=smoothstep(.60-.26*path-.12*v,.80,w3*.62+w2*.42);
    float bright=(.13+.50*lit+.30*g+.65*v);
    wa+=float3(.80,.90,.87)*path*bright*(.16+1.15*gl)*smoothstep(-.001,.012,y+.004);
    wa+=float3(.36,.56,.60)*bright*.16*exp(-pow(abs((p.x-c.x)/(r*4.5)),2.))*gl;
    k=mix(k,wa,smoothstep(-1.,1.,p.y-h));k+=float3(.16,.25,.26)*exp(-abs(p.y-h)/1.6)*(.5+lit*.5);}
  return k;}
half4 main(float2 p){
  float f=t.y;float a=fract(p.x/f)*2.-1.;float d=length((p-m.xy)*float2(1.,.72));float G=smoothstep(m.z*1.15,m.z*3.4,d);float b=(a*abs(a)*f*1.5-a*f*.45)*G;
  float3 k=scene(p+float2(b,0.));
  k+=float3(.030,.052,.056)*smoothstep(-.66,-1.,a)*G;k-=float3(.020,.024,.024)*smoothstep(.55,1.,a)*G;
  k+=(fract(sin(dot(p,float2(12.98,78.23)))*43758.5)-.5)/150.;return half4(half3(clamp(k,0.,1.)),1.);}
"""
