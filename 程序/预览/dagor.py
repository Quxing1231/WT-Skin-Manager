"""只读：从你电脑上装的 War Thunder 里取出一辆车的外形和原版贴图。不改游戏的任何文件，不上网，不带走任何东西。
格式照 wt-formats / wt-unpack 的说明写（github.com/patodois，MIT / Apache-2.0；它们又依据 Gaijin 公开的 DagorEngine 源码）。"""
from __future__ import annotations

import ctypes
import re
import struct
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "lib"))
import zstandard  # noqa: E402

MODEL, TREE = 0xB4B7D9C4, 0x56F81B6D
U = struct.Struct("<I")


class Bad(Exception):
    pass


def u32(b, o: int, n: int = 1):
    r = struct.unpack_from(f"<{n}I", b, o)
    return r if n > 1 else r[0]


def cstr(b, o: int) -> str:
    return bytes(b[o:b.index(b"\0", o)]).decode("utf-8", "replace")


_lib: list = []


def _dll():
    """解压用的小库：开源的 lztans（MIT / Apache-2.0）外面包了一个函数，源码在 bin/源码"""
    if not _lib:
        _lib.append(ctypes.CDLL(str(HERE / "bin/untans.dll")))
        _lib[0].untans.restype = ctypes.c_int
    return _lib[0]


def unoodle(p: bytes, n: int) -> bytes:
    if n > 256 << 20:
        raise Bad("解压后太大")
    out = ctypes.create_string_buffer(n)
    if _dll().untans(bytes(p), ctypes.c_size_t(len(p)), out, ctypes.c_size_t(n)):
        raise Bad("解压失败")
    return out.raw


# ---------- 资源包 ----------
def grp(path: Path) -> dict[tuple[str, int], bytes]:
    f = path.read_bytes()
    if f[:4] not in (b"GRP2", b"GRP3"):
        raise Bad(f"{path.name} 不是资源包")
    (na, nc), (ra, rc) = u32(f, 0x10, 2), u32(f, 0x20, 2)
    names = [cstr(f, o) if o >= 0 else "" for o in struct.unpack_from(f"<{nc}i", f, na)]
    rs = [struct.unpack_from("<IIH", f, ra + 12 * i) for i in range(rc)]
    return {(names[n], c): f[o:rs[i + 1][1] if i + 1 < rc else len(f)] for i, (c, o, n) in enumerate(rs)}


def models_in(path: Path) -> list[str]:
    """资源包里有哪些整车 / 零件模型。只读文件开头的目录"""
    with open(path, "rb") as f:
        h = f.read(0x40)
        if h[:4] not in (b"GRP2", b"GRP3"):
            return []
        (na, nc), (ra, rc) = u32(h, 0x10, 2), u32(h, 0x20, 2)
        if not rc:
            return []
        b = h + f.read(ra + 12 * rc - 0x40)
    ns = struct.unpack_from(f"<{nc}i", b, na)
    return [cstr(b, ns[n]) for k in range(rc) for c, _, n in [struct.unpack_from("<IIH", b, ra + 12 * k)] if c == MODEL]


def one(path: Path, want: set[tuple[str, int]]) -> dict[tuple[str, int], bytes]:
    """从资源包里只取要的几个（有的包几百 MB）"""
    with open(path, "rb") as f:
        h = f.read(0x40)
        (na, nc), (ra, rc) = u32(h, 0x10, 2), u32(h, 0x20, 2)
        b = h + f.read(ra + 12 * rc - 0x40)
        ns = struct.unpack_from(f"<{nc}i", b, na)
        rs = [struct.unpack_from("<IIH", b, ra + 12 * k) for k in range(rc)]
        out = {}
        for k, (c, o, n) in enumerate(rs):
            key = (cstr(b, ns[n]) if ns[n] >= 0 else "", c)
            if key in want:
                f.seek(o)
                out[key] = f.read(rs[k + 1][1] - o) if k + 1 < rc else f.read()
    return out


