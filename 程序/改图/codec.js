// 贴图读写和照片抠边（在后台线程里跑）。支持 DXT1/3/5、32 位 DDS、24/32 位 TGA，BC7 能读，保存时改成 DXT5。
// 保存时只重写画过的 4×4 小块，其余字节和原文件完全一样。
'use strict';

const u32 = (b, o) => (b[o] | b[o + 1] << 8 | b[o + 2] << 16 | b[o + 3] << 24) >>> 0;
const u16 = (b, o) => b[o] | b[o + 1] << 8;
const BLOCK = { DXT1: 8, DXT3: 16, DXT5: 16, BC7: 16 };

function parse(buf) {
  const b = new Uint8Array(buf);
  if (u32(b, 0) === 0x20534444) {
    const t = { b, kind: 'dds', h: u32(b, 12), w: u32(b, 16), mips: Math.max(1, u32(b, 28)), data: 128 };
    const cc = String.fromCharCode(b[84], b[85], b[86], b[87]);
    if (BLOCK[cc]) t.fmt = cc;
    else if (cc === 'DX10') {
      t.data = 148;
      t.fmt = { 71: 'DXT1', 72: 'DXT1', 74: 'DXT3', 77: 'DXT5', 78: 'DXT5', 98: 'BC7', 99: 'BC7' }[u32(b, 128)];
    } else if (u32(b, 88) === 32) {
      t.fmt = 'RAW';
      t.order = u32(b, 92) === 0xff ? [0, 1, 2, 3] : [2, 1, 0, 3];
      t.hasA = u32(b, 104) !== 0;
    }
    if (!t.fmt) throw Error('这张 DDS 的格式暂时不支持（' + cc + '）');
    return t;
  }
  if ((b[2] === 2 || b[2] === 10) && (b[16] === 24 || b[16] === 32) && b[1] === 0)
    return { b, kind: 'tga', fmt: 'TGA', w: u16(b, 12), h: u16(b, 14), mips: 1, data: 18 + b[0], px: b[16] / 8, rle: b[2] === 10, top: !!(b[17] & 32) };
  throw Error('这张贴图的格式暂时不支持');
}

const levelSize = (t, w, h) => BLOCK[t.fmt] ? Math.ceil(w / 4) * Math.ceil(h / 4) * BLOCK[t.fmt] : w * h * 4;

// ---------- 解码 ----------
function colors(b, o, dxt1, pal) {
  const c0 = u16(b, o), c1 = u16(b, o + 2);
  const r0 = (c0 >> 11) * 255 / 31, g0 = (c0 >> 5 & 63) * 255 / 63, b0 = (c0 & 31) * 255 / 31;
  const r1 = (c1 >> 11) * 255 / 31, g1 = (c1 >> 5 & 63) * 255 / 63, b1 = (c1 & 31) * 255 / 31;
  const put = (i, r, g, bl, a) => pal[i] = (a << 24 | Math.round(bl) << 16 | Math.round(g) << 8 | Math.round(r)) >>> 0;
  put(0, r0, g0, b0, 255); put(1, r1, g1, b1, 255);
  if (!dxt1 || c0 > c1) {
    put(2, (2 * r0 + r1) / 3, (2 * g0 + g1) / 3, (2 * b0 + b1) / 3, 255);
    put(3, (r0 + 2 * r1) / 3, (g0 + 2 * g1) / 3, (b0 + 2 * b1) / 3, 255);
  } else { put(2, (r0 + r1) / 2, (g0 + g1) / 2, (b0 + b1) / 2, 255); pal[3] = 0; }
}

function alphaRamp(a0, a1, r) {
  r[0] = a0; r[1] = a1;
  if (a0 > a1) for (let i = 1; i < 7; i++) r[i + 1] = Math.round(((7 - i) * a0 + i * a1) / 7);
  else { for (let i = 1; i < 5; i++) r[i + 1] = Math.round(((5 - i) * a0 + i * a1) / 5); r[6] = 0; r[7] = 255; }
}

