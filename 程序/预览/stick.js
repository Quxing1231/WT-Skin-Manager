/* 往车上贴图：一张贴纸 = 从哪个方向（水平角、俯角）贴 + 车上一点 + 宽几米 + 转几度 + 翻不翻。
   每张车身贴图配一张「贴纸层」，按空间位置烘焙出来；主画面直接采样贴纸层，所以看到的就是导出的：
   跨零件的缝自动对齐，左右共用一块贴图的地方会自己在另一面也出现。look.html 和命令行（skin.py stick）共用。 */
const STICK = (() => {
  const list = [], layers = new Map(), shines = new Map(), skip = new Set(), opt = {deep: .3, big: true, once: true};
  let coat = null;                                      // 整车底色：{a, b 两头的颜色 "#rrggbb", dir "" 单色 / "x" 前后 / "y" 上下, keep, alpha, feel}
  const NOT = /track|(?:^|_)net_|rope|antenna|glass|interior|cockpit|_seat_|pilot|propmask|_blur/;
  const V2 = `#version 300 es
in vec3 p;in vec3 n;in vec2 u;in vec2 w;uniform vec2 off;uniform vec3 A,I,J,F;uniform float flat_;out vec3 P;out vec3 N;out vec2 U;
void main(){P=p;N=n;U=u;vec3 d=p-A;gl_Position=flat_>0.?vec4((u+off)*2.-1.,0.,1.):vec4(2.*dot(d,I),2.*dot(d,J),-dot(d,F)*flat_*-1.,1.);}`;
  const DEPTH = `#version 300 es
precision highp float;in vec3 P;in vec3 N;in vec2 U;out vec4 o;uniform vec3 A,F;uniform float id,near;void main(){float d=dot(P-A,F);if(near>0.&&abs(d)>near)discard;o=vec4(d,id,0.,1.);}`;
  // 这个像素在不在贴纸里、看不看得见、朝不朝着贴的方向
  const HIT = `precision highp float;in vec3 P;in vec3 N;in vec2 U;uniform vec3 A,I,J,F;uniform sampler2D D;uniform float deep,near;
vec3 place(){vec3 d=P-A;vec2 s=vec2(dot(d,I),dot(d,J))+.5;if(min(s.x,s.y)<0.||max(s.x,s.y)>1.)return vec3(0.);
 float f=dot(normalize(N),F),k=smoothstep(.2,.32,f);if(k<=0.||(near>0.&&abs(dot(d,F))>near)||texture(D,s).r-dot(d,F)>deep)return vec3(0.);return vec3(s,k);}`;
  const BAKE = `#version 300 es
${HIT}uniform sampler2D G,K;uniform vec2 full;uniform float flip,alpha,once,soft;uniform vec4 crop;uniform vec2 size;out vec4 o;void main(){vec3 h=place();if(h.z<=0.||(once>0.&&texture(K,gl_FragCoord.xy/full).r>.5))discard;vec2 q=vec2(flip>0.?1.-h.x:h.x,1.-h.y),e=min(h.xy,1.-h.xy)*size;o=texture(G,mix(crop.xy,crop.zw,q))*h.z*alpha*(soft>0.?smoothstep(0.,soft*min(size.x,size.y)*.5,min(e.x,e.y)):1.);if(o.a<.004)discard;}`;
  // 质感层：光滑多少、金属多少、原来的凹凸压平多少（都乘过透明度），写进 _n 贴图
  const SHINE = `#version 300 es
${HIT}uniform sampler2D G,K;uniform vec2 full;uniform float flip,alpha,once,soft;uniform vec4 crop;uniform vec2 size;uniform vec3 feel;uniform float mat;out vec4 o;void main(){vec3 h=place();if(h.z<=0.||(once>0.&&texture(K,gl_FragCoord.xy/full).r>.5))discard;
 vec2 q=vec2(flip>0.?1.-h.x:h.x,1.-h.y),e=min(h.xy,1.-h.xy)*size;float a=texture(G,mix(crop.xy,crop.zw,q)).a*h.z*(soft>0.?smoothstep(0.,soft*min(size.x,size.y)*.5,min(e.x,e.y)):1.);if(a<.004)discard;o=mat>0.?vec4(feel*a,a):vec4(0.,0.,feel.z*a,0.);}`;
  // 整车底色：按空间位置渐变，跨零件不断。keep = 原来贴图的深浅（铆钉、缝、脏旧）留多少
  const COAT = `#version 300 es
precision highp float;in vec3 P;in vec3 N;in vec2 U;uniform sampler2D G,K;uniform vec2 full;uniform vec3 c0,c1,dir,feel;uniform float keep,alpha,lo,hi,shine;out vec4 o;void main(){if(shine>0.){o=vec4(feel*alpha,alpha);return;}
 vec3 c=mix(c1,c0,texture(K,gl_FragCoord.xy/full).r>.5?.5:smoothstep(lo,hi,dot(P,dir))),w=vec3(.3,.59,.11);float l=dot(texture(G,U).rgb,w),m=dot(textureLod(G,U,20.).rgb,w);c*=mix(1.,clamp(l/max(m,.03),.35,1.7),keep);o=vec4(min(c,1.)*alpha,alpha);}`;
  /** 质感：[光滑, 金属, 压平凹凸]。镜面的数值照用户自己做过的那一套（236 / 255） */
  const FEELS = {"": null, matte: [.22, 0, 0], gloss: [.8, 0, 0], mirror: [.925, 1, 1]};
  /** 一张贴纸写进 _n 的：[光滑, 金属, 压平凹凸, 1 = 光滑金属也换 / 0 = 只压平]。flat：把底下原厂的防滑纹、板纹压平（插画上不再透出纹路），材质照原来的 */
  const feelOf = (s) => { const f = FEELS[s.feel || ""], fl = Math.min(1, Math.max(0, +s.flat || 0)); return f ? [f[0], f[1], Math.max(f[2], fl), 1] : fl > 0 ? [0, 0, fl, 0] : null };
  const COVER = `#version 300 es
precision highp float;in vec3 P;in vec3 N;in vec2 U;out vec4 o;void main(){o=vec4(1.);}`;
  const QUAD = `#version 300 es
in vec3 p;void main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}`;
  // 只往没有零件用到的空隙里外扩，不会溢到别的零件
  const GROW = `#version 300 es
precision highp float;uniform sampler2D L,C;out vec4 o;void main(){ivec2 q=ivec2(gl_FragCoord.xy),z=textureSize(L,0);o=texelFetch(L,q,0);if(o.a>0.||texelFetch(C,q,0).r>.5)return;
 for(int y=-1;y<2;y++)for(int x=-1;x<2;x++){vec4 c=texelFetch(L,clamp(q+ivec2(x,y),ivec2(0),z-1),0);if(c.a>o.a)o=c;}}`;
  // 一整张画布盖上去：摊平的图层、选中的框
  const POUR = `#version 300 es
precision highp float;uniform sampler2D L;uniform vec2 full;out vec4 o;void main(){o=texture(L,gl_FragCoord.xy/full);if(o.a<.002)discard;}`;
  // 同一块贴图在车上别的地方还用着吗：先记下贴到的位置，再看有没有离得远的零件用同样的像素。a = 这个像素从贴的方向看占多大面积，负的 = 镜像
  const MARK = `#version 300 es
${HIT}out vec4 o;void main(){vec3 h=place();if(h.z<.3)discard;vec3 c=cross(dFdx(P),dFdy(P));o=vec4(P,(dot(N,c)>0.?1.:-1.)*max(length(c)*dot(normalize(N),F),1e-12));}`;
  // 从贴的方向看，每个像素是哪种材质（连不让贴的也画，镂空的洞算洞）、用的是贴图的哪一点
  const WHO = `#version 300 es
precision highp float;in vec3 P;in vec3 N;in vec2 U;out vec4 o;uniform float id,cut,near;uniform vec3 A,F;uniform sampler2D T;void main(){if(near>0.&&abs(dot(P-A,F))>near)discard;if(cut>0.&&texture(T,U).a<cut)discard;o=vec4(id,fract(U),1.);}`;
  // 图自己在这个像素上有没有东西（抠掉的、裁掉的不算）
  const INK = `#version 300 es
precision highp float;uniform sampler2D G;uniform vec4 crop;uniform vec2 full;uniform float flip;out vec4 o;void main(){vec2 h=gl_FragCoord.xy/full,q=vec2(flip>0.?1.-h.x:h.x,1.-h.y);o=vec4(texture(G,mix(crop.xy,crop.zw,q)).a);}`;
  const HAND = `#version 300 es
precision highp float;in vec2 U;in vec3 P;in vec3 N;in vec2 W;out vec4 o;uniform float id;uniform sampler2D A;uniform vec4 has;uniform float cut;void main(){if(cut>0.&&has.x>0.&&texture(A,U).a<cut)discard;vec2 x=dFdx(U),y=dFdy(U);o=vec4(P,x.x*y.y-x.y*y.x>0.?1.:2.);}`;
  let g = null;
  const make = () => g ||= {depth: prog(DEPTH, V2), bake: prog(BAKE, V2), shine: prog(SHINE, V2), coat: prog(COAT, V2), cover: prog(COVER, V2), grow: prog(GROW, QUAD), pour: prog(POUR, QUAD), mark: prog(MARK, V2), who: prog(WHO, V2), ink: prog(INK, QUAD), hand: prog(HAND), vao: gl.createVertexArray()};
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], add = (a, b, k = 1) => a.map((x, i) => x + b[i] * k);
  const key = (m) => (from.get(m.t[0]) || m.t[0] || "").toLowerCase();
  const can = (m) => m.t[0] && dims.has(m.t[0]) && !m.hide && !m.cut && !(m.rack && !$("#rack").checked) && !(S.eye ? /glass|bullet|propmask|_blur/ : NOT).test(m.t[0]) && !(S.eye && m.out) && !(/glass/.test(m.cls) && (S.eye || !/masked/.test(m.cls))) && !skip.has(key(m));

  /** 方向 → 三个轴：屏幕右、屏幕上、朝着眼睛 */
  function axes(y, p) {
    const a = y * Math.PI / 180, e = p * Math.PI / 180, f = [Math.cos(e) * Math.cos(a), Math.sin(e), -Math.cos(e) * Math.sin(a)], x = [-Math.sin(a), 0, -Math.cos(a)];
    return [x, [f[1] * x[2] - f[2] * x[1], f[2] * x[0] - f[0] * x[2], f[0] * x[1] - f[1] * x[0]], f];
  }
  const FULL = [0, 0, 1, 1];
  /** 贴纸自己的横轴、竖轴（顺时针转过的），长度除以宽高 */
  function frame(s) {
    const [x, y, f] = axes(s.yaw, s.pit), t = s.turn * Math.PI / 180, c = Math.cos(t), n = Math.sin(t), r = s.crop || FULL, high = s.wide * s.h * (r[3] - r[1]) / (s.w * (r[2] - r[0]));
    const i = x.map((v, k) => v * c - y[k] * n), j = x.map((v, k) => v * n + y[k] * c);
    return {i, j, f, x, y, high, I: i.map((v) => v / s.wide), J: j.map((v) => v / high)};
  }
  const pool = new Map();
  /** 一块能画的贴图。用完 free() 先留着，下次同样大小的直接拿来用：拖动时每一步要十来块，现建现删会卡。4096 以上的不留，太占显存 */
  function target(w, h, inner, type = gl.UNSIGNED_BYTE, z = false, mips = 1) {
    const id = [w, h, inner, z, mips].join(), old = pool.get(id)?.pop();
    if (old) { if (type !== gl.FLOAT) { bind(7, old.t); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR) } return old }
    const o = create(w, h, inner, type, z, mips), kill = o.free;
    o.free = () => { const l = pool.get(id) || pool.set(id, []).get(id); if (Math.max(w, h) > 2048 || l.length > 7) kill(); else l.push(o) };
    return o;
  }
  function create(w, h, inner, type, z, mips) {
    const t = gl.createTexture(), f = gl.createFramebuffer();
    gl.activeTexture(gl.TEXTURE7); gl.bindTexture(gl.TEXTURE_2D, t); gl.texStorage2D(gl.TEXTURE_2D, mips, inner, w, h);
    const l = type === gl.FLOAT ? gl.NEAREST : gl.LINEAR; gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, l); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, l);
    if (type === gl.FLOAT) { gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE) }
    gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    let r = null;
    if (z) { r = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, r); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, r) }
    return {t, f, r, w, h, free() { gl.deleteTexture(t); gl.deleteFramebuffer(f); if (r) gl.deleteRenderbuffer(r) }};
  }
  const onto = (o) => { gl.bindFramebuffer(gl.FRAMEBUFFER, o.f); gl.viewport(0, 0, o.w, o.h) };
  const bind = (n, t) => { gl.activeTexture(gl.TEXTURE0 + n); gl.bindTexture(gl.TEXTURE_2D, t) };
  function put(p, s, f) { gl.uniform3fv(p.u.A, s.at); gl.uniform3fv(p.u.I, f.I); gl.uniform3fv(p.u.J, f.J); gl.uniform3fv(p.u.F, f.f); gl.uniform1f(p.u.near, s.near || 0) }      // near：座舱里用，只贴离这一点前后这么近的：对面那侧的机身不挡，也不会穿过屏幕贴到后面去
  /** 从贴的方向看过去的深度图（只看贴纸框里面），顺便记下是哪种材质 */
  function depth(s, f, size) {
    const o = target(size, size, gl.RGBA32F, gl.FLOAT, true), p = make().depth;
    onto(o); gl.clearColor(-1e9, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthMask(true); gl.disable(gl.BLEND); gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
    gl.useProgram(p.p); put(p, s, f); gl.uniform1f(p.u.flat_, -1 / (S.rad * 12));
    for (const q of S.parts) { const m = S.mats[q.mat]; if (!can(m)) continue; m.two ? gl.disable(gl.CULL_FACE) : gl.enable(gl.CULL_FACE); gl.uniform1f(p.u.id, q.mat + 1); gl.bindVertexArray(q.vao); gl.drawElements(gl.TRIANGLES, q.tri * 3, gl.UNSIGNED_INT, 0) }
    return o;
  }
  /** 有的车上藏着指甲盖大的小片，一片就把整张贴图铺满一遍（歼-15T 有 24 个不到 1 平方厘米的三角形）。眼睛看不见，摊开画的时候却会让每个像素都像「叠了十几层」，
      整架飞机被当成重复的小件、一点都贴不上；还会把图糊到别处、让接缝补不了边。这里把它们排到索引的最后，摊开的时候不画（画车照画）。
      认法：按它的比例整张贴图不到 10 厘米，加起来又不到用这张贴图的面积的 1%。l = 用同一张贴图的零件 [{u, p, x}]，就地改 x，返回每个零件留下几个三角形 */
  function crumbs(l) {
    let all = 0, tiny = 0; const bad = l.map(() => []);
    l.forEach(({u, p, x}, n) => { for (let k = 0; k < x.length; k += 3) {
      const a = x[k], b = x[k + 1], c = x[k + 2], e0 = p[b * 3] - p[a * 3], e1 = p[b * 3 + 1] - p[a * 3 + 1], e2 = p[b * 3 + 2] - p[a * 3 + 2], g0 = p[c * 3] - p[a * 3], g1 = p[c * 3 + 1] - p[a * 3 + 1], g2 = p[c * 3 + 2] - p[a * 3 + 2];
      const w = Math.sqrt((e1 * g2 - e2 * g1) ** 2 + (e2 * g0 - e0 * g2) ** 2 + (e0 * g1 - e1 * g0) ** 2) / 2, v = Math.abs((u[b * 2] - u[a * 2]) * (u[c * 2 + 1] - u[a * 2 + 1]) - (u[b * 2 + 1] - u[a * 2 + 1]) * (u[c * 2] - u[a * 2])) / 2;
      all += w; if (v > .001 && w < .01 * v) { tiny += w; bad[n].push(k / 3) }
    } });
    return l.map(({x}, n) => { let e = x.length / 3; if (tiny < all * .01) for (const k of bad[n].reverse()) { e--; for (let i = 0; i < 3; i++) { const t = x[k * 3 + i]; x[k * 3 + i] = x[e * 3 + i]; x[e * 3 + i] = t } } return e });
  }
  /** 把用这张贴图的零件按贴图坐标摊开画一遍。all = 不贴的也算 */
  function spread(p, k, all, slot = 0, only = null) {
    gl.disable(gl.CULL_FACE); gl.disable(gl.DEPTH_TEST); gl.uniform1f(p.u.flat_, 1);
    for (const q of S.parts) { const m = S.mats[q.mat]; if (!m.t[0] || (slot ? m.t[slot] : key(m)) !== k || !(all || can(m)) || (only && m !== only)) continue; gl.bindVertexArray(q.vao); for (const [x, y] of q.tiles) { gl.uniform2f(p.u.off, -x, -y); gl.drawElements(gl.TRIANGLES, (q.use ?? q.tri) * 3, gl.UNSIGNED_INT, 0) } }
  }
  /** 一张贴纸碰到了哪几张贴图、中间那点离表面多远、有多少落在车上 */
  function touch(s, size = 160) {
    const f = frame(s), o = depth(s, f, size), a = new Float32Array(size * size * 4);
    onto(o); gl.readPixels(0, 0, size, size, gl.RGBA, gl.FLOAT, a); o.free(); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    const n = new Map(); let hit = 0, mid = null;
    for (let i = 0; i < size * size; i++) { const id = a[i * 4 + 1]; if (!id) continue; hit++; const k = key(S.mats[id - 1]); n.set(k, (n.get(k) || 0) + 1) }
    for (let r = 0; r < size / 2 && mid === null; r += 2) for (const [dx, dy] of [[0, 0], [r, 0], [-r, 0], [0, r], [0, -r]]) { const i = ((size / 2 + dy | 0) * size + (size / 2 + dx | 0)) * 4; if (a[i + 1]) { mid = a[i]; break } }
    return {keys: [...n].filter(([, c]) => c > 2).sort((x, y) => y[1] - x[1]).map(([k]) => k), mid, on: hit / size / size};
  }
  /** k = 哪张贴图。slot 0 = 颜色层；2 = 质感层（k 是 _n 贴图的名字） */
  function bake(k, w, h, grow, mips = 1, slot = 0, live = false, solo = false) {
    const mine = slot ? keysOf(k) : [k]; if (coat || (opt.once && list.some((s) => s.keys.some((x) => mine.includes(x))))) mine.forEach(again3);                            // 要转着看一圈车，得在动画布之前做完
    const A = target(w, h, gl.RGBA8, gl.UNSIGNED_BYTE, false, mips), C = cover(k, w, h, slot), p = slot ? make().shine : make().bake;
    onto(A); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    if (coat && (!slot || FEELS[coat.feel || ""])) {
      const p = make().coat, rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255), d = coat.dir === "y" ? 1 : 0, lim = S.parts.filter((q) => can(S.mats[q.mat])), lo = Math.min(...lim.map((q) => q.lo[d])), hi = Math.max(...lim.map((q) => q.hi[d]));
      onto(A); gl.useProgram(p.p); gl.uniform3fv(p.u.c0, rgb(coat.a)); gl.uniform3fv(p.u.c1, rgb(coat.dir ? coat.b : coat.a)); gl.uniform3f(p.u.dir, d ? 0 : 1, d, 0); gl.uniform1f(p.u.lo, lo + (hi - lo) * .12); gl.uniform1f(p.u.hi, hi - (hi - lo) * .12); gl.uniform1f(p.u.keep, coat.keep); gl.uniform1f(p.u.alpha, coat.alpha); gl.uniform1f(p.u.shine, slot ? 1 : 0); if (slot) gl.uniform3fv(p.u.feel, [...FEELS[coat.feel].slice(0, 2), 0]); gl.uniform1i(p.u.G, 6); gl.uniform1i(p.u.K, 4); gl.uniform2f(p.u.full, w, h); bind(4, again3(mine[0]));
      for (const m of new Set(S.parts.map((q) => S.mats[q.mat]))) if (m.t[0] && mine.includes(key(m)) && can(m) && (!slot || m.t[slot] === k)) { bind(6, S.parts.find((q) => S.mats[q.mat] === m).t[0] || null); gl.disable(gl.BLEND); spread(p, k, false, slot, m) }
    }
    if (!solo) for (const x of mine) { const c = live ? null : dock?.flat(x, w, h, slot), t = c ? skin2(c) : live || !dock ? flats.get(x)?.[slot ? "f" : "t"] : null; if (t) pour(A, t); if (c) gl.deleteTexture(t) }      // 摊平的图层垫在贴纸下面。导出时按导出的大小重新画一遍，不用预览那张
    for (const s of list) {
      if (!s.keys.some((x) => mine.includes(x)) || (slot && !feelOf(s))) continue;
      const f = frame(s), D = depth(s, f, 1024);
      onto(A); gl.useProgram(p.p); put(p, s, f); gl.uniform1f(p.u.deep, s.near ? .03 : opt.deep + .02); gl.uniform1f(p.u.flip, s.flip ? 1 : 0); gl.uniform1f(p.u.alpha, s.alpha ?? 1); gl.uniform1f(p.u.soft, s.soft || 0); gl.uniform4fv(p.u.crop, s.crop || FULL); gl.uniform2f(p.u.size, s.wide, f.high); gl.uniform1i(p.u.D, 5); gl.uniform1i(p.u.G, 6); gl.uniform1f(p.u.once, opt.once ? 1 : 0); bind(5, D.t); bind(6, s.tex); gl.uniform1i(p.u.K, 4); gl.uniform2f(p.u.full, w, h); bind(4, opt.once ? again3(mine[0]) : null); if (slot) { const v = feelOf(s); gl.uniform3fv(p.u.feel, v.slice(0, 3)); gl.uniform1f(p.u.mat, v[3]) }
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); spread(p, k, false, slot); gl.disable(gl.BLEND); D.free();
    }
    let a = A, b = null;
    const q = make().grow;
    for (let n = 0; n < grow; n++) { b ||= target(w, h, gl.RGBA8, gl.UNSIGNED_BYTE, false, mips); onto(b); gl.useProgram(q.p); gl.disable(gl.CULL_FACE); gl.disable(gl.DEPTH_TEST); gl.uniform1i(q.u.L, 5); gl.uniform1i(q.u.C, 6); bind(5, a.t); bind(6, C.t); gl.bindVertexArray(g.vao); gl.drawArrays(gl.TRIANGLES, 0, 3); [a, b] = [b, a] }
    b?.free(); C.keep || C.free(); if (live && !slot && glow?.key === k) pour(a, glow.t); gl.bindVertexArray(null); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    if (mips > 1) { bind(5, a.t); gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR) }
    return a;
  }
  const covers = new Map();
  /** 用这张 _n 贴图的是哪几张颜色贴图 */
  const keysOf = (n) => [...new Set(S.mats.filter((m) => m.t[0] && m.t[2] === n).map(key))];
  /** 有质感的贴纸碰到了哪几张 _n */
  const coated = () => coat && !S.eye ? [...new Set(S.parts.map((q) => S.mats[q.mat]).filter(can).map(key))] : [];
  const normals = () => [...new Set([...(coat && FEELS[coat.feel || ""] ? S.parts.map((q) => S.mats[q.mat]).filter((m) => can(m) && dims.has(m.t[2])).map((m) => m.t[2]) : []), ...list.filter(feelOf).flatMap((s) => S.mats.filter((m) => can(m) && dims.has(m.t[2]) && s.keys.includes(key(m))).map((m) => m.t[2])), ...S.mats.filter((m) => m.t[0] && dims.has(m.t[2]) && flats.get(key(m))?.f).map((m) => m.t[2])])];
  function cover(k, w, h, slot = 0) {
    const id = `${k}|${w}|${h}|${slot}`;
    if (covers.has(id)) return covers.get(id);
    const o = target(w, h, gl.R8), p = make().cover; onto(o); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.disable(gl.BLEND); gl.useProgram(p.p); spread(p, k, true, slot);
    if (w <= 2048) { o.keep = true; covers.set(id, o) }
    return o;
  }
  const FINE = 512, apart = () => S.eye ? .05 : Math.max(.35, S.rad * .02);      // 离开多远才算车上的另一处：船大，一个像素就有半米；座舱里一排螺丝挨着，几厘米就是另一颗
  let samples = null;
  /** 从十来个方向看这辆车：真的看得见的每一点用的是贴图的哪个像素、在空间哪里、是不是镜像。一辆车只算一次 */
  function seenAll() {
    if (samples) return samples;
    const was = [yaw, pit, dist, pan], w = 640, h = 440, tank = S.mats.some((m) => /_tank/.test(m.cls)); samples = new Map(); fixed = [w, h];
    for (const [y, p] of [0, 45, 90, 135, 180, -135, -90, -45].flatMap((y) => [[y, 8], [y, 40]]).concat([[90, 88]], tank ? [] : [[90, -88], [90, -35], [-90, -35]])) {
      yaw = y; pit = p; fit(.98); const a = read(P2, w, h), b = read(make().hand, w, h), had = new Map();
      for (let i = 0; i < a.length; i += 4) {
        const id = a[i + 2]; if (!id) continue; const k = key(S.mats[id - 1]), t = Math.min(FINE - 1, a[i + 1] * FINE | 0) * FINE + Math.min(FINE - 1, a[i] * FINE | 0);
        let d = had.get(k); if (!d) had.set(k, d = new Uint8Array(FINE * FINE)); if (d[t]) continue; d[t] = 1;
        let l = samples.get(k); if (!l) samples.set(k, l = []); l.push(t, b[i], b[i + 1], b[i + 2], b[i + 3]);
      }
    }
    fixed = null; [yaw, pit, dist, pan] = was; return samples;
  }
  const thrice = new Map(), minor = new Map();      // 同一份标记：显卡上的图、拿来数的数组
  /** 同一个像素在车上三处以上都用着（轮子、一样的挂块）：往上贴只会每个都出现同一小片，默认不贴。返回一张标记图 */
  function again3(k) {
    if (thrice.has(k)) return thrice.get(k);
    const l = seenAll().get(k) || [], z = FINE, n = new Uint8Array(z * z), p = new Float32Array(z * z * 6), o = new Uint8Array(z * z), gap = apart();
    for (let i = 0; i < l.length; i += 5) {
      const t = l[i], c = n[t]; if (c > 2) continue; let far = true;
      for (let j = 0; j < c; j++) if (Math.hypot(p[t * 6 + j * 3] - l[i + 1], p[t * 6 + j * 3 + 1] - l[i + 2], p[t * 6 + j * 3 + 2] - l[i + 3]) < gap) far = false;
      if (far) { if (c < 2) for (let j = 0; j < 3; j++) p[t * 6 + c * 3 + j] = l[i + 1 + j]; n[t]++ }
    }
    // 转着看只看得到一部分（轮子的胎面），再按「有几层零件叠在这个像素上」补：左右共用 × 正反两面最多 4 层，6 层以上就是重复的小件
    const c = target(z, z, gl.RGBA8), q8 = new Uint8Array(z * z * 4), g8 = make().cover; onto(c); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.enable(gl.BLEND); gl.blendColor(.04, .04, .04, .04); gl.blendFunc(gl.CONSTANT_COLOR, gl.ONE); gl.useProgram(g8.p); spread(g8, k, true); gl.disable(gl.BLEND);
    gl.readPixels(0, 0, z, z, gl.RGBA, gl.UNSIGNED_BYTE, q8); c.free(); gl.bindFramebuffer(gl.FRAMEBUFFER, null); for (let t = 0; t < z * z; t++) if (q8[t * 4] >= 58) n[t] = 3;
    for (let y = 0; y < z; y++) for (let x = 0; x < z; x++) {      // 没看到过的像素跟着旁边的算，免得边上漏一圈
      const t = y * z + x; if (n[t] > 2) o[t] = 255; if (n[t]) continue;
      for (let r = 1; r < 14 && !o[t]; r++) for (const [a, b] of [[r, 0], [-r, 0], [0, r], [0, -r]]) { const q = (y + b) * z + x + a; if (x + a >= 0 && x + a < z && y + b >= 0 && y + b < z && n[q]) { o[t] = n[q] > 2 ? 255 : 0; r = 99; break } }
    }
    if (S.eye) { const b = o.slice(); for (let t = 0; t < z * z; t++) if (b[t]) for (const d of [-z - 1, -z, -z + 1, -1, 1, z - 1, z, z + 1]) if (t + d >= 0 && t + d < z * z) o[t + d] = 255 }      // 座舱里的螺丝只有几个像素大，边上那圈也算，不然每颗螺丝都镶一圈色
    const t = gl.createTexture(); bind(6, t); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, z, z, 0, gl.RED, gl.UNSIGNED_BYTE, o); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    for (const a of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, a, gl.NEAREST); thrice.set(k, t); minor.set(k, o); return t;
  }
  /** 这张贴纸用到的像素，车上看得见的别的地方还有没有在用：占几成、在哪一侧、是不是镜像。small = 有几成落在重复的小件上、所以没贴 */
  function twice(s) {
    if (opt.once) s.keys.forEach(again3);
    const f = frame(s), D = depth(s, f, 1024), p = make().mark, z = FINE, r = {painted: 0, small: 0, big: 0, again: 0, mirror: 0, at: [0, 0, 0]};
    const all = seenAll(), gap = apart();
    for (const k of s.keys) {
      const a = target(z, z, gl.RGBA32F, gl.FLOAT), x = new Float32Array(z * z * 4);
      onto(a); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.disable(gl.BLEND); gl.useProgram(p.p); put(p, s, f); gl.uniform1f(p.u.deep, s.near ? .03 : opt.deep + .02); gl.uniform1i(p.u.D, 5); bind(5, D.t); spread(p, k); gl.readPixels(0, 0, z, z, gl.RGBA, gl.FLOAT, x); a.free();
      const no = opt.once ? minor.get(k) : null; for (let i = 3; i < x.length; i += 4) if (x[i]) { const w = Math.abs(x[i]); if (no && no[i >> 2]) { r.small += w; x[i] = 0 } else { r.painted++; r.big += w } }      // 小件按面积算：挂架自己一张贴图，像素和机身一样多，按像素算会误报
      const l = all.get(k) || [], done = new Uint8Array(z * z), far = (i, l, n) => Math.hypot(x[i] - l[n], x[i + 1] - l[n + 1], x[i + 2] - l[n + 2]) > gap;
      for (let n = 0; n < l.length; n += 5) {
        const t = l[n], i = t * 4; if (done[t] || !x[i + 3]) continue;
        if ([4, -4, z * 4, -z * 4].some((o) => !x[i + o + 3]) || !far(i, l, n + 1) || [4, -4, z * 4, -z * 4].some((o) => !far(i + o, l, n + 1))) continue;      // 挨着别的零件的边上不算
        done[t] = 1; r.again++; if (l[n + 4] !== (x[i + 3] > 0 ? 1 : 2)) r.mirror++; for (let j = 0; j < 3; j++) r.at[j] += l[n + 1 + j];
      }
    }
    D.free(); gl.bindFramebuffer(gl.FRAMEBUFFER, null); bind(5, null);
    if (r.again) r.at = r.at.map((v) => v / r.again);
    const side = !r.again ? "" : Math.abs(r.at[2] - S.mid[2]) > S.rad * .12 ? (r.at[2] < S.mid[2] ? "左侧" : "右侧") : "别的地方";
    return {small: r.small ? r.small / (r.small + r.big) : 0, share: r.painted ? r.again / r.painted : 0, mirror: r.mirror > r.again / 2, side};
  }
  /** 不让贴的材质叫什么。t = 贴图名，cls = 材质类，cut = 镂空的 */
  function kind(t, cls = "", cut = false) {
    for (const [r, n] of [[/camo_net/, "伪装网"], [/(?:^|_)net_|mesh|_grid_|lattice/, "铁丝网"], [/track/, "履带"], [/rope|chain/, "绳子、链条"], [/interior|inside|cockpit|_seat_|pilot/, "座舱"], [/(?:^|_)mg_/, "机枪"], [/antenna/, "天线"], [/propmask|_blur/, "转着的桨叶"], [/glass/, "玻璃"]]) if (r.test(t)) return n;
    if (/_mfd/.test(cls)) return "屏幕";
    return /glass/.test(cls) && !/masked/.test(cls) ? "玻璃" : cut ? "镂空的零件" : "不能换贴图的零件";
  }
  const SAME = "好几处共用的小件";
  const NINE = ["左上角", "上边", "右上角", "左边", "中间", "右边", "左下角", "下边", "右下角"];
  /** 缺在图的哪儿。ink、gone：z × z，从左上角一行行往下。挑缺了三成以上、又占得到缺口一成以上的格子，缺得多的在前；五格以上就只说好几处 */
  function whereGone(ink, gone, z) {
    const a = new Float64Array(9), b = new Float64Array(9); let all = 0;
    for (let i = 0; i < z * z; i++) { if (!ink[i]) continue; const n = Math.min(2, (i / z | 0) * 3 / z | 0) * 3 + Math.min(2, i % z * 3 / z | 0); a[n]++; if (gone[i]) { b[n]++; all++ } }
    const l = [...a.keys()].filter((n) => b[n] && b[n] >= a[n] * .3 && b[n] >= all * .1).sort((x, y) => b[y] - b[x]);
    return l.length > 4 ? ["好几处"] : l.map((n) => NINE[n]);
  }
  /** 图上有东西的地方，有几成没贴到车上：off = 落在车外面；by = [[被什么挡住, 几成]]，多的在前；gone = by 加起来；where = 缺在图的哪儿；ink、map（1 = 挡住，2 = 车外面）= z × z，从图的左上角起 */
  function lost(s, z = 192) {
    if (opt.once) s.keys.forEach(again3);
    const f = frame(s), o = target(z, z, gl.RGBA32F, gl.FLOAT, true), p = make().who, a = new Float32Array(z * z * 4), q8 = new Uint8Array(z * z * 4);
    onto(o); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthMask(true); gl.disable(gl.BLEND); gl.cullFace(gl.BACK);
    gl.useProgram(p.p); put(p, s, f); gl.uniform1f(p.u.flat_, -1 / (S.rad * 12)); gl.uniform1i(p.u.T, 6);
    for (const q of S.parts) { const m = S.mats[q.mat]; if (m.hide || (m.rack && !$("#rack").checked) || /propmask|_blur/.test(m.t[0] || "")) continue; m.two ? gl.disable(gl.CULL_FACE) : gl.enable(gl.CULL_FACE); bind(6, q.t[0] || null); gl.uniform1f(p.u.cut, m.cut && q.t[0] ? .5 : 0); gl.uniform1f(p.u.id, q.mat + 1); gl.bindVertexArray(q.vao); gl.drawElements(gl.TRIANGLES, q.tri * 3, gl.UNSIGNED_INT, 0) }
    gl.readPixels(0, 0, z, z, gl.RGBA, gl.FLOAT, a); o.free();
    const c = target(z, z, gl.RGBA8), k = make().ink; onto(c); gl.disable(gl.CULL_FACE); gl.disable(gl.DEPTH_TEST); gl.useProgram(k.p); gl.uniform1i(k.u.G, 6); gl.uniform4fv(k.u.crop, s.crop || FULL); gl.uniform2f(k.u.full, z, z); gl.uniform1f(k.u.flip, s.flip ? 1 : 0); bind(6, s.tex); gl.bindVertexArray(g.vao); gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.readPixels(0, 0, z, z, gl.RGBA, gl.UNSIGNED_BYTE, q8); c.free(); gl.bindVertexArray(null); gl.bindFramebuffer(gl.FRAMEBUFFER, null); bind(6, null);
    const ink = new Uint8Array(z * z), map = new Uint8Array(z * z), by = new Map(); let all = 0, off = 0, gone = 0;
    for (let y = 0; y < z; y++) for (let x = 0; x < z; x++) {
      const i = (y * z + x) * 4, n = (z - 1 - y) * z + (s.flip ? z - 1 - x : x); if (q8[i] < 90) continue; ink[n] = 1; all++;
      if (!a[i]) { map[n] = 2; off++; continue }
      const m = S.mats[a[i] - 1], no = opt.once && can(m) && minor.get(key(m)), few = no && no[Math.min(FINE - 1, a[i + 2] * FINE | 0) * FINE + Math.min(FINE - 1, a[i + 1] * FINE | 0)]; if (can(m) && !few) continue;
      const w = few ? SAME : skip.has(key(m)) ? "你去掉的部件" : S.eye && m.out ? "机身外面的蒙皮" : kind(m.t[0] || "", m.cls, m.cut); map[n] = 1; gone++; by.set(w, (by.get(w) || 0) + 1);
    }
    const d = all || 1; return {off: off / d, gone: gone / d, by: [...by].sort((x, y) => y[1] - x[1]).map(([w, n]) => [w, n / d]), where: whereGone(ink, map.map((v) => v === 1 ? 1 : 0), z), ink, map, z};
  }
  /** 预览：重画贴纸层。only = 只有这几张贴图变了 */
  function refresh(only) {
    const want = new Set([...coated(), ...list.flatMap((s) => s.keys), ...[...flats.keys(), ...(glow ? [glow.key] : [])].filter(onCar)]);
    for (const [k, o] of layers) if (!want.has(k)) { o.free(); layers.delete(k) }
    for (const k of want) { if (only && !only.has(k) && layers.has(k)) continue; layers.get(k)?.free(); layers.set(k, bake(k, 2048, 2048, 2, 12, 0, true)) }
    const n = new Set(normals());
    for (const [k, o] of shines) if (!n.has(k)) { o.free(); shines.delete(k) }
    for (const k of n) { if (only && shines.has(k) && !keysOf(k).some((x) => only.has(x))) continue; shines.get(k)?.free(); shines.set(k, bake(k, 2048, 2048, 2, 12, 2, true)) }
  }
  /** 贴纸动了：重新算碰到哪几张，再画 */
  function moved(s) { const was = new Set(s.keys); const t = touch(s); s.keys = t.keys; s.on = t.on; if (t.mid !== null) s.at = add(s.at, axes(s.yaw, s.pit)[2], t.mid); for (const k of s.keys) was.add(k); refresh(was); return s }
  function image(src, w, h) {
    const t = gl.createTexture(), a = X.EXT_texture_filter_anisotropic; bind(6, t); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); if (a) gl.texParameterf(gl.TEXTURE_2D, a.TEXTURE_MAX_ANISOTROPY_EXT, 8);
    return {tex: t, w, h};
  }
  /** 车在这个方向上占的框（米）：[左, 右, 下, 上]，相对 S.mid */
  function extent(y, p) {
    const [x, u] = axes(y, p), r = [1e9, -1e9, 1e9, -1e9];
    for (const q of S.parts) { const m = S.mats[q.mat]; if (m.hide || m.rack) continue; for (let i = 0; i < 8; i++) { const c = [0, 1, 2].map((j) => (i >> j & 1 ? q.hi : q.lo)[j] - S.mid[j]), a = dot(c, x), b = dot(c, u); r[0] = Math.min(r[0], a); r[1] = Math.max(r[1], a); r[2] = Math.min(r[2], b); r[3] = Math.max(r[3], b) } }
    return r;
  }
  /** 一张贴图导出时多大 */
  function size(k, slot = 0) { const m = S.mats.find((m) => m.t[0] && (slot ? m.t[slot] : key(m)) === k), [w, h] = dims.get(m.t[slot]) || [2048, 2048], n = Math.max(w, h), z = opt.big > 1 && n >= 2048 ? Math.max(1, (slot ? Math.min(opt.big, 4096) : opt.big) / n) : opt.big && n <= 2048 ? 2 : 1; return [w * z, h * z, m] }      // big：true = 2048 的放大一倍；写数字 = 2048 以上的颜色贴图放大到这个边长（质感贴图最多 4096），小件的照旧
  /** 导出：每张有内容的贴图层裁到有内容的框，交给 send(说明, 字节) */
  async function out(send, {stuck = false, sent = null} = {}) {
    const r = [], all = [...new Set([...coated(), ...list.flatMap((s) => s.keys), ...(stuck ? [] : [...flats.keys()].filter(onCar))])], glossy = normals().filter((k) => !stuck || S.mats.some((m) => m.t[2] === k && all.includes(key(m))));
    for (const [k, slot] of [...all.map((k) => [k, 0]), ...glossy.map((k) => [k, 2])]) {
      const [w, h, m] = size(k, slot); if (sent?.has(m.t[slot].toLowerCase()) || !slot && sent?.has("#" + k)) continue;
      const o = bake(k, w, h, 6, 1, slot), a = new Uint8Array(w * h * 4); onto(o); gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, a); o.free(); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      let x0 = w, x1 = -1, y0 = h, y1 = -1; const v = new Uint32Array(a.buffer);
      for (let y = 0; y < h; y++) for (let x = 0, i = y * w; x < w; x++, i++) if (v[i]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; y1 = y }
      if (x1 < 0) continue;
      const bw = x1 - x0 + 1, bh = y1 - y0 + 1, b = new Uint8Array(bw * bh * 4);
      for (let y = 0; y < bh; y++) b.set(a.subarray(((y0 + y) * w + x0) * 4, ((y0 + y) * w + x0 + bw) * 4), y * bw * 4);
      const masked = S.mats.some((m) => m.t[0] && key(m) === k && /masked_tank|masked_ship/.test(m.cls));
      const i = {t: m.t[slot], x: x0, y: y0, w: bw, h: bh, W: w, H: h, masked: masked ? 1 : 0, feel: slot ? 1 : 0, cover: slot ? "" : dock?.cover(k) || ""}; r.push(i); sent?.add(i.t.toLowerCase()); if (!slot) sent?.add("#" + k); await send(i, b);
    }
    return r;
  }
  /** 交东西给本机服务。偶尔会断一下（几十 MB 一张），再试两次；服务那边同一张只留最后一份 */
  async function post(u, body) { for (let n = 0; ; n++) try { return await fetch(u, {method: "POST", body}) } catch (e) { if (n > 1) throw e; await new Promise((r) => setTimeout(r, 400)) } }
  /** 坐在座舱里，画面上 (x, y)（0–1）这一点 → 正对着那个面贴：{yaw, pit, turn, at, per 画面宽那么远处是几米} */
  function seat(c) {
    if (views()[c.seat.view]) [, yaw, pit] = views()[c.seat.view]; else { yaw = c.seat.yaw; pit = c.seat.pit }
    fit(); dist = 1 / (c.seat.zoom || 1); draw(); const b = $("#c"); return surface(c.x * b.clientWidth, c.y * b.clientHeight);
  }
  /** 座舱里人正看着哪边：0 机头、90 左、-90 右、180 后 */
  const ahead = () => { const y = ((yaw + 180) % 360 + 360) % 360 - 180; return Math.abs(y) < 60 ? 0 : Math.abs(y) > 125 ? 180 : y > 0 ? 90 : -90 };
  /** 座舱里正对着一个面贴，要转几度才是正的：竖着的面不用转；朝上的台面，图的上边朝人正看着的那边（低头看是正的） */
  const level = (a, e) => { if (Math.abs(e) < 53) return 0; const [x, y] = axes(a, e), r = ahead() * Math.PI / 180, u = [Math.cos(r), 0, -Math.sin(r)]; return Math.atan2(dot(u, x), dot(u, y)) * 180 / Math.PI };
  /** 坐在座舱里，画面上 (px, py) 像素那一点 → 正对着那个面贴（同上）。窗外 = null。quick = 拖着的时候用，只看中间一点 */
  function surface(px, py, quick = false) {
    const b = $("#c"), p = spot(px, py); if (!p) return null;
    const me = (n, q) => dot(n, add(S.eye, q, -1)) < 0 ? n.map((v) => -v) : n;      // 看得见的就是朝着眼睛的
    const near = (quick ? [] : [[7, 0], [-7, 0], [0, 7], [0, -7]]).map(([i, j]) => spot(px + i, py + j)).map((q) => q && Math.hypot(...q.p.map((v, k) => v - p.p[k])) < .08 ? q : null);
    let n = me(p.n, p.p); for (const q of near) if (q) n = add(n, me(q.n, q.p));
    if (near.length && near.every(Boolean)) {      // 屏幕这类面片存的朝向有的是乱的：和实际的面差得多，就按实际的面算
      const u = add(near[0].p, near[1].p, -1), v = add(near[2].p, near[3].p, -1), g = me([u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]], p.p), l = Math.hypot(...g) || 1;
      if (dot(g, n) / l / (Math.hypot(...n) || 1) < .7) n = g;
    }
    const l = Math.hypot(...n) || 1; let a = Math.atan2(-n[2], n[0]) * 180 / Math.PI, e = Math.max(-89.9, Math.min(89.9, Math.asin(Math.max(-1, Math.min(1, n[1] / l))) * 180 / Math.PI));
    if (e > 70) { a = ((ahead() + 360) % 360) - 180; e = 88 }      // 差不多平的台面：当成平的，旋转就从 0 起，好调
    const t = level(a, e), f = axes(yaw, pit)[2], z = dot(add(p.p, S.eye, -1), f);
    return {yaw: a, pit: e, turn: t, at: p.p, per: 2 * z * span(b.width / b.height) * b.width / b.height};
  }
  /** 命令行：j.stick = [{img 第几张图, yaw, pit, x, y（0–1，车在这个方向上的框里从左上角算）, wide（占框宽的几成）, turn, flip, alpha}] */
  async function job(j) {
    if (j.deep !== undefined) opt.deep = j.deep;
    if (j.big !== undefined) opt.big = j.big;
    if (j.once !== undefined) opt.once = j.once;
    for (const k of j.skip || []) { skip.add(k.toLowerCase()); for (const m of S.mats) if (m.t[0] && m.t[0].toLowerCase() === k.toLowerCase().replace(/\*$/, "")) skip.add(key(m)) }
    if (j.coat) coat = {dir: "", keep: .6, alpha: 1, feel: "", b: j.coat.a, ...j.coat};
    const say = [], t0 = performance.now();
    for (const c of j.stick || []) {
      const b = await createImageBitmap(c.fill ? new ImageData(new Uint8ClampedArray(c.fill[0] * c.fill[1] * 4).map((_, i) => [255, 0, 255, 255][i & 3]), ...c.fill) : await (await fetch("/api/job?img=" + c.img)).blob()), p = c.seat ? seat(c) : null; if (c.seat && !p) throw new Error(`座舱里 ${c.x},${c.y} 这一点是空的（窗外），换个地方`); if (p) { c.yaw = p.yaw; c.pit = p.pit; c.turn = (c.turn || 0) + p.turn }
      const e = extent(c.yaw, c.pit), [x, y] = axes(c.yaw, c.pit);
      const s = {...image(b, b.width, b.height), yaw: c.yaw, pit: c.pit, turn: c.turn || 0, flip: !!c.flip, alpha: c.alpha ?? 1, soft: c.soft || 0, feel: c.feel || "", flat: c.flat || 0, crop: c.crop || [...FULL], wide: c.m || c.wide * (p ? p.per : e[1] - e[0]), near: p ? .06 : 0, keys: [], at: p ? p.at : add(add(S.mid, x, e[0] + c.x * (e[1] - e[0])), y, e[3] - c.y * (e[3] - e[2]))};
      list.push(s); const t = touch(s, 512); s.keys = t.keys; if (t.mid !== null && !p) s.at = add(s.at, axes(s.yaw, s.pit)[2], t.mid);
      const w = twice(s), l = lost(s, 512); say.push({stick: say.length + 1, keys: s.keys, on: t.on, wide: s.wide, high: frame(s).high, small: w.small, again: w.share, mirror: w.mirror, side: w.side, off: l.off, gone: l.gone, by: l.by, where: l.where});
    }
    refresh();
    if (j.out) await out((i, b) => post("/api/job?layer=" + encodeURIComponent(JSON.stringify(i)), b));
    return say.map((x) => ({...x, ms: Math.round(performance.now() - t0)}));
  }

  /** 去掉图四周的底色：从四条边往里淹，颜色和边上差不多、又连在一起的都算底。返回每个像素留多少（0–255）。far = 差多少算一样 */
  function cutout(d, w, h, far) {
    const n = w * h, keep = new Uint8Array(n).fill(255), todo = new Int32Array(n), bins = new Map(); let top = 0;
    const edge = []; for (let x = 0; x < w; x++) edge.push(x, (h - 1) * w + x); for (let y = 1; y < h - 1; y++) edge.push(y * w, y * w + w - 1);
    for (const i of edge) { if (d[i * 4 + 3] < 40) continue; const k = (d[i * 4] >> 4) << 8 | (d[i * 4 + 1] >> 4) << 4 | d[i * 4 + 2] >> 4, b = bins.get(k) || [0, 0, 0, 0]; b[0]++; for (let j = 0; j < 3; j++) b[j + 1] += d[i * 4 + j]; bins.set(k, b) }
    const base = [...bins.values()].sort((a, b) => b[0] - a[0]).filter((b, i) => i < 6 && b[0] > edge.length * .03).map((b) => [b[1] / b[0], b[2] / b[0], b[3] / b[0]]);      // 边上占得多的几种颜色
    const bg = (i) => d[i * 4 + 3] < 40 || base.some((b) => Math.max(Math.abs(d[i * 4] - b[0]), Math.abs(d[i * 4 + 1] - b[1]), Math.abs(d[i * 4 + 2] - b[2])) <= far);
    for (const i of edge) if (keep[i] && bg(i)) { keep[i] = 0; todo[top++] = i }
    while (top) { const i = todo[--top], x = i % w; for (const j of [x ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w]) if (j >= 0 && j < n && keep[j] && bg(j)) { keep[j] = 0; todo[top++] = j } }
    const o = new Uint8Array(n);      // 往里收一圈再柔一下，边上不留白线
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = y * w + x; if (!keep[i]) continue; let c = 0, m = 0; for (let b = -1; b < 2; b++) for (let a = -1; a < 2; a++) { const X = x + a, Y = y + b; if (X < 0 || Y < 0 || X >= w || Y >= h) continue; m++; if (keep[Y * w + X]) c++ } o[i] = c === m ? 255 : Math.max(0, Math.round((c / m - .45) * 255)) }
    return o;
  }

  // ---------- 一整块：从点的那个三角形往外淹 ----------
  const webs = new Map();
  /** 用这张贴图的所有三角形，和谁挨着谁（位置和贴图坐标都一样才算挨着，所以到接缝就停） */
  function web(k) {
    if (webs.has(k)) return webs.get(k);
    const ps = S.parts.filter((q) => { const m = S.mats[q.mat]; return m.t[0] && key(m) === k && !m.hide }), n = ps.reduce((a, q) => a + (q.use ?? q.tri), 0);
    const P = new Float32Array(n * 9), U = new Float32Array(n * 6), N = new Float32Array(n * 3), near = new Int32Array(n * 3).fill(-1), id = new Map(), edge = new Map(); let t = 0;
    const weld = (q, i) => { const s = `${Math.round(q.U[i * 2] * 16384)},${Math.round(q.U[i * 2 + 1] * 16384)},${Math.round(q.P[i * 3] * 2000)},${Math.round(q.P[i * 3 + 1] * 2000)},${Math.round(q.P[i * 3 + 2] * 2000)}`; let v = id.get(s); if (v === undefined) id.set(s, v = id.size); return v };
    for (const q of ps) {
      const w = new Int32Array(q.n).fill(-1);
      for (let j = 0; j < (q.use ?? q.tri); j++, t++) {
        const v = [0, 1, 2].map((i) => { const a = q.X[j * 3 + i]; P.set(q.P.subarray(a * 3, a * 3 + 3), t * 9 + i * 3); U.set(q.U.subarray(a * 2, a * 2 + 2), t * 6 + i * 2); return w[a] < 0 ? w[a] = weld(q, a) : w[a] });
        const a = [0, 1, 2].map((i) => P[t * 9 + 3 + i] - P[t * 9 + i]), b = [0, 1, 2].map((i) => P[t * 9 + 6 + i] - P[t * 9 + i]), c = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], l = Math.hypot(...c) || 1; for (let i = 0; i < 3; i++) N[t * 3 + i] = c[i] / l;
        for (let i = 0; i < 3; i++) { const x = v[i], y = v[(i + 1) % 3]; if (x === y) continue; const e = Math.min(x, y) * 4194304 + Math.max(x, y), o = edge.get(e); if (o === undefined) edge.set(e, t * 3 + i); else if (o >= 0) { near[t * 3 + i] = o / 3 | 0; near[o] = t; edge.set(e, -1) } }
      }
    }
    const r = {n, P, U, N, near}; webs.set(k, r); return r;
  }
  /** 离空间里这一点最近的三角形（点在它上面） */
  function under(w, p, n) {
    let best = -1, far = 1e9;
    for (let t = 0; t < w.n; t++) {
      const o = t * 9, N = [w.N[t * 3], w.N[t * 3 + 1], w.N[t * 3 + 2]], d = [p[0] - w.P[o], p[1] - w.P[o + 1], p[2] - w.P[o + 2]], h = Math.abs(dot(d, N)); if (h > .03 * S.rad || h >= far) continue;
      const a = [0, 1, 2].map((i) => w.P[o + 3 + i] - w.P[o + i]), b = [0, 1, 2].map((i) => w.P[o + 6 + i] - w.P[o + i]), aa = dot(a, a), ab = dot(a, b), bb = dot(b, b), da = dot(d, a), db = dot(d, b), q = aa * bb - ab * ab; if (q < 1e-16) continue;
      const u = (bb * da - ab * db) / q, v = (aa * db - ab * da) / q; if (u < -.02 || v < -.02 || u + v > 1.02 || (n && Math.abs(dot(n, N)) < .3)) continue;
      best = t; far = h;
    }
    return best;
  }
  const LOOSE = [[18, 10], [42, 26], [400, 400]];       // 选多大：离点的那里最多偏几度、相邻两片最多折几度
  function flood(w, t0, loose) {
    const [a, b] = LOOSE[loose].map((d) => d > 180 ? -2 : Math.cos(d * Math.PI / 180)), seen = new Uint8Array(w.n), todo = [t0], out = []; seen[t0] = 1;
    const nd = (x, y) => w.N[x * 3] * w.N[y * 3] + w.N[x * 3 + 1] * w.N[y * 3 + 1] + w.N[x * 3 + 2] * w.N[y * 3 + 2];
    while (todo.length) { const t = todo.pop(); out.push(t); for (let i = 0; i < 3; i++) { const u = w.near[t * 3 + i]; if (u >= 0 && !seen[u] && nd(u, t0) >= a && nd(u, t) >= b) { seen[u] = 1; todo.push(u) } } }
    return out;
  }
  /** 黑白图里最大那一片的外轮廓（洞不管）。m：w × h，非 0 = 里面，最外一圈必须是 0。返回 [[x, y]…]，沿着格子的边走（y 朝下） */
  function contour(m, w, h) {
    const lab = new Int32Array(w * h), st = []; let best = 0, most = 0, n = 0;
    for (let i = 0; i < w * h; i++) if (m[i] && !lab[i]) { let c = 0; lab[i] = ++n; st.push(i); while (st.length) { const j = st.pop(); c++; for (const k of [j - 1, j + 1, j - w, j + w]) if (m[k] && !lab[k]) { lab[k] = n; st.push(k) } } if (c > most) { most = c; best = n } }
    if (!best) return [];
    const is = (x, y) => x >= 0 && y >= 0 && x < w && y < h && lab[y * w + x] === best, i0 = lab.indexOf(best), x0 = i0 % w, y0 = i0 / w | 0, out = []; let x = x0, y = y0, dx = 1, dy = 0;
    // 里面一直在右手边。左前、右前两个格子决定直走还是拐弯
    do {
      out.push([x, y]); x += dx; y += dy;
      const L = dx ? is(dx > 0 ? x : x - 1, dx > 0 ? y - 1 : y) : is(dy > 0 ? x : x - 1, dy > 0 ? y : y - 1), R = dx ? is(dx > 0 ? x : x - 1, dx > 0 ? y : y - 1) : is(dy > 0 ? x - 1 : x, dy > 0 ? y : y - 1);
      if (L && R) [dx, dy] = [dy, -dx]; else if (!R) [dx, dy] = L ? [dy, -dx] : [-dy, dx];
    } while ((x !== x0 || y !== y0) && out.length < w * h * 4);
    return out;
  }
  /** 把锯齿的轮廓拉直：离得不到 e 的点去掉 */
  function simple(p, e) {
    if (p.length < 5) return p;
    let far = 0, b = 0; p.forEach((q, i) => { const d = Math.hypot(q[0] - p[0][0], q[1] - p[0][1]); if (d > far) { far = d; b = i } });
    const keep = new Uint8Array(p.length), st = [[0, b], [b, p.length]]; keep[0] = keep[b] = 1;
    while (st.length) {
      const [i, j] = st.pop(), s = p[i], t = p[j % p.length], l = Math.hypot(t[0] - s[0], t[1] - s[1]) || 1; let k = -1, d = e;
      for (let q = i + 1; q < j; q++) { const v = Math.abs((t[0] - s[0]) * (s[1] - p[q][1]) - (s[0] - p[q][0]) * (t[1] - s[1])) / l; if (v > d) { d = v; k = q } }
      if (k > 0) { keep[k] = 1; st.push([i, k], [k, j]) }
    }
    return p.filter((_, i) => keep[i]);
  }
  const sub3 = (A, a, b) => [A[a] - A[b], A[a + 1] - A[b + 1], A[a + 2] - A[b + 2]];
  /** 这一块在贴图上朝哪边：正对着它看的时候，图的上边、右边在贴图里是哪个方向。l = 三角形编号，now = 现在镜头的水平角 */
  function aim(w, l, W, H, N, now = 0) {
    let y = Math.round(Math.atan2(-N[2], N[0]) * 180 / Math.PI); const p = Math.asin(Math.max(-1, Math.min(1, N[1]))) * 180 / Math.PI; if (Math.abs(p) > 65) y = Math.round(now / 90) * 90;
    const [R, Y] = axes(y, p), u = [0, 0], r = [0, 0]; let all = 0;
    for (const t of l) {
      const o = t * 9, k = t * 6, a = sub3(w.P, o + 3, o), b = sub3(w.P, o + 6, o), da = [(w.U[k + 2] - w.U[k]) * W, (w.U[k + 3] - w.U[k + 1]) * H], db = [(w.U[k + 4] - w.U[k]) * W, (w.U[k + 5] - w.U[k + 1]) * H], aa = dot(a, a), ab = dot(a, b), bb = dot(b, b), q = aa * bb - ab * ab; if (q < 1e-18) continue;
      const s = Math.sqrt(q); all += s;
      for (const [D, to] of [[Y, u], [R, r]]) { const x = dot(D, a), z = dot(D, b), c = (bb * x - ab * z) / q, d = (aa * z - ab * x) / q; for (let i = 0; i < 2; i++) to[i] += (c * da[i] + d * db[i]) * s }
    }
    let rot = Math.atan2(u[0], -u[1]) * 180 / Math.PI; const near = Math.round(rot / 90) * 90; if (Math.abs(rot - near) < 8) rot = near;
    const c = rot * Math.PI / 180; return {rot: ((rot + 180) % 360 + 360) % 360 - 180, flip: r[0] * Math.cos(c) + r[1] * Math.sin(c) < 0, px: Math.hypot(...r) / (all || 1), py: Math.hypot(...u) / (all || 1), yaw: y, pit: Math.round(Math.max(-88, Math.min(88, p)))};
  }
  const side = (n) => n[1] > .75 ? "顶面" : n[1] < -.75 ? "底面" : Math.abs(n[0]) > Math.abs(n[2]) ? (n[0] > 0 ? "前面" : "后面") : n[2] < 0 ? "左侧" : "右侧";
  /** 座舱里按坐着的人说：在左边右边，是不是朝上的台面 */
  const seatSide = (p, N) => { const z = p[2] - S.eye[2], x = p[0] - S.eye[0]; return (x < -.15 ? "身后" : Math.abs(z) < .22 ? "正前" : z < 0 ? "左边" : "右边") + (N[1] > .75 ? "台面" : "") };
  /** 屏幕上点的那里是哪一块：{key, tex, set, name, pts 贴图像素, rot, flip, size [宽米, 高米], again} */
  function piece(x, y, loose = 1) {
    const h = hit(x, y), s = h && spot(x, y); if (!h || !s || !h.mat.t[0]) return null;
    const m = h.mat, d = dims.get(m.t[0]); if (!d || m.cut) return {cant: names.get(m.t[0]) || "这里"};
    const w = web(key(m)), l = Math.hypot(...s.n) || 1; let t = under(w, s.p, s.n.map((v) => v / l)); if (t < 0) t = under(w, s.p); if (t < 0) return {cant: names.get(m.t[0]) || "这里"};
    return {...cut(m, t, loose), uv: [h.u, h.v]};
  }
  function cut(m, t, loose) {
    const k = key(m), [W, H] = dims.get(m.t[0]), w = web(k), l = flood(w, t, loose), N = [0, 0, 0], b = [1e9, 1e9, -1e9, -1e9], lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
    const u0 = Math.floor((w.U[t * 6] + w.U[t * 6 + 2] + w.U[t * 6 + 4]) / 3), v0 = Math.floor((w.U[t * 6 + 1] + w.U[t * 6 + 3] + w.U[t * 6 + 5]) / 3), at = (q, i) => [(w.U[q * 6 + i * 2] - u0) * W, (w.U[q * 6 + i * 2 + 1] - v0) * H];
    for (const q of l) {
      const o = q * 9, a = sub3(w.P, o + 3, o), c = sub3(w.P, o + 6, o), s = Math.hypot(a[1] * c[2] - a[2] * c[1], a[2] * c[0] - a[0] * c[2], a[0] * c[1] - a[1] * c[0]);
      for (let i = 0; i < 3; i++) { N[i] += w.N[q * 3 + i] * s; const [U, V] = at(q, i); b[0] = Math.min(b[0], U); b[1] = Math.min(b[1], V); b[2] = Math.max(b[2], U); b[3] = Math.max(b[3], V); for (let j = 0; j < 3; j++) { lo[j] = Math.min(lo[j], w.P[o + i * 3 + j]); hi[j] = Math.max(hi[j], w.P[o + i * 3 + j]) } }
    }
    const nl = Math.hypot(...N) || 1; N.forEach((v, i) => N[i] = v / nl);
    const z = Math.min(4, 700 / Math.max(b[2] - b[0], b[3] - b[1], 1)), pad = 4, cw = Math.ceil((b[2] - b[0]) * z) + pad * 2, ch = Math.ceil((b[3] - b[1]) * z) + pad * 2, c = document.createElement("canvas"); c.width = cw; c.height = ch;
    const g2 = c.getContext("2d", {willReadFrequently: true}); g2.fillStyle = g2.strokeStyle = "#fff"; g2.lineWidth = 1.2; g2.lineJoin = "round";
    for (const q of l) { g2.beginPath(); for (let i = 0; i < 3; i++) { const [U, V] = at(q, i); g2[i ? "lineTo" : "moveTo"]((U - b[0]) * z + pad, (V - b[1]) * z + pad) } g2.closePath(); g2.fill(); g2.stroke() }
    const d = g2.getImageData(0, 0, cw, ch).data, mk = new Uint8Array(cw * ch); for (let y = 1; y < ch - 1; y++) for (let x = 1; x < cw - 1; x++) mk[y * cw + x] = d[(y * cw + x) * 4 + 3] > 100 ? 1 : 0;
    const lim = (v, m) => Math.min(m, Math.max(0, Math.round(v))), pts = simple(contour(mk, cw, ch), 1.3).map(([x, y]) => [lim((x - pad) / z + b[0], W), lim((y - pad) / z + b[1], H)]); if (pts.length < 3) return {cant: names.get(m.t[0]) || "这里"};
    const a = aim(w, l, W, H, N, S.eye ? ahead() + 180 : yaw), rr = a.rot * Math.PI / 180, e = [1e9, 1e9, -1e9, -1e9]; for (const [x, y] of pts) { const u = x * Math.cos(rr) + y * Math.sin(rr), v = y * Math.cos(rr) - x * Math.sin(rr); e[0] = Math.min(e[0], u); e[1] = Math.min(e[1], v); e[2] = Math.max(e[2], u); e[3] = Math.max(e[3], v) }
    // 车上别的地方还用不用这一块
    const L = seenAll().get(k) || [], here = new Map(), out = new Set(), gap = apart(), mid = [0, 0, 0]; let mir = 0;
    const deal = (f) => { for (let i = 0; i < L.length; i += 5) { const X = Math.round(((L[i] % FINE + .5) / FINE * W - b[0]) * z + pad), Y = Math.round((((L[i] / FINE | 0) + .5) / FINE * H - b[1]) * z + pad); if (X >= 0 && Y >= 0 && X < cw && Y < ch && mk[Y * cw + X]) f(i, [1, 2, 3].every((j) => L[i + j] > lo[j - 1] - gap && L[i + j] < hi[j - 1] + gap)) } };
    deal((i, near) => near && here.set(L[i], L[i + 4])); deal((i, near) => { if (near || out.has(L[i])) return; out.add(L[i]); for (let j = 0; j < 3; j++) mid[j] += L[i + 1 + j]; if (L[i + 4] !== (here.get(L[i]) ?? (a.flip ? 2 : 1))) mir++ });
    const far = out.size, z3 = mid[2] / (far || 1), tex = m.t[0];
    return {key: k, tex, set: sets.has(tex), W, H, name: `${names.get(tex) || "这一块"} ${S.eye ? seatSide(lo.map((v, i) => (v + hi[i]) / 2), N) : side(N)}`, pts, rot: a.rot, flip: a.flip, size: [(e[2] - e[0]) / (a.px || 1), (e[3] - e[1]) / (a.py || 1)], yaw: a.yaw, pit: a.pit, loose, at3: lo.map((v, i) => (v + hi[i]) / 2), bigger: () => loose < 2 ? cut(m, t, loose + 1) : null, smaller: () => loose ? cut(m, t, loose - 1) : null,
      again: far > Math.max(12, here.size * .12) ? {side: Math.abs(z3 - S.mid[2]) > S.rad * .12 ? (z3 < S.mid[2] ? "左侧" : "右侧") : "别的地方", mirror: mir > far / 2} : null};
  }
  /** 贴图上这一点（0–1）在车的哪里、朝哪；车上没有就 null */
  function where3(k, u, v) {
    if (!S || !onCar(k)) return null;
    const w = web(k), E = axes(yaw, pit)[2]; let best = null, top = -1;
    for (let t = 0; t < w.n; t++) {
      const o = t * 6, du = Math.floor((w.U[o] + w.U[o + 2] + w.U[o + 4]) / 3), dv = Math.floor((w.U[o + 1] + w.U[o + 3] + w.U[o + 5]) / 3), ax = w.U[o] - du, ay = w.U[o + 1] - dv, bx = w.U[o + 2] - du - ax, by = w.U[o + 3] - dv - ay, cx = w.U[o + 4] - du - ax, cy = w.U[o + 5] - dv - ay, q = bx * cy - by * cx; if (Math.abs(q) < 1e-12) continue;
      const i = ((u - ax) * cy - (v - ay) * cx) / q, j = ((v - ay) * bx - (u - ax) * by) / q; if (i < 0 || j < 0 || i + j > 1) continue;
      const N = [w.N[t * 3], w.N[t * 3 + 1], w.N[t * 3 + 2]], z = 2 + dot(N, E) + Math.min(6, Math.log2(Math.abs(q) * 1e6 + 1));      // 大片的优先（小碎片会叠在同一处）；两侧共用的，挑离现在的镜头近的那一侧
      if (z > top) { top = z; best = {p: [0, 1, 2].map((c) => w.P[t * 9 + c] * (1 - i - j) + w.P[t * 9 + 3 + c] * i + w.P[t * 9 + 6 + c] * j), n: N, t} }
    }
    return best;
  }
  /** 贴图上这一点那里，图该朝哪边放才是正的 */
  function aimAt(k, u, v) {
    const s = where3(k, u, v); if (!s) return null; const w = web(k), l = flood(w, s.t, 0), N = [0, 0, 0]; for (const t of l) for (let i = 0; i < 3; i++) N[i] += w.N[t * 3 + i]; const n = Math.hypot(...N) || 1;
    return aim(w, l, ...dims.get(S.mats.find((m) => m.t[0] && key(m) === k && dims.has(m.t[0])).t[0]), N.map((v) => v / n), S.eye ? ahead() + 180 : yaw);
  }
  /** 转过去正对贴图上的这一点 */
  function faceUV(k, u, v) {
    const s = where3(k, u, v); if (!s) return false; if (S.eye) { lookAt(s.p); return true }
    pit = Math.round(Math.max(-88, Math.min(88, Math.asin(Math.max(-1, Math.min(1, s.n[1]))) * 180 / Math.PI))); yaw = Math.abs(pit) > 70 ? Math.round(yaw / 90) * 90 : Math.round(Math.atan2(-s.n[2], s.n[0]) * 180 / Math.PI); center(s.p); redraw(); return true;
  }

  /** 贴纸中间那一片表面朝哪 → {yaw, pit}：顺着它贴，图不会被拉长。找不到就 null */
  function normalOf(s) {
    const F = axes(s.yaw, s.pit)[2];
    for (const k of s.keys) {
      const w = web(k); let t = under(w, s.at, F); if (t < 0) t = under(w, s.at); if (t < 0) continue;
      const N = [0, 0, 0]; for (const q of flood(w, t, 0)) for (let i = 0; i < 3; i++) N[i] += w.N[q * 3 + i]; let n = Math.hypot(...N); if (!n) continue; if (dot(N, F) < 0) n = -n;      // 朝着现在贴过来的那一边
      const p = Math.max(-88, Math.min(88, Math.asin(Math.max(-1, Math.min(1, N[1] / n))) * 180 / Math.PI));
      return {yaw: Math.abs(p) > 70 ? s.yaw : Math.round(Math.atan2(-N[2] / n, N[0] / n) * 180 / Math.PI * 2) / 2, pit: Math.round(p * 2) / 2};
    }
    return null;
  }
  /** 平着看这一面，正好装满：和 job() 里 0–1 的位置是同一个框，所以照着它画的图，按 0.5,0.5|1 贴回去一个像素都不差。px = 长边多少像素 */
  function plane(y, p, px) {
    const e = extent(y, p), [R, U, F] = axes(y, p), w = (e[1] - e[0]) / 2, h = (e[3] - e[2]) / 2, Z = S.rad * 8, k = px / Math.max(w, h), C = add(add(S.mid, R, e[0] + w), U, e[2] + h);
    const M = new Float32Array([R[0] / w, U[0] / h, -F[0] / Z, 0, R[1] / w, U[1] / h, -F[1] / Z, 0, R[2] / w, U[2] / h, -F[2] / Z, 0, -dot(C, R) / w, -dot(C, U) / h, dot(C, F) / Z, 1]);
    return {cam: {M, E: add(C, F, S.rad * 60)}, w: Math.max(1, Math.round(w * k)), h: Math.max(1, Math.round(h * k)), wide: w * 2, high: h * 2, eye: F};
  }
  /** 抠边窗口里垫在照片底下的车：顺着这张贴的方向平着看过去，这张自己先不画。
      o = {x, y 框中间离贴纸中间几米（沿贴纸自己的横轴、竖轴），w, h 半宽、半高（米），flip 照片是左右反着贴的}；px = 长边多少像素 */
  function backdrop(id, o, px = 2048) {
    const s = byId(id); if (!S || !s || !(o.w > 0) || !(o.h > 0)) return null;
    const f = frame(s), R = f.i, U = f.j, F = f.f, C = add(add(s.at, R, o.x), U, o.y), Z = s.near ? .12 : S.rad * 8, W = Math.max(1, Math.round(o.w >= o.h ? px : px * o.w / o.h)), H = Math.max(1, Math.round(o.h >= o.w ? px : px * o.h / o.w));
    const M = new Float32Array([R[0] / o.w, U[0] / o.h, -F[0] / Z, 0, R[1] / o.w, U[1] / o.h, -F[1] / Z, 0, R[2] / o.w, U[2] / o.h, -F[2] / Z, 0, -dot(C, R) / o.w, -dot(C, U) / o.h, dot(C, F) / Z, 1]);
    const c = document.createElement("canvas"); c.width = W; c.height = H; const x = c.getContext("2d"), a = s.alpha; s.alpha = 0; refresh(new Set(s.keys));
    try { camOver = {M, E: add(C, F, S.rad * 60)}; fixed = [W, H]; draw(); if (o.flip) { x.translate(W, 0); x.scale(-1, 1) } x.drawImage($("#c"), 0, 0) }
    finally { camOver = null; fixed = null; s.alpha = a; refresh(new Set(s.keys)); draw() }
    return c;
  }

  // ---------- 摊平的图层、选中的那一块（工作台给的画布） ----------
  const flats = new Map();                              // 哪张贴图 → {t 颜色, f 质感}
  let glow = null;
  function skin2(c) {
    const t = gl.createTexture(); bind(6, t); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    for (const [a, b] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, a, b); return t;
  }
  function pour(A, t) { const p = make().pour; onto(A); gl.useProgram(p.p); gl.disable(gl.CULL_FACE); gl.disable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.uniform1i(p.u.L, 5); gl.uniform2f(p.u.full, A.w, A.h); bind(5, t); gl.bindVertexArray(g.vao); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.disable(gl.BLEND) }
  /** 这张贴图上摊平的图层换成 c（画布，透明底）；c = null 就是没有了。f = 质感那一层 */
  function flat(k, c, f = null) {
    const o = flats.get(k); if (!o && !c) return; if (o) { gl.deleteTexture(o.t); if (o.f) gl.deleteTexture(o.f); flats.delete(k) }
    if (c) flats.set(k, {t: skin2(c), f: f ? skin2(f) : null}); if (S) { refresh(new Set([k])); redraw() }
  }
  /** 在车上描出选中的那一块。r = {key, pts, W, H} */
  function shine(r) {
    const was = glow; if (!was && !r) return; if (glow) gl.deleteTexture(glow.t); glow = null;
    if (r && onCar(r.key)) {
      const z = 2048, c = document.createElement("canvas"), q = c.getContext("2d"), p = r.pts.map(([x, y]) => [x * z / r.W, y * z / r.H]), xs = p.map((a) => a[0]), ys = p.map((a) => a[1]), d = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)); c.width = c.height = z;
      q.beginPath(); p.forEach((a, i) => i ? q.lineTo(...a) : q.moveTo(...a)); q.closePath(); q.clip(); q.fillStyle = "rgba(255,180,84,.14)"; q.fill(); q.lineJoin = "round"; for (const [w, s] of [[Math.max(6, d * .026), "rgba(0,0,0,.55)"], [Math.max(4, d * .016), "#ffb454"]]) { q.lineWidth = w; q.strokeStyle = s; q.stroke() }
      glow = {key: r.key, t: skin2(c)};
    }
    if (S) { refresh(new Set([was?.key, glow?.key].filter(Boolean))); redraw() }
  }
  /** 这张贴图上只有「直接贴在车上的」和整车底色的样子 → 画布，给贴图那边看。没有就 null */
  function solo(k, z = 1024) {
    if (!onCar(k) || !(coated().includes(k) || list.some((s) => s.keys.includes(k)))) return null;
    const o = bake(k, z, z, 2, 1, 0, true, true), a = new Uint8ClampedArray(z * z * 4); onto(o); gl.readPixels(0, 0, z, z, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(a.buffer)); o.free(); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    for (let i = 3; i < a.length; i += 4) { const v = a[i]; if (v && v < 255) for (let j = i - 3; j < i; j++) a[j] = a[j] * 255 / v }
    const c = document.createElement("canvas"); c.width = c.height = z; c.getContext("2d").putImageData(new ImageData(a, z, z), 0, 0); return c;
  }
  const onCar = (k) => !!S && S.mats.some((m) => m.t[0] && !m.hide && key(m) === k && dims.has(m.t[0]));

  // ---------- 车上的把手、拖动 ----------
  let dock = null, sel = null, pend = 0, svg = null, grab = null;
  const box = () => $("#c").getBoundingClientRect();
  function screen(p) { const {M} = cam(), b = box(), w = M[3] * p[0] + M[7] * p[1] + M[11] * p[2] + M[15]; return [((M[0] * p[0] + M[4] * p[1] + M[8] * p[2] + M[12]) / w * .5 + .5) * b.width, (.5 - (M[1] * p[0] + M[5] * p[1] + M[9] * p[2] + M[13]) / w * .5) * b.height] }
  const corner = (s, f, a, b) => screen(add(add(s.at, f.i, a * s.wide / 2), f.j, b * f.high / 2));
  /** 贴纸朝着眼睛几成。座舱里眼睛在车里面，按眼睛到贴纸的方向算；转到脑后去了算 0 */
  const facing = (s) => { const F = axes(s.yaw, s.pit)[2]; if (!S.eye) return dot(F, axes(yaw, pit)[2]); const d = add(S.eye, s.at, -1), l = Math.hypot(...d) || 1; return -dot(d, axes(yaw, pit)[2]) / l < .3 ? 0 : dot(F, d) / l };
  /** 从现在这个镜头投上去，是哪个方向 */
  const viewFrom = () => S.eye ? {yaw: ((yaw + 360) % 360) - 180, pit: Math.max(-88, Math.min(88, -pit))} : {yaw, pit};
  const quad = (s) => { const f = frame(s); return [[-1, 1], [1, 1], [1, -1], [-1, -1]].map(([a, b]) => corner(s, f, a, b)) };
  const inside = (q, x, y) => { let r = false; for (let i = 0, j = 3; i < 4; j = i++) if (q[i][1] > y !== q[j][1] > y && x < (q[j][0] - q[i][0]) * (y - q[i][1]) / (q[j][1] - q[i][1]) + q[i][0]) r = !r; return r };
  /** 动了：下一帧再重画贴纸层，拖得再快也只画最新的 */
  function change(s = sel) { s.todo = true; pend ||= requestAnimationFrame(() => { pend = 0; settle(true); for (const x of list) if (x.todo) { x.todo = false; moved(x) } draw() }) }
  const SPOT = ["yaw", "pit", "turn", "flip", "alpha", "soft", "feel", "flat", "crop", "wide", "at", "near"];
  const spotOf = (s) => Object.fromEntries(SPOT.filter((k) => k !== "near" || s.near).map((k) => [k, Array.isArray(s[k]) ? [...s[k]] : s[k]]));
  const pics = new Map();
  /** 工作台说现在车上有哪些贴纸，从下到上。x = {id, name, key 图的指纹, pic 画布, 加上 SPOT 那几样}。没变的不重算 */
  function set(l, c = null, o = {}, no = []) {
    const was = new Map(list.map((s) => [s.id, s])), order = list.map((s) => s.id).join(), dirty = new Set(), now = () => JSON.stringify([coat, opt, [...skip]]), all = now();
    coat = c; Object.assign(opt, o); skip.clear(); no.forEach((k) => skip.add(k)); const whole = all !== now();
    const next = l.map((x) => {
      const s = was.get(x.id) || {id: x.id, keys: []}, sig = JSON.stringify([s.pkey, spotOf(s)]); was.delete(x.id); s.name = x.name;
      if (s.pkey !== x.key) { let t = pics.get(x.key); if (!t) pics.set(x.key, t = image(x.pic, x.pic.width, x.pic.height)); Object.assign(s, t, {pkey: x.key}) }
      for (const k of SPOT) s[k] = Array.isArray(x[k]) ? [...x[k]] : x[k];
      if (S && (whole || sig !== JSON.stringify([s.pkey, spotOf(s)]))) { s.keys.forEach((k) => dirty.add(k)); const t = touch(s); s.keys = t.keys; s.on = t.on; s.twice = null; s.keys.forEach((k) => dirty.add(k)) }
      return s;
    });
    for (const s of was.values()) s.keys.forEach((k) => dirty.add(k));
    list.splice(0, list.length, ...next); if (order !== next.map((s) => s.id).join()) next.forEach((s) => s.keys.forEach((k) => dirty.add(k)));
    const use = new Set(list.map((s) => s.pkey)); let px = 0; for (const [k, t] of pics) if (!use.has(k)) px += t.w * t.h;
    for (const [k, t] of pics) { if (px < 3e7) break; if (!use.has(k)) { px -= t.w * t.h; gl.deleteTexture(t.tex); pics.delete(k) } }      // 撤销还用得着的留一些，太多就扔旧的
    if (!list.includes(sel)) sel = null; if (!S) return; if (whole) refresh(); else if (dirty.size) refresh(dirty); redraw();
  }
  function turnTo(s) { if (S.eye) return lookAt(s.at); yaw = s.yaw; pit = s.pit; center(s.at); redraw() }
  /** 座舱里：转头看着这一点 */
  function lookAt(p) { const d = add(p, S.eye, -1), l = Math.hypot(...d) || 1; pan = [0, 0]; yaw = Math.atan2(-d[2], d[0]) * 180 / Math.PI; pit = Math.max(-88, Math.min(88, Math.asin(d[1] / l) * 180 / Math.PI)); redraw() }
  const byId = (id) => list.find((s) => s.id === id) || null;
  function pick(s, look = true) { sel = s; if (s && look && (facing(s) < .3 || S.eye && !shown(s))) turnTo(s); redraw() }
  const shown = (s) => { const [x, y] = screen(s.at), b = box(); return x > 0 && y > 0 && x < b.width && y < b.height };
  const seen = () => { const c = $("#c"), as = c.width / c.height, h = 2 * S.rad * dist / Math.min(1, as / 1.25); return [h * as, h] };
  /** 一张 w × h 的图新放到车上，默认摆在哪。x, y：丢在屏幕的哪里 */
  function fresh(w, h, x, y) {
    if (S.eye) {      // 座舱里：正对着丢下去的那个面，大约占画面的四分之一。丢在窗外就试画面中间，还是窗外就算了
      const b = box(), q = surface(x ?? b.width / 2, y ?? b.height / 2) || (x === undefined ? null : surface(b.width / 2, b.height / 2)); if (!q) return null; const {per, ...o} = q;
      return {...o, flip: false, alpha: 1, soft: 0, feel: "", flat: 0, crop: [...FULL], wide: Math.max(.03, Math.min(.5, .26 * per * Math.min(1, w / h * 1.4))), near: .06};
    }
    const b = box(), p = spot(x ?? b.width / 2, y ?? b.height / 2) || spot(b.width / 2, b.height / 2), [W, H] = seen(); return {yaw, pit, turn: 0, flip: false, alpha: 1, soft: 0, feel: "", flat: 0, crop: [...FULL], wide: .42 * Math.min(W, H * w / h), at: p ? p.p : [...S.mid]} }
  /** 复制到车的另一边：位置、方向左右对称，图不反过来 */
  const other = (s) => ({...spotOf(s), yaw: -s.yaw, turn: -s.turn, at: [s.at[0], s.at[1], 2 * S.mid[2] - s.at[2]]});
  /** 换了涂装 / 车：全部重新算 */
  function redo() {
    for (const c of covers.values()) c.free(); covers.clear(); webs.clear(); samples = null; for (const t of thrice.values()) gl.deleteTexture(t); thrice.clear(); minor.clear();
    if (!list.length && !flats.size && !coat && !glow && !layers.size) return;
    for (const s of list) { const t = touch(s); s.keys = t.keys; s.on = t.on; s.twice = null } refresh();
  }
  /** 能贴的部件：[[哪张贴图, 叫什么]] */
  const places = () => S ? [...new Set(S.parts.map((q) => S.mats[q.mat]).filter((m) => m.t[0] && (can(m) || skip.has(key(m)))).map(key))].map((k) => [k, names.get(S.mats.find((m) => m.t[0] && key(m) === k).t[0]) || k.replace(/\.\w+$/, "")]) : [];
  /** 画框和把手（每次重画车的时候跟着动） */
  function marks_() {
    if (!svg) return;
    const s = dock && sel && facing(sel) > .2 ? sel : null; svg.style.display = s ? "" : "none"; if (!s) return;
    const q = quad(s), f = frame(s), up = corner(s, f, 0, 1), c = screen(s.at), l = Math.hypot(up[0] - c[0], up[1] - c[1]) || 1, r = [up[0] + (up[0] - c[0]) / l * 30, up[1] + (up[1] - c[1]) / l * 30];
    svg.querySelector("polygon").setAttribute("points", q.map((v) => v.join(",")).join(" ")); svg.querySelectorAll(".k").forEach((e, i) => { e.setAttribute("cx", q[i][0]); e.setAttribute("cy", q[i][1]) });
    const mid = [[0, 1], [1, 2], [2, 3], [3, 0]]; svg.querySelectorAll(".e").forEach((e, i) => { const [a, b] = mid[i].map((j) => q[j]), l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, z = Math.min(11, l / 5), x = (a[0] + b[0]) / 2, y = (a[1] + b[1]) / 2, dx = (b[0] - a[0]) / l * z, dy = (b[1] - a[1]) / l * z; for (const [k, v] of [["x1", x - dx], ["y1", y - dy], ["x2", x + dx], ["y2", y + dy]]) e.setAttribute(k, v) });
    const t = svg.querySelector(".r"), n = svg.querySelector("line"); t.setAttribute("cx", r[0]); t.setAttribute("cy", r[1]); for (const [k, v] of [["x1", up[0]], ["y1", up[1]], ["x2", r[0]], ["y2", r[1]]]) n.setAttribute(k, v);
  }
  function begin(kind, e) { e.preventDefault(); e.stopPropagation(); const c = screen(sel.at); grab = {kind, crop: [...sel.crop], high: frame(sel).high, x: e.clientX, y: e.clientY, at: [...sel.at], wide: sel.wide, turn: sel.turn, c, a: Math.atan2(e.clientY - c[1], e.clientX - c[0]), l: Math.hypot(e.clientX - c[0], e.clientY - c[1]) || 1, face: axes(sel.yaw, sel.pit)[2], more: S.eye ? sel.turn - level(sel.yaw, sel.pit) : 0}; (kind === "move" ? $("#c") : e.target).setPointerCapture(e.pointerId) }
  function pull(e) {
    if (!grab || !sel) return false; const g = grab, s = sel, f = frame(s), dx = e.clientX - g.x, dy = e.clientY - g.y; if (Math.abs(dx) + Math.abs(dy) > 2) g.went = true; if (!g.went) return true;
    const metres = (x, y) => { const o = screen(g.at), a = screen(add(g.at, x)), b = screen(add(g.at, y)), ax = a[0] - o[0], ay = a[1] - o[1], bx = b[0] - o[0], by = b[1] - o[1], d = ax * by - bx * ay || 1e-6; return [(dx * by - dy * bx) / d, (dy * ax - dx * ay) / d] };
    if (g.kind === "move" && s.near) {      // 座舱里到处是折角：跟着鼠标下面那个面走，面朝哪边变了就跟着转
      g.to = g.last = [g.c[0] + dx, g.c[1] + dy];
    }
    else if (g.kind === "move") { const [a, b] = metres(f.x, f.y); s.at = add(add(g.at, f.x, a), f.y, b) }
    else if (["left", "right", "top", "bottom"].includes(g.kind)) {      // 裁：这条边跟着鼠标走，别的地方不动；往外拉能拉回来，拉到整张为止
      const [a, b] = metres(f.i, f.j), x = g.kind === "left" || g.kind === "right", m = {left: -a, right: a, top: b, bottom: -b}[g.kind], c = [...g.crop], per = x ? g.wide / (c[2] - c[0]) : g.high / (c[3] - c[1]);
      const n = x ? ((g.kind === "right") !== s.flip ? 2 : 0) : g.kind === "bottom" ? 3 : 1;
      c[n] = n > 1 ? Math.max(c[n - 2] + .04, Math.min(1, c[n] + m / per)) : Math.min(c[n + 2] - .04, Math.max(0, c[n] - m / per));
      const grow = x ? per * (c[2] - c[0]) - g.wide : per * (c[3] - c[1]) - g.high;
      s.crop = c; if (x) s.wide = g.wide + grow; s.at = add(g.at, x ? f.i : f.j, (g.kind === "right" || g.kind === "top" ? 1 : -1) * grow / 2);
    }
    else if (g.kind === "size") s.wide = Math.max(.02, Math.min(S.rad * 6, g.wide * Math.hypot(e.clientX - g.c[0], e.clientY - g.c[1]) / g.l));
    else { let t = g.turn + (Math.atan2(e.clientY - g.c[1], e.clientX - g.c[0]) - g.a) * 180 / Math.PI; t = ((t + 180) % 360 + 360) % 360 - 180; s.turn = Math.abs(t - Math.round(t / 45) * 45) < 3 ? Math.round(t / 45) * 45 : t }
    change(s); return true;
  }
  /** 座舱里拖到的地方：贴到那个面上。一帧最多算一次，松手时再精算一次 */
  function settle(quick) {
    const g = grab, s = sel, q = g?.to && s && surface(...g.to, quick); if (quick && g) g.to = null; if (!q) return; s.at = q.at;
    if (dot(axes(q.yaw, q.pit)[2], g.face) < (g.bent && !quick ? .998 : .966)) { g.bent = true; g.face = axes(q.yaw, q.pit)[2]; Object.assign(s, {yaw: q.yaw, pit: q.pit, turn: q.turn + g.more}) }
  }
  function let_go() { if (grab?.last && sel?.near) { grab.to = grab.last; settle(false); sel.todo = true } const g = grab; grab = null; if (g?.went && dock && sel) { if (sel.todo) { sel.todo = false; moved(sel); draw() } sel.twice = null; dock.moved(sel.id, spotOf(sel)) } return !!g }
  /** 按在某张贴纸上：选中它并开始拖。返回 true 就不转车 */
  function press(e) {
    if (!dock || e.button || e.shiftKey) return false; const b = box(), x = e.clientX - b.left, y = e.clientY - b.top, s = [sel, ...[...list].reverse()].find((s) => s && facing(s) > .2 && inside(quad(s), x, y)); if (!s) return false;
    if (s !== sel) { pick(s, false); dock.picked(s.id) } begin("move", e); return true;
  }
  function start() {
    if (!Q.get("dock")) { if (Q.get("bare")) $("#sb").hidden = true; return }
    document.body.classList.add("dock");
    document.head.append(Object.assign(document.createElement("style"), {textContent: `body.dock{background:#17191c}.dock header{left:8px;right:8px;top:8px;gap:6px}.dock #n,.dock #sk,.dock #dl,.dock .alone,.dock #p,.dock #v small{display:none!important}.dock .box{background:#202327ee;color:#e9ebee;border:1px solid #363b42;padding:3px 8px}.dock button,.dock select{background:#2b2f35;border-color:#363b42;color:#e9ebee;padding:2px 8px}.dock button[aria-pressed=true]{background:#ffb454;border-color:#ffb454;color:#241600}.dock #m div{background:#202327;color:#e9ebee;border:1px solid #363b42}#sh{position:fixed;inset:0;width:100%;height:100%;pointer-events:none}#sh polygon{fill:none;stroke:#fff;stroke-width:1.5;filter:drop-shadow(0 0 1px #000)}#sh line{stroke:#fff;stroke-width:1.5}#sh .e{stroke-width:7;stroke-linecap:round;pointer-events:all;cursor:col-resize;filter:drop-shadow(0 0 1px #000)}#sh circle{r:7px;fill:#ffb454;stroke:#17191c;stroke-width:2;pointer-events:all;cursor:nwse-resize}#sh .r{cursor:grab}`}));
    svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.id = "sh"; svg.style.display = "none"; svg.innerHTML = '<polygon/><line/><line class="e" data-e="top"/><line class="e" data-e="right"/><line class="e" data-e="bottom"/><line class="e" data-e="left"/><circle class="k"/><circle class="k"/><circle class="k"/><circle class="k"/><circle class="r"/>'; document.body.append(svg);
    svg.querySelectorAll("circle,.e").forEach((c) => { c.onpointerdown = (e) => begin(c.dataset.e || (c.classList.contains("r") ? "turn" : "size"), e); c.onpointermove = pull; c.onpointerup = c.onpointercancel = let_go });
    addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) e.preventDefault() });
    addEventListener("drop", (e) => { e.preventDefault(); if (S && dock && e.dataTransfer.files.length) { const b = box(); dock.files([...e.dataTransfer.files], e.clientX - b.left, e.clientY - b.top) } });
    addEventListener("paste", (e) => dock?.paste(e)); for (const n of ["keydown", "keyup"]) addEventListener(n, (e) => dock?.[n](e));
  }
  /** 方向键：挪一点点 */
  function nudge(x, y, far) { if (!sel) return; const f = frame(sel), k = (far ? .05 : .01) * (S.eye ? .1 : S.rad / 3); sel.at = add(add(sel.at, f.x, x * k), f.y, y * k); change(); clearTimeout(nudge.t); nudge.t = setTimeout(() => { if (sel) { sel.twice = null; dock.moved(sel.id, spotOf(sel)) } }, 350) }
  const lostOf = (id) => { const s = byId(id); return s ? lost(s) : null };
  const twiceOf = (id) => { const s = byId(id); return s ? (s.twice ||= twice(s)) : null };
  return {cutout, crumbs, contour, simple, flood, aim, get coat() { return coat }, set coat(c) { coat = c }, shines, get dock() { return dock }, set dock(d) { dock = d }, get sel() { return sel }, ui: marks_, start, pick, byId, press, pull, let_go, redo, change, screen, job, list, layers, flats, skip, opt, axes, frame, key, can, touch, twice, twiceOf, lost, lostOf, kind, whereGone, SAME, moved, refresh, image, extent, out, add, dot, size,
    set, fresh, other, spotOf, turnTo, flat, shine, piece, web, cut, aimAt, faceUV, where3, places, onCar, viewFrom, level, nudge, solo, normalOf, plane, backdrop, warm: () => S && void seenAll(), hide: false};
})();