def tree(b: bytes) -> dict[str, np.ndarray]:
    """骨架：结点名 → 在整车里的位置（4×4，列向量）"""
    n = u32(b, 4)
    if n >> 31:
        raise Bad("骨架是压缩的，不认识")
    d = b[8:8 + (u32(b, 0) & 0xFFFFF)]
    return {cstr(d, struct.unpack_from("<Q", d, i * 160 + 152)[0]): np.frombuffer(d, "<f4", 16, i * 160 + 64).reshape(4, 4).T.astype(float) for i in range(n)}


# ---------- 模型 ----------
SIZE = {1: 8, 2: 12, 3: 16, 4: 4, 5: 4, 6: 4, 7: 8, 9: 4, 10: 8, 15: 4, 16: 8}


def sequence(raw: bytes, count: int, wide: bool) -> np.ndarray:
    """meshoptimizer 的索引压缩：每个数 7 位一组，最低位选两个基数中的一个"""
    a = np.frombuffer(raw, np.uint8)
    if a[0] & 0xF0 != 0xD0:
        raise Bad("索引格式不认识")
    a = a[1:-4].astype(np.int64)
    end = np.flatnonzero(a < 128)
    if len(end) != count:
        raise Bad(f"索引个数不对：{len(end)} / {count}")
    start = np.concatenate(([0], end[:-1] + 1))
    v = np.zeros(count, np.int64)
    for k in range(int((end - start).max()) + 1 if count else 0):
        ok = start + k <= end
        v[ok] |= (a[start[ok] + k] & 127) << (7 * k)
    z, out = v >> 1, np.zeros(count, np.int64)
    d = (z >> 1) ^ -(z & 1)
    for s in (0, 1):
        m = (v & 1) == s
        out[m] = np.cumsum(d[m])
    return (out & (0xFFFFFFFF if wide else 0xFFFF)).astype(np.uint32)


def buffers(d: bytes, at: int) -> list[dict]:
    ta, n = u32(d, 16, 2)
    out = []
    for i in range(n):
        vc, w1, w2, fl, da, dn = u32(d, ta + 32 * i, 6)
        stride, wide = w1 & 255, bool(fl & 0x40 or (vc > 65536 and not fl & 0x20))
        ch, o = {}, 0
        for k in range(dn):
            t, use, idx = struct.unpack_from("<IIH", d, da + 12 * k)
            ch[use, idx] = (t >> 16, o)
            o += SIZE[t >> 16]
        if o != stride:
            raise Bad("顶点格式对不上")
        v = np.frombuffer(d, np.uint8, vc * stride, at).reshape(vc, stride)
        at += vc * stride
        ic = (w2 & 0x0FFFFFFF) // (4 if wide else 2)
        ib = (w1 >> 8 | (w2 >> 28) << 24) if fl & 0x200 else w2 & 0x0FFFFFFF
        raw = d[at:at + ib]
        at += ib
        out.append({"v": v, "ch": ch, "i": sequence(raw, ic, wide) if fl & 0x200 else np.frombuffer(raw, "<u4" if wide else "<u2").astype(np.uint32)})
    return out


def field(b: dict, use: int, idx: int):
    """一个通道 → (类型, 数组)"""
    c = b["ch"].get((use, idx))
    if not c:
        return None, None
    t, o = c
    w = b["v"][:, o:o + SIZE[t]].copy()
    return t, w.view({1: "<f4", 2: "<f4", 3: "<f4", 4: "u1", 5: "u1", 6: "<i2", 7: "<i2", 9: "<i2", 10: "<i2", 15: "<f2", 16: "<f2"}[t])


def uv(b: dict, idx: int) -> np.ndarray | None:
    t, a = field(b, 3, idx)
    return None if t is None else a / 4096.0 if t == 6 else a.astype(float) if t in (1, 15) else None