// 返回 rgba（透明度一律 255，画布才不会丢颜色）和单独的 alpha
function decode(t) {
  const { w, h, b } = t, rgba = new Uint8ClampedArray(w * h * 4), px = new Uint32Array(rgba.buffer), alpha = new Uint8Array(w * h).fill(255);
  if (t.fmt === 'BC7') {
    const raw = bc7(t);
    for (let i = 0; i < w * h; i++) { alpha[i] = raw[4 * i + 3]; raw[4 * i + 3] = 255; }
    rgba.set(raw);
  } else if (BLOCK[t.fmt]) {
    const s = BLOCK[t.fmt], one = t.fmt === 'DXT1', pal = new Uint32Array(4), ramp = new Uint8Array(8);
    let o = t.data;
    for (let y = 0; y < h; y += 4) for (let x = 0; x < w; x += 4, o += s) {
      const co = one ? o : o + 8;
      colors(b, co, one, pal);
      const idx = u32(b, co + 4);
      let lo = 0, hi = 0;
      if (t.fmt === 'DXT5') { alphaRamp(b[o], b[o + 1], ramp); lo = b[o + 2] | b[o + 3] << 8 | b[o + 4] << 16; hi = b[o + 5] | b[o + 6] << 8 | b[o + 7] << 16; }
      for (let i = 0; i < 16; i++) {
        const X = x + (i & 3), Y = y + (i >> 2);
        if (X >= w || Y >= h) continue;
        const p = Y * w + X, c = pal[idx >>> 2 * i & 3];
        px[p] = (c | 0xff000000) >>> 0;
        if (one) alpha[p] = c >>> 24;
        else if (t.fmt === 'DXT5') alpha[p] = ramp[i < 8 ? lo >> 3 * i & 7 : hi >> 3 * (i - 8) & 7];
        else alpha[p] = (b[o + (i >> 1)] >> 4 * (i & 1) & 15) * 17;
      }
    }
  } else if (t.fmt === 'RAW') {
    const [R, G, B, A] = t.order;
    for (let i = 0, o = t.data; i < w * h; i++, o += 4) {
      px[i] = (0xff000000 | b[o + B] << 16 | b[o + G] << 8 | b[o + R]) >>> 0;
      if (t.hasA) alpha[i] = b[o + A];
    }
  } else {
    const d = tgaPixels(t), n = t.px;
    for (let y = 0; y < h; y++) for (let x = 0, o = (t.top ? y : h - 1 - y) * w * n, p = y * w; x < w; x++, o += n, p++) {
      px[p] = (0xff000000 | d[o] << 16 | d[o + 1] << 8 | d[o + 2]) >>> 0;
      if (n === 4) alpha[p] = d[o + 3];
    }
  }
  return { rgba, alpha };
}

function tgaPixels(t) {
  const n = t.w * t.h * t.px;
  if (!t.rle) return t.b.subarray(t.data, t.data + n);
  const out = new Uint8Array(n);
  for (let o = t.data, p = 0; p < n;) {
    const c = t.b[o++], len = ((c & 127) + 1) * t.px;
    if (c & 128) { for (let i = 0; i < len; i++) out[p + i] = t.b[o + i % t.px]; o += t.px; }
    else { out.set(t.b.subarray(o, o + len), p); o += len; }
    p += len;
  }
  return out;
}

function bc7(t) {
  const cv = new OffscreenCanvas(t.w, t.h), gl = cv.getContext('webgl', { premultipliedAlpha: false, alpha: true, antialias: false });
  const ext = gl && gl.getExtension('EXT_texture_compression_bptc');
  if (!ext) throw Error('这台电脑的显卡驱动读不了 BC7 贴图');
  const sh = (k, s) => { const o = gl.createShader(k); gl.shaderSource(o, s); gl.compileShader(o); return o; };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, 'attribute vec2 a;varying vec2 v;void main(){v=a*.5+.5;gl_Position=vec4(a,0,1);}'));
  gl.attachShader(p, sh(gl.FRAGMENT_SHADER, 'precision highp float;varying vec2 v;uniform sampler2D s;void main(){gl_FragColor=texture2D(s,v);}'));
  gl.linkProgram(p); gl.useProgram(p);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.bindAttribLocation(p, 0, 'a'); gl.vertexAttribPointer(gl.getAttribLocation(p, 'a'), 2, gl.FLOAT, false, 0, 0);
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
  for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
  gl.compressedTexImage2D(gl.TEXTURE_2D, 0, ext.COMPRESSED_RGBA_BPTC_UNORM_EXT, t.w, t.h, 0, t.b.subarray(t.data, t.data + levelSize(t, t.w, t.h)));
  gl.viewport(0, 0, t.w, t.h); gl.drawArrays(gl.TRIANGLES, 0, 3);
  const out = new Uint8Array(t.w * t.h * 4);
  gl.readPixels(0, 0, t.w, t.h, gl.RGBA, gl.UNSIGNED_BYTE, out);
  if (gl.getError()) throw Error('BC7 贴图解码失败');
  gl.getExtension('WEBGL_lose_context')?.loseContext();
  return out;                                   // 第 0 行就是贴图第一行
}

