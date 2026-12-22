"""涂装管家：动手的部分（装上 / 换上这版 / 收起 / 放回 / 挪到第一层 / 改贴图后缀）。
从不删除用户的东西，从不覆盖；换下来的都在游戏文件夹里的「涂装管家_收起来的」；中途出错全部挪回。"""
from __future__ import annotations

import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import scan

OFF = scan.OFF
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class Stop(Exception):
    pass


def skins(g: Path) -> Path:
    return g / "UserSkins"


def shelf(g: Path) -> Path:
    return g / OFF / "收起来的"


def free(root: Path, name: str) -> Path:
    """root 下一个还没人用的文件夹名：name、name (2)、name (3)…"""
    p, k = root / name, 2
    while p.exists():
        p, k = root / f"{name} ({k})", k + 1
    return p


TRIES = 10


def mv(s: Path, d: Path) -> None:
    """挪文件夹。刚写好的贴图常常被杀毒软件、索引扫一两秒，那一下会挪不动：等一等再试"""
    for k in range(TRIES):
        try:
            s.replace(d)
            return
        except PermissionError:
            if k == TRIES - 1:
                raise
            time.sleep(.25)


def back(done: list[tuple[Path, Path]]) -> None:
    """按相反的顺序挪回去"""
    for s, d in reversed(done):
        try:
            mv(d, s)
        except OSError:
            pass