class Stream:
    def __init__(self, b: bytes, at: int = 0):
        self.b, self.at = b, at

    def take(self, n: int) -> bytes:
        if self.at + n > len(self.b) or n < 0:
            raise Bad("文件比说的短")
        r = self.b[self.at:self.at + n]
        self.at += n
        return r

    def u32(self) -> int:
        return U.unpack(self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]


def vertices(s: Stream, word: int) -> list[dict]:
    if word >> 29 == 6:
        h = s.u32()
        b = s.take(h & 0x3FFFFFFF)
        d = zstandard.ZstdDecompressor().decompress(b, max_output_size=256 << 20) if b[:4] == b"\x28\xb5\x2f\xfd" else unoodle(b[4:], u32(b, 0))
        return buffers(d, word & 0x1FFFFFFF)
    if word >> 30:
        raise Bad("顶点压缩方式不认识")
    head = s.take(word)
    ta, n = u32(head, 16, 2)
    total = 0
    for i in range(n):
        vc, w1, w2, fl = u32(head, ta + 32 * i, 4)
        total += vc * (w1 & 255) + ((w1 >> 8 | (w2 >> 28) << 24) if fl & 0x200 else w2 & 0x0FFFFFFF)
    return buffers(head + s.take(total), word)


def elements(d: bytes, at: int = 0) -> list[tuple[int, int, int, int, int]]:
    """一块网格用到的：(材质, 顶点组, 从第几个索引, 几个三角形, 顶点起点)"""
    a, n = u32(d, at, 2)
    a2, n2 = u32(d, at + 16, 2)
    out = []
    for t, k in [(a, n)] + ([] if u32(d, at + 32) >> 31 else [(a2, n2)]):
        for i in range(k):
            m, v = struct.unpack_from("<QQ", d, t + 48 * i + 8)
            out.append((m, v, *u32(d, t + 48 * i + 36, 3)))
    return out


def model(b: bytes, lod: int = 0) -> dict:
    """一辆车的模型，只取一级精细度。parts = [(结点名, 是不是跟着骨头走的, 顶点组, 元素)]"""
    s = Stream(b)
    size, tc, _, _, word = (s.u32() for _ in range(5))
    if tc != 0xFFFFFFFF:
        raise Bad("这个模型自己带材质，不认识")
    vd = vertices(s, word)
    d = s.take(size)
    if size < 0x44:
        raise Bad("不是车辆模型")
    off, scale = np.frombuffer(d, "<f4", 3, 0x28).astype(float), np.frombuffer(d, "<f4", 3, 0x38).astype(float)
    nm = s.take(s.u32())
    (na, nc), (ia, _) = u32(nm, 0, 2), u32(nm, 16, 2)
    names = [""] * nc
    for i in range(nc):
        names[struct.unpack_from("<H", nm, ia + 2 * i)[0]] = cstr(nm, struct.unpack_from("<Q", nm, na + 8 * i)[0])
    la, ln = u32(d, 0, 2)
    parts, skins = [], []
    for k in range(ln):
        sc = s.take(struct.unpack_from("<Q", d, la + 16 * k)[0])
        ra, rn = u32(sc, 0, 2)
        skins.append(u32(sc, 20))
        for i in range(rn):
            ms, node = struct.unpack_from("<Q", sc, ra + 32 * i)[0], u32(sc, ra + 32 * i + 24)
            m = s.take(ms)
            if k == min(lod, ln - 1):
                parts.append((names[node], False, vd, elements(m)))
    if any(skins):
        sec = s.at
        var, total = s.u32(), s.u32()
        if var == 1:
            s.take(8)
            tc, _, _, word = (s.u32() for _ in range(4))
            sv = vertices(s, word)
            z = Stream(zlib.decompress(s.take(sec + 8 + total - s.at)))
            for k, n in enumerate(skins):
                nodes = [z.u32() for _ in range(n)]
                sizes = [z.u64() & 0x3FFFFFFF for _ in range(n)]
                for node, size in zip(nodes, sizes):
                    m = z.take(size)
                    if k == min(lod, ln - 1):
                        parts.append((names[node], True, sv, elements(m, 0x38)))
    return {"parts": parts, "off": off, "scale": scale, "lods": ln}


