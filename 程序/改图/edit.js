'use strict';
/* 改图工作台。左边是装着涂装的车（/look?dock=1，放在 iframe 里，叫 CAR），右边是摊平的贴图。
   放上去的东西分两种：S.stick.list 直接贴在车上（按空间位置投，能跨几块）；S.tex[贴图].layers 裁在某一块里。
   两种最后都画进同一张「贴纸层」，所以车上看到的就是存出来的。画布、裁剪、抠边、调框来自原来的「涂装编辑器」。
   飞机能坐进座舱改（S.seat）：左边换成座舱的外形。直接贴的图里 on.near 的是贴在座舱里的，两边各画各的，存的时候合成一套。 */
window.DIARY ||= Object.assign(()=>{},{err(){}});      // 刚更新、黑色小窗口还是旧的那次：没有日志也照样能用
const $ = s => document.querySelector(s), Q = new URLSearchParams(location.search);
const ROWS = 'ABCDEFGHIJKLMNOP';
const FONTS = ['Microsoft YaHei', 'Arial Black', 'Impact', 'Vladimir Script', 'Edwardian Script ITC', 'Georgia', 'Baskerville Old Face', '华文行楷', '楷体', '黑体', 'Yu Gothic UI', 'Stencil'];

// ---------- 通用 ----------
async function api(path, opt = {}) {
  let r;
  try { r = await fetch(path, opt); }
  catch { throw Error('连不上程序。黑色小窗口是不是关掉了？重新双击「涂装管家.cmd」，已经自动保存的还在。'); }
  if (!r.ok) { let m = '出错了'; try { m = (await r.json()).err; } catch { } throw Error(m); }
  return r;
}
const getJson = async p => (await api(p)).json();
const post = (p, body) => api(p, { method: 'POST', body: JSON.stringify(body) }).then(r => r.json());
const E = encodeURIComponent;
const fileUrl = f => { const t = texOf(f); return t.orig ? `/api/tex?id=${S.skin.id}&car=${E(S.car)}&t=${E(t.orig)}` : `/api/file?id=${S.skin.id}&f=${E(f)}`; };

function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k.startsWith('on') ? e.addEventListener(k.slice(2), v) : k in e && k !== 'list' ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null));
  return e;
}
let toastT;
function toast(m) { const t = $('#toast'); t.textContent = m; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => t.hidden = true, Math.max(4200, m.length * 120)); }
function ask(title, text, { input, list, ok = '好', cancel = '取消' } = {}) {       // list: [{ label, on }]，返回每项勾没勾
  $('#askT').textContent = title; $('#askP').textContent = text; $('#askOk').textContent = ok; $('#askNo').textContent = cancel; $('#askNo').hidden = !cancel;
  const i = $('#askI'); i.hidden = input == null; i.value = input ?? '';
  const ticks = (list || []).map(t => el('input', { type: 'checkbox', checked: t.on })), able = () => $('#askOk').disabled = !!list && !ticks.some(t => t.checked);
  $('#askL').hidden = !list; $('#askL').replaceChildren(...ticks.map((t, n) => el('label', { className: 'check', onchange: able }, t, list[n].label))); able();
  const d = $('#dlgAsk'); d.returnValue = ''; d.showModal(); if (input != null) i.select();
  return new Promise(res => d.addEventListener('close', () => res(d.returnValue === 'ok' ? input != null ? i.value.trim() : list ? ticks.map(t => t.checked) : true : null), { once: true }));
}
$('#askI').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#dlgAsk').close('ok'); } });

const worker = new Worker('/codec.js'), jobs = new Map(); let jobId = 0;
worker.onmessage = e => { const j = jobs.get(e.data.id); jobs.delete(e.data.id); if (e.data.error) DIARY('出错', `处理图片（${j.op}）：${e.data.error}`, e.data.stack); e.data.error ? j.no(Error(e.data.error)) : j.ok(e.data.r); };
worker.onerror = e => DIARY('出错', `处理图片的后台：${e.message || '没起来'}`, `${e.filename}:${e.lineno}`);
const run = (op, args, move = []) => new Promise((ok, no) => { jobs.set(++jobId, { ok, no, op }); worker.postMessage({ id: jobId, op, args }, move); });


// ---------- 名称 ----------
let parts = { built: [], mine: [] }, game = false;
const isNormal = t => t.from.every(f => /_(n|ao|mask|nm)\*?$/i.test(f));
const isCamo = t => t.from.some(f => /_camo_/i.test(f));
function texName(t) {
  const f = t.from[0].toLowerCase();
  const k = [['camo', '迷彩底图'], ['era', '反应装甲'], ['turret', '炮塔'], ['twingun', '双管炮'], ['gun', '火炮与武器'], ['body', '车体'], ['armor', '附加装甲'], ['track', '履带'], ['wheel', '负重轮'], ['bags', '外挂杂物'], ['mg_', '机枪'],
    ['cockpit', '座舱'], ['pylon', '挂架'], ['apu', '挂架'], ['aku', '挂架'], ['missile', '导弹'], ['9m1', '导弹'], ['rvv', '导弹'], ['_kh', '导弹'], ['_r_', '导弹'], ['gunpod', '机炮吊舱'], ['nozzle', '喷口'], ['engine', '发动机'], ['net', '伪装网'], ['add', '附件']].find(([a]) => f.includes(a));
  return k ? k[1] : S && S.skin.vehicles.some(v => f.startsWith(v.slice(0, 5))) ? '主贴图' : '其他';
}
const isGround = s => s.vehicles.some(v => /^(ussr|us|germ|ger|uk|jp|it|fr|cn|sw|il)_/.test(v));

// ---------- 编辑状态 ----------
let S = null;                                  // 当前打开的涂装
const images = new Map();                      // 图片 id → { bm, blob, name }
const base = { file: null, w: 0, h: 0, lv: [] }; // 当前贴图的底图，几档大小
const layersOf = f => { const t = texOf(f), o = S.tex[f] ||= { layers: [], alpha: 'auto' }; if (t?.orig) o.orig ||= { tex: t.orig, w: t.w, h: t.h }; return o.layers; };      // orig：这套没换过的原版贴图，重新打开时要能再取
const here = () => S.cur ? layersOf(S.cur) : [];
const sel = () => here().find(l => l.id === S.sel);                      // 选中的、裁在某一块里的
const stuck = () => S.stick.list.find(l => l.id === S.sel);              // 选中的、直接贴在车上的
const texOf = f => S.skin.textures.find(t => t.file === f);
const keyOf = f => f.toLowerCase(), fileOf = k => S.skin.textures.find(t => keyOf(t.file) === k)?.file;
const newId = () => Math.random().toString(36).slice(2, 10).padEnd(8, '0');
const STICKY = () => ({ list: [], coat: null, opt: { deep: .3, big: true, once: true }, skip: [] });

