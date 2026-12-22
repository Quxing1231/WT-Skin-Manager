"""改图工作台的后端：一套涂装有哪些贴图、自动保存的工程、记住的部位、删进回收站。
写入只有三处：我的工程/、数据/我的部位.json、数据/记录.json 里的 made（哪几套是这里存出来的 → 只有这些才能换掉、删掉）。"""
from __future__ import annotations

import ctypes
import json
import re
import struct
import time
import zipfile
from pathlib import Path

import scan
from ops import Stop
from place import TOP, at

HERE = Path(__file__).resolve().parent
WORKS = TOP / "我的工程"
MYPARTS = at("我的部位.json")
BUILT = HERE / "改图/parts.json"
PLAN = "工程.json"


def read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp")
    t.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    t.replace(p)


def clean(name: str) -> str:
    name = str(name).strip().rstrip(". ")
    if not name or len(name) > 80 or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.startswith(".") or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        raise Stop('名字不能空着，80 个字以内，也不能有 \\ / : * ? " < > |')
    return name


# ---------- 以前那个「涂装编辑器」（只读，认得它的工程、部位框、导出记录） ----------
def old() -> Path | None:
    return next((p for p in (scan.USER / "Desktop/涂装/涂装编辑器", scan.USER / "Desktop/涂装编辑器") if (p / "app/server.py").is_file()), None)


def old_made() -> dict[str, str]:
    d = read(old() / "app/exported.json", {}) if old() else {}
    return d if isinstance(d, dict) else {p: "" for p in d}


# ---------- 贴图 ----------
def head(b: bytes, name: str) -> tuple[int, int, str] | None:
    """只看文件头：(宽, 高, 格式)"""
    if b[:4] == b"DDS " and len(b) >= 92:
        h, w = struct.unpack_from("<II", b, 12)
        cc = b[84:88]
        if cc == b"DX10" and len(b) >= 132:
            return w, h, {71: "DXT1", 72: "DXT1", 74: "DXT3", 77: "DXT5", 78: "DXT5", 98: "BC7", 99: "BC7"}.get(struct.unpack_from("<I", b, 128)[0], "?")
        return w, h, cc.decode("latin-1") if cc.strip(b"\0") else f"RGB{struct.unpack_from('<I', b, 88)[0]}"
    if name.lower().endswith(".tga") and len(b) > 18 and b[2] in (2, 10) and b[16] in (24, 32):
        return (*struct.unpack_from("<HH", b, 12), f"TGA{b[16]}")
    return None


def peek(s: dict, n: str) -> bytes:
    p = Path(s["path"])
    if s.get("kind") != "zip":
        with open(p / n, "rb") as f:
            return f.read(148)
    full = f"{s['from']}/{n}" if s.get("from") else n
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            with z.open(next(i for i in z.infolist() if i.filename.replace("\\", "/") == full)) as f:
                return f.read(148)
    return scan.read_in(p, full)[:148]


def textures(s: dict, car: str) -> list[dict]:
    """这套涂装里能改的贴图：[{file, from: [游戏里的贴图…], tag, w, h, fmt}]。car 的排在前面"""
    have, out = {n.lower(): n for n in s.get("files", {})}, {}
    blks = sorted(s.get("rules", {}), key=lambda b: b.rsplit(".", 1)[0].lower() != car.lower())
    for b in blks:
        st = {f.lower() for f in s.get("sets", {}).get(b, [])}
        for f, t in s["rules"][b]:
            n = have.get(t.lower())
            if not n or re.search(r"[\\/]", f) or not f.strip("*"):
                continue
            o = out.setdefault(n, {"file": n, "from": [], "tag": "set_tex" if f.lower() in st else "replace_tex"})
            if f not in o["from"]:
                o["from"].append(f)
    done = []
    for n, o in out.items():
        try:
            i = head(peek(s, n), n)
        except (OSError, KeyError, StopIteration, zipfile.BadZipFile, RuntimeError):
            i = None
        if i and i[2] != "?":
            done.append(o | {"w": i[0], "h": i[1], "fmt": i[2]})
    return done


# ---------- 部位 ----------
def parts() -> dict:
    mine = read(MYPARTS, None)
    if mine is None and old():
        mine = read(old() / "app/my_parts.json", [])    # 第一次：把以前调过的框带过来
    return {"built": read(BUILT, []), "mine": mine or []}


def save_parts(l) -> None:
    if not isinstance(l, list) or len(l) > 2000 or not all(isinstance(p, dict) and isinstance(p.get("pts"), list) and isinstance(p.get("vehicles"), list) and p.get("name") and p.get("tex") for p in l):
        raise Stop("部位的数据不对，没有存")
    write(MYPARTS, l)


# ---------- 工程 ----------
IMG = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp", b"GIF8": "image/gif", b"BM": "image/bmp"}


def kind(b: bytes) -> str:
    return next((v for k, v in IMG.items() if b.startswith(k)), "")


def where(name: str) -> Path:
    return WORKS / clean(name)


def pic_at(name: str, i: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]{4,16}", i or ""):
        raise Stop("图片的编号不对")
    return where(name) / f"图_{i}"


def save_pic(name: str, i: str, raw: bytes) -> None:
    p = pic_at(name, i)
    if not kind(raw[:8]):
        raise Stop("这不是图片")
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp")
    t.write_bytes(raw)
    t.replace(p)