def position(b: dict, m: dict) -> np.ndarray:
    t, a = field(b, 0, 0)
    return a[:, :3] / 32767.0 * m["scale"] + m["off"] if t == 10 else a[:, :3].astype(float)


# ---------- 材质说明（二进制 BLK） ----------
def blk(raw: bytes, shared: tuple | None = None, top: bool = False) -> dict:
    """{名字, p: {参数}, b: [子块]}。shared = 压缩档案里公用的 (名字表, 带字典的解压器)；top = 只要最外层的参数（快得多）"""
    f = raw[0]
    pub: list[str] = []
    if f in (3, 4, 5):
        if not shared:
            raise Bad("这份说明要用公用名字表")
        pub = shared[0]
        if f > 3:
            raw = b"\1" + (shared[1] if f == 5 else zstandard.ZstdDecompressor()).decompressobj().decompress(raw[1:])
        f = 1
    if f == 2:
        raw = zstandard.ZstdDecompressor().decompress(raw[4:4 + int.from_bytes(raw[1:4], "little")], max_output_size=1 << 29)
        f = raw[0]
    if f not in (1, 6):
        raise Bad(f"材质说明的格式是 {f}，不认识")
    at = 1

    def var() -> int:
        nonlocal at
        r = k = 0
        while True:
            c = raw[at]
            at += 1
            r |= (c & 127) << k
            if c < 128:
                return r
            k += 7
    names: list[str] = []
    n = var()
    if n:
        size = var()
        names = [x.decode("utf-8", "replace") for x in raw[at:at + size].split(b"\0")[:n]]
        at += size
    bc, pc, cs = var(), var(), var()
    cx = raw[at:at + cs]
    at += cs
    table = raw[at:at + pc * 8]
    at += pc * 8

    def name(i: int) -> str:
        return pub[i] if i < len(pub) else names[i - len(pub)]

    def value(i: int):
        h, v = struct.unpack_from("<II", table, i * 8)
        t = h >> 24
        x = (name(v & 0x7FFFFFFF) if v >> 31 else cstr(cx, v)) if t == 1 else struct.unpack("<i", U.pack(v))[0] if t == 2 else struct.unpack("<f", U.pack(v))[0] if t == 3 else bool(v & 255) if t == 9 else struct.unpack_from("<%df" % (t - 2), cx, v) if t in (4, 5, 6) else None
        return name(h & 0xFFFFFF), x
    info, nxt = [], 0
    for _ in range(1 if top else bc):
        nid, p, c = var(), var(), var()
        first = var() if c else 0
        if f == 6:
            st = var() if p else 0
        else:
            st, nxt = nxt, nxt + p
        info.append((nid, st, p, first, c))

    def build(i: int) -> dict:
        nid, st, p, first, c = info[i]
        return {"name": name(nid - 1) if nid else "", "p": [value(k) for k in range(st, st + p)], "i": (first, c)}
    root = build(0)
    root["sub"] = lambda b: [build(k) for k in range(b["i"][0], b["i"][0] + b["i"][1])]
    return root