async function boot() {
  try {
    const st = await getJson('/api/state'); game = !!st.game; parts = await getJson('/api/parts'); let w = null, id = Q.get('id'), car = Q.get('car') || '';
    if (Q.get('work')) { w = await getJson(`/api/work?name=${E(Q.get('work'))}${Q.get('old') ? '&old=1' : ''}`); id = w.id; car = w.car || car; }
    const k = await getJson(`/api/skin?id=${id}&car=${E(car)}`); if (!k.cars.some(c => c.id === car)) car = k.cars[0]?.id || ''; let rec = null;
    if (!w && k.rec && await ask('接着改上次贴的？', `「${k.dir}」是以前在车上贴图存出来的，上次的图和位置都还在。`, { ok: '接着改', cancel: '在它上面重新开始' })) rec = await getJson(`/api/stick_rec?id=${id}`).catch(e => (toast(e.message), null));
    const from = id; if (rec) { id = rec.base; Object.assign(k, await getJson(`/api/skin?id=${id}&car=${E(car)}`)); }
    const used = new Set(st.works.map(x => x.name)); let name = w?.name || k.dir.slice(0, 60).replace(/[\\/:*?"<>|]/g, '_') + '_我的版'; if (!w) for (let i = 2, n = name; used.has(name); i++) name = n + i;
    S = { skin: { id, name: k.dir, vehicles: k.cars.map(c => c.id.toLowerCase()), textures: k.textures }, car, cars: k.cars, name, next: k.next || k.dir + '_v2', to: k.to || '', sign: k.sign || '', saved: w?.saved || '', tex: {}, stick: STICKY(), cur: null, sel: null, region: null, seat: false, view: { x: 0, y: 0, z: 1, rot: 0, flip: false }, hist: [], at: -1, dirty: false, thumbs: {}, sent: new Set(), fresh: !w };
    if (w) await openWork(w); if (rec) await openRec(rec, from);
    for (const [f, t] of Object.entries(S.tex)) if (t.orig && !texOf(f)) { const n = addOrig(t.orig); if (!n.w) try { const b = await getBase(f); Object.assign(n, { w: b.w, h: b.h }); Object.assign(t.orig, { w: b.w, h: b.h }); } catch (e) { toast(e.message); } }      // 12-22 以前存的工程没记尺寸
    $('#title').textContent = `${k.cars.find(c => c.id === car)?.cn || car} · ${k.dir}`; document.title = k.dir + ' - 改图';
    if (k.baked) ask('先说一声', '这个模板是套着别的涂装生成的，底图是那套涂装的，不是原版的。想从原版开始，先在游戏里把这辆车换回默认涂装，再生成一次。', { cancel: '' });
    S.colors = S.skin.textures.filter(t => !isNormal(t)).sort((a, b) => isCamo(a) - isCamo(b)); snapshot(); resize(); showAll();
    const c = $('#car'); c.src = `/look?id=${id}&car=${E(car)}&dock=1`;
    const first = Object.keys(S.tex).find(f => S.tex[f].layers.length && texOf(f)) || partList()[0]?.file || S.colors[0]?.file;
    if (first) { await setTex(first); fit(); } else toast('这套涂装里没有能改的贴图文件，可以直接贴在车上。'); loadThumbs(S);
  } catch (e) { DIARY.err('改图打不开', e); await ask('打不开', e.message, { ok: '回涂装管家', cancel: '' }); location.href = '/'; }
}
async function openWork(w) {
  const old = w.v !== 2; S.tex = w.tex || {}; if (w.stick) S.stick = { ...STICKY(), ...w.stick };
  for (const [id, i] of Object.entries(w.images || {})) {       // 以前的工程把图写在里面，新的单独存
    const blob = await (await (old ? fetch(i.data) : api(`/api/work_img?name=${E(w.name)}&id=${id}`))).blob(); images.set(id, { bm: await createImageBitmap(blob), blob, name: old ? i.name : i }); if (!old) S.sent.add(id);
  }
  if (old) S.dirty = true;
}
async function openRec(r, from) {                // 以前「往车上贴图」留下的记录
  const ids = new Map();
  for (const x of r.list) {
    if (!ids.has(x.n)) { const blob = await (await api(`/api/stick_pic?id=${from}&n=${x.n}`)).blob(), id = newId(); images.set(id, { bm: await createImageBitmap(blob), blob, name: x.name }); ids.set(x.n, id); }
    const { n, name, alpha, ...on } = x; S.stick.list.push({ ...bare('image'), img: ids.get(n), name, op: alpha ?? 1, on: { soft: 0, feel: '', crop: [0, 0, 1, 1], ...on, u: images.get(ids.get(n)).bm.width } });
  }
  const { coat, ...opt } = r.opt || {}; Object.assign(S.stick, { coat: coat || null, opt: { ...S.stick.opt, ...opt }, skip: r.skip || [] }); S.dirty = true;
}
function addOrig(o) {                            // 这套涂装没换、还用着游戏原版的贴图：也能改，存的时候会多出一张
  const t = { file: o.tex, from: [o.tex + '*'], tag: 'replace_tex', orig: o.tex, w: o.w || o.W, h: o.h || o.H }; S.skin.textures.push(t); S.colors?.push(t); return t;
}

async function loadThumbs(st) {
  for (const t of [...st.colors]) {
    if (S !== st) return; if (st.thumbs[t.file]) continue;
    try {
      const r = await run('thumb', { buf: await (await api(fileUrl(t.file))).arrayBuffer(), max: 1024 }), c = new OffscreenCanvas(r.w, r.h);
      c.getContext('2d').putImageData(new ImageData(r.rgba, r.w, r.h), 0, 0); st.thumbs[t.file] = c;
    } catch { continue; }
    showTexs(); showParts();
  }
}

async function getBase(file) {
  const d = await run('decode', { buf: await (await api(fileUrl(file))).arrayBuffer() });
  const full = new OffscreenCanvas(d.w, d.h); full.getContext('2d').putImageData(new ImageData(d.rgba, d.w, d.h), 0, 0);
  return { w: d.w, h: d.h, full, fmt: d.fmt };
}
let texJob = 0;
async function setTex(file) {
  endFrame();
  if (base.file === file) { S.cur = file; return true; }
  const job = ++texJob; busy('正在打开贴图…');
  try {
    const b = await getBase(file); if (job !== texJob) return false;
    const lv = [b.full]; for (let k = 0; k < 3 && Math.max(lv[k].width, lv[k].height) > 700; k++) { const p = lv[k], c = new OffscreenCanvas(Math.max(1, p.width >> 1), Math.max(1, p.height >> 1)), x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(p, 0, 0, c.width, c.height); lv.push(c); }
    Object.assign(base, { file, w: b.w, h: b.h, lv }); S.cur = file; if (!stuck()) S.sel = null; S.region = null; showAll(); return true;
  } catch (e) { toast(e.message); return false; } finally { if (job === texJob) busy(''); }
}
function busy(m) { $('#busy').hidden = !m; $('#busy').textContent = m; }

// ---------- 撤销与保存 ----------
const pack = () => JSON.stringify({ tex: S.tex, stick: S.stick });
function snapshot() { S.hist.length = S.at + 1; S.hist.push(pack()); if (S.hist.length > 100) S.hist.shift(); S.at = S.hist.length - 1; buttons(); }
const saveSoon = (ms = 2500) => { S.dirty = true; $('#saved').textContent = '有改动'; clearTimeout(commit.t); commit.t = setTimeout(save, ms); };
function commit() { stickSync(); if (pack() === S.hist[S.at]) return; snapshot(); showLayers(); draw(); saveSoon(); }
function step(d) {
  if (frame) return endFrame(false); if (S.at + d < 0 || S.at + d >= S.hist.length) return; S.at += d; const j = JSON.parse(S.hist[S.at]); S.tex = j.tex; S.stick = j.stick;
  if (sel()?.region) S.region = sel().region; buttons(); showAll(); feedAll(); stickSync(); saveSoon();
}
function buttons() { $('#undo').disabled = S.at <= 0; $('#redo').disabled = S.at >= S.hist.length - 1; }
const hasAny = () => S.stick.list.some(l => !l.hide) || !!S.stick.coat || Object.values(S.tex).some(t => t.layers.some(l => !l.hide));
let saving = null;
async function save() {
  while (saving) await saving; if (!S?.dirty) return; S.dirty = false;
  return saving = (async () => {
    const used = {}; for (const l of [...S.stick.list, ...Object.values(S.tex).flatMap(t => t.layers)]) if (l.img) used[l.img] = images.get(l.img).name;
    const pic = async id => { await api(`/api/work_img?name=${E(S.name)}&id=${id}`, { method: 'POST', body: images.get(id).blob }); S.sent.add(id); };
    try {
      if (S.fresh) { S.name = (await post('/api/work_new', { name: S.name })).name; S.fresh = false; }      // 同一套开了两个网页：各存各的
      for (const id of Object.keys(used)) if (!S.sent.has(id)) await pic(id);
      const d = { name: S.name, id: S.skin.id, car: S.car, tex: S.tex, stick: S.stick, images: used, saved: S.saved, sign: S.sign }; let r = await post('/api/work', d);
      if (r.lost) { for (const id of r.lost) await pic(id); r = await post('/api/work', d); if (r.lost) throw Error('有的图没存上'); }
      if (!S.dirty) $('#saved').textContent = '已自动保存';
    } catch (e) { S.dirty = true; DIARY.err('自动保存', e); $('#saved').textContent = '没保存上'; toast(e.message); }
  })().finally(() => saving = null);
}

// ---------- 车那一边 ----------
let CAR = null, carOk = false, carBad = false;  // carOk：外形读好了；carBad：这辆车读不了
window.DOCK = {
  car(win, a) { CAR = a; CAR.win = win; },
  ready() { carOk = true; $('#carMsg').hidden = true; stickSync(); feedAll(); glowSync(); showAll(); setTimeout(() => CAR.STICK.warm(), 300); },      // 先转着看一圈记下来，第一次点就不用等
  bad(e) { carOk = false; carBad = true; $('#carMsg').hidden = false; $('#carMsg').textContent = `看不了车：${e.message}。贴图那边照样能改、能存。`; setView('flat'); showAll(); },
  flat(k, w, h, slot) { const f = fileOf(k); return f ? flatOf(f, w, h, slot) : null; },
  cover(k) { return { keep: 'keep', 0: 'own', 255: 'set' }[S.tex[fileOf(k)]?.alpha] || ''; },
  picked(id) { S.sel = id; S.region = null; glowSync(); showAll(); },
  moved(id, { alpha, ...spot }) { const l = S.stick.list.find(l => l.id === id); if (!l) return; l.on = { ...spot, u: l.on.u }; commit(); showProps(); },
  seat: on => goSeat(on),
  cabin(list) { seatOk = !!list; cabTex = new Set(list || []); if (seatOk && (Q.get('seat') || S.stick.list.length && S.stick.list.every(near) && !S.stick.coat)) goSeat(true); },
  tap, files: (f, x, y) => addFiles(f, 'car', x, y), paste: e => onPaste(e), keydown: e => onKey(e), keyup: e => { if (e.key === ' ') space = false; },
};
let seatOk = false, cabTex = new Set(), moving = null;      // seatOk：这架有座舱；cabTex：只有座舱里才有的贴图
const near = l => !!l.on?.near, gameName = f => { const t = texOf(f); return (t?.orig || t?.from[0] || '').replace(/\*$/, '').toLowerCase(); };
/** 坐进座舱 / 回到外面。换外形要两三秒 */
async function goSeat(on) {
  while (moving) await moving; if (!S || !carOk || !seatOk || S.seat === on) return;
  return moving = (async () => {
    endFrame(); S.sel = null; S.region = null; glowSync(); clearTimeout(overSoon.t); carOk = false; CAR.STICK.set([], null, S.stick.opt, S.stick.skip); $('#carMsg').hidden = false; $('#carMsg').textContent = on ? '正在坐进座舱…' : '正在回到外面…';
    try { await CAR.ride(on); S.seat = on; } catch (e) { toast(`${on ? '坐不进去' : '出不来'}：${e.message}`); }
    carOk = true; $('#carMsg').hidden = true; glowing = ''; over.sig = ''; showAll(); feedAll(); setTimeout(() => carOk && CAR.STICK.warm(), 300);
  })().finally(() => moving = null);
}
/** 点了车上一处：落在记住的部位里就选那个部位，不然选中那一整块 */
async function tap(x, y) {
  endFrame(); const r = CAR.STICK.piece(x, y); if (!r) { S.sel = null; S.region = null; return showAll(); }
  if (r.cant) { S.sel = null; S.region = null; showAll(); return toast(`「${r.cant}」这里没有能单独选的一块。图可以直接贴在车上。`); }
  const t = S.skin.textures.find(t => keyOf(t.file) === r.key) || addOrig(r), u = r.uv[0] * r.W, v = r.uv[1] * r.H, area = p => Math.abs(p.reduce((a, [x, y], i) => { const [X, Y] = p[(i + 1) % p.length]; return a + x * Y - X * y; }, 0));
  const known = partList().filter(p => p.file === t.file).map(p => [p, toPx(p)]).filter(([, q]) => { path(meter, q.pts); return meter.isPointInPath(u, v); }).sort((a, b) => area(a[1].pts) - area(b[1].pts))[0];
  if (known) return goPart(known[0], false); await pickPiece(r, t.file);
}
async function pickPiece(r, file = fileOf(r.key)) {
  S.sel = null; if (!await setTex(file)) return; setRegion({ name: r.name, pts: r.pts, rot: r.rot, flip: r.flip, piece: r }); look(upright(S.region), r.rot, r.flip);
}
/** 某张贴图上裁在块里的图层 → 一张透明底的画布。feel：只画质感（光滑、金属、压平） */
function flatOf(file, w, h, feel) {
  const t = texOf(file), L = (S.tex[file]?.layers || []).filter(l => !l.hide && (!feel || FEELS[l.feel])); if (!t || !L.length) return null;
  const c = document.createElement('canvas'); c.width = w; c.height = h; const x = c.getContext('2d');
  for (const l of L) {
    if (!feel) { x.save(); x.scale(w / t.w, h / t.h); paint(x, l, t.w, t.h); x.restore(); continue; }
    const o = new OffscreenCanvas(w, h), y = o.getContext('2d'); y.scale(w / t.w, h / t.h); paint(y, l, t.w, t.h); y.setTransform(1, 0, 0, 1, 0, 0); y.globalCompositeOperation = 'source-in'; y.fillStyle = `rgb(${FEELS[l.feel].map(v => Math.round(v * 255))})`; y.fillRect(0, 0, w, h); x.drawImage(o, 0, 0);
  }
  return c;
}
const FEELS = { matte: [.22, 0, 0], gloss: [.8, 0, 0], mirror: [.925, 1, 1] };      // 和 stick.js 的一样
const fed = new Map();                         // 已经交给车的：贴图 → 内容的指纹
function feed(f) {
  if (!carOk) return; const t = texOf(f), L = S.tex[f]?.layers || []; if (!t) return; const z = drag ? 1024 : 2048, sig = L.length ? z + JSON.stringify(L) + L.filter(l => l.cut && !plain(l.cut)).map(l => !!loadCut(l).bm) : '';
  if ((fed.get(f) || '') === sig) return; fed.set(f, sig); const w = Math.min(z, t.w), h = Math.min(z, t.h); CAR.STICK.flat(keyOf(f), flatOf(f, w, h), flatOf(f, w, h, true));
}
function feedAll() { for (const f of new Set([...Object.keys(S.tex), ...fed.keys()])) feed(f); }
let glowing = '';
function glowSync() { if (!carOk) return; const r = S.region, t = r && texOf(S.cur), sig = t && !stuck() && !S.sel ? S.cur + JSON.stringify(r.pts) : ''; if (sig === glowing) return; glowing = sig; CAR.STICK.shine(sig ? { key: keyOf(S.cur), pts: r.pts, W: t.w, H: t.h } : null); }

const bare = type => ({ id: newId(), type, op: 1, br: 1, co: 1, sa: 1, ow: 0, oc: '#ffffff', x: 0, y: 0, rot: 0, s: 1, sy: 1, flip: false });
const arts = new Map();
/** 贴在车上的一层 → 一张图（抠过、调过色、描过边的）。u：图的宽是多少「自己的单位」，字变长了、抠小了，车上的大小跟着变 */
function artOf(l, quick) {                      // quick：正在拉滑块，先画小的
  const k = JSON.stringify([!!quick, l.type, l.img, l.cut, l.br, l.co, l.sa, l.ow, l.oc, l.text, l.font, l.style, l.color]); let a = arts.get(k); if (a) return a;
  if (l.cut && !plain(l.cut) && !loadCut(l).bm) return null;                  // 还在抠，好了会再来
  const z = size(l), p = l.ow > 0 ? l.ow + 2 : 0, w = z.w + 2 * p, h = z.h + 2 * p, g = Math.min((quick ? 1400 : 4096) / Math.max(w, h), l.type === 'text' ? 4 : 1), c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w * g)); c.height = Math.max(1, Math.round(h * g));
  const x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.translate(c.width / 2, c.height / 2); x.scale(c.width / w, c.height / h); art(x, l, z);
  arts.set(k, a = { key: k, pic: c, u: w }); let all = 0; for (const x of arts.values()) all += x.pic.width * x.pic.height;
  for (const [q, x] of arts) { if (all < 5e7 || q === k) break; all -= x.pic.width * x.pic.height; arts.delete(q); } return a;      // 最多留 200 MB，旧的先扔
}
function stickSync(quick) {
  if (!carOk) return; const items = [], now = stuck();
  for (const l of S.stick.list) { if (near(l) !== S.seat) continue; const a = artOf(l, quick && l === now); if (!a) continue; if (l.on.u && Math.abs(l.on.u - a.u) > .01) l.on.wide *= a.u / l.on.u; l.on.u = a.u; if (!l.hide) items.push({ ...l.on, id: l.id, name: l.name, key: a.key, pic: a.pic, alpha: l.op }); }
  const k = CAR.STICK, want = now && near(now) === S.seat ? now : null; k.set(items, S.seat ? null : S.stick.coat, S.stick.opt, S.stick.skip); if ((k.sel?.id || null) !== (want?.id || null)) k.pick(want ? k.byId(want.id) : null, false); overSoon();
}
// 直接贴在车上的，贴图那边也画出来（1024，停手以后才重画）
const over = { file: null, cv: null, sig: '' };
function overSoon() {
  clearTimeout(overSoon.t); overSoon.t = setTimeout(() => {
    if (!carOk || !S.cur) return; const sig = S.cur + S.seat + JSON.stringify(S.stick); if (sig === over.sig) return; over.sig = sig; over.file = S.cur; over.cv = CAR.STICK.solo(keyOf(S.cur)); draw();
  }, 120);
}
let stickQ = 0; const stickSoon = () => stickQ ||= requestAnimationFrame(() => { stickQ = 0; stickSync(true); });
function setView(v) { $('#editor').dataset.view = v; for (const b of document.querySelectorAll('#views button')) b.setAttribute('aria-pressed', b.dataset.v === v); requestAnimationFrame(() => { if (!S) return; resize(); if (v !== 'car' && base.file) S.region ? look(upright(S.region), S.region.rot, S.region.flip) : fit(); }); }

// ---------- 几何 ----------
const rad = d => d * Math.PI / 180, norm = d => ((d + 180) % 360 + 360) % 360 - 180;
const viewM = (v = S.view) => new DOMMatrix().translateSelf(v.x, v.y).scaleSelf(v.z * (v.flip ? -1 : 1), v.z).rotateSelf(-v.rot);
const layerM = l => new DOMMatrix().translateSelf(l.x, l.y).rotateSelf(l.rot).scaleSelf(l.flip ? -l.s : l.s, l.s * l.sy);
const tp = (m, x, y) => ({ x: m.a * x + m.c * y + m.e, y: m.b * x + m.d * y + m.f });
const box = p => { const x = p.map(a => a[0]), y = p.map(a => a[1]), a = Math.min(...x), b = Math.min(...y); return { x: a, y: b, w: Math.max(...x) - a, h: Math.max(...y) - b }; };
// 部位按正立方向看时的宽高和中心
function upright(r) {
  const m = new DOMMatrix().rotateSelf(-r.rot), b = box(r.pts.map(p => { const q = tp(m, p[0], p[1]); return [q.x, q.y]; })), c = tp(m.inverse(), b.x + b.w / 2, b.y + b.h / 2);
  return { w: b.w, h: b.h, x: c.x, y: c.y };
}
const meter = new OffscreenCanvas(8, 8).getContext('2d');
function size(l) {
  if (l.type === 'image') { const b = images.get(l.img).bm, k = cutK(b); return l.cut ? { w: l.cut.box[2] / k, h: l.cut.box[3] / k } : { w: b.width, h: b.height }; }
  meter.font = `${l.style || ''} 100px "${l.font}"`; const m = meter.measureText(l.text || ' ');
  return { w: Math.max(10, m.actualBoundingBoxLeft + m.actualBoundingBoxRight), h: Math.max(10, m.actualBoundingBoxAscent + m.actualBoundingBoxDescent), l: m.actualBoundingBoxLeft, a: m.actualBoundingBoxAscent };
}
function path(c, pts) { c.beginPath(); pts.forEach((p, i) => i ? c.lineTo(p[0], p[1]) : c.moveTo(p[0], p[1])); c.closePath(); }


