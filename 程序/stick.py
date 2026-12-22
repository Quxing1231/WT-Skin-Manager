"""把网页烘焙好的「贴纸层」压进贴图，出一套新的涂装。原来那套只读；没画到的地方逐字节不动（格式能照旧的时候）。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import scan
from ops import Stop, home
from place import TOP, at

HERE = Path(__file__).resolve().parent
TEXCONV = next((p for p in (HERE / "bin/texconv.exe", TOP.parent / "给AI用/涂装制作/bin/texconv.exe") if p.is_file()), HERE / "bin/texconv.exe")
BLOCK = {b"DXT1": ("BC1_UNORM", 8), b"DXT3": ("BC2_UNORM", 16), b"DXT5": ("BC3_UNORM", 16)}


def texconv(src: Path, out: Path, *args: str) -> Path:
    if not TEXCONV.is_file():
        raise Stop("少了 bin\\texconv.exe，做不成贴图。把涂装管家整个文件夹重新复制一份")
    out.mkdir(exist_ok=True)
    r = subprocess.run([str(TEXCONV), "-nologo", "-y", "--ignore-srgb", "--tga-zero-alpha", "-sepalpha", "-o", str(out), *args, "--", str(src)], capture_output=True, text=True, errors="replace", creationflags=0x08004000)
    f = next(out.glob(src.stem + ".*"), None)
    if not f:
        raise Stop(f"{src.name} 处理不了：{(r.stdout + r.stderr).strip()[-200:]}")
    return f


def read_tga(b: bytes) -> np.ndarray:
    """不压缩的 24 / 32 位 TGA → 高×宽×4（RGBA，从上往下）"""
    n, kind, w, h, bits, d = b[0], b[2], *struct.unpack_from("<2H", b, 12), b[16], b[17]
    if kind != 2 or bits not in (24, 32):
        raise Stop("贴图的格式认不得")
    a = np.frombuffer(b, np.uint8, w * h * bits // 8, 18 + n).reshape(h, w, bits // 8)
    o = np.full((h, w, 4), 255, np.uint8)
    o[..., :3] = a[..., 2::-1]
    if bits == 32:
        o[..., 3] = a[..., 3]
    return o if d & 32 else o[::-1]


def write_tga(a: np.ndarray, down: bool = False) -> bytes:
    """down：从上往下存（快一点，中间文件用）；平时按游戏模板的习惯从下往上"""
    h, w = a.shape[:2]
    o = np.empty_like(a)
    for i, k in enumerate((2, 1, 0, 3)):
        o[..., i] = a[..., k]
    return struct.pack("<3B5x4H2B", 0, 0, 2, 0, 0, w, h, 32, 40 if down else 8) + (o if down else o[::-1]).tobytes()


def decode(b: bytes, name: str, w: int, h: int, t: Path) -> np.ndarray:
    """贴图 → 像素，顺便放大到 w × h"""
    f = t / f"in{Path(name).suffix.lower() if b[:4] != b'DDS ' else '.dds'}"
    f.write_bytes(b)
    return read_tga(texconv(f, t / "a", "-m", "1", "-ft", "tga", "-f", "R8G8B8A8_UNORM", "-w", str(w), "-h", str(h), "-if", "CUBIC").read_bytes())


def feel(px: np.ndarray, lay: dict) -> np.ndarray:
    """质感层叠到 _n 贴图上：R 光滑、B 金属换成贴纸的；凹凸（G、A）按压平的程度拉回 127。返回动过哪些像素。
    只压平（flat）的贴纸透明度是 0、第三个通道有值：光滑、金属照原来的，只动凹凸"""
    x, y, w, h = (lay[k] for k in "xywh")
    o = np.frombuffer(lay["px"], np.uint8).reshape(h, w, 4).astype(np.uint16)
    v = px[y:y + h, x:x + w]
    a, f = 255 - o[..., 3], o[..., 2]
    for to, fr in ((0, 0), (2, 1)):
        v[..., to] = np.minimum(o[..., fr] + (v[..., to] * a + 127) // 255, 255)
    for k in (1, 3):
        v[..., k] = (v[..., k] * (255 - f) + 127 * f + 127) // 255
    on = np.zeros(px.shape[:2], bool)
    on[y:y + h, x:x + w] = (o[..., 3] > 0) | (f > 0)
    return on


def mix(px: np.ndarray, lay: dict, cover: str) -> np.ndarray:
    """把贴纸层（颜色已经乘过透明度）叠上去，返回动过哪些像素。cover：透明通道怎么办 —— own 用自己的颜色（清成 0）、set（255）、keep 不动"""
    x, y, w, h = (lay[k] for k in "xywh")
    src = np.frombuffer(lay["px"], np.uint8).reshape(h, w, 4)
    on = np.zeros(px.shape[:2], bool)
    for i in range(0, h, 512):                          # 一条一条来：8192 的一次算完要两个多 GB 内存
        o = src[i:i + 512].astype(np.uint16)
        v = px[y + i:y + i + len(o), x:x + w]
        a, k = o[..., 3], 255 - o[..., 3:4]
        v[..., :3] = np.minimum(o[..., :3] + (v[..., :3] * k + 127) // 255, 255)
        if cover == "own":
            v[..., 3] = (v[..., 3] * (255 - a) + 127) // 255
        elif cover == "set":
            v[..., 3] = v[..., 3] + ((255 - v[..., 3]) * a + 127) // 255
        on[y + i:y + i + len(o), x:x + w] = a > 0
    return on


def levels(w: int, h: int) -> int:
    return max(w, h).bit_length()


def encode(px: np.ndarray, old: bytes, on: np.ndarray, t: Path, alpha: bool) -> bytes:
    """像素 → dds。原来就是同样大小的 DXT，就只把画到的方块（和各级小图里对应的方块）换进原文件"""
    h, w = px.shape[:2]
    four = old[84:88] if old[:4] == b"DDS " else b""
    H, W, n = (struct.unpack_from("<I", old, k)[0] for k in (12, 16, 28)) if four else (0, 0, 0)
    n, (fmt, bs) = max(1, n), BLOCK.get(four, BLOCK[b"DXT5"])
    keep = four in BLOCK and (W, H) == (w, h) and not (four == b"DXT1" and alpha)
    if not keep:
        (fmt, bs), n = BLOCK[b"DXT5"], levels(w, h)
    f = t / "out.tga"
    f.write_bytes(write_tga(px, True))
    new = bytearray(texconv(f, t / "b", "-m", str(n), "-ft", "dds", "-f", fmt, "-dx9", "-if", "BOX").read_bytes())
    if not keep or len(new) != len(old):
        return bytes(new)
    out, at = bytearray(old), 128
    for lv in range(n):
        lw, lh = max(1, w >> lv), max(1, h >> lv)
        bw, bh, s = (lw + 3) // 4, (lh + 3) // 4, 4 << lv
        pad = np.zeros((bh * s, bw * s), bool)
        c = on[:bh * s, :bw * s]
        pad[:c.shape[0], :c.shape[1]] = c
        hit = np.nonzero(pad.reshape(bh, s, bw, s).any((1, 3)).ravel())[0]
        a, b = (np.frombuffer(z, np.uint8, bw * bh * bs, at).reshape(-1, bs) for z in (out, new))
        a[hit] = b[hit]
        at += bw * bh * bs
        del a, b
    return bytes(out)


def files(s: dict) -> list[str]:
    return list(s["files"])


def take(s: dict, n: str) -> bytes:
    p = Path(s["path"])
    return scan.read_in(p, f"{s['from']}/{n}" if s.get("from") else n) if s.get("kind") == "zip" else (p / n).read_bytes()


def hits(frm: str, tex: str) -> bool:
    f = frm.lower()
    return bool(f.strip("*")) and tex.lower() == f.rstrip("*")


def next_name(name: str, taken) -> str:
    """BMPT72_Plana_v7_Stage → BMPT72_Plana_v8；没有版本号的 → 名字_v2"""
    two = re.fullmatch(r"(.+?)\s*\((\d+)\)\s*", name)     # 歼16 (2)：Windows 复制出来的第二份
    if two and not re.search(r"v\d+", two[1], re.I):
        name = f"{two[1]}_v{two[2]}"
    b = re.sub(r"[ _\-]*v\d+(?:\.\d+)*(?:[ _\-].*)?$", "", name, flags=re.I) or name
    m = re.search(r"v(\d+)", name[len(b):], re.I)
    n = int(m[1]) + 1 if m else 2
    while taken(f"{b}_v{n}"):
        n += 1
    return f"{b}_v{n}"


def fresh_name(s: dict, taken) -> str:
    """新的一套建议叫什么。空模板（template_车名）→ 车名_v1"""
    d = s["dir"].replace("\\", "/").rsplit("/", 1)[-1]
    if d.lower().startswith("template_"):
        d, n = d[9:], 1
        while taken(f"{d}_v{n}"):
            n += 1
        return f"{d}_v{n}"
    return next_name(d, taken)


# ---------- 记下贴了什么，下次能接着改 ----------
MEMO = at("贴图记录")


def memo_dir(name: str) -> Path:
    return MEMO / hashlib.sha1(name.lower().encode()).hexdigest()[:16]


def remember(name: str, base: dict, car: str, rec: dict, pics: dict[int, bytes]) -> None:
    """新的一套叫 name，是在 base 上贴的。图和摆法存一份"""
    d = memo_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    for n, b in pics.items():
        (d / f"{n}.png").write_bytes(b)
    (d / "贴图.json").write_text(json.dumps({"name": name, "base": base["path"], "from": base.get("from", ""), "dir": base["dir"], "car": car, **rec}, ensure_ascii=False), encoding="utf-8")


def recall(name: str) -> dict | None:
    try:
        r = json.loads((memo_dir(name) / "贴图.json").read_text(encoding="utf-8"))
        return r if isinstance(r.get("list"), list) and all((memo_dir(name) / f"{int(x['n'])}.png").is_file() for x in r["list"]) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def build(s: dict, car: str, out: Path, lays: list[dict], original, uses=None) -> dict:
    """s 这套涂装 + 贴纸层 → 新文件夹 out。lays：[{t 游戏里的贴图名, x y w h W H, masked, px 字节}]；original(贴图名) → 原版 dds；
    uses(车, 贴图名) → 那辆车用不用这张（一套管好几辆车时，新换的贴图要不要也写给它；不给就只写 car 这一辆）"""
    if not re.fullmatch(r"[^<>:\"/\\|?*\x00-\x1f]{1,80}", out.name) or out.name[-1] in ". ":
        raise Stop(f"文件夹不能叫这个名字：{out.name}")
    if out.exists():
        raise Stop(f"已经有一个叫 {out.name} 的了，换个名字，不会覆盖")
    if not lays:
        raise Stop("贴纸都没有落在车上，没有东西可以存")
    for y in lays:
        if not (0 <= y["x"] and 0 <= y["y"] and 0 < y["w"] and 0 < y["h"] and y["x"] + y["w"] <= y["W"] <= 8192 and y["y"] + y["h"] <= y["H"] <= 8192 and len(y["px"]) == y["w"] * y["h"] * 4):
            raise Stop("贴图的数据不完整，再存一次")
    have = {n.lower(): n for n in files(s)}
    blk = next((n for n in have.values() if n.lower() == car.lower() + ".blk"), None)
    if not blk:
        raise Stop(f"这套涂装里没有 {car}.blk")
    txt = take(s, blk).decode("utf-8", "replace")
    if scan.baked(txt):                                 # 套着别的涂装生成的模板：地址是那套涂装的，对不上，拿掉
        txt = re.sub(r"\b(?:replace_tex|set_tex)\s*\{[^}]*(?:UserSkins[\\/]|@0x[0-9A-Fa-f]{6})[^}]*\}\s*", "", txt)
    rs, st = scan.rules(txt), scan.sets(txt)
    tmp = out.with_name(f".{out.name}.正在做")
    if tmp.exists():
        shutil.rmtree(tmp)                              # 上次没做完剩下的，是自己建的
    res = {"改了": [], "新加": []}
    try:
        tmp.mkdir(parents=True)
        for n in have.values():
            (tmp / n).write_bytes(take(s, n))
        jobs, more = [], []
        for y in lays:
            if y.get("file"):                           # 车上看不到的贴图（导弹那些）：网页直接说是哪个文件
                name = have.get(y["file"].lower())
                if not name:
                    raise Stop(f"这套涂装里没有 {y['file']}")
                jobs.append((y, name, (tmp / name).read_bytes(), y.get("cover") or "keep"))
                res["改了"].append(name)
                continue
            mine_ = [t for f, t in rs if hits(f, y["t"])]    # 同一张写了两条、前一条的文件没带上：用后面那条（和看车网页一致）
            to = next((t for t in mine_ if t.lower() in have), mine_[0] if mine_ else "")
            name, mine = have.get(to.lower(), ""), True
            if name:
                old = (tmp / name).read_bytes()
            else:
                old, name, mine = original(y["t"]), (to if re.fullmatch(r"[^<>:\"/\\|?*]+\.dds", to, re.I) else f"{y['t']}.dds"), False
                if not old:
                    raise Stop(f"没有取到原版贴图 {y['t']}")
                if not to or to != name:
                    more.append((y["t"], f'\n\nreplace_tex{{\n  from:t="{y["t"]}*"\n  to:t="{name}"\n}}\n'))
                    txt = txt.rstrip() + more[-1][1]
                have[name.lower()] = name
            jobs.append((y, name, old, "feel" if y.get("feel") else y["cover"] if y.get("cover") else "keep" if not y.get("masked") else "set" if mine and any(hits(f, y["t"]) for f in st) else "own"))
            res["改了" if mine else "新加"].append(name)

        def one(j: tuple) -> None:
            y, name, old, by = j
            t = Path(tempfile.mkdtemp())
            try:
                px = decode(old, name, y["W"], y["H"], t).copy()
                on = feel(px, y) if by == "feel" else mix(px, y, by)
                (tmp / name).write_bytes(write_tga(px) if name.lower().endswith(".tga") else encode(px, old, on, t, by not in ("keep", "feel")))
            finally:
                shutil.rmtree(t, ignore_errors=True)
        if len({j[1].lower() for j in jobs}) < len(jobs):
            raise Stop("同一张贴图交了两次，再存一次")
        with ThreadPoolExecutor(1 if any(max(y["W"], y["H"]) > 4096 for y in lays) else 2) as ex:      # 一张 4096 的要几百 MB 内存，不多开
            list(ex.map(one, jobs))
        (tmp / blk).write_text(txt, encoding="utf-8", newline="\n")
        for n in [n for n in have.values() if more and uses and n.lower().endswith(".blk") and n != blk]:      # 一套管好几国的：用着同一批贴图的那几份也加上，不然只有这一国看得见
            o = (tmp / n).read_bytes()
            r = scan.rules(o.decode("utf-8", "replace"))
            if {b.lower() for _, b in r} & {b.lower() for _, b in rs} and (add := [w for t, w in more if not any(hits(a, t) for a, _ in r) and uses(n[:-4], t)]):
                (tmp / n).write_bytes(o.rstrip() + "".join(add).encode())      # 只在后面接，原来的字节不动（别人写的可能不是 UTF-8）
        tmp.rename(out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)          # 只清自己刚建的
        raise
    return res