def cards(game: Path, which: str = "aces.vromfs.bin") -> tuple[bytes, dict, tuple | None]:
    """拆开游戏的车辆说明（aces.vromfs.bin）：(全部内容, {文件名: (从哪开始, 多长)}, 共用的词典)"""
    raw = (game / which).read_bytes()
    full, hw = u32(raw, 8, 2)
    at = 16 + (struct.unpack_from("<H", raw, 16)[0] if raw[:4] == b"VRFx" else 0)
    size = hw & 0x3FFFFFFF
    b = bytearray(raw[at:at + (size or full)])
    if size:
        key = [0xAA55AA55, 0xF00FF00F, 0xAA55AA55, 0x12481248]
        end = len(b) // 4 * 4
        for o, ks in ((0, key), (end - 16, key[::-1])):
            for k, x in enumerate(ks):
                struct.pack_into("<I", b, o + 4 * k, u32(b, o + 4 * k) ^ x)
        b = zstandard.ZstdDecompressor().decompress(bytes(b), max_output_size=full)
    b = bytes(b)
    (na, n), da = u32(b, 0, 2), u32(b, 16)
    files = {}
    for i in range(n):
        o = struct.unpack_from("<Q", b, na + 8 * i)[0]
        name = b[o:b.index(b"\0", o)]
        files[name.decode("utf-8", "replace").lower().replace("\\", "/")] = u32(b, da + 16 * i, 2)
    nm = next((v for k, v in files.items() if k.endswith("?nm")), None)
    shared = None
    if nm:
        x = b[nm[0]:nm[0] + nm[1]]
        d = files.get(x[8:40].hex() + ".dict")
        y = zstandard.ZstdDecompressor().decompressobj().decompress(x[40:])
        at2, vals = 0, []
        for _ in range(2):
            r = k = 0
            while True:
                c = y[at2]
                at2 += 1
                r |= (c & 127) << k
                if c < 128:
                    break
                k += 7
            vals.append(r)
        shared = ([t.decode("utf-8", "replace") for t in y[at2:at2 + vals[1]].split(b"\0")[:vals[0]]], zstandard.ZstdDecompressor(zstandard.ZstdCompressionDict(b[d[0]:d[0] + d[1]])) if d else zstandard.ZstdDecompressor())
    return b, files, shared


CARD = r"gamedata/(?:units/(?:tankmodels|ships)|flightmodels)/([\w.\-]+)\.blk"


def coats(game: Path, cars: set[str]) -> dict[str, dict]:
    """这几辆车的说明里和涂装有关的：{车: {"swap": {基础贴图: 这一型换成哪张}, "own": [官方范本给这辆车列的贴图], "more": 还有没有别的换法（坦克迷彩）}}"""
    b, files, shared = cards(game)
    out = {}
    for k, (o, size) in files.items():
        if (m := re.fullmatch(CARD, k)) and size and m[1] in cars:
            try:
                r, swap, own, more = blk(b[o:o + size], shared), {}, [], False
            except (Bad, IndexError, ValueError, struct.error, zstandard.ZstdError):
                continue
            kids = lambda x, n: [y for y in r["sub"](x) if y["name"] == n]  # noqa: B023, E731
            for x in kids(r, "default_skin"):
                for y in kids(x, "replace_tex"):
                    p = dict(y["p"])
                    if p.get("from") and p.get("to"):
                        swap[p["from"].rstrip("*").lower()] = p["to"].rstrip("*").lower()
                more = more or bool(kids(x, "set_tex"))
            for x in kids(r, "user_skin"):
                own += [str(v).rstrip("*").lower() for y in kids(x, "replace_tex") for n, v in y["p"] if n == "from"]
            out[m[1]] = {"swap": swap, "own": own, "more": more}
    return out


def units(game: Path) -> dict[str, str]:
    """每辆车用的是哪个模型：{车辆代号: 模型名}"""
    b, files, shared = cards(game)
    out = {}
    for k, (o, size) in files.items():
        m = re.fullmatch(CARD, k)
        if m and size:
            try:
                v = dict(blk(b[o:o + size], shared, True)["p"]).get("model")
            except (Bad, IndexError, ValueError, struct.error, zstandard.ZstdError):
                continue
            if isinstance(v, str):
                out[m.group(1)] = v.lower()
    return out


def descs(game: Path) -> list[Path]:
    """材质说明文件：补丁的先"""
    return [p for top in ("patch", "content.hq", "content", ".") for p in sorted((game / top).glob("**/res/dynModelDesc.bin") if top != "." else []) if p.is_file()]


def used_textures(p: Path) -> dict[str, list[str]]:
    """一份材质说明里：模型名 → 它用的贴图名"""
    root = blk(p.read_bytes())
    sub = root["sub"]
    return {b["name"]: [v.rstrip("*") for k in sub(b) if k["name"] == "tex" for _, v in k["p"] if isinstance(v, str)] for b in sub(root)}