// ---------- 裁剪和抠边的结果 ----------
// 图层里的 cut 存抠边参数、crop（裁剪，照片坐标的 [左, 上, 宽, 高]）和 box（最后露出来的外框）。
// 抠好的图按参数缓存，缺了就重算。crop 不影响抠图，所以拖边裁剪时不用重算。
const cuts = new Map(); let sent = null;
const cutK = bm => Math.min(1, 2560 / Math.max(bm.width, bm.height));   // 要和 codec.js 的 CUT_MAX 一致
const cutKey = l => { const { box, crop, ...c } = l.cut; return l.img + JSON.stringify(c); };
function runCut(img, { box, crop, ...cut }) {
  const a = { key: img, cut }; if (sent !== img) { a.bm = images.get(img).bm; sent = img; }
  return run('cut', a).catch(e => { sent = null; throw e; });
}
function loadCut(l) {
  const k = cutKey(l); let e = cuts.get(k); if (e) return e;
  cuts.set(k, e = {}); e.job = runCut(l.img, l.cut).then(r => { if (!r.box) throw Error(`“${l.name}”抠完什么都没剩，重新抠一下。`); Object.assign(e, r); dropCuts(); draw(); stickSync(); feedAll(); });
  e.job.catch(() => cuts.delete(k)); return e;
}
function dropCuts() {                          // 没有图层在用的，只留最近几份给撤销用
  const used = new Set([...(S?.stick.list || []), ...Object.values(S?.tex || {}).flatMap(t => t.layers)].filter(l => l.cut).map(cutKey)), spare = [...cuts.keys()].filter(k => !used.has(k) && cuts.get(k).bm);
  for (const k of spare.slice(0, -8)) cuts.delete(k);
}
// 换抠边结果时图在车上的位置不动，只是外框变了
function setCut(l, cut) {
  const mid = () => { const b = images.get(l.img).bm, k = cutK(b), c = l.cut?.box; return c ? [(c[0] + c[2] / 2) / k - b.width / 2, (c[1] + c[3] / 2) / k - b.height / 2] : [0, 0]; };
  const a = mid(); if (cut) { l.cut = cut; l.oc ||= '#ffffff'; } else { delete l.cut; if (l.type === 'image') l.ow = 0; } const b = mid(), m = layerM(l), x = b[0] - a[0], y = b[1] - a[1]; l.x += m.a * x + m.c * y; l.y += m.b * x + m.d * y;
}
const plain = c => !c || !c.auto && !c.seeds.length && !c.keep.length && !c.strokes.length;      // 只裁剪过，没抠过
// 贴在车上的图（照片的抠边坐标）：x, y, w, h 整张小图（抠剩的外框加描边）在照片上占哪块；u 它有多宽（自己的单位）；c 车上露出来的那部分；m 照片上 1 像素在车上几米；mid 露出来那块的中心
function onGeo(l) {
  const k = cutK(images.get(l.img).bm), b = shownBox(l), z = size(l), p = l.ow > 0 ? l.ow + 2 : 0, c = l.on.crop || [0, 0, 1, 1], w = (z.w + 2 * p) * k, h = (z.h + 2 * p) * k, x = b[0] - p * k, y = b[1] - p * k;
  return { x, y, w, h, u: z.w + 2 * p, c, m: l.on.wide / ((c[2] - c[0]) * w), mid: [x + (c[0] + c[2]) / 2 * w, y + (c[1] + c[3]) / 2 * h] };
}
const onAxes = on => { const [x, y] = CAR.STICK.axes(on.yaw, on.pit), t = rad(on.turn || 0), c = Math.cos(t), n = Math.sin(t); return [x.map((v, k) => v * c - y[k] * n), x.map((v, k) => v * n + y[k] * c)]; };      // 贴纸自己的横轴、竖轴（米）
/** 抠边、恢复整张图以后，贴在车上的照片不挪地方：车上露出来的还是照片上原来那一块，一样大。g = 改之前的 onGeo */
function anchor(l, g) {
  if (!carOk || !l.on || l.type !== 'image') return; const n = onGeo(l), lim = v => Math.min(1, Math.max(0, v)); let c = [0, 0, 1, 1];
  if (g.c.some((v, i) => v !== c[i])) { const a = [g.x + g.c[0] * g.w, g.y + g.c[1] * g.h, g.x + g.c[2] * g.w, g.y + g.c[3] * g.h]; c = [lim((a[0] - n.x) / n.w), lim((a[1] - n.y) / n.h), lim((a[2] - n.x) / n.w), lim((a[3] - n.y) / n.h)]; if (c[2] - c[0] < .04 || c[3] - c[1] < .04) c = [0, 0, 1, 1]; }
  const mx = n.x + (c[0] + c[2]) / 2 * n.w, my = n.y + (c[1] + c[3]) / 2 * n.h, dx = (mx - g.mid[0]) * g.m * (l.on.flip ? -1 : 1), dy = (g.mid[1] - my) * g.m, [i, j] = onAxes(l.on);
  l.on = { ...l.on, crop: c, wide: g.m * (c[2] - c[0]) * n.w, u: n.u, at: l.on.at.map((v, k) => v + i[k] * dx + j[k] * dy) };
}
const meet = (a, b) => { const x = Math.max(a[0], b[0]), y = Math.max(a[1], b[1]); return [x, y, Math.min(a[0] + a[2], b[0] + b[2]) - x, Math.min(a[1] + a[3], b[1] + b[3]) - y]; };
const photoBox = l => { const b = images.get(l.img).bm, k = cutK(b); return [0, 0, Math.round(b.width * k), Math.round(b.height * k)]; };
const fullBox = l => l.cut && loadCut(l).box || photoBox(l);      // 不裁剪时的外框
const shownBox = l => l.cut?.box || photoBox(l);
// 照片坐标 → 贴图坐标
function photoM(l) { const k = cutK(images.get(l.img).bm), b = shownBox(l); return layerM(l).translateSelf(-(b[0] + b[2] / 2) / k, -(b[1] + b[3] / 2) / k).scaleSelf(1 / k, 1 / k); }
// 画照片的 r 这一块，坐标系是图层自己的。没抠过的直接用原图，不损失清晰度
function drawPhoto(c, l, r) {
  const bm = images.get(l.img).bm, k = cutK(bm), b = shownBox(l), e = !plain(l.cut) && loadCut(l); if (e) { if (!e.bm) return; r = meet(r, e.box); } if (r[2] < 1 || r[3] < 1) return;
  const at = [(r[0] - b[0] - b[2] / 2) / k, (r[1] - b[1] - b[3] / 2) / k, r[2] / k, r[3] / k], f = bm.width / photoBox(l)[2];
  e ? c.drawImage(e.bm, r[0] - e.box[0], r[1] - e.box[1], r[2], r[3], ...at) : c.drawImage(bm, r[0] * f, r[1] * f, r[2] * f, r[3] * f, ...at);
}
function cropLayer(l, r) {                     // 照片留在原位，只改露出来的范围
  const w = fullBox(l), b = meet(r.map(Math.round), w); if (b[2] < 8 || b[3] < 8) return;
  setCut(l, { ...(l.cut || { ...newCut(images.get(l.img).bm), auto: false }), crop: b.every((v, i) => v === w[i]) ? null : b, box: b });
}
const solidAt = (e, x, y) => { const i = Math.floor((x - e.box[0]) * e.gw / e.box[2]), j = Math.floor((y - e.box[1]) * e.gh / e.box[3]); return i < 0 || j < 0 || i >= e.gw || j >= e.gh ? 0 : e.hi[j * e.gw + i]; };
function solidShare(e, b) {                    // 外框里有多少是实的
  const w = e.box[2] / e.gw, h = e.box[3] / e.gh; let n = 0, all = 0;
  for (let j = 0; j < e.gh; j++) for (let i = 0; i < e.gw; i++) { const x = e.box[0] + (i + .5) * w, y = e.box[1] + (j + .5) * h; if (x < b[0] || y < b[1] || x > b[0] + b[2] || y > b[1] + b[3]) continue; all += 2; n += (e.hi[j * e.gw + i] > 7) + (e.lo[j * e.gw + i] > 7); }
  return all ? n / all : 1;
}
// 沿轮廓的描边：把剪影分三轮往四周挪，叠成粗一圈的形状
function outline(e, b, ow, color) {
  const t = [ow, color, b].join(); if (e.line?.t === t) return e.line;
  const g = Math.min(1, 1400 / Math.max(b[2], b[3])), p = Math.ceil(ow * g) + 2, w = Math.ceil(b[2] * g) + 2 * p, h = Math.ceil(b[3] * g) + 2 * p;
  let a = new OffscreenCanvas(w, h), x = a.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(e.bm, b[0] - e.box[0], b[1] - e.box[1], b[2], b[3], p, p, b[2] * g, b[3] * g);
  for (const f of [1, 2, 4]) { const n = new OffscreenCanvas(w, h), r = ow * g * f / 7; x = n.getContext('2d'); x.drawImage(a, 0, 0); for (let i = 0; i < 16; i++) x.drawImage(a, Math.cos(i * Math.PI / 8) * r, Math.sin(i * Math.PI / 8) * r); a = n; }
  x.globalCompositeOperation = 'source-in'; x.fillStyle = color; x.fillRect(0, 0, w, h); return e.line = { t, cv: a, p: p / g, w: w / g, h: h / g };
}
// 在露出来的形状里找一块指定宽高比、没有空隙的最大矩形，坐标相对图层中心
function solidRect(l, ratio, e = loadCut(l)) {
  const z = size(l), full = Math.min(z.h, z.w / ratio); if (!e.bm) return plain(l.cut) ? { x: 0, y: 0, w: full * ratio, h: full } : null;
  const b = l.cut.box, { gw, lo } = e, cw = e.box[2] / gw, ch = e.box[3] / e.gh, k = cutK(images.get(l.img).bm), u = (b[0] - e.box[0]) / cw, v = (b[1] - e.box[1]) / ch, U = u + b[2] / cw, V = v + b[3] / ch, solid = (i, j) => lo[j * gw + i] >= 250;
  let all = true; for (let j = Math.floor(v + 1e-6); all && j < Math.min(e.gh, Math.ceil(V - 1e-6)); j++) for (let i = Math.floor(u + 1e-6); i < Math.min(gw, Math.ceil(U - 1e-6)); i++) if (!solid(i, j)) { all = false; break; }
  if (all) return { x: 0, y: 0, w: full * ratio, h: full };
  const i0 = Math.ceil(u - 1e-6), j0 = Math.ceil(v - 1e-6), nw = Math.floor(U + 1e-6) - i0, nh = Math.floor(V + 1e-6) - j0; if (nw < 1 || nh < 1) return null;
  const W = nw + 1, sum = new Int32Array(W * (nh + 1)), lw = cw / k, lh = ch / k, ox = (i0 - (u + U) / 2) * lw, oy = (j0 - (v + V) / 2) * lh;
  for (let y = 0; y < nh; y++) for (let x = 0, n = 0; x < nw; x++) { n += solid(i0 + x, j0 + y); sum[(y + 1) * W + x + 1] = sum[y * W + x + 1] + n; }
  const find = h => {
    const a = Math.max(1, Math.ceil(h * ratio / lw - 1e-6)), b = Math.max(1, Math.ceil(h / lh - 1e-6)); let best = null, bd = 1e9;
    for (let y = 0; y + b <= nh; y++) for (let x = 0; x + a <= nw; x++) if (sum[(y + b) * W + x + a] - sum[y * W + x + a] - sum[(y + b) * W + x] + sum[y * W + x] === a * b) { const d = Math.hypot(x + a / 2 - nw / 2, y + b / 2 - nh / 2); if (d < bd) { bd = d; best = { x: ox + (x + a / 2) * lw, y: oy + (y + b / 2) * lh, w: h * ratio, h }; } }
    return best;
  };
  let a = 0, c = full, got = null; for (let i = 0; i < 13; i++) { const m = i ? (a + c) / 2 : full, r = find(m); if (r) { a = m; got = r; if (!i) break; } else c = m; }
  return got && got.h > full / 4 ? got : null;
}

// 把一层画到贴图坐标里。预览和导出用同一个函数，所见即所得。
function paint(c, l, w, h, fade = 1) {         // fade：调位置时让底图透出来，导出不用
  if (l.hide) return;
  c.save(); if (l.region) { path(c, l.region.pts); c.clip(); }
  c.globalAlpha = (l.op ?? 1) * fade; c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high';
  if (l.type === 'fill') { c.fillStyle = l.color; c.fillRect(0, 0, w, h); }
  else {
    const m = layerM(l); c.save(); c.transform(m.a, m.b, m.c, m.d, m.e, m.f); art(c, l, size(l));
    c.restore();
  }
  if (l.bw > 0 && l.region) { path(c, l.region.pts); c.lineWidth = l.bw * 2; c.strokeStyle = l.bc; c.stroke(); }
  c.restore();
}

// 一层自己的样子，以它的中心为原点
function art(c, l, z) {
  const f = [l.br !== 1 && `brightness(${l.br})`, l.co !== 1 && `contrast(${l.co})`, l.sa !== 1 && `saturate(${l.sa})`].filter(Boolean).join(' '); const e = l.cut && l.ow > 0 && loadCut(l);
  if (e?.bm) { const k = cutK(images.get(l.img).bm), o = outline(e, l.cut.box, l.ow * k, l.oc); c.drawImage(o.cv, -z.w / 2 - o.p / k, -z.h / 2 - o.p / k, o.w / k, o.h / k); }
  if (f) c.filter = f;
  if (l.type === 'image') l.cut ? drawPhoto(c, l, l.cut.box) : c.drawImage(images.get(l.img).bm, -z.w / 2, -z.h / 2);
  else {
    c.font = `${l.style || ''} 100px "${l.font}"`; const x = -z.w / 2 + z.l, y = -z.h / 2 + z.a;
    if (l.ow > 0) { c.lineJoin = 'round'; c.lineWidth = l.ow * 2; c.strokeStyle = l.oc; c.strokeText(l.text, x, y); }
    c.fillStyle = l.color; c.fillText(l.text, x, y);
  }
}

