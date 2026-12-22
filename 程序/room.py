"""腾地方：把涂装的贴图在硬盘上压小。用的是 Windows 自己的透明压缩（和 compact /exe 是同一个东西）：
文件还在原处、名字大小时间都不变，谁来读都是原来的内容，一个字节不差；谁要改它，Windows 会先自动还原。什么都不删。
游戏开着不压；正在用的、刚写好的跳过；关掉窗口停在哪都行，每个文件要么压好了要么还是原样。"""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import threading
import time
import zlib
from pathlib import Path

import scan

KIND = re.compile(r"\.(?:dds|tga|bmp|psd|raw|bgra)(?:\.bin)?$", re.I)      # 没压过的大图。png / jpg / zip 本来就是压过的，再压没用
SMALL = 256 << 10
FRESH = 300                                             # 五分钟内刚写的先不碰：可能还在生成
CHUNK = 32 << 10
XPRESS16K = 3
KEEP_FREE = 5 << 30                                     # 还原的时候至少给硬盘留这么多

_w: list = []


def _win():
    """用得着的几个系统函数。不是 Windows 10 以上的给 None"""
    if not _w:
        try:
            from ctypes import wintypes as W
            k, f = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("WofUtil", use_last_error=True)
            k.GetCompressedFileSizeW.argtypes, k.GetCompressedFileSizeW.restype = [W.LPCWSTR, ctypes.POINTER(W.DWORD)], W.DWORD
            k.CreateFileW.argtypes, k.CreateFileW.restype = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE], W.HANDLE
            k.CloseHandle.argtypes = [W.HANDLE]
            k.DeviceIoControl.argtypes = [W.HANDLE, W.DWORD, ctypes.c_void_p, W.DWORD, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p]
            k.GetVolumePathNameW.argtypes = [W.LPCWSTR, W.LPWSTR, W.DWORD]
            k.GetVolumeInformationW.argtypes = [W.LPCWSTR, W.LPWSTR, W.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, W.LPWSTR, W.DWORD]
            f.WofSetFileDataLocation.argtypes, f.WofSetFileDataLocation.restype = [W.HANDLE, W.ULONG, ctypes.c_void_p, W.ULONG], ctypes.c_long
            f.WofIsExternalFile.argtypes, f.WofIsExternalFile.restype = [W.LPCWSTR, ctypes.POINTER(W.BOOL), ctypes.POINTER(W.ULONG), ctypes.c_void_p, ctypes.POINTER(W.ULONG)], ctypes.c_long
            _w.extend((k, f))
        except (OSError, AttributeError, ImportError, ValueError):
            _w.extend((None, None))
    return _w if _w[0] else None


def long(p) -> str:
    """路径太长（超过 260 个字）也打得开"""
    s = os.path.abspath(p)
    return s if s.startswith("\\\\") else "\\\\?\\" + s


def able(p: Path) -> bool:
    """这个文件夹所在的盘能不能这样压：要 Windows 10 以上、NTFS"""
    if not _win() or not p.exists():
        return False
    k, a, b = _w[0], ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(40)
    return bool(k.GetVolumePathNameW(str(p), a, 300) and k.GetVolumeInformationW(a.value, None, 0, None, None, None, b, 40)) and b.value == "NTFS"


def disk(p) -> int:
    """在硬盘上真的占多少"""
    if not _win():
        return os.path.getsize(p)
    hi = ctypes.c_ulong(0)
    ctypes.set_last_error(0)
    lo = _w[0].GetCompressedFileSizeW(long(p), ctypes.byref(hi))
    if lo == 0xFFFFFFFF and ctypes.get_last_error():
        raise OSError(ctypes.get_last_error(), "读不到大小", str(p))
    return hi.value << 32 | lo


def packed(p) -> bool:
    """是不是已经这样压过"""
    if not _win():
        return False
    yes, who, n = ctypes.c_int(0), ctypes.c_ulong(0), ctypes.c_ulong(0)
    return _w[1].WofIsExternalFile(long(p), ctypes.byref(yes), ctypes.byref(who), None, ctypes.byref(n)) == 0 and bool(yes.value) and who.value == 2


