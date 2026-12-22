// node --test 预览/stick.test.js —— 不用浏览器就能算的那几样
const test = require("node:test"), assert = require("node:assert"), fs = require("fs"), path = require("path");
const STICK = new Function(fs.readFileSync(path.join(__dirname, "stick.js"), "utf8") + ";return STICK")();
const near = (a, b, e = 1e-9) => a.every((v, i) => Math.abs(v - b[i]) < e);
const img = (w, h, f) => { const d = new Uint8ClampedArray(w * h * 4); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) d.set(f(x, y), (y * w + x) * 4); return d };

test("方向：前是 +x，左是 -z，三个轴两两垂直", () => {
  assert(near(STICK.axes(0, 0)[2], [1, 0, 0])); assert(near(STICK.axes(90, 0)[2], [0, 0, -1])); assert(near(STICK.axes(90, 90)[2], [0, 1, 0]));
  for (const [y, p] of [[0, 8], [37, -20], [-142, 61], [90, 88]]) { const [a, b, c] = STICK.axes(y, p); for (const [u, v, w] of [[a, b, 0], [b, c, 0], [a, c, 0], [a, a, 1], [b, b, 1], [c, c, 1]]) assert(Math.abs(STICK.dot(u, v) - w) < 1e-9) }
});
test("贴纸的横竖轴：顺时针转 90 度，图的右边朝下", () => {
  const f = STICK.frame({yaw: 90, pit: 0, turn: 90, wide: 2, w: 100, h: 50}), [x, y] = STICK.axes(90, 0);
  assert(near(f.i, y.map((v) => -v))); assert(near(f.j, x)); assert.equal(f.high, 1);
  assert.equal(STICK.frame({yaw: 0, pit: 0, turn: 0, wide: 1, w: 100, h: 100, crop: [0, 0, .5, 1]}).high, 2);      // 裁掉一半宽，同样的宽就高一倍
});
test("去底：白底去掉，人物里面的白留着，边上不留白线", () => {
  const d = img(80, 60, (x, y) => { const r = Math.hypot(x - 40, y - 30); return r < 6 ? [255, 255, 255, 255] : r < 20 ? [200, 40, 80, 255] : [250 + (x % 3), 250, 252, 255] }), o = STICK.cutout(d, 80, 60, 28);
  assert.equal(o[0], 0); assert.equal(o[30 * 80 + 40], 255); assert.equal(o[30 * 80 + 30], 255); assert.equal(o[30 * 80 + 10], 0);
  for (let i = 0; i < o.length; i++) if (d[i * 4] > 245 && Math.hypot(i % 80 - 40, (i / 80 | 0) - 30) > 8) assert.equal(o[i], 0);
});
test("去底：两种颜色的底（天和地）都认；满幅的图不会被掏空", () => {
  const two = img(60, 60, (x, y) => Math.abs(x - 30) < 10 && Math.abs(y - 30) < 12 ? [20, 20, 20, 255] : y < 30 ? [120, 180, 250, 255] : [90, 160, 60, 255]), o = STICK.cutout(two, 60, 60, 28);
  assert.equal(o[5 * 60 + 5], 0); assert.equal(o[55 * 60 + 5], 0); assert.equal(o[30 * 60 + 30], 255);
  let s = 7; const noise = img(64, 64, () => [0, 1, 2].map(() => (s = Math.imul(s, 1103515245) + 12345 >>> 0) >>> 20 & 255).concat(255)); assert(STICK.cutout(noise, 64, 64, 10).filter((v) => v > 128).length > 64 * 64 * .6);
});
test("去底：本来就透明的地方算底，整张一个颜色不出错，一个像素也行", () => {
  const d = img(20, 20, (x) => x < 10 ? [0, 0, 0, 0] : [255, 0, 0, 255]); assert.equal(STICK.cutout(d, 20, 20, 5)[3], 0);
  assert.equal(STICK.cutout(img(9, 9, () => [5, 5, 5, 255]), 9, 9, 10).some((v) => v), false); STICK.cutout(img(1, 1, () => [1, 2, 3, 255]), 1, 1, 10);
});
// ---------- 歼-15T：指甲盖大的小片把整张贴图铺满，整架飞机被当成重复的小件，一点都贴不上 ----------
const quad = (at, size, u0, u1) => ({u: [u0, u0, u1, u0, u1, u1, u0, u1], p: [at, 0, 0, at + size, 0, 0, at + size, size, 0, at, size, 0], x: [0, 1, 2, 0, 2, 3]});
const join = (...l) => { const r = {u: [], p: [], x: []}; for (const q of l) { const n = r.p.length / 3; r.u.push(...q.u); r.p.push(...q.p); r.x.push(...q.x.map((v) => v + n)) } return {u: new Float32Array(r.u), p: new Float32Array(r.p), x: new Uint32Array(r.x)} };
const tris = (x, n = x.length / 3) => Array.from({length: n}, (_, i) => [...x.slice(i * 3, i * 3 + 3)].join()).sort();
test("占满整张贴图的小碎片排到最后、不算进去；车身一片不少，三角形一个没丢", () => {
  const body = quad(0, 10, 0, .9), a = join(quad(1, .007, 0, 1), body, quad(2, .007, 0, 1)), b = join(quad(5, .01, 0, 1), quad(20, 3, .1, .4)), was = tris(a.x);
  assert.deepEqual(STICK.crumbs([a, b]), [2, 2]);
  assert.deepEqual(tris(a.x, 2), ["4,5,6", "4,6,7"]); assert.deepEqual(tris(b.x, 2), ["4,5,6", "4,6,7"]); assert.deepEqual(tris(a.x), was);
});
test("本来就很小的东西用自己的一张贴图：不能当成碎片去掉", () => {
  const a = join(quad(0, .05, 0, 1), quad(1, .05, 0, 1)), was = [...a.x]; assert.deepEqual(STICK.crumbs([a]), [4]); assert.deepEqual([...a.x], was);
  assert.deepEqual(STICK.crumbs([join(quad(0, 10, 0, 1))]), [2]); assert.deepEqual(STICK.crumbs([{u: new Float32Array(), p: new Float32Array(), x: new Uint32Array()}]), [0]);
});
// ---------- 点一下选中一整块 ----------
const grid = (s) => { const r = s.trim().split("\n").map((l) => l.trim()); return [Uint8Array.from(r.join("").split("").map((c) => c === "#" ? 1 : 0)), r[0].length, r.length] };
const area = (p) => Math.abs(p.reduce((a, [x, y], i) => { const [X, Y] = p[(i + 1) % p.length]; return a + x * Y - X * y }, 0)) / 2;
test("描轮廓：方块、L 形、只挑最大的一片；洞不管；对角挨着的不算一片，也不会绕不出来", () => {
  assert.deepEqual(STICK.simple(STICK.contour(...grid("......\n.####.\n.####.\n......")), .5).sort(), [[1, 1], [1, 3], [5, 1], [5, 3]]);
  const l = STICK.contour(...grid(".......\n.##....\n.##....\n.#####.\n.#####.\n......."));
  assert.equal(area(l), 14); assert.equal(STICK.simple(l, .5).length, 6);
  assert.equal(area(STICK.contour(...grid("........\n.#.####.\n...#..#.\n...####.\n........"))), 12);
  assert.equal(area(STICK.contour(...grid("......\n.##...\n.##...\n...##.\n......"))), 4); assert.deepEqual(STICK.contour(new Uint8Array(16), 4, 4), []);
  let s = 9; const n = 60, m = new Uint8Array(n * n); for (let y = 1; y < n - 1; y++) for (let x = 1; x < n - 1; x++) m[y * n + x] = (s = Math.imul(s, 1103515245) + 12345 >>> 0) >>> 24 > 90 ? 1 : 0; const p = STICK.contour(m, n, n); assert(p.length > 8 && p.length < n * n * 4);
});
test("拉直：圆还是圆，点少很多", () => {
  const p = Array.from({length: 720}, (_, i) => [100 + 80 * Math.cos(i * Math.PI / 360), 100 + 80 * Math.sin(i * Math.PI / 360)]), q = STICK.simple(p, 1); assert(q.length < 40); assert(Math.abs(area(q) / area(p) - 1) < .03);
});
// 一面左侧的竖墙（朝 -z），贴图坐标按 map 摆；两片三角形
const wall = (map, n = [0, 0, -1]) => { const c = [[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], t = [0, 1, 2, 0, 2, 3]; return {n: 2, P: new Float32Array(t.flatMap((i) => c[i])), U: new Float32Array(t.flatMap((i) => map(...c[i]))), N: new Float32Array([...n, ...n]), near: new Int32Array([-1, -1, 1, 0, -1, -1])} };
test("朝向：左侧看过去，车头（+x）在左边。贴图摆正、上下倒、左右反、转 90 度都认得", () => {
  // 正对左侧看：屏幕右 = -x，屏幕上 = +y
  const a = (map, n) => { const r = STICK.aim(wall(map, n), [0, 1], 1000, 1000, n || [0, 0, -1]); return [Math.round(r.rot) + 0, r.flip] };
  assert.deepEqual(a((x, y) => [.5 - x * .1, .5 - y * .1]), [0, false]); assert.deepEqual(a((x, y) => [.5 + x * .1, .5 - y * .1]), [0, true]);
  assert.deepEqual(a((x, y) => [.5 + x * .1, .5 + y * .1]).map((v) => v === 180 ? -180 : v), [-180, false]);      // 转了 180 度
  assert.deepEqual(a((x, y) => [.5 + y * .1, .5 - x * .1]), [90, false]); assert.deepEqual(a((x, y) => [.5 + y * .1, .5 + x * .1]), [90, true]);
  assert.deepEqual(a((x, y) => [.5 - x * .1, .5 - y * .1], [0, 0, 1]), [0, true]);      // 同一块贴图右侧也用：从右边看就是反的
  const r = STICK.aim(wall((x, y) => [.5 - x * .1, .5 - y * .1]), [0, 1], 1000, 2000, [0, 0, -1]); assert(Math.abs(r.px - 100) < .01 && Math.abs(r.py - 200) < .01);      // 一米多少像素
});
test("往外淹：到折角就停，选大一点就翻过去，接缝断开的永远过不去", () => {
  const N = [[0, 0, -1], [0, .5, -.866], [0, 1, 0], [0, 1, 0]], w = {n: 4, N: new Float32Array(N.flat()), near: new Int32Array([1, -1, -1, 0, 2, -1, 1, -1, -1, -1, -1, -1])};
  assert.deepEqual([0, 1, 2].map((l) => STICK.flood(w, 0, l).length), [1, 1, 3]);
});
// ---------- 图被什么挡掉了 ----------
test("不让贴的材质说得出名字", () => {
  for (const [t, cls, cut, n] of [["camo_net_a_t80e1_c", "rendinst_atest", true, "伪装网"], ["net_f_c", "", true, "铁丝网"], ["us_net_tile_roll_c", "", false, "铁丝网"], ["mesh2_a", "", true, "铁丝网"], ["ussr_t_80b_track_c", "", true, "履带"], ["rope_c", "", false, "绳子、链条"], ["mg_pkt_c", "", true, "机枪"], ["f_15a_interior_c", "", false, "座舱"], ["", "glass", false, "玻璃"], ["battleship_marat_c", "", true, "镂空的零件"], ["", "", false, "不能换贴图的零件"]]) assert.equal(STICK.kind(t, cls, cut), n, t);
});
test("缺在图的哪儿：按九宫格说，缺得多的在前；零星几点不说；到处都缺就不一格格列", () => {
  const z = 90, all = new Uint8Array(z * z).fill(1), at = (f) => Uint8Array.from({length: z * z}, (_, i) => f(i % z, i / z | 0) ? 1 : 0);
  assert.deepEqual(STICK.whereGone(all, at((x, y) => x < 30 && y < 30), z), ["左上角"]);
  assert.deepEqual(STICK.whereGone(all, at((x, y) => y >= 60 && (x >= 60 || (x >= 30 && y >= 75))), z), ["右下角", "下边"]);
  assert.deepEqual(STICK.whereGone(all, at((x, y) => x === 5 && y === 5), z), []);
  assert.deepEqual(STICK.whereGone(all, all, z), ["好几处"]);
  assert.deepEqual(STICK.whereGone(at((x) => x >= 60), at((x, y) => x >= 60 && y < 30), z), ["右上角"]);      // 抠掉的地方不算
  assert.deepEqual(STICK.whereGone(new Uint8Array(z * z), new Uint8Array(z * z), z), []);
});
