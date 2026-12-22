"""涂装管家：只读的部分。认出 War Thunder 的 UserSkins、下载区、桌面上哪些文件夹 / 压缩包是涂装，给哪几辆车，哪一版装着，游戏里正用着哪套，有没有装错。
这里不写任何涂装文件；只在自己旁边存一份校验值缓存，免得几十个 16 MB 的贴图每次打开都重读。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path

from place import TOP, at

HERE = Path(__file__).resolve().parent
USER = Path(os.environ.get("USERPROFILE") or Path.home())
TEX = (".dds", ".tga", ".png", ".jpg")
STEAM = [Path("C:/Program Files (x86)/Steam"), Path("C:/Program Files/Steam"), Path("D:/Steam"), Path("D:/SteamLibrary"), Path("E:/SteamLibrary")]
OFF = "涂装管家_收起来的"
DEPTH = 5                                               # 桌面 / 下载往下找几层解开的涂装文件夹
SKIP = {"node_modules", "appdata", "$recycle.bin", "warthundercdk", "__pycache__", OFF}
PRIVATE = re.compile(r"勿看|别看|不要看|不许看|不准看|禁止查看|隐私|私密|private", re.I)                 # 你写着「AI 勿看」「私密」的文件夹：整个不进去


# ---------- 车名、游戏在哪、游戏里选着哪套 ----------
_cn: list = []


def names() -> dict[str, str]:
    """车辆代号 → 中文名（旁边有地图管家就用它的型号表，那份能更新；没有就用自己带的 车名.json；都没有就空）。
    型号表跟不上游戏更新（12-21 的 F-35、歼-35 就不在 12-13 那份里）：看过车以后，游戏自己的车辆表记在
    预览/外形缓存/模型在哪.json，里面有的车也算认识（没有中文名就空着），不再报「游戏里没有这辆车」"""
    srcs = [p for p in (TOP.parent / "地图管家/型号表.json", HERE / "车名.json") if p.is_file()] + [HERE / "预览/外形缓存/模型在哪.json"]
    stamp = [(str(p), p.stat().st_mtime) for p in srcs if p.is_file()]
    if _cn and _cn[0] == stamp:
        return dict(_cn[1])
    cn: dict[str, str] = {}
    for p in srcs[:-1]:
        try:
            t = json.loads(p.read_text(encoding="utf-8")).get("cn", "")
            cn = dict(t) if isinstance(t, dict) else {a: b.lstrip("\u2417") for a, _, b in (x.partition("\t") for x in t.split("\n")) if b}
            break                                       # 第一份读得出来就用它；坏了才用下一份
        except (OSError, ValueError, AttributeError):
            pass
    try:
        for c in json.loads(srcs[-1].read_text(encoding="utf-8")).get("cars", {}):
            cn.setdefault(c.lower(), "")
    except (OSError, ValueError, AttributeError):
        pass
    _cn[:] = [stamp, cn]
    return dict(cn)


def game() -> Path | None:
    """War Thunder 装在哪：Steam 各个库里找；官网启动器默认装在 %LOCALAPPDATA%\\WarThunder"""
    libs = []
    for s in STEAM:
        libs.append(s)
        v = s / "steamapps/libraryfolders.vdf"
        if v.is_file():
            libs += [Path(x.replace("\\\\", "\\")) for x in re.findall(r'"path"\s+"([^"]+)"', v.read_text(encoding="utf-8", errors="replace"))]
    for p in [s / "steamapps/common/War Thunder" for s in libs] + [USER / "AppData/Local/WarThunder"]:
        if (p / "aces.vromfs.bin").is_file() or (p / "UserSkins").is_dir():
            return p
    return None


def chosen() -> dict[str, str]:
    """游戏存档里每辆车现在选的是哪套用户涂装：{车辆代号: 文件夹名}。只读，读不到就空"""
    for doc in (USER / "Documents", USER / "OneDrive/Documents", USER / "OneDrive/文档"):
        f = doc / "My Games/WarThunder/Saves/last/production/global.blk"
        try:
            m = re.search(r"(?m)^\s*userSkins\s*\{([^}]*)\}", f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if m:
            return {a.lower(): b for a, b in re.findall(r'"?([^\s:"]+)"?\s*:\s*t\s*=\s*"([^"]*)"', m.group(1)) if b}
    return {}


# ---------- .blk ----------
def rules(blk: str) -> list[tuple[str, str]]:
    """.blk 里每条换贴图的规矩：(游戏里的贴图 from, 用哪张 to)"""
    out = []
    for body in re.findall(r"\b(?:replace_tex|set_tex)\s*\{([^}]*)\}", blk):
        g = {k: v for k, v in re.findall(r'\b(from|to)\s*:\s*t\s*=\s*"([^"]*)"', body)}
        if g.get("to"):
            out.append((g.get("from", ""), g["to"]))
    return out


def sets(blk: str) -> list[str]:
    """用 set_tex（迷彩那一层）换的是哪几张"""
    return [m[1] for b in re.findall(r"\bset_tex\s*\{([^}]*)\}", blk) if (m := re.search(r'\bfrom\s*:\s*t\s*=\s*"([^"]*)"', b))]


def baked(blk: str) -> bool:
    """套着别的涂装时点了「创建涂装范本」：from 写成了那套涂装在硬盘上的地址，换一次开机就对不上了"""
    return any(re.search(r"UserSkins[\\/]|@0x[0-9A-Fa-f]{6,}", a) for a, _ in rules(blk))


def rank(car: str, frm: str) -> int:
    """哪张贴图最能代表这套涂装（数字小的先）：机身 / 车体 → 炮塔 → 别的 → 迷彩花纹 → 履带、座舱、挂架这些"""
    f = frm.lower()
    short = re.sub(r"^(?:us|ussr|germ|uk|jp|cn|it|fr|sw|il)_", "", car.lower())
    if re.search(r"_n\*?$|_n[_.]|_ao|_mask|_dmg", f):
        return 9
    if re.search(r"track|cockpit|interior|glass|pylon|launcher|missile|tank_iaf|drop_tank|fuel_tank|gun_pod|flame|wheel", f):
        return 6
    if "camo" in f and not f.startswith(short):
        return 5
    if re.fullmatch(re.escape(car.lower()) + r"(?:_c)?\*?|" + re.escape(short) + r"(?:_c)?\*?", f):
        return 0
    if re.search(r"body|fuselage|hull|corpus", f):
        return 1
    if re.search(r"turret|tower|wing", f):
        return 2
    return 3 if f.startswith(short[:5]) else 4


_stock: list = []


def stock() -> set[str]:
    """游戏自带的贴图名（小写，不带 $hq）。看过车以后记在 预览/外形缓存/贴图在哪.json；没有就是空的。
    .blk 里 to 写的是游戏自带的另一张（迷彩 uk_camo_…、通用的 empty_glass、star……），文件夹里本来就不用有"""
    f = HERE / "预览/外形缓存/贴图在哪.json"
    try:
        t = f.stat().st_mtime
        if not _stock or _stock[0] != t:
            _stock[:] = [t, {k.split("$")[0].lower() for k in json.loads(f.read_text(encoding="utf-8")).get("tex", {})}]
        return _stock[1]
    except (OSError, ValueError, AttributeError):
        return set()


def describe(blks: dict[str, str], have: dict[str, int], cn: dict[str, str]) -> dict:
    """一套涂装（第一层的 .blk 文字 + 文件名和大小）→ 给哪几辆车、缺哪些贴图、预览用哪几张"""
    low = {k.lower(): k for k in have}
    stem: dict[str, list[str]] = {}
    for k in have:
        if k.lower().endswith(TEX):
            stem.setdefault(k.lower().rsplit(".", 1)[0], []).append(k)
    miss, near, pics, seen = [], {}, [], set()
    for b, txt in blks.items():
        car = b.rsplit(".", 1)[0]
        for f, t in rules(txt):
            if t.lower() in low:
                if t.lower() not in seen and rank(car, f) < 9:
                    seen.add(t.lower())
                    pics.append((rank(car, f), -have[low[t.lower()]], low[t.lower()]))
            elif t not in miss and not ((n := re.sub(r"\.\w{2,4}$", "", t.rstrip("*")).lower()) != f.rstrip("*").lower() and n in stock()):
                miss.append(t)
                alt = stem.get(re.sub(r"\.\w{2,4}$", "", t.lower()), [])
                if len(alt) == 1:                       # 只差后缀：f_15a_n.dda ↔ f_15a_n.dds
                    near[t] = alt[0]
    cars = sorted(b.rsplit(".", 1)[0] for b in blks)
    return {"cars": [{"id": c, "cn": cn.get(c.lower(), "")} for c in cars], "size": sum(have.values()), "n": len(have), "miss": [m for m in miss if m not in near], "near": near,
            "unknown": [c for c in cars if cn and c.lower() not in cn], "baked": any(baked(t) for t in blks.values()), "tex": [p for _, _, p in sorted(pics)[:8]], "rules": {b: rules(t) for b, t in blks.items()}, "sets": {b: sets(t) for b, t in blks.items()}}


_blk: dict[str, tuple] = {}


def blk_text(p: Path, st: os.stat_result) -> str:
    """.blk 的文字；不是换贴图的（地图、按键设置这些，可能很大）只记一个空的，不留着、也不重读"""
    k = (st.st_mtime_ns, st.st_size)
    if _blk.get(str(p), (None,))[0] != k:
        try:
            t = p.read_bytes()[:400_000].decode("utf-8", "replace")
        except OSError:
            return ""
        _blk[str(p)] = (k, t if rules(t) else "")
    return _blk[str(p)][1]


def folder(d: Path, cn: dict[str, str]) -> dict | None:
    """一个文件夹第一层就有换贴图的 .blk → 是一套涂装；不是就返回 None"""
    try:
        fs = {x.name: x.stat() for x in d.iterdir() if x.is_file()}
    except OSError:
        return None
    blks = {n: t for n in fs if n.lower().endswith(".blk") for t in [blk_text(d / n, fs[n])] if t}
    if not blks:
        return None
    r = describe(blks, {n: s.st_size for n, s in fs.items() if n not in blks}, cn)
    r["size"] = sum(s.st_size for s in fs.values())
    # 复制文件夹会改文件夹的时间，贴图自己的时间不变：看最新的那个文件
    return r | {"path": str(d), "t": max(s.st_mtime for s in fs.values()), "born": getattr(d.stat(), "st_birthtime", 0.0), "files": {n: [s.st_size, s.st_mtime_ns] for n, s in fs.items()}}


# ---------- 同一套的不同版本 ----------
def base(name: str) -> str:
    """BMPT72_Plana_v3_Duo、BMPT72_Plana_v4_Light、BMPT72_Plana (2) → 都是 bmpt72_plana"""
    s = name.lower().replace("+", " ")
    s = re.sub(r"\s*\(\d+\)\s*$", "", s)
    m = re.match(r"^(.+?)[\s_\-.]*(?:(?:\b|_)v(?:er)?|版本?|第)\s*\.?\d+", s)
    s = m.group(1) if m else re.sub(r"[\s_\-]*(?:[248]k|final|new|新|旧|old)$", "", s)
    return re.sub(r"[\s_\-.]+", "_", s).strip("_") or name.lower()


def version(name: str) -> tuple[int, ...]:
    m = re.search(r"(?:(?:\b|_)v(?:er)?|第)\s*\.?(\d+(?:\.\d+)*)", name.lower()) or re.search(r"\((\d+)\)\s*$", name)
    return tuple(int(x) for x in m.group(1).split(".")) if m else (1,)


def when(s: dict) -> tuple[float, float]:
    """哪一版新：先看里面最新的文件，一样就看文件夹什么时候建的（新版常常是把旧版整个复制过来再改一张）"""
    return s["t"], s.get("born", 0.0)


def same_line(a: dict, b: dict) -> bool:
    """同一套涂装的两个版本：名字去掉版本尾巴一样，而且至少有一辆车是共同的"""
    return a["base"] == b["base"] and bool({c["id"].lower() for c in a["cars"]} & {c["id"].lower() for c in b["cars"]})


# ---------- 校验值 ----------
_crc: dict[str, tuple] = {}
_dirty = [False, None]


def _cache() -> Path:
    return at("校验值缓存.json")


def crc_load() -> None:
    if _dirty[1] == _cache():
        return
    _dirty[1] = _cache()
    try:
        for k, v in json.loads(_cache().read_text(encoding="utf-8")).items():
            _crc.setdefault(k, (int(v[0]), int(v[1]), int(v[2])))
    except (OSError, ValueError, TypeError, IndexError, AttributeError):
        pass


def crc_save() -> None:
    if not _dirty[0]:
        return
    _dirty[0] = False
    try:
        t = _cache().with_suffix(".tmp")
        t.write_text(json.dumps({k: list(v) for k, v in _crc.items() if Path(k).exists()}), encoding="utf-8")
        t.replace(_cache())
    except OSError:
        pass


def crc(p: Path) -> int:
    crc_load()
    st = p.stat()
    c = _crc.get(str(p))
    if not c or c[:2] != (st.st_mtime_ns, st.st_size):
        v = 0
        with open(p, "rb") as h:
            for b in iter(lambda: h.read(1 << 20), b""):
                v = zlib.crc32(b, v)
        c = _crc[str(p)] = (st.st_mtime_ns, st.st_size, v)
        _dirty[0] = True
    return c[2]


PARTS = ((r"track", "履带"), (r"cockpit|interior|glass|gauge|_seat_|gunsight|_hud_", "座舱"), (r"drop_tank|fuel_tank|gal_", "副油箱"), (r"pylon|launcher|adapter|rack", "挂架"), (r"missile|bomb|rocket|^su_r_|^su_9m|^ch_pl|^us_aim|^us_agm", "导弹 / 炸弹"), (r"camo", "迷彩花纹"), (r"armor|era|bags|skirt", "附加装甲"),
         (r"turret|tower", "炮塔"), (r"gun|barrel|cannon", "炮"), (r"wheel|chassis|suspension", "轮子"), (r"wing", "机翼"), (r"fuselage", "机身"), (r"body|hull|corpus", "车身"))


def part(car: str, frm: str, to: str) -> str:
    """一张贴图是车的哪里（给人看的）：认得出来的写中文，认不出来的用文件名"""
    f = frm.lower().rstrip("*")
    n = re.sub(r"_[cn]\d?$", "", f)
    short = re.sub(r"^(?:us|ussr|germ|uk|jp|cn|it|fr|sw|il)_", "", car.lower())
    s = next((v for k, v in PARTS if re.search(k, f)), "") or ("整个机身" if n in (car.lower(), short) else "")
    return (s or to.rsplit(".", 1)[0]) + ("的反光材质" if re.search(r"_n\d?$", f) else "")


def parts(s: dict) -> dict[str, str]:
    """一套涂装里 文件名（小写）→ 是车的哪里"""
    out = {}
    for b, t in s.get("rules", {}).items():
        for f, to in t:
            out.setdefault(to.lower(), part(b.rsplit(".", 1)[0], f, to))
    return out


def twin(n: str) -> str:
    """同一张贴图的另一种格式：x.dds ↔ x.tga"""
    return n[:-4] + {".dds": ".tga", ".tga": ".dds"}.get(n[-4:].lower(), n[-4:])


def words(s: dict, n: str) -> str:
    """一套里的 .blk 写了什么（文件夹、压缩包都行）"""
    b = read_in(Path(s["path"]), f"{s['from']}/{n}" if s["from"] else n) if s.get("kind") == "zip" else (Path(s["path"]) / n).read_bytes()
    return b.decode("utf-8", "replace")


def changes(new: dict, old: dict) -> list[dict]:
    """和上一版比：哪几个文件不一样 / 多了 / 少了"""
    x, y = ({k.lower(): (k, v) for k, v in s["files"].items()} for s in (new, old))
    name, out = {**parts(old), **parts(new)}, []
    swap = {twin(k): k for k in x if k not in y and twin(k) in y and twin(k) not in x}      # x.dds 换成了 x.tga：是同一张改了，不是多一张少一张
    for k in sorted(set(x) | set(y)):
        if k in swap:
            continue
        if k in swap.values():
            out.append({"file": x[k][0], "part": name.get(k, ""), "how": "改了"})
            continue
        if k not in x or k not in y:
            how = "多了" if k in x else "少了"
        else:
            (n1, v1), (n2, v2) = x[k], y[k]
            if v1[0] == v2[0]:
                if len(v1) == 2 and len(v2) == 2 and v1[1] == v2[1]:
                    continue
                try:
                    if (v1[2] if len(v1) == 3 else crc(Path(new["path"]) / n1)) == (v2[2] if len(v2) == 3 else crc(Path(old["path"]) / n2)):
                        continue
                except OSError:
                    continue
            if swap and k.endswith(".blk"):             # .blk 只是跟着换了后缀：不单独说
                try:
                    a, b = words(new, n1).lower(), words(old, n2).lower()
                    for o, w in swap.items():
                        b = b.replace(o, w)
                    if a == b:
                        continue
                except (OSError, StopIteration, subprocess.SubprocessError):
                    pass
            how = "改了"
        out.append({"file": (x.get(k) or y[k])[0], "part": name.get(k, "") or ("换贴图的规矩" if k.endswith(".blk") else ""), "how": how})
    return out


def same(a: dict, b: dict) -> bool:
    """两套是不是一模一样。文件名（不分大小写）和大小先比；复制出来的时间也一样就算同一个，不然比校验值"""
    x, y = ({k.lower(): (k, v) for k, v in s["files"].items()} for s in (a, b))
    if set(x) != set(y) or any(x[k][1][0] != y[k][1][0] for k in x):
        return False
    for k in sorted(x, key=lambda k: x[k][1][0]):      # 小的先比：.blk 不一样就不用读大贴图了
        (n1, v1), (n2, v2) = x[k], y[k]
        if len(v1) == 2 and len(v2) == 2 and v1[1] == v2[1]:
            continue
        try:
            c1 = v1[2] if len(v1) == 3 else crc(Path(a["path"]) / n1)
            c2 = v2[2] if len(v2) == 3 else crc(Path(b["path"]) / n2)
        except OSError:
            return False
        if None in (c1, c2) or c1 != c2:
            return False
    return True


# ---------- 装着的 ----------
def label(s: dict, name: str) -> dict:
    return s | {"dir": name, "base": base(name), "ver": list(version(name))}


def installed(g: Path, cn: dict[str, str] | None = None, root: Path | None = None) -> list[dict]:
    """UserSkins（或者收起来的文件夹）下面每个文件夹一条。deep = .blk 在更里面一层的那几套"""
    root, cn, out = root or g / "UserSkins", names() if cn is None else cn, []
    for d in sorted(root.iterdir(), key=lambda x: x.name.lower()) if root.is_dir() else []:
        if not d.is_dir():
            continue
        s, deep = folder(d, cn), []
        if s is None:
            subs = [x for p in sorted({b.parent for b in d.rglob("*.blk")}) for x in [folder(p, cn)] if x]
            deep = [label(x, Path(x["path"]).name) | {"rel": Path(x["path"]).relative_to(d).as_posix()} for x in subs]
            have = [x for x in d.rglob("*") if x.is_file()]
            s = {"cars": list({c["id"]: c for x in subs for c in x["cars"]}.values()), "size": sum(x.stat().st_size for x in have), "n": len(have), "miss": [], "near": {}, "unknown": [], "baked": False,
                 "tex": [], "path": str(d), "t": max((x.stat().st_mtime for x in have), default=d.stat().st_mtime), "files": {}}
        out.append(label(s, d.name) | {"deep": deep, "in": getattr(d.stat(), "st_birthtime", d.stat().st_ctime)})
    for s in out:
        s["older"] = [o["dir"] for o in out if o is not s and same_line(o, s)]
    return out


# ---------- 还没装的：压缩包、解开的文件夹 ----------
def seven() -> str | None:
    for p in (shutil.which("7z"), "C:/Program Files/7-Zip/7z.exe", "C:/Program Files (x86)/7-Zip/7z.exe"):
        if p and Path(p).is_file():
            return str(p)
    return None


def unzip(f: Path) -> zipfile.ZipFile:
    """打开 zip，里面的中文名字认对。Mac 和一些国产压缩软件打的包不写明编码，Python 会认成外国字（Θ£▓Φ…），装进游戏文件夹名就是乱码"""
    z = zipfile.ZipFile(f)
    for i in z.infolist():
        if i.flag_bits & 0x800 or i.filename.isascii():
            continue
        for enc in ("utf-8", "gb2312", "gbk"):
            try:
                n = i.filename.encode("cp437").decode(enc)
            except UnicodeError:
                continue
            if enc != "gbk" or re.search("[\u4e00-\u9fff]{2}", n):         # 欧洲字母也可能凑巧能按 gbk 读
                i.filename = n
                z.NameToInfo[n] = i
                break
    return z


def entries(f: Path) -> list[tuple[str, int, int | None]] | None:
    """压缩包里的 (路径, 大小, CRC)；7z / rar 要装了 7-Zip 才看得了；读不了返回 None"""
    if f.suffix.lower() == ".zip":
        try:
            with unzip(f) as z:
                return [(i.filename.replace("\\", "/"), i.file_size, i.CRC) for i in z.infolist() if not i.is_dir()]
        except (zipfile.BadZipFile, OSError, ValueError):
            return None
    if not seven():
        return None
    o = subprocess.run([seven(), "l", "-slt", "-sccUTF-8", "-p-", str(f)], capture_output=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
    if o.returncode:
        return None
    out = []
    for b in o.stdout.split("----------", 1)[-1].split("\n\n"):
        d = dict(x.split(" = ", 1) for x in b.strip().splitlines() if " = " in x)
        if d.get("Path") and d.get("Folder") != "+" and not d.get("Attributes", "").startswith("D"):
            out.append((d["Path"].replace("\\", "/"), int(d.get("Size") or 0), int(d["CRC"], 16) if re.fullmatch(r"[0-9A-Fa-f]{8}", d.get("CRC", "")) else None))
    return out


def read_in(f: Path, name: str) -> bytes:
    """压缩包里的一个文件"""
    if f.suffix.lower() == ".zip":
        with unzip(f) as z:
            i = next(i for i in z.infolist() if i.filename.replace("\\", "/") == name)
            return z.read(i)
    return subprocess.run([seven() or "7z", "x", "-so", "-sccUTF-8", "-p-", "-spd", str(f), name.replace("/", "\\")], capture_output=True, creationflags=0x08000000).stdout


_zip: dict[str, tuple] = {}


def pack(f: Path, cn: dict[str, str]) -> list[dict]:
    """一个压缩包里有几套涂装。按修改时间和大小记住，不重复读"""
    st = f.stat()
    k = (st.st_mtime_ns, st.st_size, len(cn))
    if _zip.get(str(f), (None,))[0] != k:
        es, out = entries(f) or [], []
        if any(e.lower().endswith(TEX) for e, _, _ in es):
            dirs: dict[str, list] = {}
            for e, n, c in es:
                dirs.setdefault(e.rpartition("/")[0], []).append((e.rpartition("/")[2], n, c))
            for pre, fs in dirs.items():
                try:
                    blks = {n: read_in(f, f"{pre}/{n}" if pre else n)[:400_000].decode("utf-8", "replace") for n, z, _ in fs if n.lower().endswith(".blk") and z < 4_000_000}
                except (OSError, RuntimeError, zipfile.BadZipFile, StopIteration, NotImplementedError, zlib.error):
                    blks = {}                           # 有密码、坏的
                blks = {n: t for n, t in blks.items() if rules(t)}
                if blks:
                    have = {n: z for n, z, _ in fs}
                    r = describe(blks, {n: z for n, z in have.items() if n not in blks}, cn) | {"size": sum(have.values())}
                    out.append(label(r, pre.rpartition("/")[2] or re.sub(r"\s*\(\d+\)$", "", f.stem)) | {"path": str(f), "from": pre, "files": {n: [z, 0, c] for n, z, c in fs}, "t": st.st_mtime, "kind": "zip"})
        _zip[str(f)] = (k, out)
    return [dict(x) for x in _zip[str(f)][1]]


def walk(top: Path, deep: int):
    """往下走几层：(文件夹, 压缩包们, 有没有 .blk)。程序项目、隐藏文件夹、自己这一堆不进去"""
    todo = [(top, 0)]
    while todo:
        d, k = todo.pop()
        zs, blk, subs = [], False, []
        try:
            with os.scandir(d) as it:
                for e in it:
                    n = e.name.lower()
                    if e.is_dir(follow_symlinks=False):
                        if not n.startswith(".") and n not in SKIP and not PRIVATE.search(n) and Path(e.path) != TOP and not (Path(e.path) / "给你看.md").is_file():
                            subs.append(Path(e.path))
                    elif n.endswith((".zip", ".7z", ".rar")):
                        zs.append(Path(e.path))
                    elif n.endswith(".blk"):
                        blk = True
        except OSError:
            continue
        yield d, zs, blk
        if k < deep:
            todo += [(s, k + 1) for s in subs]


def waiting(g: Path | None, cn: dict[str, str] | None = None) -> list[dict]:
    """桌面和下载里的涂装：解开的文件夹 + 压缩包里的。同一份东西既有文件夹又有压缩包的只留文件夹"""
    cn, out = names() if cn is None else cn, []
    gp = str(g).lower() if g else None
    for top in (USER / "Desktop", USER / "Downloads", USER / "OneDrive/Desktop"):
        if not top.is_dir() or (gp and str(top).lower().startswith(gp)):
            continue
        for d, zs, blk in walk(top, DEPTH):
            rel = d.relative_to(top).as_posix()
            if blk and d != top:
                s = folder(d, cn)
                if s:
                    name = d.name
                    out.append(label(s, name) | {"kind": "dir", "from": "", "where": f"{'桌面' if top.name == 'Desktop' else '下载'}\\" + str(Path(rel).parent if Path(rel).parent != Path(".") else "").replace("/", "\\")})
            for z in zs:
                try:
                    ps = pack(z, cn)
                except OSError:
                    continue
                out += [p | {"where": f"{'桌面' if top.name == 'Desktop' else '下载'}\\" + (rel + "\\" if rel != "." else "").replace("/", "\\") + z.name} for p in ps]
    for s in out:
        s["tpl"] = s["dir"].lower().startswith("template_") or s["baked"]
        s["drop"] = bool(re.search(r"撤回|作废|废弃|备份|backup|\bold\b", s["where"] + "\\" + s["dir"], re.I))
        s["id"] = hashlib.sha1(f"{s['path']}|{s['from']}".encode()).hexdigest()[:12]
    out.sort(key=lambda s: (s["kind"] != "dir", s["drop"], *(-x for x in when(s))))
    best: list[dict] = []
    for s in out:
        hit = next((b for b in best if b["dir"].lower() == s["dir"].lower() and same(b, s)), None) if not s["tpl"] else None
        if hit:
            hit.setdefault("also", []).append(s["where"])
        else:
            best.append(s)
    return best


def lines(wait: list[dict], on: list[dict]) -> list[dict]:
    """把还没装的按「同一套的不同版本」归组；标出哪一版装着。组按最新一版的时间排"""
    flat = [x for s in on for x in ([s] if not s["deep"] else [d | {"dir": s["dir"], "sub": d["rel"]} for d in s["deep"]])]
    groups: list[dict] = []
    for s in sorted((x for x in wait if not x["tpl"]), key=lambda s: (s["drop"], *(-x for x in when(s)))):
        hit = next((f for f in flat if same(f, s)), None)
        s["as"] = (hit["dir"] + ("\\" + hit["sub"].replace("/", "\\") if hit.get("sub") else "")) if hit else ""
        g = next((g for g in groups if any(same_line(v, s) for v in g["vers"])), None)
        if not g:
            g = {"vers": []}
            groups.append(g)
        g["vers"].append(s)
    for g in groups:
        g["vers"].sort(key=lambda s: (s["drop"], *(-x for x in when(s))))
        v = g["vers"][0]
        g["name"] = v["dir"]
        g["cars"] = list({c["id"]: c for s in g["vers"] for c in s["cars"]}.values())
        # 装着的、和这组是同一套的（名字一样的也算：就地改过的同名文件夹）
        g["on"] = [s["dir"] for s in on if not s["deep"] and any(same_line(s, v) or s["dir"].lower() == v["dir"].lower() for v in g["vers"])]
        g["done"] = bool(v["as"])
    return groups


if __name__ == "__main__":
    import sys
    import time
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()
    gg, nn = game(), names()
    ss = installed(gg, nn) if gg else []
    print("游戏：", gg, f"{time.time() - t0:.1f} 秒")
    print("装着", len(ss), "套；多套了一层", sum(bool(x["deep"]) for x in ss), "；缺贴图", sum(bool(x["miss"]) for x in ss), "；只差后缀", sum(bool(x["near"]) for x in ss), "；可能是旧版", sum(bool(x["older"]) for x in ss), "；不认识的车", sum(bool(x["unknown"]) for x in ss))
    ww = waiting(gg, nn)
    print("没装的涂装", len(ww), f"{time.time() - t0:.1f} 秒")
    for q in lines(ww, ss):
        print("*", q["name"], "|", "、".join(c["cn"] or c["id"] for c in q["cars"])[:60], "| 装着：", q["on"])
        for v in q["vers"]:
            print("    ", v["kind"], v["dir"], time.strftime("%m-%d %H:%M", time.localtime(v["t"])), v["where"], "→", v["as"] or "没装", "丢" if v["drop"] else "", "也在", v.get("also", []))
    print("模板：", [(s["dir"], "套着别的涂装生成的" if s["baked"] else "") for s in ww if s["tpl"]])
    print("游戏里选着：", chosen())
    crc_save()
    print(f"{time.time() - t0:.1f} 秒")