// ---------- 画布 ----------
const cv = $('#cv'), ctx = cv.getContext('2d'); let dpr = 1, queued = false, showBase = false, tool = '', drag = null, rub = null, mouse = null;
function resize() { dpr = devicePixelRatio || 1; const r = cv.getBoundingClientRect(); cv.width = Math.max(1, r.width * dpr); cv.height = Math.max(1, r.height * dpr); draw(); }
new ResizeObserver(() => S && resize()).observe($('#flat'));
function draw() { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; if (S) { render(); if (S.cur) feed(S.cur); glowSync(); } }); } }
function render() {
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = '#0f1113'; ctx.fillRect(0, 0, cv.width, cv.height);
  if (!base.file) return;
  const m = new DOMMatrix().scaleSelf(dpr, dpr).multiplySelf(viewM()), z = S.view.z * dpr;
  ctx.setTransform(m); drawBase(ctx, z);
  if (!showBase) for (const l of here()) { if (l.id === S.sel && l.type === 'image' && !l.hide) ghost(l, m); ctx.setTransform(m); paint(ctx, l, base.w, base.h, clear(l) ? 1 - under : 1); }
  ctx.setTransform(m); if (!showBase && over.cv && over.file === S.cur) ctx.drawImage(over.cv, 0, 0, base.w, base.h);
  const r = S.region; if (r && !showBase) { path(ctx, r.pts); ctx.lineWidth = 3 / z * dpr; ctx.strokeStyle = '#000a'; ctx.stroke(); ctx.lineWidth = 1.5 / z * dpr; ctx.strokeStyle = '#ffb454'; ctx.setLineDash([6 / z * dpr, 4 / z * dpr]); ctx.stroke(); ctx.setLineDash([]); }
  if (rub) { ctx.fillStyle = '#ffb45433'; ctx.strokeStyle = '#ffb454'; ctx.lineWidth = 1.5 / z * dpr; ctx.fillRect(rub.x, rub.y, rub.w, rub.h); ctx.strokeRect(rub.x, rub.y, rub.w, rub.h); }
  const l = sel(); if (l && l.type !== 'fill' && !showBase) {
    const h = handles(l); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.lineWidth = 1.5; ctx.strokeStyle = '#fff'; path(ctx, h.c.map(p => [p.x, p.y])); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(h.t.x, h.t.y); ctx.lineTo(h.r.x, h.r.y); ctx.stroke(); ctx.fillStyle = '#ffb454'; ctx.strokeStyle = '#17191c';
    for (const p of h.c) { ctx.beginPath(); ctx.rect(p.x - 5, p.y - 5, 10, 10); ctx.fill(); ctx.stroke(); } ctx.beginPath(); ctx.arc(h.r.x, h.r.y, 6, 0, 7); ctx.fill(); ctx.stroke();
    ctx.lineCap = 'round'; for (const p of h.e) if (p) for (const [w, s] of [[8, '#17191c'], [5, '#fff']]) { ctx.lineWidth = w; ctx.strokeStyle = s; ctx.beginPath(); ctx.moveTo(p.x - p.u * 10, p.y - p.v * 10); ctx.lineTo(p.x + p.u * 10, p.y + p.v * 10); ctx.stroke(); } ctx.lineCap = 'butt';
  }
  if (frame) { ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.lineWidth = 1.5; for (const g of frameGrips()) { ctx.fillStyle = g.add ? '#17191c' : '#ffb454'; ctx.strokeStyle = g.add ? '#ffb454' : '#17191c'; ctx.beginPath(); frame.dots ? ctx.arc(g.x, g.y, g.add ? 4.5 : 6.5, 0, 7) : ctx.rect(g.x - 6, g.y - 6, 12, 12); ctx.fill(); ctx.stroke(); } }
}
// 底图透出来：拖图、调框、拉“透出底图”时自动透，按下工具栏的按钮就一直透
let under = .45, seeThrough = false, sliding = false;
function clear(l) {
  if (frame) return frame.on.some(o => o.l === l); if (l.type !== 'image') return false;
  return S.sel ? l.id === S.sel && (seeThrough || sliding || !!drag?.l) : seeThrough;
}
// 选中的图露在框外和裁掉的部分，淡淡地画出来，好知道还能往哪边挪
function ghost(l, m) {
  const w = fullBox(l), b = shownBox(l), all = () => { ctx.setTransform(m.multiply(layerM(l))); ctx.globalAlpha = .3; ctx.imageSmoothingEnabled = true; drawPhoto(ctx, l, w); };
  const shape = () => { l.region.pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.closePath(); };
  ctx.save();
  if (l.region) { ctx.save(); ctx.setTransform(m); ctx.beginPath(); ctx.rect(-1e5, -1e5, 2e5, 2e5); shape(); ctx.clip('evenodd'); all(); ctx.restore(); ctx.setTransform(m); ctx.beginPath(); shape(); ctx.clip(); }
  if (b.some((v, i) => Math.abs(v - w[i]) > .5)) { ctx.setTransform(m.multiply(photoM(l))); ctx.beginPath(); ctx.rect(-1e5, -1e5, 2e5, 2e5); ctx.rect(...b); ctx.clip('evenodd'); all(); }
  ctx.restore();
}
function drawBase(c, z) {                       // z：贴图的 1 像素在屏幕上有多大
  let k = 0; while (k + 1 < base.lv.length && z * 2 ** (k + 1) <= 1.01) k++;
  c.imageSmoothingEnabled = z < 3; c.imageSmoothingQuality = 'medium'; c.drawImage(base.lv[k], 0, 0, base.w, base.h);
}
function handles(l) {
  const z = size(l), m = viewM().multiply(layerM(l)), c = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => tp(m, a * z.w / 2, b * z.h / 2)), o = tp(m, 0, 0), t = { x: (c[0].x + c[1].x) / 2, y: (c[0].y + c[1].y) / 2 }, d = Math.hypot(t.x - o.x, t.y - o.y) || 1;
  const e = l.type === 'image' ? c.map((p, i) => { const q = c[(i + 1) % 4], n = Math.hypot(q.x - p.x, q.y - p.y); return n > 60 ? { x: (p.x + q.x) / 2, y: (p.y + q.y) / 2, u: (q.x - p.x) / n, v: (q.y - p.y) / n } : null; }) : [];   // 上、右、下、左，用来裁剪
  return { c, o, t, e, r: { x: t.x + (t.x - o.x) / d * 26, y: t.y + (t.y - o.y) / d * 26 } };
}
function look(b, rot, flip, pad = .72) {       // 把一块区域转正并放大到画面中间
  const W = cv.clientWidth, H = cv.clientHeight, z = Math.min(W * pad / b.w, H * pad / b.h, 12); Object.assign(S.view, { rot, flip, z, x: 0, y: 0 });
  const c = tp(viewM(), b.x, b.y); S.view.x = W / 2 - c.x; S.view.y = H / 2 - c.y; draw(); status();
}
const fit = () => look({ x: base.w / 2, y: base.h / 2, w: base.w, h: base.h }, 0, false, .94);
function zoomAt(x, y, k) { const v = S.view, z = Math.min(24, Math.max(.02, v.z * k)); k = z / v.z; v.x = x - (x - v.x) * k; v.y = y - (y - v.y) * k; v.z = z; draw(); status(); }
function status() {
  let t = Math.round(S.view.z * 100) + '%';
  if (mouse && base.file) { const p = tp(viewM().inverse(), mouse.x, mouse.y); if (p.x >= 0 && p.y >= 0 && p.x < base.w && p.y < base.h) { t += `　${Math.floor(p.x)}, ${Math.floor(p.y)}　${ROWS[Math.floor(p.x / base.w * 16)]}${Math.floor(p.y / base.h * 16) + 1} 格`; } }
  $('#status').textContent = t;
}
const at = e => { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
function hit(p) {
  const q = tp(viewM().inverse(), p.x, p.y);
  for (const l of [...here()].reverse()) {
    if (l.hide) continue;
    if (l.region) { path(meter, l.region.pts); if (!meter.isPointInPath(q.x, q.y)) continue; }
    if (l.type === 'fill') { if (l.region) return l; continue; }
    if (!within(l, q)) continue;
    if (l.cut && l.id !== S.sel) { const e = loadCut(l), a = tp(photoM(l).inverse(), q.x, q.y); if (e.bm && solidAt(e, a.x, a.y) < 40) continue; }
    return l;
  }
  const s = sel(); if (s?.type === 'image' && !s.hide && within(s, q)) return s;      // 露在框外的部分也能拖
}
const within = (l, q) => { const z = size(l), a = tp(layerM(l).inverse(), q.x, q.y); return Math.abs(a.x) <= z.w / 2 && Math.abs(a.y) <= z.h / 2; };
const resizeCursor = (x, y) => ['ew-resize', 'nwse-resize', 'ns-resize', 'nesw-resize'][Math.round(((Math.atan2(y, x) * 180 / Math.PI + 360) % 180) / 45) % 4];
function grip(l, p) {                          // 鼠标压在选中图层的哪个把手上
  const h = handles(l), near = (a, d) => a && Math.hypot(a.x - p.x, a.y - p.y) < d;
  if (near(h.r, 13)) return { k: 'rot', h, cursor: 'grab' }; const c = h.c.find(a => near(a, 12)); if (c) return { k: 'scale', h, cursor: resizeCursor(c.x - h.o.x, c.y - h.o.y) };
  const i = h.e.findIndex(a => near(a, 12)); return i < 0 ? null : { k: 'crop', h, i, cursor: resizeCursor(-h.e[i].v, h.e[i].u) };
}
let space = false;
cv.addEventListener('pointerdown', e => {
  if (!base.file) return; cv.focus(); cv.setPointerCapture(e.pointerId); const p = at(e), q = tp(viewM().inverse(), p.x, p.y), pan = () => drag = { k: 'pan', p, x: S.view.x, y: S.view.y };
  if (e.button || space) return pan();
  if (tool === 'box') return drag = { k: 'box', q };
  if (frame) return frameDown(p, q) || pan();
  const l = sel(), g = l && l.type !== 'fill' && grip(l, p), h = g?.h;
  if (g?.k === 'rot') return drag = { k: 'rot', l, o: h.o, a: Math.atan2(p.y - h.o.y, p.x - h.o.x), rot: l.rot };
  if (g?.k === 'scale') return drag = { k: 'scale', l, o: h.o, d: Math.hypot(p.x - h.o.x, p.y - h.o.y), s: l.s };
  if (g) return drag = { k: 'crop', l, i: g.i, m: photoM(l).inverse(), r: shownBox(l) };
  const t = hit(p); if (t) { pick(t.id); return drag = t.type === 'fill' ? pan() : { k: 'move', l: t, q, x: t.x, y: t.y }; }
  pan(); drag.click = true;
});
cv.addEventListener('pointermove', e => {
  const p = mouse = at(e); status(); if (!drag) { const l = sel(); cv.style.cursor = tool === 'box' ? 'crosshair' : space ? 'grab' : frame ? frameCursor(p) : l && l.type !== 'fill' && grip(l, p)?.cursor || (hit(p) ? 'move' : 'default'); return; }
  const q = tp(viewM().inverse(), p.x, p.y), d = drag;
  if (d.k === 'pan') { if (Math.hypot(p.x - d.p.x, p.y - d.p.y) > 3) d.click = false; S.view.x = d.x + p.x - d.p.x; S.view.y = d.y + p.y - d.p.y; }
  else if (d.k === 'move') { d.l.x = d.x + q.x - d.q.x; d.l.y = d.y + q.y - d.q.y; }
  else if (d.k === 'scale') { d.l.s = Math.max(.005, d.s * Math.hypot(p.x - d.o.x, p.y - d.o.y) / (d.d || 1)); syncProps(); }
  else if (d.k === 'rot') { let a = d.rot + (Math.atan2(p.y - d.o.y, p.x - d.o.x) - d.a) * 180 / Math.PI * (S.view.flip ? -1 : 1); const s = Math.round(a / 90) * 90; if (Math.abs(a - s) < 2.5) a = s; d.l.rot = norm(a); syncProps(); }
  else if (d.k === 'crop') {                    // j：0 管左右，1 管上下
    const a = tp(d.m, q.x, q.y), w = fullBox(d.l), r = [...d.r], lim = (v, lo, hi) => Math.min(hi, Math.max(lo, v)), j = d.i % 2 ? 0 : 1, v = j ? a.y : a.x;
    if (d.i === 0 || d.i === 3) { const end = r[j] + r[j + 2]; r[j] = lim(v, w[j], end - 8); r[j + 2] = end - r[j]; } else r[j + 2] = lim(v, r[j] + 8, w[j] + w[j + 2]) - r[j];
    cropLayer(d.l, r); syncProps();
  } else if (d.k === 'frame') frameDrag(d, q);
  else rub = clip4(d.q, q);
  draw();
});
function clip4(a, b) { const f = (v, m) => Math.min(m, Math.max(0, Math.round(v))), x = f(Math.min(a.x, b.x), base.w), y = f(Math.min(a.y, b.y), base.h); return { x, y, w: f(Math.max(a.x, b.x), base.w) - x, h: f(Math.max(a.y, b.y), base.h) - y }; }
const endDrag = () => {
  const d = drag; drag = null; if (!d) return;
  if (d.k === 'box') { const r = rub; rub = null; setTool(''); if (r && r.w > 7 && r.h > 7) { const a = carOk && CAR.STICK.aimAt(keyOf(S.cur), (r.x + r.w / 2) / base.w, (r.y + r.h / 2) / base.h) || S.view; setRegion({ name: '框选的区域', pts: rect(r), rot: a.rot, flip: a.flip }); faceRegion(S.region); } }      // 车上看得到的，朝向照车上算
  else if (d.k === 'frame') showRegion(); else if (d.click) { S.sel = null; S.region = null; showAll(); }
  else if (d.k === 'crop') { const l = d.l; if (l.cut && plain(l.cut) && !l.cut.crop && loadCut(l).lo?.every(v => v === 255)) setCut(l, null); commit(); showAll(); } else if (d.k !== 'pan') commit();
  draw();
};
cv.addEventListener('pointerup', endDrag); cv.addEventListener('pointercancel', endDrag); cv.addEventListener('contextmenu', e => e.preventDefault());
cv.addEventListener('pointerleave', () => { mouse = null; status(); });
cv.addEventListener('wheel', e => { e.preventDefault(); const l = sel(), k = Math.exp(-(e.deltaY || e.deltaX) * .0014), p = at(e); if (e.shiftKey && l && l.type !== 'fill') { l.s = Math.max(.005, l.s * k); syncProps(); draw(); clearTimeout(cv.t); cv.t = setTimeout(commit, 400); } else zoomAt(p.x, p.y, k); }, { passive: false });
const rect = r => [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]];


// ---------- 调部位的框 ----------
// on 是框里的图层，how 记着它原来是“填满”还是“完整放下”，框变了就跟着重新摆
let frame = null; const frameM = () => new DOMMatrix().rotateSelf(-S.region.rot);      // 贴图坐标 → 部位正过来的方向
const copyPts = p => p.map(a => [...a]);
function startFrame() {
  const r = S.region, key = r && JSON.stringify(r.pts); if (!r) return; S.sel = null; setTool('');
  frame = { was: copyPts(r.pts), dots: false, on: here().filter(l => l.region && JSON.stringify(l.region.pts) === key).map(l => ({ l, how: l.type === 'fill' ? '' : putHow(l), was: JSON.stringify(l) })) }; showAll();
}
function setFrame(pts) {
  const lim = (v, m) => Math.min(m, Math.max(0, Math.round(v))); S.region.pts = pts = pts.map(([x, y]) => [lim(x, base.w), lim(y, base.h)]);
  for (const { l, how } of frame.on) { const f = turned(l); l.region.pts = copyPts(pts); if (how) place(l, how, f); }
}
const frameBox = () => { const m = frameM(); return box(S.region.pts.map(p => { const q = tp(m, p[0], p[1]); return [q.x, q.y]; })); };
function frameGrips() {                        // 画面坐标
  const v = viewM(), r = S.region.pts;
  if (frame.dots) return [...r.map((p, n) => ({ n, add: true, ...tp(v, (p[0] + r[(n + 1) % r.length][0]) / 2, (p[1] + r[(n + 1) % r.length][1]) / 2) })), ...r.map((p, n) => ({ n, ...tp(v, p[0], p[1]) }))];
  const b = frameBox(), m = v.multiply(frameM().inverse()); return [[.5, 0], [1, .5], [.5, 1], [0, .5], [0, 0], [1, 0], [1, 1], [0, 1]].map(([i, j]) => ({ i, j, ...tp(m, b.x + i * b.w, b.y + j * b.h) }));
}
const frameGrip = p => frameGrips().reverse().find(g => Math.hypot(g.x - p.x, g.y - p.y) < 12), inFrame = p => { const q = tp(viewM().inverse(), p.x, p.y); path(meter, S.region.pts); return meter.isPointInPath(q.x, q.y); };
function frameCursor(p) { const g = frameGrip(p); if (!g) return inFrame(p) ? 'move' : 'default'; if (frame.dots) return g.add ? 'copy' : 'move'; const o = frameGrips().reduce((a, b) => ({ x: a.x + b.x / 8, y: a.y + b.y / 8 }), { x: 0, y: 0 }); return resizeCursor(g.x - o.x, g.y - o.y); }
function frameDown(p, q) {
  const g = frameGrip(p); if (!g && !inFrame(p)) return null; const pts = copyPts(S.region.pts);
  if (g?.add) { pts.splice(g.n + 1, 0, [q.x, q.y]); g.n++; setFrame(pts); } return drag = { k: 'frame', g, q, pts, b: frameBox() };
}
function frameDrag({ g, q: from, pts, b }, q) {
  if (!g) { const o = box(pts), dx = Math.min(base.w - o.x - o.w, Math.max(-o.x, q.x - from.x)), dy = Math.min(base.h - o.y - o.h, Math.max(-o.y, q.y - from.y)); return setFrame(pts.map(([x, y]) => [x + dx, y + dy])); }
  if (frame.dots) return setFrame(pts.map((p, n) => n === g.n ? [q.x, q.y] : p));
  const m = frameM(), back = m.inverse(), p = tp(m, q.x, q.y); let x0 = b.x, y0 = b.y, x1 = b.x + b.w, y1 = b.y + b.h;
  if (g.i === 0) x0 = Math.min(p.x, x1 - 8); else if (g.i === 1) x1 = Math.max(p.x, x0 + 8); if (g.j === 0) y0 = Math.min(p.y, y1 - 8); else if (g.j === 1) y1 = Math.max(p.y, y0 + 8);
  setFrame(pts.map(([x, y]) => { const a = tp(m, x, y), r = tp(back, x0 + (a.x - b.x) / b.w * (x1 - x0), y0 + (a.y - b.y) / b.h * (y1 - y0)); return [r.x, r.y]; }));
}
cv.addEventListener('dblclick', e => { const g = frame?.dots && frameGrip(at(e)); if (g && !g.add && S.region.pts.length > 3) { setFrame(S.region.pts.filter((p, n) => n !== g.n)); showRegion(); draw(); } });
function endFrame(keep = true) {
  const f = frame; if (!f) return; const r = S.region, moved = JSON.stringify(r.pts) !== JSON.stringify(f.was);
  if (!keep) { r.pts = f.was; for (const { l, was } of f.on) Object.assign(l, JSON.parse(was)); } frame = null;
  const p = keep && moved && partList().find(p => p.name === r.name && p.file === S.cur);
  if (p) savePart({ ...p, rot: r.rot, flip: r.flip }, r.pts).then(() => { showParts(); toast(`记住了，以后“${r.name}”都用这个框`); }, e => toast(e.message));
  else if (keep && moved) toast('框改好了。以后还要用，就点“记住这个部位”'); commit(); showAll();
}
const partKey = p => p.tex.toLowerCase() + '|' + p.name;
async function savePart(p, pts) {
  const t = texOf(S.cur), q = { vehicles: p.vehicles, tex: p.tex, name: p.name, kind: 'poly', rot: p.rot, flip: !!p.flip, pts: pts.map(([x, y]) => [+(x / t.w).toFixed(6), +(y / t.h).toFixed(6)]) }; if (p.note) q.note = p.note;
  parts.mine = [...parts.mine.filter(m => partKey(m) !== partKey(q)), q]; await post('/api/parts', { mine: parts.mine });
}