// ---------- 编码 ----------
const P = new Float32Array(48), PAL = new Float32Array(12);
const pack = (r, g, b) => Math.round(Math.min(255, Math.max(0, r)) * 31 / 255) << 11 | Math.round(Math.min(255, Math.max(0, g)) * 63 / 255) << 5 | Math.round(Math.min(255, Math.max(0, b)) * 31 / 255);

function colorBlock(px, w, h, x, y, out, o, rounds) {
  let mr = 0, mg = 0, mb = 0, same = true;
  const first = px[y * w + x] & 0xffffff;
  for (let i = 0; i < 16; i++) {
    const c = px[Math.min(h - 1, y + (i >> 2)) * w + Math.min(w - 1, x + (i & 3))];
    if ((c & 0xffffff) !== first) same = false;
    mr += P[3 * i] = c & 255; mg += P[3 * i + 1] = c >> 8 & 255; mb += P[3 * i + 2] = c >> 16 & 255;
  }
  mr /= 16; mg /= 16; mb /= 16;
  let A0 = mr, A1 = mg, A2 = mb, B0 = mr, B1 = mg, B2 = mb;
  if (!same) {
    let a = 0, b = 0, c = 0, d = 0, e = 0, f = 0;
    for (let i = 0; i < 48; i += 3) {
      const r = P[i] - mr, g = P[i + 1] - mg, l = P[i + 2] - mb;
      a += r * r; b += r * g; c += r * l; d += g * g; e += g * l; f += l * l;
    }
    let vx = .6, vy = .7, vz = .4;
    for (let k = 0; k < 5; k++) {
      const x1 = vx * a + vy * b + vz * c, y1 = vx * b + vy * d + vz * e, z1 = vx * c + vy * e + vz * f, m = Math.max(Math.abs(x1), Math.abs(y1), Math.abs(z1));
      if (m < 1e-6) break;
      vx = x1 / m; vy = y1 / m; vz = z1 / m;
    }
    const n = vx * vx + vy * vy + vz * vz + 1e-9;
    let lo = 1e9, hi = -1e9;
    for (let i = 0; i < 48; i += 3) { const t = ((P[i] - mr) * vx + (P[i + 1] - mg) * vy + (P[i + 2] - mb) * vz) / n; if (t < lo) lo = t; if (t > hi) hi = t; }
    A0 += vx * hi; A1 += vy * hi; A2 += vz * hi; B0 += vx * lo; B1 += vy * lo; B2 += vz * lo;
  }
  let best = 1e18, b0 = 0, b1 = 0, bi = 0;
  for (let k = 0; k < rounds; k++) {
    let c0 = pack(A0, A1, A2), c1 = pack(B0, B1, B2);
    if (c0 < c1) { const t = c0; c0 = c1; c1 = t; }
    PAL[0] = (c0 >> 11) * 255 / 31; PAL[1] = (c0 >> 5 & 63) * 255 / 63; PAL[2] = (c0 & 31) * 255 / 31;
    PAL[3] = (c1 >> 11) * 255 / 31; PAL[4] = (c1 >> 5 & 63) * 255 / 63; PAL[5] = (c1 & 31) * 255 / 31;
    for (let j = 0; j < 3; j++) { PAL[6 + j] = (2 * PAL[j] + PAL[3 + j]) / 3; PAL[9 + j] = (PAL[j] + 2 * PAL[3 + j]) / 3; }
    let id = 0, err = 0, aa = 0, bb = 0, ab = 0, ax = 0, ay = 0, az = 0, bx = 0, by = 0, bz = 0;
    for (let i = 0; i < 16; i++) {
      const r = P[3 * i], g = P[3 * i + 1], l = P[3 * i + 2];
      let q = 0, bd = 1e9;
      for (let j = 0; j < (c0 === c1 ? 1 : 4); j++) {
        const dr = r - PAL[3 * j], dg = g - PAL[3 * j + 1], db = l - PAL[3 * j + 2], D = .9 * dr * dr + 1.4 * dg * dg + .7 * db * db;
        if (D < bd) { bd = D; q = j; }
      }
      err += bd; id |= q << 2 * i;
      const wa = q === 0 ? 1 : q === 1 ? 0 : q === 2 ? 2 / 3 : 1 / 3, wb = 1 - wa;
      aa += wa * wa; bb += wb * wb; ab += wa * wb; ax += wa * r; ay += wa * g; az += wa * l; bx += wb * r; by += wb * g; bz += wb * l;
    }
    if (err < best) { best = err; b0 = c0; b1 = c1; bi = id; }
    const det = aa * bb - ab * ab;
    if (same || Math.abs(det) < 1e-4) break;
    A0 = (ax * bb - bx * ab) / det; A1 = (ay * bb - by * ab) / det; A2 = (az * bb - bz * ab) / det;
    B0 = (bx * aa - ax * ab) / det; B1 = (by * aa - ay * ab) / det; B2 = (bz * aa - az * ab) / det;
  }
  out[o] = b0; out[o + 1] = b0 >> 8; out[o + 2] = b1; out[o + 3] = b1 >> 8;
  out[o + 4] = bi; out[o + 5] = bi >> 8; out[o + 6] = bi >> 16; out[o + 7] = bi >>> 24;
}