def _open(p, write: bool):
    """打开。别人正在写它就打不开（不和生成贴图的程序抢）；允许别人读"""
    h = _w[0].CreateFileW(long(p), 0xC0000000 if write else 0x80000000, 1, None, 3, 0x02000000, None)
    return None if h in (None, ctypes.c_void_p(-1).value) else h


def press(p) -> bool:
    """压一个文件。压不小、正被占用、不让动的返回 False，文件还是原样"""
    h = _open(p, False) if _win() else None
    if h is None:
        return False
    try:
        return _w[1].WofSetFileDataLocation(h, 2, (ctypes.c_ulong * 2)(XPRESS16K, 0), 8) == 0
    finally:
        _w[0].CloseHandle(h)


def loose(p) -> bool:
    """还原一个文件：在硬盘上又占回原来那么大，内容和修改时间不变"""
    st = os.stat(p)
    h = _open(p, True) if _win() else None
    if h is None:
        return False
    try:                                                # 一用「要写」的方式打开，Windows 多半已经自己还原了，这句就会说「本来就没压」：所以看结果，不看它
        _w[0].DeviceIoControl(h, 0x90314, None, 0, None, 0, ctypes.byref(ctypes.c_ulong(0)), None)
    finally:
        _w[0].CloseHandle(h)
    if os.stat(p).st_mtime_ns != st.st_mtime_ns:
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    return not packed(p)