def materials(p: Path, name: str) -> list[dict]:
    """一个模型的材质表：先是固定零件的（matR），后面是履带这类跟着骨头走的（matS）"""
    root = blk(p.read_bytes())
    sub = root["sub"]
    me = next((b for b in sub(root) if b["name"] == name), None)
    if me:
        kids = {b["name"]: b for b in sub(me)}
        tex = [v for _, v in kids["tex"]["p"] if isinstance(v, str)] if "tex" in kids else []
        out = []
        for k in ("matR", "matS"):
            for m in sub(kids[k]) if k in kids else []:
                q = dict(m["p"])
                out.append({"skin": k == "matS", "cls": q.get("cls") or "", "two": bool(q.get("two_sided")), "par": q.get("par") or "", "t": {i: tex[q[f"t{i}"]].rstrip("*") for i in range(10) if isinstance(q.get(f"t{i}"), int) and q[f"t{i}"] < len(tex)}})
        return out
    raise Bad(f"材质说明里没有 {name}")


# ---------- 原版贴图 ----------
def packs(game: Path):
    for d in ("content.hq", "content", "patch"):
        yield from (game / d).rglob("*.dxp.bin") if (game / d).is_dir() else ()


def dxp_names(p: Path) -> dict[str, tuple[bytes, int, int]]:
    """贴图包里有哪些：名字 → (32 字节的头, 数据在哪, 多大)。只读文件开头"""
    with open(p, "rb") as f:
        h = f.read(16)
        if len(h) < 16 or h[:4] != b"DxP2":
            return {}
        d = f.read(u32(h, 12))
    (na, n), ha, ra = u32(d, 0, 2), u32(d, 16), u32(d, 32)
    out = {}
    for i in range(n):
        head = d[ha + 32 * i:ha + 32 * i + 32]
        if u32(head, 4) or u32(head, 24):
            o, size = u32(d, ra + 24 * i + 12, 2)
            out[cstr(d, struct.unpack_from("<Q", d, na + 8 * i)[0])] = (head, o, size)
    return out


def texture(p: Path, head: bytes, at: int, size: int) -> bytes:
    """一张原版贴图 → 标准 dds（DXT1 / DXT5 / BC7 / ATI1 / ATI2）"""
    four, fl, w, h, levels, _, depth, bpp, _, sh, mem, packed = struct.unpack("<4sIHHBBHHBBII", head[4:])
    with open(p, "rb") as f:
        f.seek(at)
        d = f.read(size)
    how = fl >> 29
    if how == 3:
        d = unoodle(d, mem)
    elif how == 1:
        d = zstandard.ZstdDecompressor().decompress(d, max_output_size=mem)
    elif how == 4:
        d = zlib.decompress(d)
    elif how:
        raise Bad("贴图压缩方式不认识")
    if fl & (0x800 | 0x1000 | 0x20000 | 0x200000) or not sh & 15:
        raise Bad("不是普通的压缩贴图")
    n = 1 if fl & 0x6000 else levels
    sizes = [max(1, (max(1, w >> k) + 3) // 4) * max(1, (max(1, h >> k) + 3) // 4) << (sh & 15) for k in range(n)]
    if fl & 0x40000:                                    # 小图在前：倒过来
        o, parts = 0, []
        for z in reversed(sizes):
            parts.append(d[o:o + z])
            o += z
        d = b"".join(reversed(parts))
    d = d[:sum(sizes)]
    hd = b"DDS " + struct.pack("<7I", 124, 0xA1007, h, w, sizes[0], 0, n) + b"\0" * 44
    if four == b"BC7 ":
        return hd + struct.pack("<II4s5I", 32, 4, b"DX10", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0) + struct.pack("<5I", 98, 3, 0, 1, 0) + d
    return hd + struct.pack("<II4s5I", 32, 4, four, 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0) + d