const RAMP = new Uint8Array(8), AV = new Uint8Array(16);
function alphaBlock(al, w, h, x, y, out, o, dxt3) {
  let lo = 255, hi = 0;
  for (let i = 0; i < 16; i++) { const v = AV[i] = al[Math.min(h - 1, y + (i >> 2)) * w + Math.min(w - 1, x + (i & 3))]; if (v < lo) lo = v; if (v > hi) hi = v; }
  if (dxt3) { for (let i = 0; i < 8; i++) out[o + i] = Math.round(AV[2 * i] / 17) | Math.round(AV[2 * i + 1] / 17) << 4; return; }
  alphaRamp(hi, lo, RAMP);
  out[o] = hi; out[o + 1] = lo;
  const bits = [0, 0];
  if (hi > lo) for (let i = 0; i < 16; i++) {
    let q = 0, bd = 999;
    for (let j = 0; j < 8; j++) { const d = Math.abs(AV[i] - RAMP[j]); if (d < bd) { bd = d; q = j; } }
    bits[i >> 3] |= q << 3 * (i & 7);
  }
  for (let k = 0; k < 2; k++) for (let j = 0; j < 3; j++) out[o + 2 + 3 * k + j] = bits[k] >> 8 * j;
}

function half(px, al, w, h) {
  const W = Math.max(1, w >> 1), H = Math.max(1, h >> 1), p2 = new Uint32Array(W * H), a2 = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    const r0 = Math.min(h - 1, 2 * y) * w, r1 = Math.min(h - 1, 2 * y + 1) * w;
    for (let x = 0; x < W; x++) {
      const x0 = Math.min(w - 1, 2 * x), x1 = Math.min(w - 1, 2 * x + 1), a = px[r0 + x0], b = px[r0 + x1], c = px[r1 + x0], d = px[r1 + x1];
      p2[y * W + x] = (0xff000000 | ((a >> 16 & 255) + (b >> 16 & 255) + (c >> 16 & 255) + (d >> 16 & 255) + 2 >> 2) << 16
        | ((a >> 8 & 255) + (b >> 8 & 255) + (c >> 8 & 255) + (d >> 8 & 255) + 2 >> 2) << 8 | (a & 255) + (b & 255) + (c & 255) + (d & 255) + 2 >> 2) >>> 0;
      a2[y * W + x] = al[r0 + x0] + al[r0 + x1] + al[r1 + x0] + al[r1 + x1] + 2 >> 2;
    }
  }
  return [p2, a2, W, H];
}

