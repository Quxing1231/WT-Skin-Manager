"""涂装的小图：只用 Python 自带的库，把 DDS / TGA 贴图缩成一张小 PNG，给网页当预览。
贴图大多是 4096×4096 的 DXT5、又没有现成的小图，所以按方块抽样：每个输出点取一个 4×4 方块的平均颜色，很快。
透明通道不管（游戏里它是「迷彩盖住多少」，不是真的透明）。看不懂的格式返回 None。"""
from __future__ import annotations

import struct
import zlib


class Src:
    """bytes 或者打开着的文件，按位置读一段"""

    def __init__(self, f):
        self.f = f

    def at(self, off: int, n: int) -> bytes:
        if isinstance(self.f, (bytes, bytearray)):
            return bytes(self.f[off:off + n])
        self.f.seek(off)
        return self.f.read(n)


def png(w: int, h: int, rows: list[bytes]) -> bytes:
    def chunk(k: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 6)) + chunk(b"IEND", b"")


# 一个字节里 4 个 2 位下标各出现几次
_CNT = [tuple(sum((b >> s & 3) == k for s in (0, 2, 4, 6)) for k in range(4)) for b in range(256)]
_565 = [((v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63, (v & 31) * 255 // 31) for v in range(65536)]


def block(c0: int, c1: int, idx: bytes, dxt1: bool) -> tuple[int, int, int]:
    """一个 4×4 颜色方块的平均颜色"""
    n0 = n1 = n2 = n3 = 0
    for b in idx:
        a = _CNT[b]
        n0 += a[0]
        n1 += a[1]
        n2 += a[2]
        n3 += a[3]
    p, q = _565[c0], _565[c1]
    if dxt1 and c0 <= c1:                               # 三色 + 透明黑
        a, b, d = 2 * n0 + n2, 2 * n1 + n2, 2 * (n0 + n1 + n2) or 1
    else:
        a, b, d = 3 * n0 + 2 * n2 + n3, 3 * n1 + n2 + 2 * n3, 48
    return (p[0] * a + q[0] * b) // d, (p[1] * a + q[1] * b) // d, (p[2] * a + q[2] * b) // d


def shift(m: int) -> tuple[int, int]:
    """通道掩码 → (右移几位, 最大值)"""
    if not m:
        return 0, 0
    s = (m & -m).bit_length() - 1
    return s, m >> s


def dds(s: Src, side: int) -> bytes | None:
    h = s.at(0, 148)
    if len(h) < 128 or h[:4] != b"DDS ":
        return None
    H, W, _, _, mips = struct.unpack_from("<5I", h, 12)
    flags, four, bits, rm, gm, bm = struct.unpack_from("<I4sIIII", h, 80)
    off = 128
    if flags & 4 and four == b"DX10":
        fmt = struct.unpack_from("<I", h, 128)[0]
        off = 148
        four = {70: b"DXT1", 71: b"DXT1", 72: b"DXT1", 73: b"DXT3", 74: b"DXT3", 75: b"DXT3", 76: b"DXT5", 77: b"DXT5", 78: b"DXT5"}.get(fmt, b"")
        if fmt in (28, 29, 87, 91):                     # 没压缩的 RGBA / BGRA
            flags, bits, (rm, gm, bm) = 64, 32, (0xFF, 0xFF00, 0xFF0000) if fmt in (28, 29) else (0xFF0000, 0xFF00, 0xFF)
    if not (0 < W <= 16384 and 0 < H <= 16384):
        return None
    comp = bool(flags & 4) and four in (b"DXT1", b"DXT2", b"DXT3", b"DXT4", b"DXT5")
    if flags & 4 and not comp and flags != 64:
        return None
    if not comp and bits not in (16, 24, 32):
        return None
    size = (lambda w, h: max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if four == b"DXT1" else 16)) if comp else (lambda w, h: w * h * bits // 8)
    for _ in range(max(1, mips) - 1):                   # 有现成的小图就用刚好够大的那一级
        if max(W, H) // 2 < side * (4 if comp else 1):
            break
        off += size(W, H)
        W, H = max(1, W // 2), max(1, H // 2)
    k = max(1.0, max(W, H) / side)
    w, h2 = max(1, round(W / k)), max(1, round(H / k))
    rows = []
    if comp:
        n, dx, bw = (8, 0, (W + 3) // 4) if four == b"DXT1" else (16, 8, (W + 3) // 4)
        xs = [min(bw - 1, int((x + .5) * W / w) // 4) * n + dx for x in range(w)]
        last, cache = -1, b""
        for y in range(h2):
            by = min((H + 3) // 4 - 1, int((y + .5) * H / h2) // 4)
            if by != last:
                r = s.at(off + by * bw * n, bw * n)
                if len(r) < bw * n:
                    return None
                out = bytearray()
                for x in xs:
                    out += bytes(block(r[x] | r[x + 1] << 8, r[x + 2] | r[x + 3] << 8, r[x + 4:x + 8], n == 8))
                last, cache = by, bytes(out)
            rows.append(cache)
    else:
        n = bits // 8
        ch = [shift(m) for m in (rm, gm, bm)]
        if not ch[0][1]:
            return None
        xs = [min(W - 1, int((x + .5) * W / w)) * n for x in range(w)]
        for y in range(h2):
            r = s.at(off + min(H - 1, int((y + .5) * H / h2)) * W * n, W * n)
            if len(r) < W * n:
                return None
            out = bytearray()
            for x in xs:
                v = int.from_bytes(r[x:x + n], "little")
                out += bytes((v >> a & m) * 255 // m if m else 0 for a, m in ch)
            rows.append(bytes(out))
    return png(w, h2, rows)


def tga(s: Src, side: int) -> bytes | None:
    h = s.at(0, 18)
    if len(h) < 18:
        return None
    idl, cmap, kind = h[0], h[1], h[2]
    W, H, bits, desc = struct.unpack_from("<HHBB", h, 12)
    if cmap or kind not in (2, 3, 10, 11) or bits not in (8, 24, 32) or not (0 < W <= 16384 and 0 < H <= 16384):
        return None
    n, off = bits // 8, 18 + idl
    if kind >= 10:                                      # 压缩过的：只能从头解
        raw, out, i, want, got = s.at(off, W * H * (n + 1) + 64), [], 0, W * H, 0
        while got < want and i < len(raw):
            c = (raw[i] & 127) + 1
            if raw[i] & 128:
                out.append(raw[i + 1:i + 1 + n] * c)
                i += 1 + n
            else:
                out.append(raw[i + 1:i + 1 + n * c])
                i += 1 + n * c
            got += c
        data = b"".join(out)
        if len(data) < W * H * n:
            return None
        s, off = Src(data), 0
    k = max(1.0, max(W, H) / side)
    w, h2 = max(1, round(W / k)), max(1, round(H / k))
    xs = [min(W - 1, int((x + .5) * W / w)) * n for x in range(w)]
    rows = []
    for y in range(h2):
        sy = min(H - 1, int((y + .5) * H / h2))
        r = s.at(off + (sy if desc & 32 else H - 1 - sy) * W * n, W * n)
        if len(r) < W * n:
            return None
        rows.append(b"".join(r[x:x + 1] * 3 if n == 1 else bytes((r[x + 2], r[x + 1], r[x])) for x in xs))
    return png(w, h2, rows)


def boxes(a, b, n: int = 64) -> list[list[float]] | None:
    """两张一样大、一样格式的 dds（或者没压缩的 tga）哪里不一样：dds 直接比压缩块，返回几个框 [左, 上, 宽, 高]（0–1）。比不了返回 None"""
    a, b = Src(a), Src(b)
    h, g = a.at(0, 128), b.at(0, 128)
    at, up = 128, False
    if len(h) == len(g) == 128 and h[:4] != b"DDS " and h[1:3] == b"\0\2" and h[16] in (24, 32) and h[0] == g[0] and h[1:3] + h[12:18] == g[1:3] + g[12:18]:
        (W, H), flags, four, bits, at, up = struct.unpack_from("<2H", h, 12), 0, b"", h[16], 18 + h[0], not h[17] & 32      # tga 多半是从下往上存的
    elif len(h) < 128 or len(g) < 128 or h[:4] != b"DDS " or h[12:20] != g[12:20] or h[80:108] != g[80:108]:
        return None
    else:
        H, W = struct.unpack_from("<2I", h, 12)
        flags, four, bits = struct.unpack_from("<I4sI", h, 80)
    if flags & 4 and four in (b"DXT1", b"DXT3", b"DXT5"):
        u, rows, cols = 8 if four == b"DXT1" else 16, (H + 3) // 4, (W + 3) // 4
    elif not flags & 4 and bits in (24, 32):
        u, rows, cols = bits // 8, H, W
    else:
        return None
    if not (0 < W <= 16384 and 0 < H <= 16384):
        return None
    hit, step, nx, ny = set(), cols * u, min(n, cols), min(n, rows)
    for y in range(rows):
        p, q = a.at(at + y * step, step), b.at(at + y * step, step)
        if p == q:
            continue
        k = (rows - 1 - y if up else y) * ny // rows
        for x in range(nx):
            if (x, k) not in hit:
                s, e = x * cols // nx * u, (x + 1) * cols // nx * u
                if p[s:e] != q[s:e]:
                    hit.add((x, k))
    out = []
    while hit:                                          # 挨着的格子并成一个框
        todo, got = [hit.pop()], []
        while todo:
            x, y = todo.pop()
            got.append((x, y))
            for c in [(x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]:
                if c in hit:
                    hit.remove(c)
                    todo.append(c)
        x0, y0 = min(c[0] for c in got), min(c[1] for c in got)
        out.append([x0 / nx, y0 / ny, (max(c[0] for c in got) + 1 - x0) / nx, (max(c[1] for c in got) + 1 - y0) / ny])
    return sorted(out, key=lambda r: -r[2] * r[3])[:40]


def small(f, name: str, side: int) -> tuple[bytes, str] | None:
    """f = 打开着的文件或者 bytes。返回 (图, 类型)；png / jpg 原样给浏览器自己缩。坏的、看不懂的返回 None"""
    try:
        return _small(f, name, side)
    except (struct.error, IndexError, ValueError, ZeroDivisionError, MemoryError):
        return None


def _small(f, name: str, side: int) -> tuple[bytes, str] | None:
    s, n = Src(f), name.lower()
    if n.endswith(".dds"):
        r = dds(s, side)
        return (r, "image/png") if r else None
    if n.endswith(".tga"):
        r = tga(s, side)
        return (r, "image/png") if r else None
    if n.endswith((".png", ".jpg", ".jpeg")):
        return s.at(0, 1 << 26), "image/png" if n.endswith(".png") else "image/jpeg"
    return None