// ---------- 部位与贴图列表 ----------
function partList() {
  const mine = new Map(parts.mine.map(p => [partKey(p), p])), own = new Set(parts.built.map(partKey));      // 自带的部位改过框，就用改过的
  return [...parts.built.map(p => mine.has(partKey(p)) ? { ...p, ...mine.get(partKey(p)), vehicles: p.vehicles, mine: true, over: true } : p), ...parts.mine.filter(p => !own.has(partKey(p))).map(p => ({ ...p, mine: true }))].flatMap(p => {
    if (!p.vehicles.some(v => S.skin.vehicles.includes(v.toLowerCase()))) return [];
    const t = S.skin.textures.find(t => t.from.some(f => f.toLowerCase() === p.tex.toLowerCase())); return t ? [{ ...p, file: t.file, t }] : [];
  });
}
const toPx = p => ({ name: p.name, note: p.note, rot: p.rot, flip: !!p.flip, pts: p.pts.map(([x, y]) => [Math.round(x * p.t.w), Math.round(y * p.t.h)]) });
function miniOf(file, r) {                    // 列表里的小图，部位会转正显示
  const c = el('canvas', { width: 92, height: 92 }), s = S.thumbs[file], t = texOf(file); if (!s) return c;
  const b = r ? upright(r) : { x: t.w / 2, y: t.h / 2, w: t.w, h: t.h }, k = Math.min(92 / b.w, 92 / b.h), x = c.getContext('2d');
  x.translate(46, 46); x.beginPath(); x.rect(-b.w * k / 2, -b.h * k / 2, b.w * k, b.h * k); x.clip(); x.scale(r?.flip ? -k : k, k); x.rotate(rad(-(r?.rot || 0))); x.translate(-b.x, -b.y); x.imageSmoothingQuality = 'high'; x.drawImage(s, 0, 0, t.w, t.h); return c;
}
function showParts() {
  const list = partList(); $('#noParts').hidden = list.length > 0; $('#noParts').textContent = !carBad ? '在车上点一下要改的地方，就会选中那一整块。常用的点右边的“记住这个部位”，以后从这里直接选。' : '点“框选区域”，在贴图上框一块。常用的点右边的“记住这个部位”，以后从这里直接选。';
  $('#parts').replaceChildren(...list.map(p => { const r = toPx(p); return el('div', { className: 'line' }, el('button', { className: 'item', 'aria-current': S.region?.name === p.name && S.cur === p.file, onclick: () => goPart(p) }, miniOf(p.file, r), el('span', {}, p.name, p.over ? el('small', { textContent: '框改过' }) : null)), p.mine ? el('button', { className: 'mini', title: p.over ? '换回自带的框' : '删掉这条部位记录', 'aria-label': (p.over ? '换回自带的框 ' : '删掉部位 ') + p.name, textContent: p.over ? '还原' : '✕', onclick: () => dropPart(p) }) : null); }));
}
async function goPart(p, turn = true) { S.sel = null; if (await setTex(p.file)) { const r = toPx(p); setRegion(r); look(upright(r), r.rot, r.flip); if (turn) faceRegion(r); } }
async function faceRegion(r) {
  if (!carOk) return; const to = cabTex.has(gameName(S.cur)); if (seatOk && to !== S.seat) { const id = S.sel; await goSeat(to); if (!carOk || S.seat !== to) return; S.region = r; S.sel = id; showAll(); }
  const u = upright(r); CAR.STICK.faceUV(keyOf(S.cur), u.x / base.w, u.y / base.h); }
async function dropPart(p) {
  if (!await (p.over ? ask('换回自带的框？', `“${p.name}”会用回原来的框。已经放好的图不动。`, { ok: '换回' }) : ask('删掉这个部位？', `“${p.name}”会从列表里去掉，涂装不受影响。`, { ok: '删掉' }))) return;
  endFrame(false); parts.mine = parts.mine.filter(q => partKey(q) !== partKey(p)); await post('/api/parts', { mine: parts.mine }); if (S.region?.name === p.name) { S.region = null; S.sel = null; } showAll();
}
function showTexs() {
  const list = S.colors;
  $('#texs').replaceChildren(...list.map(t => { const n = S.colors.indexOf(t) + 1, c = (S.tex[t.file]?.layers || []).length; return el('button', { className: 'item', 'aria-current': S.cur === t.file, onclick: async () => { if (await setTex(t.file)) fit(); } }, miniOf(t.file), el('span', {}, `${n}　${texName(t)}`, el('small', { textContent: (t.orig ? '原版 ' : '') + t.file + (c ? `，放了 ${c} 样` : '') }))); }));
}
function setRegion(r) { endFrame(); S.region = r; S.sel = null; showAll(); }


// ---------- 右侧面板 ----------
const metre = v => v < .995 ? Math.round(v * 100) + ' 厘米' : v.toFixed(1) + ' 米';
function showRegion() {
  const r = S.region, b = $('#regionBox'); b.replaceChildren(); const pickFile = how => () => { $('#file').dataset.how = how; $('#file').click(); };
  if (frame) {
    const u = upright(r), seg = el('div', { className: 'seg', id: 'frameHow' }, ...[['拉大小', false], ['拖点改形状', true]].map(([t, v]) => el('button', { textContent: t, 'aria-pressed': frame.dots === v, onclick: () => { frame.dots = v; showRegion(); draw(); } })));
    return b.append(el('h3', { textContent: `调整“${r.name}”的框` }), el('p', { className: 'dim', textContent: `${Math.round(u.w)} × ${Math.round(u.h)} 像素，在贴图那边拖` }), seg,
      el('p', { className: 'dim', textContent: frame.dots ? '拖实心点改形状，拖空心点加一个点，双击实心点去掉它。' : '拖四边和四角改大小，按住框里拖动改位置。' }), el('div', { className: 'btns' }, el('button', { textContent: '取消', onclick: () => endFrame(false) }), el('button', { className: 'main', textContent: '改好了', onclick: () => endFrame() })));
  }
  if (!r && !carOk && !carBad) return b.append(el('h3', { textContent: '放图' }), el('p', { className: 'dim', textContent: '正在读这辆车的外形，读好就能放。第一次打开这辆车要多等几秒。' }));
  if (!r) return b.append(el('h3', { textContent: '放图' }), el('p', { className: 'dim', textContent: S.seat ? '把图拖到舱壁、仪表板、两边的台面上，会正对着那个面贴住。想正好填满一块（标牌、面板），先点一下那一块。' : carOk ? '直接贴在车上，能跨着几块，接缝自动对齐。想正好填满某一块，先在车上点一下那一块。' : '从左边点一个部位，或者在贴图上框一块，图会裁在框里。' }),
    el('button', { className: 'main wide', textContent: '放一张图', onclick: pickFile(carOk ? 'car' : 'fill') }), el('button', { textContent: '写字', onclick: () => addText(carOk ? 'car' : 'fill') }));
  const p = r.piece, u = upright(r), again = p?.again, go = q => q && pickPiece({ ...q, uv: p.uv });
  b.append(el('h3', { textContent: r.name }), el('p', { className: 'dim', textContent: p ? `大约 ${metre(p.size[0])} × ${metre(p.size[1])}` : `${Math.round(u.w)} × ${Math.round(u.h)} 像素，宽高比约 ${(u.w / u.h).toFixed(2)}` }));
  if (r.note) b.append(el('p', { className: 'note', textContent: r.note }));
  if (again) b.append(el('p', { className: 'note', textContent: `${again.side}用的是同一块贴图，放上去的会一起出现${again.mirror ? '，而且是反的。有字的话换个地方' : ''}。` }));
  b.append(el('button', { className: 'main wide', textContent: '放图，填满这一块', onclick: pickFile('fill') }), el('div', { className: 'btns' }, ...(carOk ? [el('button', { title: '不裁在框里，能跨到旁边', textContent: '直接贴在车上', onclick: pickFile('car') })] : []), el('button', { textContent: '写字', onclick: () => addText('fill') }), el('button', { textContent: '铺底色', onclick: addFill }),
    ...(p ? [el('button', { textContent: '选小一点', disabled: p.loose === 0, onclick: () => go(p.smaller()) }), el('button', { textContent: '选大一点', disabled: p.loose === 2, onclick: () => go(p.bigger()) })] : []),
    el('button', { title: '没框全，或者框歪了，自己拉', textContent: '调整框', onclick: () => { if ($('#editor').dataset.view === 'car') setView('both'); startFrame(); } }), el('button', { textContent: '朝向转 90°', title: '决定新放的图片朝哪边', onclick: () => { r.rot = norm(r.rot + 90); look(upright(r), r.rot, r.flip); showRegion(); } }), el('button', { textContent: '记住这个部位', title: '以后同一辆车直接从左边点它', onclick: keepPart })));
}
async function keepPart() {
  const name = await ask('记住这个部位', '起个认得出的名字，下次给同一辆车换图时直接点它。', { input: S.region.name === '框选的区域' ? '' : S.region.name, ok: '记住' }); if (!name) return;
  const r = S.region, t = texOf(S.cur), old = partList().find(p => p.name === name && p.file === S.cur);
  try { await savePart({ vehicles: old?.vehicles || S.skin.vehicles, tex: old?.tex || t.from[0], name, note: old?.note, rot: r.rot, flip: r.flip }, r.pts); r.name = name; showAll(); toast('记住了，在左边“部位”里'); } catch (e) { toast(e.message); }
}
const regionCopy = () => S.region ? { name: S.region.name, pts: S.region.pts.map(p => [...p]), rot: S.region.rot, flip: S.region.flip } : null;
function place(l, how = 'cover', mirror = false, e) {   // mirror：用户自己又翻转过。e：还没存进缓存的抠边结果
  const r = l.region, z = size(l), u = r ? upright(r) : null;
  if (u) { l.x = u.x; l.y = u.y; l.rot = norm(r.rot); l.flip = !!r.flip !== mirror; l.sy = 1; const o = l.cut && l.ow > 0 ? 2 * l.ow : 0, a = u.w / (z.w + o), b = u.h / (z.h + o), q = l.cut && how === 'cover' && solidRect(l, u.w / u.h, e);
    l.s = how === 'cover' ? Math.max(u.w / z.w, u.h / z.h) : Math.min(a, b) * (l.type === 'text' ? .82 : 1);
    if (q) { l.s = u.w / q.w; l.x = l.y = 0; const c = tp(layerM(l), q.x, q.y); l.x = u.x - c.x; l.y = u.y - c.y; }   // 抠过的图：保证部位里没有空隙
    return !l.cut || how !== 'cover' || !!q; }
  else { const c = tp(viewM().inverse(), cv.clientWidth / 2, cv.clientHeight / 2); l.x = Math.min(base.w, Math.max(0, c.x)); l.y = Math.min(base.h, Math.max(0, c.y)); l.rot = norm(S.view.rot); l.flip = S.view.flip; l.sy = 1; l.s = Math.min(cv.clientWidth, cv.clientHeight) * .45 / S.view.z / Math.max(z.w, z.h); }
}
function put(l) { endFrame(); here().push(l); S.sel = l.id; commit(); showAll(); }
/** 新的一层直接贴到车上。x, y：丢在车那边的哪里 */
function stick(l, x, y) {
  const a = artOf(l), o = a && CAR.STICK.fresh(a.pic.width, a.pic.height, x, y); if (!a) return; if (!o) return toast('这里是窗外，贴不上。拖到舱壁、仪表板、两边的台面上。'); l.on = { ...o, u: a.u }; delete l.on.alpha; if (l.type === 'text') l.on.wide *= .8;
  S.stick.list.push(l); S.sel = l.id; S.region = null; stickSync(); const on = CAR.STICK.byId(l.id); if (on) { CAR.STICK.moved(on); l.on = { ...CAR.STICK.spotOf(on), u: a.u }; delete l.on.alpha; } commit(); showAll();
}
/** how：car 直接贴在车上，fill 裁在选中的那一块里；不说就看有没有选着一块 */
async function addFiles(files, how, x, y) {
  const list = [...files].filter(f => f.type.startsWith('image/')); if (!list.length) return toast('这不是图片。能用 JPG、PNG、WebP。'); if (!carOk && !carBad && !S.region && how !== 'fill') return toast('车还没读好，等几秒再放。'); how ||= S.region || !carOk ? 'fill' : 'car'; if (how === 'car' && !carOk) how = 'fill'; if (how === 'fill' && !base.file) return;
  for (const f of list) {
    try {
      let bm = await createImageBitmap(f), blob = f; const big = Math.max(bm.width, bm.height);
      if (big > 8192) { bm = await createImageBitmap(bm, { resizeWidth: Math.round(bm.width * 8192 / big), resizeHeight: Math.round(bm.height * 8192 / big), resizeQuality: 'high' }); const c = new OffscreenCanvas(bm.width, bm.height); c.getContext('2d').drawImage(bm, 0, 0); blob = await c.convertToBlob(); }
      const id = newId(); images.set(id, { bm, blob, name: f.name || '粘贴的图' }); const l = { ...bare('image'), img: id, name: f.name || '粘贴的图', ...(how === 'fill' ? { region: regionCopy(), bw: 0, bc: '#ffffff' } : {}) };
      const k = Math.min(1, 256 / Math.max(bm.width, bm.height)), w = Math.max(1, Math.round(bm.width * k)), h = Math.max(1, Math.round(bm.height * k)), q = new OffscreenCanvas(w, h).getContext('2d'); q.drawImage(bm, 0, 0, w, h);
      const p = await run('peek', { w, h, d: q.getImageData(0, 0, w, h).data }); let fit = 'cover';
      if (p.clear) { const c = { ...newCut(bm), auto: false }, r = await runCut(id, c); if (r.box) { l.cut = { ...c, box: r.box }; cuts.set(cutKey(l), r); if (r.left * r.w * r.h < r.box[2] * r.box[3] * .98) fit = 'fit'; } }   // 自带透明的图：按看得见的形状来摆
      if (how === 'car') stick(l, x, y); else { place(l, fit); put(l); } if (p.edge) toast('这张图四周有一圈底色。点右边的“抠边”，可以按它的形状去掉。');
    } catch (e) { console.warn(e); DIARY.err(`打不开图片 ${f.name}`, e); toast(`打不开“${f.name}”，文件可能坏了。`); }
  }
}
function addText(how) {
  const l = { ...bare('text'), name: '文字', text: S.sign || '写点什么', font: 'Vladimir Script', color: '#ffffff', ow: 5, oc: '#101426' };
  if (how === 'car' && carOk) stick(l); else { if (!base.file) return; Object.assign(l, { region: regionCopy(), bw: 0, bc: '#ffffff' }); place(l, 'fit'); put(l); } $('#props textarea')?.select();
}
function addFill() { put({ ...bare('fill'), name: '底色', color: '#20243a', region: regionCopy(), bw: 0, bc: '#ffffff' }); }
$('#file').addEventListener('change', e => { addFiles([...e.target.files], e.target.dataset.how); e.target.value = ''; });