// patch: {x,y,w,h, rgba, cover}  cover 是每个像素被新图盖住的程度；mode: 'keep' | 0 | 255
function encode(src, patch, mode, fast) {
  let t = parse(src);
  const { rgba, alpha } = decode(t);
  let px = new Uint32Array(rgba.buffer), al = alpha, w = t.w, h = t.h;
  const bw = Math.ceil(w / 4), bh = Math.ceil(h / 4);
  let dc = new Uint8Array(bw * bh), da = new Uint8Array(bw * bh), np = new Uint32Array(patch.rgba.buffer, patch.rgba.byteOffset, patch.w * patch.h), changed = 0;
  const noAlpha = t.fmt === 'DXT1' || t.kind === 'tga' && t.px === 3 || t.fmt === 'RAW' && !t.hasA;
  for (let y = 0; y < patch.h; y++) for (let x = 0; x < patch.w; x++) {
    const i = y * patch.w + x, cv = patch.cover[i];
    if (!cv) continue;
    const X = x + patch.x, Y = y + patch.y, p = Y * w + X, k = (Y >> 2) * bw + (X >> 2), c = (np[i] | 0xff000000) >>> 0;
    if (px[p] !== c) { px[p] = c; dc[k] = 1; changed++; }
    if (mode !== 'keep' && !noAlpha) {
      const a = Math.round(al[p] + (mode - al[p]) * cv / 255);
      if (a !== al[p]) { al[p] = a; da[k] = 1; changed++; }
    } else if (t.fmt === 'DXT1' && al[p] < 255) { al[p] = 255; dc[k] = 1; }
  }
  if (t.kind === 'tga') return { buf: writeTga(t, px, al), changed };
  let out;
  if (t.fmt === 'BC7') {                       // 没有 BC7 编码器，整张转成 DXT5
    const n = { ...t, fmt: 'DXT5', data: 128 };
    let size = 128;
    for (let k = 0, a = w, b = h; k < t.mips; k++, a = Math.max(1, a >> 1), b = Math.max(1, b >> 1)) size += levelSize(n, a, b);
    out = new Uint8Array(size); out.set(t.b.subarray(0, 128));
    out.set([68, 88, 84, 53], 84);
    const v = new DataView(out.buffer); v.setUint32(8, 0xA1007, true); v.setUint32(20, levelSize(n, w, h), true); v.setUint32(80, 4, true);
    t = n; dc.fill(1); da.fill(1);
  } else out = t.b.slice();
  const s = BLOCK[t.fmt];
  let count = 0; for (const v of dc) count += v;
  const rounds = fast || count > 600000 ? 1 : 3;
  for (let lv = 0, o = t.data; lv < t.mips; lv++) {
    if (o + levelSize(t, w, h) > out.length) break;
    const BW = Math.ceil(w / 4), BH = Math.ceil(h / 4);
    for (let y = 0; y < BH; y++) for (let x = 0; x < BW; x++) {
      const k = y * BW + x;
      if (!dc[k] && !da[k]) continue;
      if (s) {
        const at = o + k * s;
        if (dc[k]) colorBlock(px, w, h, 4 * x, 4 * y, out, t.fmt === 'DXT1' ? at : at + 8, rounds);
        if (da[k] && t.fmt !== 'DXT1') alphaBlock(al, w, h, 4 * x, 4 * y, out, at, t.fmt === 'DXT3');
      } else {
        const [R, G, B, A] = t.order;
        for (let Y = 4 * y; Y < Math.min(h, 4 * y + 4); Y++) for (let X = 4 * x; X < Math.min(w, 4 * x + 4); X++) {
          const p = Y * w + X, q = o + 4 * p, c = px[p];
          out[q + R] = c; out[q + G] = c >> 8; out[q + B] = c >> 16; if (t.hasA) out[q + A] = al[p];
        }
      }
    }
    o += levelSize(t, w, h);
    if (lv + 1 < t.mips) {
      const [p2, a2, W, H] = half(px, al, w, h), nb = Math.ceil(W / 4), nh = Math.ceil(H / 4), c2 = new Uint8Array(nb * nh), d2 = new Uint8Array(nb * nh);
      for (let y = 0; y < BH; y++) for (let x = 0; x < BW; x++) { const k = y * BW + x, j = Math.min(nh - 1, y >> 1) * nb + Math.min(nb - 1, x >> 1); c2[j] |= dc[k]; d2[j] |= da[k]; }
      px = p2; al = a2; w = W; h = H; dc = c2; da = d2;
    }
  }
  return { buf: out, changed };
}

function writeTga(t, px, al) {
  const n = t.px, out = t.rle ? new Uint8Array(t.data + t.w * t.h * n) : t.b.slice();
  if (t.rle) { out.set(t.b.subarray(0, t.data)); out[2] = 2; }
  for (let y = 0; y < t.h; y++) for (let x = 0, o = t.data + (t.top ? y : t.h - 1 - y) * t.w * n, p = y * t.w; x < t.w; x++, o += n, p++) {
    const c = px[p];
    out[o] = c >> 16; out[o + 1] = c >> 8; out[o + 2] = c; if (n === 4) out[o + 3] = al[p];
  }
  return out;
}