def guess(p, size: int) -> int:
    """压完大约多大：抽六小块压一下看比例。1.28 是拿 80 张真贴图对出来的：总数差不到一成，单张可能差两成"""
    n = z = 0
    with open(p, "rb") as f:
        for k in range(6):
            f.seek(max(0, size - CHUNK) * k // 5)
            b = f.read(CHUNK)
            n += len(b)
            z += min(len(b), len(zlib.compress(b, 4)))
    return int(size * min(1, z / n * 1.28)) if n else size


def roots(sets: list[dict], extra: list[Path] = ()) -> list[Path]:
    """游戏和收起目录照常扫描。桌面、下载只处理已识别的涂装目录，跳过旁边的文件夹。"""
    tops = [scan.USER / x for x in ("Desktop", "Downloads", "OneDrive/Desktop")]
    out = [p for p in extra if p.is_dir()]
    for s in sets:
        if s.get("kind") != "dir":
            continue
        p = Path(s["path"])
        t = next((t for t in tops if t in p.parents), None)
        if not t or p in out:
            continue
        try:
            # 从桌面或下载往下的路径上有链接或目录联接时，不能绕过 files() 的过滤。
            if p.resolve(strict=True) != t.resolve(strict=True) / p.relative_to(t):
                continue
            if p.is_dir() and any(p.glob("*.blk")):
                out.append(p)
        except (OSError, RuntimeError):
            continue
    return [p for p in out if able(p)]


def files(tops: list[Path]):
    """[(路径, 大小, 修改时间)]。写着「勿看」的文件夹不进去；快捷方式指到别处的、只存在网盘上的不碰"""
    todo, seen = [str(p) for p in tops], set()
    while todo:
        d = todo.pop()
        if d.lower() in seen:
            continue
        seen.add(d.lower())
        try:
            with os.scandir(d) as it:
                for e in it:
                    st = e.stat(follow_symlinks=False)
                    if e.is_symlink() or st.st_file_attributes & 0x441400:      # 链接、脱机、只在网盘上
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if not scan.PRIVATE.search(e.name) and e.name.lower() not in ("$recycle.bin", ".git"):
                            todo.append(e.path)
                    elif st.st_size >= SMALL and KIND.search(e.name):
                        yield e.path, st.st_size, st.st_mtime_ns
        except OSError:
            continue


_guess: dict[str, tuple] = {}                           # 路径 → (大小, 时间, 估的)；压不小的记成原来那么大，不再试


def look(tops: list[Path], stop=lambda: False) -> dict:
    """一共多大、占着多大、还能腾出多少、要压哪些。keep 是没压过、压了也小不了多少的"""
    r = {"size": 0, "disk": 0, "gain": 0, "todo": [], "done": [], "keep": []}
    for p, n, t in files(tops):
        if stop():
            break
        try:
            d = disk(p)
            r["size"] += n
            r["disk"] += min(d, n)
            if packed(p):
                r["done"].append((p, n, d))
                continue
            if _guess.get(p, ())[:2] != (n, t):
                _guess[p] = (n, t, guess(p, n) if d >= n * .95 else n)        # 已经用别的办法压过的不管
            g = n - _guess[p][2]
        except OSError:
            continue
        if g > n * .05:
            r["todo"].append((p, n, g))
            r["gain"] += g
        else:
            r["keep"].append((p, n, d))
    r["todo"].sort(key=lambda x: -x[2])                 # 腾得多的先压：中途停下也值
    return r


def heaps(tops: list[Path], r: dict) -> dict[str, dict]:
    """把 look() 看到的文件按「套」归拢，给人挑：编号 → {path, top, size, disk, gain, todo, done}。
    游戏、收起目录下按第一层分组。桌面和下载里每个识别出的涂装目录单独算一套。"""
    whole = {t for t in tops if any(t.glob("*.blk"))}
    deep = sorted(tops, key=lambda t: -len(t.parts))    # 一个套着另一个的，算里面那个的
    out: dict[str, dict] = {}
    for k in ("todo", "done", "keep"):
        for x in r[k]:
            p = Path(x[0])
            t = next((t for t in deep if t in p.parents), None)
            if t is None:
                continue
            q = p.relative_to(t).parts
            d = t if t in whole or len(q) < 2 else t / q[0]
            h = out.setdefault(hashlib.sha1(str(d).lower().encode()).hexdigest()[:12], {"path": d, "top": t, "size": 0, "disk": 0, "gain": 0, "todo": [], "done": []})
            h["size"] += x[1]
            h["disk"] += x[1] if k == "todo" else min(x[1], x[2])
            if k == "todo":
                h["gain"] += x[2]
            if k != "keep":
                h[k].append(x)
    return out


class Job:
    """后台一个一个压（或者还原），网页隔一会来问一次"""
    def __init__(self, busy=lambda: False):
        self.busy = busy                                # 游戏开着没有
        self.one = threading.Lock()                     # 正在压一个文件：装涂装、挪文件夹要等它压完这一个
        self.t: threading.Thread | None = None
        self.quit = self.even = False
        self.now: dict = {}

    def on(self) -> bool:
        return bool(self.t and self.t.is_alive())

    def go(self, what: str, todo: list[tuple], even: bool = False) -> None:
        """even：游戏开着也接着做（用户点过头的）"""
        if self.on():
            return
        self.quit, self.even = False, even
        self.now = {"what": what, "i": 0, "n": len(todo), "saved": 0, "skip": 0, "why": "", "on": True}
        self.t = threading.Thread(target=self.run, args=(what, todo), daemon=True)
        self.t.start()

    def stop(self) -> None:
        self.quit = True

    def run(self, what: str, todo: list[tuple]) -> None:
        s = self.now
        try:
            for p, n, _ in todo:
                if self.quit:
                    s["why"] = "停下了"
                    break
                if not self.even and self.busy():
                    s["why"] = "游戏"
                    break
                try:
                    with self.one:
                        s["saved"] += (self.shrink if what == "press" else self.grow)(p)
                except (OSError, FullDisk) as e:
                    if isinstance(e, FullDisk):
                        s["why"] = "满"
                        break
                    s["skip"] += 1
                s["i"] += 1
                time.sleep(.002)                        # 让一让，等着的人先拿到锁
        finally:
            s["on"] = False

    @staticmethod
    def shrink(p: str) -> int:
        st = os.stat(p)
        if time.time() - st.st_mtime < FRESH:
            raise OSError("刚写好的，先不碰")
        a = disk(p)
        if not press(p):
            if (h := _open(p, False)) is None:
                raise OSError("正在用")
            _w[0].CloseHandle(h)
            _guess[p] = (st.st_size, st.st_mtime_ns, st.st_size)      # 打得开、就是压不小：记住，不再试
            return 0
        return max(0, a - disk(p))

    @staticmethod
    def grow(p: str) -> int:
        import shutil
        if shutil.disk_usage(Path(p).parent).free < KEEP_FREE + os.path.getsize(p):
            raise FullDisk
        a = disk(p)
        if not loose(p):
            raise OSError("正在用")
        return a - disk(p)


class FullDisk(Exception):
    pass
