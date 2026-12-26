/* The Orvima sky: a sun over water seen through ridged glass. One small shader, drawn only when something changes.
   sky(canvas, () => ({x, y, r, night, rib})) returns redraw(). x and y are the sun's centre, 0 to 1 from the top left; r is its radius as a share of the screen's shorter side.
   Optional: deep (0 to 1, a dark night with stars), moon (1 draws the disc as the moon), waves (0 to 1) with time in seconds, clear (1 takes the ridges out of the glass),
   and ring [x, y, radius in pixels, how much is drawn, how inked, shown, dot shown] for the logo in the homepage's opening. */
window.sky = (cv, look) => {
  const g = cv.getContext('webgl', { antialias: false, alpha: false, powerPreference: 'low-power' });
  if (!g) { cv.style.background = 'linear-gradient(160deg,#e6f7f4,#9fdcdc 55%,#46aeb1)'; return () => { cv.style.filter = look().night > .5 ? 'brightness(.35)' : 'none' } }
  const sh = (t, s) => { const o = g.createShader(t); g.shaderSource(o, s); g.compileShader(o); return o }, p = g.createProgram();
  g.attachShader(p, sh(g.VERTEX_SHADER, 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}'));
  g.attachShader(p, sh(g.FRAGMENT_SHADER, `precision highp float;
uniform vec2 s;uniform vec4 u;uniform vec2 w;uniform vec4 z;uniform vec4 o;uniform vec3 e;
float hs(vec2 c){return fract(sin(dot(c,vec2(127.1,311.7)))*43758.5453);}
vec3 scene(vec2 p){ // p in pixels, y down
  float n=w.x,m=min(s.x,s.y*1.25);vec2 q=p/s,c=u.xy*s;float r=u.z*m,d=length(p-c);
  vec3 day=mix(vec3(.90,.97,.96),vec3(.60,.86,.865),smoothstep(-.1,1.05,q.y*.8+q.x*.32));
  vec3 eve=mix(vec3(.035,.15,.20),vec3(.33,.27,.32),smoothstep(.0,.8,q.y));
  vec3 k=mix(day,eve,n);
  if(z.w>0.){k=mix(k,mix(vec3(.006,.030,.062),vec3(.030,.125,.180),smoothstep(0.,.85,q.y)),z.w);
    vec2 cs=p/(m*.036),ci=floor(cs);float hh=hs(ci);if(hh>.74){vec2 at=vec2(hs(ci+3.1),hs(ci+7.7))*.7+.15;float ds=length(fract(cs)-at)*m*.036;k+=vec3(.85,.95,1.)*z.w*smoothstep(1.9+hh*1.2,.2,ds)*(.35+.65*hs(ci+1.7))*(.75+.25*sin(z.x*2.6+hh*90.))*smoothstep(.78,.35,q.y);}}
  k=mix(k,mix(vec3(.56,.66,.80),vec3(1.,.70,.50),smoothstep(.02,.82,q.y)),4.*n*(1.-n)*.88*min(1.,z.y*1.6)); // dawn, between night and morning
  k+=mix(vec3(1.,.40,.20),vec3(.16,.30,.38),u.w)*.42*n*z.y*exp(-pow(d/(r*2.6),2.))*(1.-.45*z.w);
  k=mix(k,mix(mix(vec3(1.,.86,.56),vec3(.98,.47,.27),n),vec3(.27,.46,.54),u.w),exp(-pow(max(d-r*.55,0.)/(r*1.02),2.))*mix(.86,.72,n)*(1.-.35*z.w));
  vec3 sun=mix(vec3(1.,.73,.20),vec3(1.,.37,.19),smoothstep(c.y-r,c.y+r*.8,p.y));sun=mix(sun,sun*vec3(1.,.86,.80),n);sun=mix(sun,mix(vec3(.97,.99,.96),vec3(.72,.86,.88),smoothstep(-r,r,dot(p-c,vec2(.55,.83)))),u.w); // the same disc comes back as the moon
  k=mix(k,sun,smoothstep(1.6,-1.6,d-r));
  float x=q.x,h=.845-.052*sin(x*3.1+.25)-.03*x+.03*n,X=p.x/m,T=z.x;h+=z.y*(.011*sin(X*6.+T*1.2)+.006*sin(X*13.-T*1.7)+.003*sin(X*27.+T*2.3)); // the shore, and its waves
  vec3 wa=mix(mix(vec3(.40,.78,.78),vec3(.16,.60,.63),smoothstep(h,1.,q.y)),mix(vec3(.05,.27,.32),vec3(.02,.12,.16),smoothstep(h,1.,q.y)),n);
  wa=mix(wa,mix(vec3(.012,.085,.115),vec3(.004,.030,.048),smoothstep(h,1.,q.y)),z.w*.8);
  float up=mix(1.,smoothstep(-r,r*.9,h*s.y-c.y),max(z.y,z.w));
  float lit=up*exp(-pow((p.x-c.x)/(r*(.45+1.3*max(q.y-h,0.)*3.)),2.))*(.55+.45*sin((q.y-h)*150.+sin(x*21.)*1.6));
  wa=mix(wa,mix(mix(vec3(1.,.80,.50),vec3(1.,.50,.28),n),vec3(.62,.82,.86),u.w),clamp(lit,0.,1.)*mix(.34,.62,n));wa=mix(wa,mix(vec3(.93,.60,.50),vec3(.24,.42,.52),smoothstep(h,1.,q.y)),4.*n*(1.-n)*.6*min(1.,z.y*1.6));
  if(z.y>0.)for(int i=1;i<4;i++){float j=float(i),y=h+.028*j*(1.+.35*j)+z.y*(.007+.003*j)*sin(X*(8.-j*1.3)+T*(.9+.35*j)+j*2.1)+.003*sin(X*21.+j*4.-T*1.6),dy=(q.y-y)*s.y;
    float near=exp(-pow((p.x-c.x)/(r*(1.6+j*.9)),2.))*up;wa=mix(wa,wa*(1.-.13*j*.6),z.y*smoothstep(0.,1.5,dy));wa+=z.y*mix(vec3(.05,.13,.15),mix(vec3(1.,.55,.30),vec3(.45,.65,.70),u.w),near)*(.35+.55*near)*exp(-abs(dy-1.)/(1.2+j*.7))*(.55+.45*sin(X*(17.-j*3.)+T*1.4+j));}
  return mix(k,wa,smoothstep(-.8,.8,(q.y-h)*s.y));}
void main(){vec2 p=vec2(gl_FragCoord.x,s.y-gl_FragCoord.y);
  float f=w.y,a=fract(p.x/f)*2.-1.,G=smoothstep(0.,.25,(1.-z.z)*1.25-p.x/s.x),bend=(a*abs(a)*f*1.55-a*f*.45)*G; // the ridged glass slides in from the left
  vec3 k=vec3(0.);for(int i=0;i<4;i++){float oo=(float(i)-1.5)*.22;vec2 z=p+vec2(bend+oo*f*.35*G,0.);z.x+=0.;vec3 t=scene(z);k+=t;}k*=.25;
  k+=vec3(.10,.10,.095)*smoothstep(-.62,-1.,a)*(1.-w.x*.62)*G;k-=vec3(.050,.040,.036)*smoothstep(.55,1.,a)*G;
  if(e.y>0.){ // the ring of the logo: a bent glass rod, 280 degrees of it, drawn round to the gap where the sun waits
    vec2 v=p-o.xy;float R=o.z,W=R*.206,l=length(v),A=-.0873,sp=4.8869*o.w,g2=mod(atan(v.y,v.x)-A,6.28318);vec2 ca=vec2(cos(A),sin(A))*R,cb=vec2(cos(A+sp),sin(A+sp))*R,dr;float ds;
    if(g2<=sp){dr=v/max(l,.01)*sign(l-R);ds=abs(l-R);}else{vec2 a1=v-ca,b1=v-cb;float la=length(a1),lb=length(b1);if(la<lb){ds=la;dr=a1/max(la,.01);}else{ds=lb;dr=b1/max(lb,.01);}}
    float on=e.y*smoothstep(0.,.06,o.w),q1=ds/W,sha=smoothstep(W*2.6,W*.4,ds);k*=1.-.20*on*sha*(1.-e.x);
    if(ds<W+1.5){vec3 b=scene(p-dr*pow(min(q1,1.),1.7)*W*3.4);b=b*1.10+vec3(.015,.05,.055);b=mix(b,vec3(.86,1.,.99),.16+.34*smoothstep(.45,1.,q1)+.10*(1.-w.x));
      float side=dot(dr,normalize(vec2(-.55,-.83)));b+=vec3(1.)*(.62*smoothstep(.30,.95,side)*smoothstep(.22,.5,q1)*smoothstep(.92,.62,q1)+.55*smoothstep(.80,1.,q1)*(.35+.65*max(side,0.)));b+=vec3(1.,.52,.26)*.55*exp(-pow(length(p-u.xy*s)/(R*.95),2.))*smoothstep(.2,1.,q1)*w.x; // the sun catches the rod
      b=mix(b,mix(vec3(.0235,.157,.1725),vec3(.93,.98,.97),w.x),e.x);k=mix(k,b,on*smoothstep(.8,-.8,ds-W));}
    float dd=length(v-vec2(.70711,-.70711)*R)-R*.308;vec2 dc=o.xy+vec2(.70711,-.70711)*R;k=mix(k,mix(mix(vec3(1.,.63,.17),vec3(1.,.32,.16),smoothstep(-1.,.8,(p.y-dc.y)/(R*.308))),vec3(1.,.455,.25),e.x),e.z*smoothstep(.8,-.8,dd));}
  k+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.98,78.23)))*43758.5)-.5)/170.;
  gl_FragColor=vec4(k,1.);}`));
  g.linkProgram(p); g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW); g.enableVertexAttribArray(0); g.bindAttribLocation(p, 0, 'a'); g.vertexAttribPointer(g.getAttribLocation(p, 'a'), 2, g.FLOAT, false, 0, 0);
  const at = n => g.getUniformLocation(p, n), S = at('s'), U = at('u'), V = at('w'), Z = at('z'), O = at('o'), E = at('e'); let asked = 0;
  const draw = () => { asked = 0; const q = Math.min(1, 1500 / cv.clientWidth), W = Math.round(cv.clientWidth * q), H = Math.round(cv.clientHeight * q), l = look(); if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; g.viewport(0, 0, W, H) } g.uniform2f(S, W, H); g.uniform4f(U, l.x, l.y, l.r, l.moon || 0); g.uniform2f(V, l.night, Math.max(17, W / 46) * (l.rib || 1)); g.uniform4f(Z, l.time || 0, l.waves || 0, l.clear || 0, l.deep || 0); const o = l.ring || [0, 0, 0, 0, 0, 0, 0]; g.uniform4f(O, o[0] * q, o[1] * q, o[2] * q, o[3]); g.uniform3f(E, o[4], o[5], o[6]); g.drawArrays(g.TRIANGLES, 0, 3) };
  const ask = () => { asked ||= requestAnimationFrame(draw) }; addEventListener('resize', ask); cv.addEventListener('webglcontextlost', e => e.preventDefault()); cv.addEventListener('webglcontextrestored', () => location.reload()); draw(); return ask;
};