// ---------- 缩略图：压缩贴图只看每个小块的两个端点色，很快 ----------
function thumb(buf, max) {
  const t = parse(buf), k = Math.min(1, max / Math.max(t.w, t.h)), W = Math.max(1, Math.round(t.w * k)), H = Math.max(1, Math.round(t.h * k)), out = new Uint8ClampedArray(W * H * 4);
  const full = t.fmt === 'BC7' ? decode(t).rgba : null, tp = t.kind === 'tga' && t.rle ? decode(t).rgba : null, pal = new Uint32Array(4);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const X = Math.min(t.w - 1, Math.floor((x + .5) / k)), Y = Math.min(t.h - 1, Math.floor((y + .5) / k)), q = 4 * (y * W + x);
    let r, g, b;
    if (full || tp) { const o = 4 * (Y * t.w + X), s = full || tp; r = s[o]; g = s[o + 1]; b = s[o + 2]; }
    else if (BLOCK[t.fmt]) {
      const o = t.data + ((Y >> 2) * Math.ceil(t.w / 4) + (X >> 2)) * BLOCK[t.fmt] + (t.fmt === 'DXT1' ? 0 : 8);
      colors(t.b, o, false, pal);
      const c = pal[u32(t.b, o + 4) >>> 2 * ((Y & 3) * 4 + (X & 3)) & 3]; r = c & 255; g = c >> 8 & 255; b = c >> 16 & 255;
    } else if (t.fmt === 'RAW') { const o = t.data + 4 * (Y * t.w + X); r = t.b[o + t.order[0]]; g = t.b[o + t.order[1]]; b = t.b[o + t.order[2]]; }
    else { const o = t.data + t.px * ((t.top ? Y : t.h - 1 - Y) * t.w + X); r = t.b[o + 2]; g = t.b[o + 1]; b = t.b[o]; }
    out[q] = r; out[q + 1] = g; out[q + 2] = b; out[q + 3] = 255;
  }
  return { w: W, h: H, rgba: out };
}

// ---------- 抠边：把照片四周不规则的底去掉 ----------
// 参数 c：auto 去掉四边的底色，shade 连影子一起去，tol 去底力度，seeds 点选要去掉的地方，keep 圈出来要留的，
// strokes 画笔（e 为 1 是擦掉，0 是补回），shrink 收边，soft 柔边。坐标都按缩到 CUT_MAX 以内的图来记。
// 同样的图和参数每次算出来都一样，所以工程里只存参数，原图不动。
const CUT_MAX = 2560;
let photo = null;                                // 最近一张图，连续调参数时不用重传
function openPhoto(key, bm) {
  const k = Math.min(1, CUT_MAX / Math.max(bm.width, bm.height)), w = Math.max(1, Math.round(bm.width * k)), h = Math.max(1, Math.round(bm.height * k));
  const x = new OffscreenCanvas(w, h).getContext('2d', { willReadFrequently: true });
  x.imageSmoothingQuality = 'high'; x.drawImage(bm, 0, 0, w, h); bm.close();
  photo = { key, w, h, d: x.getImageData(0, 0, w, h).data };
}

// 四条边上最多的颜色。clear 表示四边本来就是透明的
function edgeColor({ w, h, d }) {
  const at = [], bins = new Map();
  for (let x = 0; x < w; x++) at.push(x, (h - 1) * w + x);
  for (let y = 1; y < h - 1; y++) at.push(y * w, y * w + w - 1);
  let clear = 0, top = null;
  for (const p of at) {
    const o = 4 * p;
    if (d[o + 3] < 16) { clear++; continue; }
    const k = d[o] >> 4 << 8 | d[o + 1] >> 4 << 4 | d[o + 2] >> 4, b = bins.get(k) || [0, 0, 0, 0];
    b[0]++; b[1] += d[o]; b[2] += d[o + 1]; b[3] += d[o + 2]; bins.set(k, b);
    if (!top || b[0] > top[0]) top = b;
  }
  if (!top || clear > at.length / 2) return { clear: true, share: clear / at.length };
  const c = [top[1] / top[0], top[2] / top[0], top[3] / top[0]];
  let n = 0; for (const p of at) if (d[4 * p + 3] > 15 && far(d, 4 * p, c) < 24) n++;
  return { c, share: n / at.length };
}
const far = (d, o, c) => Math.max(Math.abs(d[o] - c[0]), Math.abs(d[o + 1] - c[1]), Math.abs(d[o + 2] - c[2]));

// 影子：和底色 c 同一个色调，只是更暗
function shaded(d, o, c, tol) {
  const k = (d[o] * c[0] + d[o + 1] * c[1] + d[o + 2] * c[2]) / (c[0] * c[0] + c[1] * c[1] + c[2] * c[2] + 1);
  return k > .45 && k < 1.02 && Math.max(Math.abs(d[o] - k * c[0]), Math.abs(d[o + 1] - k * c[1]), Math.abs(d[o + 2] - k * c[2])) <= Math.max(10, tol / 2);
}