def unload(g: Path, item: dict) -> Path:
    """把要装的那一套放进临时文件夹，逐个核对大小。只拿第一层的文件（.blk 和它的贴图）"""
    root, tmp = skins(g), g / OFF / "正在装"
    root.mkdir(parents=True, exist_ok=True)
    if not any(n.lower().endswith(".blk") for n in item["files"]):
        raise Stop("这一套里没有 .blk，不是涂装")
    for n in item["files"]:
        if n in ("", ".", "..") or BAD.search(n):
            raise Stop(f"里面有奇怪的文件名：{n}，没有装")
    if sum(v[0] for v in item["files"].values()) * 1.1 > shutil.disk_usage(root).free:
        raise Stop("游戏所在的硬盘放不下了")
    shutil.rmtree(tmp, ignore_errors=True)
    out = tmp / "套"
    out.mkdir(parents=True)
    src = Path(item["path"])
    if item["kind"] == "dir":
        for n in item["files"]:
            shutil.copy2(src / n, out / n)
    elif src.suffix.lower() == ".zip":
        with scan.unzip(src) as z:
            for i in z.infolist():
                pre, _, n = i.filename.replace("\\", "/").rpartition("/")
                if not i.is_dir() and pre == item["from"] and n in item["files"]:
                    with z.open(i) as a, open(out / n, "wb") as b:
                        shutil.copyfileobj(a, b, 1 << 20)
    else:
        seven = scan.seven()
        if not seven:
            raise Stop("7z / rar 要先装 7-Zip，或者你自己解压到桌面，它也认得")
        r = subprocess.run([seven, "x", "-y", "-p-", "-sccUTF-8", f"-o{tmp / '解压'}", str(src)], capture_output=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
        if r.returncode:
            raise Stop("压缩包解不开（有密码，或者没下完）")
        for n in item["files"]:
            f = tmp / "解压" / item["from"] / n
            if f.is_symlink() or not f.is_file():
                raise Stop(f"{n} 没解出来，没有装")
            f.replace(out / n)
    for n, v in item["files"].items():
        if not (out / n).is_file() or (out / n).stat().st_size != v[0]:
            raise Stop(f"{n} 和原来的大小对不上（是不是正在重新生成？），没有装")
    return out


def renew(g: Path, item: dict, name: str) -> Path:
    """UserSkins 里的 name 换成 item（同名，游戏里不用重新选）。返回换下来的那份现在在哪"""
    at, old = skins(g) / name, free(shelf(g), name)
    try:
        new = unload(g, item)
        old.parent.mkdir(parents=True, exist_ok=True)
        mv(at, old)
        try:
            mv(new, at)
        except OSError:
            mv(old, at)
            raise
    finally:
        shutil.rmtree(g / OFF / "正在装", ignore_errors=True)
    return old


def put_in(g: Path, item: dict, retire: list[str]) -> str:
    """装上 item，同时把 retire 里的旧版收起来。先全部准备好再一起挪；哪一步不行就全部退回。返回一句话"""
    root, name = skins(g), BAD.sub("_", item["dir"]).strip(" .") or "涂装"
    for r in retire:
        if not (root / r).is_dir():
            raise Stop(f"「{r}」已经不在了，刷新一下")
    done: list[tuple[Path, Path]] = []
    try:
        new = unload(g, item)
        try:
            for r in retire:
                d = free(shelf(g), f"{r}（{time.strftime('%m-%d %H.%M')} 换下的）" if r.lower() == name.lower() else r)
                d.parent.mkdir(parents=True, exist_ok=True)
                mv(root / r, d)
                done.append((root / r, d))
            dst = free(root, name)
            mv(new, dst)
        except BaseException:
            back(done)
            raise
    finally:
        shutil.rmtree(g / OFF / "正在装", ignore_errors=True)
    s = f"装好了「{dst.name}」"
    if dst.name != name:
        s += "（同名的已经有一套不一样的，这套加了编号）"
    return s + ("，" + "、".join(f"「{r}」" for r in retire) + " 收起来了" if retire else "")


def switch(g: Path, name: str, on: bool) -> str:
    """收起来 = 整个文件夹挪到 涂装管家_收起来的（游戏不加载了）；放回去 = 挪回 UserSkins。目标已经有同名的就不动"""
    a, b = (shelf(g), skins(g)) if on else (skins(g), shelf(g))
    s = a / name
    if not s.is_dir():
        raise Stop("这套涂装已经不在原来的地方了，刷新一下")
    m = re.match(r"^(.+)（\d\d-\d\d \d\d\.\d\d 换下的）(?: \(\d+\))?$", name) if on else None
    d = b / (m.group(1) if m and not (b / m.group(1)).exists() else name)
    if d.exists():
        raise Stop(f"要挪去的地方已经有一个「{d.name}」，没有动")
    b.mkdir(parents=True, exist_ok=True)
    mv(s, d)
    return f"「{d.name}」放回去了" if on else f"「{name}」收起来了，在「收起来的」里随时能放回去"


def lift(g: Path, name: str) -> str:
    """.blk 多套了一层：把里面每个「第一层有 .blk 的子文件夹」挪成 UserSkins 下单独的一套；外面那层挪到 涂装管家_收起来的/外层（不删）"""
    root, top = skins(g), skins(g) / name
    if not top.is_dir():
        raise Stop("这套涂装已经不在原来的地方了，刷新一下")
    if any(x.suffix.lower() == ".blk" for x in top.iterdir() if x.is_file()):
        raise Stop("这套的 .blk 已经在第一层了，不用挪")
    subs = sorted({b.parent for b in top.rglob("*.blk")}, key=lambda p: len(p.parts))
    subs = [p for p in subs if not any(q != p and q in p.parents for q in subs)]      # 只挪最外面那层有 .blk 的
    if not subs:
        raise Stop("里面没有 .blk，不是涂装")
    done: list[tuple[Path, Path]] = []
    out: list[str] = []

    def shell() -> Path:
        d = free(g / OFF / "外层", name)
        d.parent.mkdir(parents=True, exist_ok=True)
        mv(top, d)
        done.append((top, d))
        return d
    try:
        if len(subs) == 1:                              # 只有一套：外层收走，里面那套挪回来，用原来的名字
            rel = subs[0].relative_to(top)
            d = shell()
            mv(d / rel, top)
            done.append((d / rel, top))
            out = [name]
        else:
            for p in subs:
                d = free(root, p.name)
                mv(p, d)
                done.append((p, d))
                out.append(d.name)
            shell()
    except BaseException:
        back(done)
        raise
    return f"挪好了：「{name}」的 .blk 现在在第一层" if len(out) == 1 else "挪好了，分成了 " + "、".join(f"「{x}」" for x in out) + f" {len(out)} 套"


def fix(g: Path, name: str, cn: dict[str, str]) -> str:
    """.blk 里写的贴图名和文件夹里的只差后缀（f_15a_n.dda ↔ f_15a_n.dds）：把 .blk 改对；改之前的 .blk 留一份"""
    top = skins(g) / name
    s = scan.folder(top, cn) if top.is_dir() else None
    if not s or not s["near"]:
        raise Stop("没有要改的了，刷新一下")
    keep = free(g / OFF / "改之前的blk", f"{name}（{time.strftime('%m-%d %H.%M')}）")
    keep.mkdir(parents=True)
    n, wrote = 0, []
    try:
        for b in sorted(top.glob("*.blk")):
            raw = new = b.read_bytes()
            for old, right in s["near"].items():
                new, k = re.subn(rb'(\bto\s*:\s*t\s*=\s*")' + re.escape(old.encode("utf-8")) + rb'"', lambda m, r=right: m.group(1) + r.encode("utf-8") + b'"', new)
                n += k
            if new != raw:
                (keep / b.name).write_bytes(raw)
                t = b.with_name(b.name + ".tmp")
                t.write_bytes(new)
                wrote.append((b, raw))
                t.replace(b)
    except OSError:
        for b, raw in wrote:
            b.with_name(b.name + ".tmp").unlink(missing_ok=True)
            b.write_bytes(raw)
        raise
    return f"改好了「{name}」里 {n} 处贴图名，改之前的 .blk 留了一份"


def home(s: dict) -> Path:
    """新的一套放哪：原来那套就在桌面 / 下载里的，放它旁边；装在游戏里的，放 桌面\\涂装（有的话）或者桌面"""
    if s.get("kind"):
        return Path(s["path"]).parent
    for d in (scan.USER / "Desktop", scan.USER / "OneDrive/Desktop"):
        if d.is_dir():
            return d / "涂装" if (d / "涂装").is_dir() else d
    raise Stop("没找到桌面文件夹")


def pack(s: dict) -> tuple[Path, bool]:
    """打包成 zip 发给别人：一层文件夹，只放 .blk、贴图和作者的说明，不带工程、预览图。返回 (zip, 是不是新做的)"""
    d, name = Path(s["path"]), s["dir"].replace("\\", "/").rsplit("/", 1)[-1]
    if s.get("kind") == "zip" or not d.is_dir():
        raise Stop("这一套本来就在压缩包里，直接发那个就行" if s.get("kind") == "zip" else "这套涂装已经不在原来的地方了，刷新一下")
    want = {t.lower() for r in s.get("rules", {}).values() for _, t in r}
    fs = sorted(p for p in d.iterdir() if p.is_file() and (p.suffix.lower() in (".blk", ".dds", ".tga", ".txt") or p.name.lower() in want))
    root, k = home(s), 1
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".{name}.zip.正在做"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in fs:
                z.write(p, f"{name}/{p.name}")
        with zipfile.ZipFile(tmp) as z:
            crc = sorted((i.filename, i.CRC) for i in z.infolist())
        while True:                                     # 同名的已经有了：一模一样就用那份，不一样就另起名字，不覆盖
            out = root / (f"{name}.zip" if k == 1 else f"{name} ({k}).zip")
            if not out.exists():
                tmp.replace(out)
                return out, True
            try:
                with zipfile.ZipFile(out) as z:
                    if sorted((i.filename.replace("\\", "/"), i.CRC) for i in z.infolist() if not i.is_dir()) == crc:
                        return out, False
            except (OSError, zipfile.BadZipFile):
                pass
            k += 1
    finally:
        tmp.unlink(missing_ok=True)