def claim(name: str) -> str:
    """新的一份工程占个名字：同一套开了两个网页在改，第二个叫「…2」，不会互相盖掉"""
    name, k, n = clean(name)[:70].rstrip(". "), 2, ""
    WORKS.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            where(n or name).mkdir()
            return n or name
        except FileExistsError:
            if not any(where(n or name).iterdir()):     # 占了名字、一张图都没交就关掉的
                return n or name
            n, k = f"{name}{k}", k + 1


def save(d: dict, base: dict | None) -> str:
    """base：book 里的那一套。图片要先交好"""
    name = clean(d.get("name", ""))
    if not base or not isinstance(d.get("tex"), dict) or not isinstance(d.get("stick"), dict):
        raise Stop("工程的数据不完整，没有存")
    pics = d.get("images") if isinstance(d.get("images"), dict) else {}
    lost = [i for i in pics if not pic_at(name, i).is_file()]
    if lost:
        return "|".join(["少图", *lost])                # 网页补交这几张再存一次
    keep = {k: d.get(k) for k in ("car", "tex", "stick", "images", "saved")}
    write(where(name) / PLAN, {"v": 2, "name": name, "base": {"path": base["path"], "from": base.get("from", ""), "dir": base["dir"]}, "t": int(time.time()), **keep})
    return ""


def listing(cn: dict[str, str]) -> list[dict]:
    out = []
    for p in WORKS.glob(f"*/{PLAN}") if WORKS.is_dir() else []:
        d = read(p, None)
        if isinstance(d, dict) and isinstance(d.get("base"), dict):
            n = sum(len(t.get("layers", [])) for t in d["tex"].values()) + len(d["stick"].get("list", []))
            out.append({"name": p.parent.name, "t": int(p.stat().st_mtime), "car": d.get("car", ""), "cn": cn.get(str(d.get("car", "")).lower(), "") or d.get("car", ""), "dir": d["base"].get("dir", ""), "saved": d.get("saved") or "", "n": n})
    for p in (old() / "我的工程").glob("*.json") if old() else []:
        if (WORKS / p.stem / PLAN).is_file():
            continue                                    # 已经接过来改过了
        with p.open("rb") as f:
            m = re.search(r'"skin":\s*("(?:[^"\\]|\\.)*")', f.read(4096).decode("utf-8", "ignore"))
        if m:
            at = json.loads(m[1]).split("|")[-1]
            out.append({"name": p.stem, "t": int(p.stat().st_mtime), "car": "", "cn": "", "dir": at.rsplit("/", 1)[-1], "saved": "", "n": 0, "old": True})
    return sorted(out, key=lambda w: -w["t"])


def find_base(b: dict, book: dict[str, dict]) -> str:
    """工程记着的底子现在是哪一套：原来的地方 → 同名的（换版时被收起来了）"""
    fr, low = b.get("from", ""), str(b.get("dir", "")).lower()
    ks = [k for k, o in book.items() if str(o.get("path", "")).lower() == str(b.get("path", "")).lower() and o.get("from", "") == fr]
    ks = ks or [k for k, o in book.items() if str(o.get("dir", "")).lower() == low or str(o.get("dir", "")).lower().startswith(low + "（")]
    return ks[0] if ks else ""


def load(name: str, book: dict[str, dict], g: Path | None, from_old: bool = False) -> dict:
    if not from_old:
        d = read(where(name) / PLAN, None)
        if not isinstance(d, dict):
            raise Stop("没有找到这份没做完的")
    else:
        d = read(old() / "我的工程" / f"{clean(name)}.json", None) if old() else None
        if not isinstance(d, dict):
            raise Stop("没有找到这份没做完的")
        root, _, rel = str(d.get("skin", "")).partition("|")
        top = g / "UserSkins" if root == "游戏" and g else old().parent
        d["base"] = {"path": str((top / rel).resolve()), "from": "", "dir": rel.rsplit("/", 1)[-1]}
    d["id"] = find_base(d["base"], book)
    if not d["id"]:
        raise Stop(f"这一份是在「{d['base'].get('dir')}」上改的，那套涂装已经找不到了。放回桌面或者游戏里再打开")
    return d


def tidy(name: str) -> None:
    """工程里不再用到、又放了很久的图清掉（撤销过的图先留着）"""
    d = read(where(name) / PLAN, None)
    if isinstance(d, dict):
        for p in where(name).glob("图_*"):
            if p.name[2:] not in (d.get("images") or {}) and time.time() - p.stat().st_mtime > 7 * 86400:
                p.unlink(missing_ok=True)


# ---------- 删 ----------
def recycle(path: Path) -> bool:
    """移到回收站。放不进回收站时 Windows 会自己弹窗问"""
    class Op(ctypes.Structure):
        if struct.calcsize("P") == 4:
            _pack_ = 1
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", ctypes.c_uint), ("src", ctypes.c_void_p), ("dst", ctypes.c_void_p), ("flags", ctypes.c_ushort), ("aborted", ctypes.c_int), ("names", ctypes.c_void_p), ("title", ctypes.c_void_p)]
    src = ctypes.create_unicode_buffer(str(path) + "\0")
    op = Op(None, 3, ctypes.cast(src, ctypes.c_void_p), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, 0, None, None)
    ctypes.windll.ole32.CoInitialize(None)
    try:
        code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    finally:
        ctypes.windll.ole32.CoUninitialize()
    return code == 0 and not op.aborted and not path.exists()


def forget_tmp() -> None:
    """上次没写完的临时文件（是自己建的）"""
    for p in WORKS.glob("*/*.tmp") if WORKS.is_dir() else []:
        p.unlink(missing_ok=True)