function pick(id) { const q = S.stick.list.find(l => l.id === id); if (q && carOk && seatOk && near(q) !== S.seat) return goSeat(near(q)).then(() => near(q) === S.seat && pick(id)); endFrame(); S.sel = id; const l = sel(); S.region = l ? l.region || S.region : null; if (stuck() && carOk) CAR.STICK.pick(CAR.STICK.byId(id)); showAll(); }
async function pickIn(f, id) { if (!await setTex(f)) return; pick(id); const r = sel()?.region; if (r) { look(upright(r), r.rot, r.flip); faceRegion(r); } }
function showLayers() {
  const row = (l, L, i, where, go) => {
    const mv = d => { const [q] = L.splice(i, 1); L.splice(i + d, 0, q); commit(); showAll(); };
    return el('div', { className: 'line' }, el('button', { className: 'item', 'aria-current': S.sel === l.id, onclick: go }, el('span', { style: l.hide ? 'opacity:.45' : '' }, l.type === 'text' ? `文字：${l.text}` : l.name, el('small', { textContent: where }))),
      el('button', { className: 'mini', textContent: l.hide ? '显示' : '隐藏', onclick: () => { l.hide = !l.hide; commit(); showAll(); } }),
      el('button', { className: 'mini', title: '往上一层', 'aria-label': '往上一层', textContent: '↑', disabled: i === L.length - 1, onclick: () => mv(1) }), el('button', { className: 'mini', title: '往下一层', 'aria-label': '往下一层', textContent: '↓', disabled: i === 0, onclick: () => mv(-1) }));
  };
  const up = L => L.map((l, i) => [l, i]).reverse(), out = up(S.stick.list).map(([l, i]) => row(l, S.stick.list, i, near(l) ? '贴在座舱里' : '贴在车上', () => pick(l.id)));
  for (const t of S.skin.textures) for (const [l, i] of up(S.tex[t.file]?.layers || [])) out.push(row(l, S.tex[t.file].layers, i, l.region ? l.region.name : texName(t), () => S.cur === t.file ? pickIn(t.file, l.id) : pickIn(t.file, l.id)));
  $('#layers').replaceChildren(...(out.length ? out : [el('p', { className: 'dim', textContent: '还没放东西。' })])); $('#export').disabled = !hasAny();
}
let syncs = []; const syncProps = () => syncs.forEach(f => f());
function slider(name, min, max, stepv, get, set, show, { live = draw, done = commit, list = syncs } = {}) {
  const i = el('input', { type: 'range', min, max, step: stepv, 'aria-label': name }), o = el('output'), f = () => { i.value = get(); o.textContent = show(get()); };
  i.addEventListener('input', () => { set(+i.value); o.textContent = show(get()); live(); }); i.addEventListener('change', done); f(); list.push(f); return el('div', { className: 'ctl' }, el('span', { textContent: name }), i, o);
}
function colorIn(name, l, k, live = draw) { const i = el('input', { type: 'color', value: l[k], 'aria-label': name }); i.addEventListener('input', () => { l[k] = i.value; live(); }); i.addEventListener('change', () => commit()); return el('label', { className: 'row' }, el('span', { textContent: name, className: 'grow' }), i); }
const feelIn = (get, set) => { const s = el('select', { 'aria-label': '质感', onchange: () => { set(s.value); commit(); } }, ...[['', '跟原来一样'], ['matte', '哑光'], ['gloss', '亮面'], ['mirror', '镜面金属']].map(([v, t]) => el('option', { value: v, textContent: t }))); s.value = get(); return el('label', { className: 'row' }, el('span', { textContent: '质感', className: 'grow' }), s); };
const pct = v => Math.round(v * 100) + '%';
function showProps() {
  const l = sel() || stuck(), b = $('#props'); syncs = []; b.replaceChildren(); if (!l) return texOptions(b);
  const on = l.on, live = on ? stickSoon : draw, r = l.region, dir = r?.flip ? -1 : 1, off = r ? r.rot : 0, btn = (t, f, o = {}) => el('button', { textContent: t, onclick: () => { f(); commit(); syncProps(); draw(); }, ...o }), sl = (n, a, z, d, g, s, w, o) => slider(n, a, z, d, g, s, w, { live, ...o });
  b.append(el('h3', { textContent: l.type === 'text' ? '调整文字' : l.type === 'fill' ? '调整底色' : '调整图片' }));
  if (l.type === 'text') {
    const t = el('textarea', { rows: 1, value: l.text, 'aria-label': '文字内容' }); t.addEventListener('input', () => { l.text = t.value.replace(/\n/g, ' '); live(); }); t.addEventListener('change', () => { S.sign = l.text.trim(); commit(); showLayers(); });
    const f = el('input', { value: l.font, 'aria-label': '字体' }); f.setAttribute('list', 'fonts'); f.addEventListener('change', () => { l.font = f.value.replace(/["\\;]/g, '') || 'Microsoft YaHei'; commit(); });
    b.append(t, el('label', {}, '字体（可以直接填电脑里装的字体名）', f), el('datalist', { id: 'fonts' }, ...FONTS.map(v => el('option', { value: v }))), colorIn('字的颜色', l, 'color', live), colorIn('描边颜色', l, 'oc', live), sl('描边', 0, 30, 1, () => l.ow, v => l.ow = v, v => v));
  }
  if (on) return stickProps(b, l, on, btn, sl, live);
  if (l.type === 'image') {
    b.append(el('p', { className: 'dim', textContent: `${r ? '变淡的部分在框外，不会显示。' : ''}在贴图那边拖动图片选露出哪一块，拉四角缩放，拉四边的白条裁掉多余的。` }),
      slider('透出底图', 0, 1, .01, () => under, v => { under = v; sliding = true; }, pct, { done: () => { sliding = false; draw(); } }), cutButtons2(l));
  }
  if (l.type === 'fill') b.append(colorIn('颜色', l, 'color'));
  else {
    b.append(slider('大小', -5, 3, .01, () => Math.log2(l.s), v => l.s = 2 ** v, () => pct(l.s)), slider('旋转', -180, 180, .5, () => norm((l.rot - off) * dir), v => l.rot = norm(off + v * dir), v => Math.round(v * 10) / 10 + '°'), slider('拉高压扁', .4, 2.5, .01, () => l.sy, v => l.sy = v, pct));
    b.append(el('div', { className: 'btns' }, r ? btn('填满部位', () => { if (!place(l, 'cover', l.flip !== !!r.flip)) toast('这个形状没法不留空隙地填满。空的地方可以先点“铺底色”。'); }) : null, r ? btn('完整放下', () => place(l, 'fit', l.flip !== !!r.flip)) : null, btn('转 90°', () => l.rot = norm(l.rot + 90 * dir)), btn('左右翻转', () => l.flip = !l.flip)));
  }
  b.append(slider('不透明度', 0, 1, .01, () => l.op, v => l.op = v, pct)); tune(b, l, sl); b.append(feelIn(() => l.feel || '', v => l.feel = v));
  if (r) b.append(slider(l.cut ? '部位边框' : '边框粗细', 0, 40, 1, () => l.bw, v => l.bw = v, v => v), colorIn('边框颜色', l, 'bc'));
  b.append(el('button', { textContent: '删掉', onclick: remove }));
}
const cutButtons2 = l => el('div', { className: 'btns' }, el('button', { title: '去掉照片四周不规则的边，只留想要的形状', textContent: plain(l.cut) ? '抠边' : '调整抠边', onclick: () => openCut(l) }), l.cut ? el('button', { textContent: '恢复整张图', onclick: () => { const g = l.on && carOk && onGeo(l); setCut(l, null); if (g) anchor(l, g); commit(); showAll(); } }) : null);
function tune(b, l, sl) {
  if (l.type === 'image') b.append(sl('亮度', .3, 2, .01, () => l.br, v => l.br = v, pct), sl('对比度', .3, 2, .01, () => l.co, v => l.co = v, pct), sl('饱和度', 0, 2, .01, () => l.sa, v => l.sa = v, pct));
  if (l.cut) { const z = size(l), n = Math.max(z.w, z.h) / 400; b.append(sl('轮廓描边', 0, 40, 1, () => Math.round((l.ow || 0) / n), v => l.ow = v * n, v => v), colorIn('描边颜色', l, 'oc', l.on ? stickSoon : draw)); }
}
/** 直接贴在车上的那种 */
function stickProps(b, l, on, btn, sl, live) {
  const k = CAR?.STICK, old = stickProps.warn, warn = stickProps.warn = el('div', { id: 'warn' }); if (old?.of === l.id) warn.append(...old.childNodes); warn.of = l.id; b.append(warn);      // 重新算好之前先留着上次说的，滑块不会上下跳
  b.append(el('p', { className: 'dim', textContent: '在车上拖动挪位置，拉四个角改大小，拉四边的白条裁掉多余的，拉上面的圆点转。' })); if (l.type === 'image') b.append(cutButtons2(l));
  const face = carOk && k.byId(l.id) && k.normalOf(k.byId(l.id)) || { yaw: on.yaw, pit: on.pit }, lean = (v, a) => Math.max(-88, Math.min(88, v)) - a;      // 斜多少：和正对表面比
  b.append(sl('旋转', -180, 180, .5, () => norm(on.turn || 0), v => on.turn = Math.abs(v - Math.round(v / 45) * 45) < 1.5 ? Math.round(v / 45) * 45 : v, v => Math.round(v) + '°'),
    el('div', { className: 'btns' }, btn('转 90°', () => on.turn = norm((on.turn || 0) + 90)), btn('转正', () => on.turn = on.near && carOk ? k.level(on.yaw, on.pit) : 0), btn('左右翻', () => on.flip = !on.flip)),
    el('h4', { textContent: '贴的方向' }), el('p', { className: 'dim', textContent: '图是顺着这个方向投到车上的，斜着投会被拉长、跑偏。' }),
    el('div', { className: 'btns' }, el('button', { title: '顺着这一块表面贴，图不变形', textContent: '正对表面', onclick: () => reaim(l, face) }), el('button', { title: '从你现在看车的角度投上去', textContent: '按现在的视角', onclick: () => carOk && reaim(l, k.viewFrom()) }), el('button', { textContent: '转过去看', title: '镜头转到贴的方向', onclick: () => carOk && k.turnTo(k.byId(l.id)) })),
    sl('左右斜', -75, 75, .5, () => Math.round(norm(on.yaw - face.yaw) * 2) / 2, v => on.yaw = norm(face.yaw + v), v => (v > 0 ? '+' : '') + Math.round(v) + '°', { done: () => reaim(l) }),
    sl('上下斜', -75, 75, .5, () => Math.round(lean(on.pit, face.pit) * 2) / 2, v => on.pit = Math.max(-88, Math.min(88, face.pit + v)), v => (v > 0 ? '+' : '') + Math.round(v) + '°', { done: () => reaim(l) }),
    el('div', { className: 'btns' }, el('button', { title: '位置左右对称，图和字不会反', textContent: '另一边也贴', onclick: () => otherSide(l) })),
    sl('不透明度', .05, 1, .01, () => l.op, v => l.op = v, pct), sl('边上变淡', 0, 1, .01, () => on.soft, v => on.soft = v, pct)); tune(b, l, sl);
  b.append(feelIn(() => on.feel, v => on.feel = v), sl('压平底下的纹路', 0, 1, .05, () => on.flat || 0, v => on.flat = v, pct),
    el('p', { className: 'dim', textContent: '原厂的防滑纹、板纹会透过图显出来（进游戏才明显）。往右拉把图底下压平，光滑、金属照原来的。' }), el('button', { textContent: '删掉', onclick: remove })); clearTimeout(stickProps.t); if (l.hide) return;
  stickProps.t = setTimeout(() => {
    const s = carOk && S.sel === l.id && k.byId(l.id), t = s && k.twiceOf(l.id); warn.replaceChildren(); if (!t) return; const p = (m, c = 'note') => warn.append(el('p', { className: c, textContent: m }));
    if (t.small > .5) { p(`${t.small > .98 ? '这里' : '这里大半'}是车上好几处共用的小件（轮子、挂架那种），图没有贴上去。`); warn.append(el('button', { textContent: '照样贴上', onclick: () => { S.stick.opt.once = false; commit(); showAll(); } })); }
    if (t.share > .08) p(`${t.side || '别的地方'}用的是同一块贴图，${t.share > .9 ? '整张' : '有一部分'}也会在那边出现${t.mirror ? '，而且是反的。有字的话挪到别处' : ''}。`);
    const o = k.lostOf(l.id), by = o.by.filter(([w, n]) => n >= .01 && !(w === k.SAME && t.small > .5));
    if (o.gone >= .05 && by.length) { p(`有 ${pct(o.gone)} 贴不上去：${by.map(([w, n]) => `${w} ${pct(n)}`).join('、')}${o.where.length ? `。缺在图的${o.where.join('、')}` : ''}。脸和字避开红的地方。`); warn.append(gapPic(l, o)); }
    if (o.off > .5) p(`有 ${pct(o.off)} 落在车外面，不会显示。`);
  }, 260);
}
/** 小图：这张图在车上缺了哪儿。红 = 被挡住、贴不上，灰 = 在车外面 */
function gapPic(l, o) {
  const a = artOf(l).pic, c = l.on.crop || [0, 0, 1, 1], w = a.width * (c[2] - c[0]), h = a.height * (c[3] - c[1]), f = Math.min(200 / w, 110 / h), cv = el('canvas', { className: 'gap', width: Math.max(1, Math.round(w * f)), height: Math.max(1, Math.round(h * f)) }), x = cv.getContext('2d');
  const m = el('canvas', { width: o.z, height: o.z }), mx = m.getContext('2d'), d = mx.createImageData(o.z, o.z); o.map.forEach((v, i) => v && d.data.set(v === 1 ? [235, 40, 40, 190] : [90, 95, 102, 170], i * 4)); mx.putImageData(d, 0, 0);
  cv.setAttribute('role', 'img'); cv.setAttribute('aria-label', '红的地方贴不上去'); x.drawImage(a, a.width * c[0], a.height * c[1], w, h, 0, 0, cv.width, cv.height); x.drawImage(m, 0, 0, cv.width, cv.height); return cv;
}
/** 换了贴的方向：中心还在车上原来那一点，再贴回表面上 */
function reaim(l, d) {
  if (!carOk || !l.on) return; if (d) l.on = { ...l.on, yaw: d.yaw, pit: d.pit }; stickSync(); const s = CAR.STICK.byId(l.id);
  if (s) { CAR.STICK.moved(s); l.on = { ...CAR.STICK.spotOf(s), u: l.on.u }; delete l.on.alpha; } commit(); showProps();
}
function otherSide(l) { if (!carOk) return; const { alpha, ...o } = CAR.STICK.other(CAR.STICK.byId(l.id)), q = { ...JSON.parse(JSON.stringify(l)), id: newId(), on: { ...o, u: l.on.u } }; S.stick.list.push(q); S.sel = q.id; commit(); CAR.STICK.turnTo(CAR.STICK.byId(q.id)); showAll(); }
function texOptions(b) {
  const t = S.cur && texOf(S.cur); if (!t || isNormal(t) || !here().length) return; const m = S.tex[S.cur];
  const s = el('select', { onchange: () => { m.alpha = s.value; commit(); } }, ...[['auto', '自动（推荐）'], ['keep', '完全不动'], ['0', '改成 0'], ['255', '改成 255']].map(([v, n]) => el('option', { value: v, textContent: n }))); s.value = m.alpha;
  b.append(el('details', {}, el('summary', { textContent: '高级：透明通道' }), el('p', { className: 'dim', textContent: '地面载具的透明通道决定这里显示图案还是迷彩。进游戏后图案被迷彩盖住，再来这里换一种。' }), s));
}
/** 整辆车的：底色、贴到哪些部件 */
function showWhole() {
  const b = $('#whole'), c = S.stick.coat, o = S.stick.opt; if (!carOk) return b.replaceChildren(); const was = [...b.querySelectorAll('details')].map(d => d.open);
  const pair = (t, i) => el('label', { className: 'row' }, el('span', { textContent: t, className: 'grow' }), i), check = (t, v, f, title = '') => el('label', { className: 'check', title }, el('input', { type: 'checkbox', checked: v, onchange: e => { f(e.target.checked); commit(); showAll(); } }), t);
  const list = (k, a) => { const s = el('select', { onchange: () => { c[k] = s.value; commit(); showWhole(); } }, ...a.map(([v, t]) => el('option', { value: v, textContent: t }))); s.value = c[k]; return s; }, sl = (n, k, a) => slider(n, a, 1, .01, () => c[k], v => c[k] = v, pct, { live: stickSoon, list: [] });
  const coat = el('details', { open: was[0] ?? !!c }, el('summary', { textContent: c ? '整车底色（已刷）' : '整车底色' }), check('先把整辆车刷一遍', !!c, v => S.stick.coat = v ? { a: '#f28ab2', b: '#6c5ce7', dir: 'x', keep: .6, alpha: 1, feel: '' } : null));
  if (c) coat.append(list('dir', [['', '一种颜色'], ['x', '车头到车尾渐变'], ['y', '上到下渐变']]), colorIn(c.dir === 'y' ? '上面的颜色' : c.dir ? '车头的颜色' : '颜色', c, 'a', stickSoon), ...(c.dir ? [colorIn(c.dir === 'y' ? '下面的颜色' : '车尾的颜色', c, 'b', stickSoon)] : []), sl('留原纹路', 'keep', 0), sl('盖住多少', 'alpha', .1), pair('质感', list('feel', [['', '跟原来一样'], ['matte', '哑光'], ['gloss', '亮面'], ['mirror', '镜面金属']])));
  const all = CAR.STICK.places(), no = new Set(S.stick.skip); if (S.seat) return b.replaceChildren(el('p', { className: 'dim', textContent: '现在坐在座舱里。整车底色只刷机身外面，座舱不动。改了座舱的涂装进不了官方市场，自己用、发 WT Live 不影响。' }));
  b.replaceChildren(coat, el('details', { open: was[1] ?? false }, el('summary', { textContent: no.size ? `贴到哪些部件（去掉了 ${no.size} 个）` : '贴到哪些部件' }), el('p', { className: 'dim', textContent: '去掉勾的，直接贴在车上的图和整车底色都不碰它，也不让它挡住后面的。' }),
    ...all.map(([k, n]) => check(n, !no.has(k), v => { v ? no.delete(k) : no.add(k); S.stick.skip = [...no]; })), check('灯和把手后面也贴上', o.deep > .1, v => o.deep = v ? .3 : .02, '换个角度看，灯后面不会露出原来的颜色'), check('轮子、螺丝这些重复的小件不贴', o.once, v => o.once = v), check('贴图放大一倍，字更清楚', o.big, v => o.big = v, '原来 2048 的变成 4096，文件会大一些')));
}
function remove() { for (const L of [here(), S.stick.list]) { const i = L.findIndex(l => l.id === S.sel); if (i >= 0) { L.splice(i, 1); S.sel = null; commit(); return showAll(); } } }
function showAll() { if (!sel() && !stuck()) S.sel = null; showRegion(); showLayers(); showProps(); showWhole(); showTexs(); showParts(); glowSync(); stickSync(); draw(); status(); }

// ---------- 抠边窗口 ----------
let C = null; const cutCv = $('#cutCv'), cutCtx = cutCv.getContext('2d'), cutSyncs = [];
const HINTS = { pick: '点一下多余的地方，和它连在一起、颜色相近的都会去掉。', keep: '按住拖一圈，圈外全部去掉。也可以一下一下点出轮廓，点回起点结束。', erase: '涂过的地方去掉。', heal: '涂过的地方恢复成原图。' };
const newCut = bm => ({ auto: true, shade: false, tol: 28, seeds: [], keep: [], strokes: [], shrink: Math.min(3, Math.max(1, Math.round(Math.max(bm.width, bm.height) * cutK(bm) / 1200))), soft: 1, crop: null });
function openCut(l) {
  const bm = images.get(l.img).bm, k = cutK(bm), first = plain(l.cut), { box, ...old } = l.cut || {};      // 只裁剪过的，抠边从头来，裁剪留着
  C = { l, bm, w: Math.round(bm.width * k), h: Math.round(bm.height * k), cut: first ? { ...newCut(bm), crop: l.cut?.crop || null } : JSON.parse(JSON.stringify(old)), first, hist: [], at: -1, tool: 'pick', r: Math.max(4, Math.round(Math.max(bm.width, bm.height) * k / 50)), v: { x: 0, y: 0, z: 1 }, res: null, plan: null, drag: null, lasso: null, mouse: null, space: false };
  $(`#cutBack input[value="car"]`).checked = true; $('#cutUnder').hidden = false; $('#cutFlip').hidden = !l.on?.flip; $('#dlgCut').showModal(); if (l.on) setTimeout(() => underCar(l), 30); cutCv.focus(); cutSize(); const z = C.v.z = Math.min(cutCv.clientWidth * .92 / C.w, cutCv.clientHeight * .92 / C.h); C.v.x = (cutCv.clientWidth - C.w * z) / 2; C.v.y = (cutCv.clientHeight - C.h * z) / 2;
  C.hist = [JSON.stringify(C.cut)]; C.at = 0; cutButtons(); cutTool('pick'); cutSync(); cutRun();
}
/** 贴在车上的图：顺着贴的方向看过去的车，垫在照片底下（照片四周各多看半张） */
function underCar(l) {
  if (C?.l !== l || !carOk || !l.on) return; const g = onGeo(l), e = Math.max(C.w, C.h) * .5, r = [-e, -e, C.w + 2 * e, C.h + 2 * e], s = l.on.flip ? -1 : 1;
  try { const cv = CAR.STICK.backdrop(l.id, { x: s * (r[0] + r[2] / 2 - g.mid[0]) * g.m, y: (g.mid[1] - r[1] - r[3] / 2) * g.m, w: r[2] / 2 * g.m, h: r[3] / 2 * g.m, flip: l.on.flip }); if (cv && C?.l === l) { C.under = { cv, r }; cutDraw(); } } catch (e) { console.warn(e); }
}
function cutRun() {
  const c = C; c.again = true; c.job ||= (async () => {
    while (c.again && C === c) {
      c.again = false; $('#cutInfo').textContent = '正在算…';
      try {
        const r = await runCut(c.l.img, c.cut);
        if (C !== c) return r.bm?.close(); c.res?.bm?.close(); c.res = r; c.put ??= !!putHow(c.l); c.plan = cutPlan();
        if (c.first && c.cut.auto && (r.edge < .5 || r.left < .03 || r.left > .985)) { c.first = false; c.cut.auto = false; c.hist[c.at] = JSON.stringify(c.cut); cutSync(); cutTool('keep'); c.again = true; c.flat = true; continue; }
        c.first = false; $('#cutInfo').textContent = !r.box ? '全都去掉了。把“去底力度”调小，或者撤销一步。' : c.flat ? '四周没有整片的底色，没法自动去。把要留的圈出来就行。' : !c.plan ? '裁剪留下的那块全被去掉了。' : `留下 ${Math.round(r.left * 100)}%`;
      } catch (e) { $('#cutInfo').textContent = e.message; }
      $('#cutOk').disabled = !c.plan; cutDraw();
    }
  })().finally(() => c.job = null); cutDraw();
}
function cutMark() { const j = JSON.stringify(C.cut); if (j === C.hist[C.at]) return; C.hist.length = C.at + 1; C.hist.push(j); C.at++; cutButtons(); }
function cutDone() { C.flat = false; cutMark(); cutRun(); }
function cutStep(d) { if (C.lasso) { C.lasso = null; return cutDraw(); } if (C.at + d < 0 || C.at + d >= C.hist.length) return; C.at += d; C.cut = JSON.parse(C.hist[C.at]); C.flat = false; cutButtons(); cutSync(); cutRun(); }
function cutButtons() { $('#cutUndo').disabled = C.at <= 0; $('#cutRedo').disabled = C.at >= C.hist.length - 1; }
function cutSync() { $('#cutAuto').checked = C.cut.auto; $('#cutShade').checked = C.cut.shade; $('#cutShade').disabled = !C.cut.auto; cutSyncs.forEach(f => f()); }
function cutTool(t) { C.tool = t; C.lasso = null; for (const b of document.querySelectorAll('#cutTools button')) b.setAttribute('aria-pressed', b.dataset.tool === t); $('#cutHint').textContent = HINTS[t]; $('#cutBrush').hidden = t !== 'erase' && t !== 'heal'; cutCv.style.cursor = t === 'pick' ? 'pointer' : 'crosshair'; cutDraw(); }
// 还是按“填满”或“完整放下”摆着的图，形状或框变了就重新摆；自己挪过的不动
const turned = l => !!l.region && l.flip !== !!l.region.flip;
const putHow = l => l.region ? ['cover', 'fit'].find(how => { const t = { ...l }; place(t, how, turned(l)); return ['x', 'y', 's', 'rot', 'sy'].every(k => Math.abs(t[k] - l[k]) < 1e-3); }) : undefined;
function cutPlan() {                           // 现在就套用的话，这张图会怎么摆。窗口里的底图和最后套用都用它
  const r = C.res, t = { ...C.l }; if (!r?.box) return null; const b = meet(C.cut.crop || r.box, r.box); if (b[2] < 1 || b[3] < 1) return null;
  setCut(t, { ...C.cut, box: b }); if (C.put) place(t, solidShare(r, b) < .98 ? 'fit' : 'cover', turned(C.l), r); return t;
}
function cutSize() { const r = cutCv.getBoundingClientRect(), d = devicePixelRatio || 1; cutCv.width = Math.max(1, r.width * d); cutCv.height = Math.max(1, r.height * d); }
new ResizeObserver(() => { if (C) { cutSize(); cutDraw(); } }).observe(cutCv);
function cutDraw() { if (C && !C.queued) { C.queued = true; requestAnimationFrame(() => { if (C) { C.queued = false; cutRender(); } }); } }
const cutPat = (() => { const c = new OffscreenCanvas(24, 24), x = c.getContext('2d'); x.fillStyle = '#5a5f68'; x.fillRect(0, 0, 24, 24); x.fillStyle = '#494e56'; x.fillRect(0, 0, 12, 12); x.fillRect(12, 12, 12, 12); return cutCtx.createPattern(c, 'repeat'); })();
function cutRender() {
  const x = cutCtx, d = devicePixelRatio || 1, { v, res, w, h } = C, back = $('#cutBack input:checked').value;
  const car = back === 'car', l = C.l, view = new DOMMatrix([d * v.z, 0, 0, d * v.z, d * v.x, d * v.y]), onto = car && !l.on && view.multiply(photoM(C.plan || l).inverse()), crop = C.cut.crop;
  x.setTransform(1, 0, 0, 1, 0, 0); x.fillStyle = car ? '#0f1113' : back || cutPat; x.fillRect(0, 0, cutCv.width, cutCv.height);
  x.setTransform(d * v.z, 0, 0, d * v.z, d * v.x, d * v.y); x.imageSmoothingEnabled = v.z < 3; x.imageSmoothingQuality = 'high';
  if (car && l.on) { if (C.under) { x.setTransform(view); x.imageSmoothingEnabled = true; x.drawImage(C.under.cv, ...C.under.r); } }      // 贴在车上的：垫车
  else if (car) {                              // 把车上原来的图案垫在照片底下，部位以外的压暗
    x.setTransform(onto); drawBase(x, Math.hypot(onto.a, onto.b)); const L = here(); for (const q of L.slice(0, L.indexOf(l))) paint(x, q, base.w, base.h);
    if (l.region) { x.beginPath(); x.rect(-1e5, -1e5, 2e5, 2e5); l.region.pts.forEach((p, i) => i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1])); x.closePath(); x.fillStyle = '#0f1113b8'; x.fill('evenodd'); }
    x.setTransform(view); x.imageSmoothingEnabled = v.z < 3; x.imageSmoothingQuality = 'high';
  }
  if (car || !back) { x.globalAlpha = car ? .12 : .22; x.drawImage(C.bm, 0, 0, w, h); x.globalAlpha = 1; }
  x.save(); if (crop) { x.beginPath(); x.rect(...crop); x.clip(); } if (car) x.globalAlpha = 1 - under; if (res?.box) x.drawImage(res.bm, res.box[0], res.box[1]); else if (!res) x.drawImage(C.bm, 0, 0, w, h); x.restore();
  if (car && l.region) { x.setTransform(onto); path(x, l.region.pts); x.setTransform(view); x.lineWidth = 3 / v.z; x.strokeStyle = '#000a'; x.stroke(); x.lineWidth = 1.5 / v.z; x.strokeStyle = '#ffb454'; x.setLineDash([6 / v.z, 4 / v.z]); x.stroke(); x.setLineDash([]); }
  x.lineWidth = 1 / v.z; x.strokeStyle = '#ffffff80'; x.strokeRect(0, 0, w, h); x.lineCap = x.lineJoin = 'round';
  const line = (p, more) => { x.beginPath(); p.forEach((q, i) => i ? x.lineTo(q[0], q[1]) : x.moveTo(q[0], q[1])); if (more) x.lineTo(more[0], more[1]); x.stroke(); };
  if (C.drag?.k === 'brush') { x.strokeStyle = C.tool === 'erase' ? '#ff6b5a99' : '#5ad08c99'; x.lineWidth = 2 * C.r; line(C.drag.p, C.drag.p.length < 2 ? [C.drag.p[0][0] + .01, C.drag.p[0][1]] : null); }
  if (C.lasso) { x.strokeStyle = '#000b'; x.lineWidth = 4 / v.z; line(C.lasso, C.mouse); x.strokeStyle = '#ffb454'; x.lineWidth = 2 / v.z; line(C.lasso, C.mouse); x.fillStyle = '#ffb454'; x.beginPath(); x.arc(C.lasso[0][0], C.lasso[0][1], 6 / v.z, 0, 7); x.fill(); }
  if (C.mouse && !$('#cutBrush').hidden) { x.lineWidth = 3 / v.z; x.strokeStyle = '#000a'; x.beginPath(); x.arc(C.mouse[0], C.mouse[1], C.r, 0, 7); x.stroke(); x.lineWidth = 1.5 / v.z; x.strokeStyle = '#fff'; x.stroke(); }
}
const cutAt = e => { const r = cutCv.getBoundingClientRect(), a = e.clientX - r.left, b = e.clientY - r.top; return { a, b, p: [(a - C.v.x) / C.v.z, (b - C.v.y) / C.v.z] }; }, whole = p => [Math.round(p[0]), Math.round(p[1])];
function endLasso() { const p = C.lasso; C.lasso = null; if (p && p.length > 2) { C.cut.keep.push(p.map(whole)); cutDone(); } else cutDraw(); }
cutCv.addEventListener('pointerdown', e => {
  if (!C) return; cutCv.focus(); cutCv.setPointerCapture(e.pointerId); const q = cutAt(e), pan = { k: 'pan', a: q.a, b: q.b, x: C.v.x, y: C.v.y };
  if (e.button || C.space) C.drag = pan; else if (C.tool === 'pick') C.drag = { ...pan, seed: whole(q.p) };
  else if (C.tool === 'keep') {
    const f = C.lasso?.[0]; if (f && C.lasso.length > 2 && Math.hypot(f[0] - q.p[0], f[1] - q.p[1]) * C.v.z < 12) return endLasso();
    C.drag = { k: 'lasso', first: !C.lasso, len: 0 }; (C.lasso ||= []).push(q.p);
  } else C.drag = { k: 'brush', p: [q.p] };
  cutDraw();
});
cutCv.addEventListener('pointermove', e => {
  if (!C) return; const q = cutAt(e), g = C.drag; C.mouse = q.p;
  if (g?.k === 'pan') { if (Math.hypot(q.a - g.a, q.b - g.b) > 4) g.seed = null; if (!g.seed) { C.v.x = g.x + q.a - g.a; C.v.y = g.y + q.b - g.b; } }
  else if (g) { const L = g.k === 'lasso' ? C.lasso : g.p, z = L.at(-1), n = Math.hypot(z[0] - q.p[0], z[1] - q.p[1]); if (n * C.v.z > 3) { L.push(q.p); g.len += n * C.v.z; } }
  cutDraw();
});
const cutUp = () => {
  if (!C) return; const g = C.drag; C.drag = null; if (!g) return;
  if (g.seed) { const [x, y] = g.seed, b = C.res?.box; if (x >= 0 && y >= 0 && x < C.w && y < C.h && b) { if (!solidAt(C.res, x, y)) $('#cutInfo').textContent = '这里已经去掉了。'; else { C.cut.seeds.push([x, y]); cutDone(); } } }
  else if (g.k === 'lasso') { if (g.first && g.len > 60) endLasso(); }
  else if (g.k === 'brush') { C.cut.strokes.push({ e: C.tool === 'erase' ? 1 : 0, r: C.r, p: g.p.map(whole) }); cutDone(); }
  cutDraw();
};
cutCv.addEventListener('pointerup', cutUp); cutCv.addEventListener('pointercancel', () => { if (C) { C.drag = null; cutDraw(); } }); cutCv.addEventListener('contextmenu', e => e.preventDefault());
cutCv.addEventListener('pointerleave', () => { if (C) { C.mouse = null; cutDraw(); } }); cutCv.addEventListener('dblclick', () => { if (C?.lasso) endLasso(); });
cutCv.addEventListener('wheel', e => { e.preventDefault(); if (!C) return; const q = cutAt(e), v = C.v, z = Math.min(16, Math.max(.03, v.z * Math.exp(-(e.deltaY || e.deltaX) * .0014))), k = z / v.z; v.x = q.a - (q.a - v.x) * k; v.y = q.b - (q.b - v.y) * k; v.z = z; cutDraw(); }, { passive: false });
{
  const how = { live: () => cutRun(), done: () => cutDone(), list: cutSyncs }, get = (k, d) => () => C ? C.cut[k] : d, set = k => v => { C.cut[k] = v; C.flat = false; };
  $('#cutTol').append(slider('去底力度', 2, 120, 1, get('tol', 28), set('tol'), v => v, how));
  $('#cutUnder').append(slider('透出底图', 0, 1, .01, () => under, v => under = v, v => Math.round(v * 100) + '%', { live: cutDraw, done: () => { }, list: cutSyncs }));
  $('#cutBrush').append(slider('画笔粗细', 2, 200, 1, () => C ? C.r : 20, v => C.r = v, v => v, { live: cutDraw, done: () => { }, list: cutSyncs }));
  $('#cutEdge').append(slider('往里收', 0, 20, 1, get('shrink', 1), set('shrink'), v => v, how), slider('边缘柔和', 0, 30, 1, get('soft', 1), set('soft'), v => v, how));
}
$('#cutAuto').onchange = e => { C.cut.auto = e.target.checked; cutSync(); cutDone(); }; $('#cutShade').onchange = e => { C.cut.shade = e.target.checked; cutDone(); };
$('#cutTools').onclick = e => e.target.dataset.tool && cutTool(e.target.dataset.tool);
$('#cutBack').onchange = () => { const car = $('#cutBack input:checked').value === 'car'; $('#cutUnder').hidden = !car; $('#cutFlip').hidden = !car || !C?.l.on?.flip; cutDraw(); };
$('#cutUndo').onclick = () => cutStep(-1); $('#cutRedo').onclick = () => cutStep(1);
$('#cutReset').onclick = () => { C.cut = { ...newCut(C.bm), crop: C.cut.crop }; C.lasso = null; C.first = true; cutMark(); cutSync(); cutRun(); };
function closeCut() { C = null; $('#dlgCut').close(); cv.focus(); }
async function cutCancel() { if (C && C.at > 0 && !await ask('不要这次的改动？', '抠边会回到打开这个窗口之前的样子。', { ok: '不要了', cancel: '接着抠' })) return; closeCut(); }
$('#cutNo').onclick = cutCancel; $('#dlgCut').addEventListener('cancel', e => { e.preventDefault(); if (C?.lasso) { C.lasso = null; cutDraw(); } else cutCancel(); });
$('#dlgCut').addEventListener('close', () => { if (!$('#dlgCut').open) C = null; });   // 连按两次 Esc 时浏览器会直接关窗
$('#dlgCut').addEventListener('keydown', e => {
  if (!C) return; const k = e.key.toLowerCase(), m = e.ctrlKey || e.metaKey;
  if (m && k === 'z') { e.preventDefault(); cutStep(e.shiftKey ? 1 : -1); } else if (m && k === 'y') { e.preventDefault(); cutStep(1); }
  else if (k === 'enter' && C.lasso) { e.preventDefault(); endLasso(); } else if (k === ' ' && e.target === cutCv) { e.preventDefault(); C.space = true; }
});
addEventListener('keyup', e => { if (C && e.key === ' ') C.space = false; });
$('#cutOk').onclick = async () => {
  const c = C, l = c.l; await c.job; if (C !== c || !c.plan) return;
  const p = c.plan; if (c.res.left > .9999 && !c.cut.crop) { setCut(p, null); if (c.put) place(p, 'cover', turned(l)); } else cuts.set(cutKey(p), c.res);
  const g = l.on && carOk && onGeo(l); for (const k of ['x', 'y', 's', 'rot', 'sy', 'flip', 'cut', 'oc']) p[k] === undefined ? delete l[k] : l[k] = p[k]; if (g) anchor(l, g);
  closeCut(); commit(); showAll();
};


// ---------- 工具栏与快捷键 ----------
function showTab(id) { for (const b of document.querySelectorAll('#tabs button')) { const on = b.dataset.tab === id; b.setAttribute('aria-selected', on); $('#' + b.dataset.tab).hidden = !on; } }
$('#tabs').addEventListener('click', e => e.target.dataset.tab && showTab(e.target.dataset.tab));
$('#views').addEventListener('click', e => e.target.dataset.v && setView(e.target.dataset.v));
function setTool(t) { tool = t; $('#tBox').setAttribute('aria-pressed', t === 'box'); cv.style.cursor = t ? 'crosshair' : 'default'; }
$('#tBox').onclick = () => setTool(tool ? '' : 'box');
$('#tTurn').onclick = () => { const v = S.view, W = cv.clientWidth / 2, H = cv.clientHeight / 2, c = tp(viewM().inverse(), W, H); v.rot = norm(v.rot + 90); const q = tp(viewM(), c.x, c.y); v.x += W - q.x; v.y += H - q.y; draw(); };
$('#tSee').onclick = e => { seeThrough = !seeThrough; e.target.setAttribute('aria-pressed', seeThrough); draw(); };
$('#tFit').onclick = fit; $('#undo').onclick = () => step(-1); $('#redo').onclick = () => step(1);
for (const [a, v] of [['pointerdown', true], ['pointerup', false], ['pointerleave', false]]) $('#compare').addEventListener(a, () => { showBase = v; if (carOk) { CAR.STICK.hide = v; CAR.redraw(); } draw(); });
$('#back').onclick = async () => { endFrame(); clearTimeout(commit.t); await save(); if (!S.dirty || await ask('还没保存上', '离开的话，刚才的改动会丢。', { ok: '离开', cancel: '留下' })) { S.dirty = false; location.href = '/'; } };
const typing = e => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== 'range' && e.target.type !== 'checkbox';
function onKey(e) {
  if (!S || document.querySelector('dialog[open]')) return; const k = e.key.toLowerCase(), m = e.ctrlKey || e.metaKey;
  if (m && k === 's') { e.preventDefault(); S.dirty = true; save(); return; } if (typing(e)) return;
  const arrow = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[k], at = e.target === cv, car = e.target.ownerDocument !== document;
  if (m && k === 'z') { e.preventDefault(); step(e.shiftKey ? 1 : -1); } else if (m && k === 'y') { e.preventDefault(); step(1); }
  else if (k === 'delete' || k === 'backspace') { e.preventDefault(); remove(); } else if (frame && k === 'enter' && at) endFrame(); else if (k === 'escape') { if (frame) return endFrame(false); setTool(''); rub = null; S.sel = null; showAll(); } else if (k === ' ' && at) { e.preventDefault(); space = true; }
  else if (arrow && stuck() && (car || at) && carOk) { e.preventDefault(); CAR.STICK.nudge(arrow[0], -arrow[1], e.shiftKey); }
  else if (arrow && at && sel() && sel().type !== 'fill') { e.preventDefault(); const l = sel(), n = e.shiftKey ? 10 : 1, v = viewM().inverse(), d = arrow.map(a => a * n), z = S.view.z; l.x += (v.a * d[0] + v.c * d[1]) * z; l.y += (v.b * d[0] + v.d * d[1]) * z; draw(); clearTimeout(cv.t); cv.t = setTimeout(commit, 400); }
}
addEventListener('keydown', onKey); addEventListener('keyup', e => { if (e.key === ' ') space = false; }); addEventListener('blur', () => space = false);
function onPaste(e) { if (S && !typing(e) && !document.querySelector('dialog[open]') && e.clipboardData.files.length) { e.preventDefault(); addFiles([...e.clipboardData.files]); } }
addEventListener('paste', onPaste);
let depth = 0; const st = $('#flat'), hasFile = e => e.dataTransfer?.types.includes('Files');
addEventListener('dragover', e => e.preventDefault()); addEventListener('drop', e => e.preventDefault());
st.addEventListener('dragenter', e => { if (hasFile(e)) { depth++; $('#drop').hidden = false; } }); st.addEventListener('dragleave', e => { if (hasFile(e) && --depth <= 0) { depth = 0; $('#drop').hidden = true; } });
st.addEventListener('drop', e => { depth = 0; $('#drop').hidden = true; addFiles([...e.dataTransfer.files], 'fill'); });
addEventListener('beforeunload', e => { if (S?.dirty) { save(); e.preventDefault(); } });
// 中间那条线：拖动改车和贴图各占多宽
$('#split').addEventListener('pointerdown', e => { e.preventDefault(); const b = $('#split'), r = $('#stage').getBoundingClientRect(); b.setPointerCapture(e.pointerId); $('#car').style.pointerEvents = 'none'; const mv = e => $('#stage').style.setProperty('--car', Math.min(85, Math.max(15, (e.clientX - r.left) / r.width * 100)) + '%'), up = () => { $('#car').style.pointerEvents = ''; b.removeEventListener('pointermove', mv); }; b.addEventListener('pointermove', mv); b.addEventListener('pointerup', up, { once: true }); b.addEventListener('pointercancel', up, { once: true }); });

// ---------- 存 ----------
function alphaMode(f) { const t = texOf(f), a = S.tex[f]?.alpha || 'auto'; if (a !== 'auto') return { keep: 'keep', 0: 'own', 255: 'set' }[a]; return isNormal(t) || isCamo(t) || !isGround(S.skin) ? 'keep' : t.tag === 'set_tex' ? 'set' : 'own'; }
async function sendLay(sid, i, b) {
  for (let n = 0; ; n++) { let r; try { r = await fetch(`/api/stick?sid=${sid}&i=${E(JSON.stringify(i))}`, { method: 'POST', body: b }); } catch (e) { if (n > 1) throw Error('连不上程序。黑色小窗口是不是关掉了？'); await new Promise(r => setTimeout(r, 400)); continue; } const j = await r.json(); if (j.err) throw Error(j.err); return; }
}
/** 车上看不到的贴图（导弹那些），或者这辆车的外形读不了：直接从画布交 */
async function sendFlat(sid, f) {
  const t = texOf(f), c = flatOf(f, t.w, t.h); if (!c) return false; const d = c.getContext('2d').getImageData(0, 0, t.w, t.h).data, v = new Uint32Array(d.buffer), W = t.w, H = t.h; let x0 = W, x1 = -1, y0 = H, y1 = -1;
  for (let y = 0, i = 0; y < H; y++) for (let x = 0; x < W; x++, i++) if (v[i] >>> 24) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; y1 = y; } if (x1 < 0) return false;
  const w = x1 - x0 + 1, h = y1 - y0 + 1, b = new Uint8Array(w * h * 4); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const s = ((y0 + y) * W + x0 + x) * 4, o = (y * w + x) * 4, a = d[s + 3]; for (let k = 0; k < 3; k++) b[o + k] = Math.round(d[s + k] * a / 255); b[o + 3] = a; }
  await sendLay(sid, { t: t.from[0].replace(/\*$/, ''), file: t.orig ? '' : f, x: x0, y: y0, w, h, W, H, masked: alphaMode(f) === 'own' ? 1 : 0, feel: 0, cover: alphaMode(f) }, b); return true;
}
const nextName = n => /_v\d+$/i.test(n) ? n.replace(/(_v)(\d+)$/i, (_, a, d) => a + (+d + 1)) : n + '_v2';
$('#export').onclick = () => {
  endFrame(); if (!hasAny()) return toast('还没放任何东西。'); const s = S.saved;
  $('#exAgain').hidden = !s; $('#exSame').checked = !!s; $('#exOld').textContent = s; $('#exName').value = s ? nextName(s) : S.next; $('#exMsg').textContent = ''; $('#exMsg').className = 'msg'; $('#exGame').disabled = !game; $('#exGame').checked = game; $('#exTo').textContent = S.to || '桌面'; $('#exGo').hidden = false; $('#exCancel').textContent = '取消'; exSync(); $('#dlgExport').showModal();
};
const exSync = () => { $('#exNew').hidden = $('#exSame').checked; $('#exSwapL').hidden = $('#exSame').checked || !$('#exGame').checked; }; for (const i of ['#exSame', '#exOther', '#exGame']) $(i).onchange = exSync;
$('#exCancel').onclick = () => $('#dlgExport').close(); $('#dlgExport form').addEventListener('submit', e => e.preventDefault());
$('#exGo').onclick = async () => {
  const msg = $('#exMsg'), go = $('#exGo'), same = $('#exSame').checked && !!S.saved, name = same ? S.saved : $('#exName').value.trim(); msg.className = 'msg'; let was = null; go.disabled = $('#exCancel').disabled = true; const say = t => { msg.textContent = t; return new Promise(r => setTimeout(r, 20)); };
  try {
    if (!name) throw Error('给它起个名字。'); await say('正在画到贴图上…'); await Promise.all([...S.stick.list, ...Object.values(S.tex).flatMap(t => t.layers)].filter(l => !l.hide && l.cut && !plain(l.cut)).map(l => loadCut(l).job));
    was = S.seat; S.sel = null; S.region = null; showAll(); feedAll(); const sid = String(Date.now()); let n = 0; S.dirty = true; await save(); if (S.dirty) throw Error('工程没保存上，先别关这个页面。');
    const sent = new Set(), lay = async (i, b) => { await say(`正在画到贴图上… ${++n}`); await sendLay(sid, i, b); }, on = S.stick.list.filter(l => !l.hide), flat = Object.entries(S.tex).filter(([f, t]) => texOf(f) && t.layers.some(l => !l.hide)).map(([f]) => f);
    if (carOk && seatOk && on.some(near)) { await goSeat(true); if (!S.seat) throw Error('座舱没坐进去，里面贴的图画不上。再存一次试试。'); await CAR.STICK.out(lay, { stuck: true, sent }); }      // 座舱里贴的先画，碰到的贴图别处就不再交
    if (carOk && (!S.seat || on.some(l => !near(l)) || S.stick.coat || flat.some(f => !cabTex.has(gameName(f))))) { await goSeat(false); if (S.seat) throw Error('没回到外面，机身上贴的图画不上。再存一次试试。'); await CAR.STICK.out(lay, { sent }); }
    for (const f of flat) if (!sent.has('#' + keyOf(f)) && !sent.has(gameName(f))) { await say(`正在画到贴图上… ${n + 1}`); if (await sendFlat(sid, f)) n++; }
    if (!n) throw Error('放上去的东西都落在车外面，没有东西可以存。'); await say('正在压成贴图，十来秒…');
    const r = await post('/api/stick_save', { id: S.skin.id, car: S.car, sid, name, work: S.name, replace: same, game: $('#exGame').checked ? same || !$('#exSwap').checked ? 'add' : 'swap' : '' });
    S.saved = r.dir; if (r.base) { S.skin.id = r.base; if (CAR) CAR.id = r.base; } S.dirty = true; await save(); go.hidden = true; $('#exCancel').textContent = '完成'; if (r.warn) msg.className = 'msg bad';
    msg.textContent = `存好了，改了 ${r.n} 张贴图，在 ${r.path}。` + (r.warn ? '\n' + r.warn : r.game ? `\n${r.say}。\n回到游戏，在这辆车的涂装界面点「更新自定涂装列表」${r.again ? '' : `，再选「${r.dir}」`}。` : '');
    msg.append('\n', el('button', { type: 'button', textContent: '打开文件夹', onclick: () => post('/api/open', { id: r.id }).catch(e => toast(e.message)) }), ' ', el('button', { type: 'button', textContent: '打包发人', onclick: async e => { e.target.disabled = true; try { toast((await post('/api/pack', { id: r.id })).ok); } catch (x) { toast(x.message); } e.target.disabled = false; } }));
  } catch (e) { DIARY.err('存成涂装', e); msg.textContent = e.message; msg.className = 'msg bad'; } finally { go.disabled = $('#exCancel').disabled = false; if (was !== null) goSeat(was); }
};

boot();
