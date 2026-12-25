/* The Orvima sky: a sun over water seen through ridged glass. One small shader, drawn only when something changes.
   sky(canvas, () => ({x, y, r, night, rib})) returns redraw(). x and y are the sun's centre, 0 to 1 from the top left; r is its radius as a share of the screen's shorter side. */
window.sky = (cv, look) => {
  const g = cv.getContext('webgl', { antialias: false, alpha: false, powerPreference: 'low-power' });
  if (!g) { cv.style.background = 'linear-gradient(160deg,#e6f7f4,#9fdcdc 55%,#46aeb1)'; return () => { cv.style.filter = look().night > .5 ? 'brightness(.35)' : 'none' } }
  const sh = (t, s) => { const o = g.createShader(t); g.shaderSource(o, s); g.compileShader(o); return o }, p = g.createProgram();
  g.attachShader(p, sh(g.VERTEX_SHADER, 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}'));
  g.attachShader(p, sh(g.FRAGMENT_SHADER, `precision highp float;
uniform vec2 s;uniform vec4 u;uniform vec2 w;
vec3 scene(vec2 p){ // p in pixels, y down
  float n=w.x,m=min(s.x,s.y*1.25);vec2 q=p/s,c=u.xy*s;float r=u.z*m,d=length(p-c);
  vec3 day=mix(vec3(.90,.97,.96),vec3(.60,.86,.865),smoothstep(-.1,1.05,q.y*.8+q.x*.32));
  vec3 eve=mix(vec3(.035,.15,.20),vec3(.33,.27,.32),smoothstep(.0,.8,q.y));
  vec3 k=mix(day,eve,n);
  k=mix(k,mix(vec3(1.,.86,.56),vec3(.98,.47,.27),n),exp(-pow(max(d-r*.55,0.)/(r*1.02),2.))*mix(.86,.72,n));
  vec3 sun=mix(vec3(1.,.73,.20),vec3(1.,.37,.19),smoothstep(c.y-r,c.y+r*.8,p.y));sun=mix(sun,sun*vec3(1.,.86,.80),n);
  k=mix(k,sun,smoothstep(1.6,-1.6,d-r));
  float x=q.x,h=.845-.052*sin(x*3.1+.25)-.03*x+.03*n; // the shore
  vec3 wa=mix(mix(vec3(.40,.78,.78),vec3(.16,.60,.63),smoothstep(h,1.,q.y)),mix(vec3(.05,.27,.32),vec3(.02,.12,.16),smoothstep(h,1.,q.y)),n);
  float lit=exp(-pow((p.x-c.x)/(r*(.45+1.3*max(q.y-h,0.)*3.)),2.))*(.55+.45*sin((q.y-h)*150.+sin(x*21.)*1.6));
  wa=mix(wa,mix(vec3(1.,.80,.50),vec3(1.,.50,.28),n),clamp(lit,0.,1.)*mix(.34,.62,n));
  return mix(k,wa,smoothstep(-.8,.8,(q.y-h)*s.y));}
void main(){vec2 p=vec2(gl_FragCoord.x,s.y-gl_FragCoord.y);
  float f=w.y,a=fract(p.x/f)*2.-1.,bend=a*abs(a)*f*1.55-a*f*.45;
  vec3 k=vec3(0.);for(int i=0;i<4;i++){float o=(float(i)-1.5)*.22;vec2 z=p+vec2(bend+o*f*.35,0.);z.x+=0.;vec3 t=scene(z);k+=t;}k*=.25;
  k+=vec3(.10,.10,.095)*smoothstep(-.62,-1.,a)*(1.-w.x*.62);k-=vec3(.050,.040,.036)*smoothstep(.55,1.,a);
  k+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.98,78.23)))*43758.5)-.5)/170.;
  gl_FragColor=vec4(k,1.);}`));
  g.linkProgram(p); g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW); g.enableVertexAttribArray(0); g.bindAttribLocation(p, 0, 'a'); g.vertexAttribPointer(g.getAttribLocation(p, 'a'), 2, g.FLOAT, false, 0, 0);
  const at = n => g.getUniformLocation(p, n), S = at('s'), U = at('u'), V = at('w'); let asked = 0;
  const draw = () => { asked = 0; const q = Math.min(1, 1500 / cv.clientWidth), W = Math.round(cv.clientWidth * q), H = Math.round(cv.clientHeight * q), l = look(); if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; g.viewport(0, 0, W, H) } g.uniform2f(S, W, H); g.uniform4f(U, l.x, l.y, l.r, 0); g.uniform2f(V, l.night, Math.max(17, W / 46) * (l.rib || 1)); g.drawArrays(g.TRIANGLES, 0, 3) };
  const ask = () => { asked ||= requestAnimationFrame(draw) }; addEventListener('resize', ask); cv.addEventListener('webglcontextlost', e => e.preventDefault()); cv.addEventListener('webglcontextrestored', () => location.reload()); draw(); return ask;
};