// 从起点往外漫，颜色接近 c 的连成一片去掉
function flood({ w, h, d }, off, queue, starts, c, tol, shade) {
  let n = 0;
  const add = p => { if (!off[p] && (d[4 * p + 3] < 16 || far(d, 4 * p, c) <= tol || shade && shaded(d, 4 * p, c, tol))) { off[p] = 1; queue[n++] = p; } };
  for (const p of starts) add(p);
  for (let i = 0; i < n; i++) {
    const p = queue[i], x = p % w;
    if (x) add(p - 1); if (x < w - 1) add(p + 1); if (p >= w) add(p - w); if (p < w * (h - 1)) add(p + w);
  }
  return n;
}

// 去底后剩下的零星小点也去掉，免得轮廓被它们撑大
function dropSpecks(w, h, off, queue, min) {
  const seen = off.slice();
  for (let s = 0; s < seen.length; s++) {
    if (seen[s]) continue;
    let n = 0; const add = p => { if (!seen[p]) { seen[p] = 1; queue[n++] = p; } };
    add(s);
    for (let i = 0; i < n; i++) {
      const p = queue[i], x = p % w;
      if (x) add(p - 1); if (x < w - 1) add(p + 1); if (p >= w) add(p - w); if (p < w * (h - 1)) add(p + w);
    }
    if (n < min) for (let i = 0; i < n; i++) off[queue[i]] = 1;
  }
}

// 每个像素离去掉的部分有多远（3 为 1 像素）。图片自己的直边不算边界，留到头的地方保持整齐
function distance(w, h, off) {
  const D = new Uint16Array(w * h);
  for (let y = 0, p = 0; y < h; y++) for (let x = 0; x < w; x++, p++) {
    if (off[p]) continue;
    let m = 60000;
    if (x) m = D[p - 1] + 3;
    if (y) { m = Math.min(m, D[p - w] + 3); if (x) m = Math.min(m, D[p - w - 1] + 4); if (x < w - 1) m = Math.min(m, D[p - w + 1] + 4); }
    D[p] = Math.min(m, 60000);
  }
  for (let y = h - 1, p = w * h - 1; y >= 0; y--) for (let x = w - 1; x >= 0; x--, p--) {
    let m = D[p]; if (!m) continue;
    if (x < w - 1) m = Math.min(m, D[p + 1] + 3);
    if (y < h - 1) { m = Math.min(m, D[p + w] + 3); if (x < w - 1) m = Math.min(m, D[p + w + 1] + 4); if (x) m = Math.min(m, D[p + w - 1] + 4); }
    D[p] = m;
  }
  return D;
}

function cutout(c) {
  const { w, h, d } = photo, n = w * h, off = new Uint8Array(n), queue = new Int32Array(n), al = new Uint8Array(n).fill(255);
  let edge = 1;                                  // 四边有多少是同一种底色
  if (c.auto) {
    const e = edgeColor(photo); edge = e.share;
    if (!e.clear) { const s = []; for (let x = 0; x < w; x++) s.push(x, n - w + x); for (let y = 0; y < h; y++) s.push(y * w, y * w + w - 1); flood(photo, off, queue, s, e.c, c.tol, c.shade); }
  }
  for (const [x, y] of c.seeds) { const p = Math.min(h - 1, Math.max(0, y)) * w + Math.min(w - 1, Math.max(0, x)); flood(photo, off, queue, [p], [d[4 * p], d[4 * p + 1], d[4 * p + 2]], c.tol); }
  const board = () => new OffscreenCanvas(w, h).getContext('2d', { willReadFrequently: true });
  if (c.keep.length) {
    const x = board(); for (const pts of c.keep) { x.beginPath(); pts.forEach((p, i) => i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1])); x.fill(); }
    const m = x.getImageData(0, 0, w, h).data; for (let p = 0; p < n; p++) if (m[4 * p + 3] < 128) off[p] = 1;
  }
  if (c.auto || c.seeds.length) dropSpecks(w, h, off, queue, n * 4e-4);
  if (off.includes(1)) {
    const D = distance(w, h, off), a = c.shrink * 3, s = Math.max(1, c.soft * 3);
    for (let p = 0; p < n; p++) al[p] = off[p] ? 0 : Math.min(255, Math.max(0, (D[p] - a) / s * 255));
  }
  if (c.strokes.length) {
    const x = board(), m = new ImageData(w, h); for (let p = 0; p < n; p++) m.data[4 * p + 3] = al[p];
    x.putImageData(m, 0, 0); x.lineCap = x.lineJoin = 'round';
    for (const s of c.strokes) { x.globalCompositeOperation = s.e ? 'destination-out' : 'source-over'; x.lineWidth = 2 * s.r; x.beginPath(); s.p.forEach((p, i) => i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1])); if (s.p.length < 2) x.lineTo(s.p[0][0] + .01, s.p[0][1]); x.stroke(); }
    const r = x.getImageData(0, 0, w, h).data; for (let p = 0; p < n; p++) al[p] = r[4 * p + 3];
  }
  // 半透明的边上混着原来的底色，换成旁边实心处的颜色，不留白边
  const out = new Uint8ClampedArray(d), px = new Uint32Array(out.buffer); let q = 0;
  const soft = p => al[p] && al[p] < 255 && d[4 * p + 3] === 255, done = new Uint8Array(n);
  const reach = (p, from) => { if (soft(p) && !done[p]) { done[p] = 1; px[p] = px[from]; queue[q++] = p; } };
  const around = p => { const x = p % w; if (x) reach(p - 1, p); if (x < w - 1) reach(p + 1, p); if (p >= w) reach(p - w, p); if (p < n - w) reach(p + w, p); };
  for (let p = 0; p < n; p++) if (al[p] === 255) around(p);
  for (let i = 0; i < q; i++) around(queue[i]);
  let x0 = w, y0 = h, x1 = -1, y1 = -1, left = 0;
  for (let y = 0, p = 0; y < h; y++) for (let x = 0; x < w; x++, p++) {
    const a = out[4 * p + 3] = al[p] * d[4 * p + 3] / 255; if (a < 8) continue;
    left++; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  if (x1 < 0) return { box: null, left: 0, edge };
  const W = x1 - x0 + 1, H = y1 - y0 + 1, cv = new OffscreenCanvas(W, H);
  cv.getContext('2d').putImageData(new ImageData(out, w, h), -x0, -y0);
  // 粗略的形状格子：lo 用来找能铺满的地方，hi 用来判断鼠标点没点中
  const g = Math.min(1, 160 / Math.max(W, H)), gw = Math.max(1, Math.round(W * g)), gh = Math.max(1, Math.round(H * g)), lo = new Uint8Array(gw * gh).fill(255), hi = new Uint8Array(gw * gh);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const a = out[4 * ((y + y0) * w + x + x0) + 3], k = Math.min(gh - 1, Math.floor(y * gh / H)) * gw + Math.min(gw - 1, Math.floor(x * gw / W)); if (a < lo[k]) lo[k] = a; if (a > hi[k]) hi[k] = a; }
  return { bm: cv.transferToImageBitmap(), box: [x0, y0, W, H], left: left / n, edge, w, h, gw, gh, lo, hi };
}

// 刚放进来的图先看一眼小图：有没有透明的地方，四周有没有能去掉的底
function peek(p) {
  const n = p.w * p.h; let clear = 0; for (let i = 0; i < n; i++) if (p.d[4 * i + 3] < 16) clear++;
  const e = edgeColor(p); if (clear > n * .002 || e.clear) return { clear: true };
  const s = []; for (let x = 0; x < p.w; x++) s.push(x, n - p.w + x); for (let y = 0; y < p.h; y++) s.push(y * p.w, y * p.w + p.w - 1);
  const off = flood(p, new Uint8Array(n), new Int32Array(n), s, e.c, 28) / n;
  return { clear: false, edge: e.share > .6 && off > .04 && off < .95 };
}

if (typeof importScripts === 'function') onmessage = e => {
  const { id, op, args } = e.data;
  try {
    let r, move = [];
    if (op === 'decode') { const t = parse(args.buf), d = decode(t); r = { w: t.w, h: t.h, fmt: t.fmt, mips: t.mips, rgba: d.rgba }; move = [d.rgba.buffer]; }
    else if (op === 'thumb') { r = thumb(args.buf, args.max); move = [r.rgba.buffer]; }
    else if (op === 'cut') { if (args.bm) openPhoto(args.key, args.bm); if (photo?.key !== args.key) throw Error('图片没传到'); r = cutout(args.cut); if (r.bm) move = [r.bm]; }
    else if (op === 'peek') r = peek(args);
    else { r = encode(args.buf, args.patch, args.mode, args.fast); move = [r.buf.buffer]; }
    postMessage({ id, r }, move);
  } catch (err) { postMessage({ id, error: err.message, stack: err.stack }); }
};
