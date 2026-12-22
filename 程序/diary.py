"""日志：崩了、出错了，把当时在做什么和详细报错记进最外面的 日志.txt。只写在这台电脑上，不上传；路径里的 Windows 用户名换成 <用户>。
只有双击打开的涂装管家才记（server.py 最后那段叫 start）。别的程序 import server 时不调 start，这里什么都不做。
硬崩（黑色小窗口直接没了）时 Python 来不及写日志，由 faulthandler 写进 数据/日志_硬崩_<编号>.tmp，涂装管家.cmd 接着运行「diary.py 退出码」把它收进 日志.txt；没收成的，下次打开时收。"""
from __future__ import annotations

import atexit
import ctypes
import faulthandler
import os
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

from place import DATA, HERE, TOP

BIG = 1_000_000                                         # 打开时超过这么大就换一本，上一本留成 日志_旧.txt
CODES = {0xC0000005: "访问了不该碰的内存", 0xC0000017: "内存不够", 0xC000012D: "内存不够", 0xC00000FD: "栈用完了", 0xC0000409: "程序自己发现内存坏了", 0xC0000374: "内存堆坏了", 0xC000001D: "处理器不认识的指令", 0xC0000135: "少了 dll", 0xC0000142: "dll 没加载起来", 0xC000013A: "窗口被关掉，或者按了 Ctrl+C", 3: "程序自己中止"}

_at: list[Path] = []                                    # 日志在哪；空的 = 没开，什么都不记
_dump: list = []                                        # 硬崩时写的那个文件，一直开着
_lock = threading.Lock()
_seen: dict[str, int] = {}                             # 出过的错 → 几次
_said: dict[str, str] = {}
_hook: list = []
_why = ["正常"]


def clean(s: str) -> str:
    """去掉 Windows 用户名"""
    for h in {str(Path.home()), os.environ.get("USERPROFILE") or str(Path.home())}:
        if len(h) > 3:
            s = re.sub(r"[\\/]+".join(map(re.escape, re.split(r"[\\/]+", h.rstrip("\\/")))) + r"(?![\w])", lambda _: "<用户>", s, flags=re.I)
    return re.sub(r"(?i)\b([a-z]:[\\/]+(?:users|用户)[\\/]+)[^\\/:*?\"<>|\r\n']+", r"\1<用户>", s)


def say(s: str, more: str = "") -> None:
    """记一行；more 缩进写在下面。记不下来也不能影响正事"""
    if not _at:
        return
    t = time.strftime("%H:%M:%S  ") + s + "".join("\n          " + x for x in more.rstrip().splitlines())
    try:
        with _lock, open(_at[0], "a", encoding="utf-8", errors="replace") as f:
            f.write(clean(t) + "\n")
    except OSError:
        pass


def once(k: str, s: str) -> None:
    """k 这件事和上次说的一样就不再记"""
    if _at and _said.get(k) != s:
        _said[k] = s
        say(s)


def bad(what: str, told: str, e: BaseException | None = None) -> None:
    """出错：在做什么、网页上说了什么、真正的原因。一模一样的只详细记一次，后面只数次数"""
    if not _at:
        return
    e = e.__cause__ if e is not None and type(e).__name__ == "Stop" else e      # Stop 是说给人听的话，网页上那句就是；背后有真错误的记真错误
    more = "".join(traceback.format_exception(e)) if e is not None else ""
    k = f"{told}|{more}"
    with _lock:
        if len(_seen) > 500:
            _seen.clear()
        n = _seen[k] = _seen.get(k, 0) + 1
    if n == 1:
        say(f"【出错】{what}：{told}" if more else f"没做成  {what}：{told}", (more + mem()) if more else "")
    elif n & (n - 1) == 0:                              # 第 2、4、8、16… 次
        say(f"同上，第 {n} 次  {what}：{told}")


class _Mem(ctypes.Structure):
    _fields_ = [("n", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(k, ctypes.c_uint64) for k in ("all", "free", "allpage", "freepage", "allv", "freev", "ext")]


class _Mine(ctypes.Structure):
    _fields_ = [("n", ctypes.c_uint32), ("faults", ctypes.c_uint32)] + [(k, ctypes.c_size_t) for k in ("peak", "now", "a", "b", "c", "d", "page", "peakpage")]


def _mem() -> tuple[float, float, float, float]:
    """(这个程序占的, 占过最多的, 电脑还剩的, 电脑一共的)，GB"""
    k, a, b = ctypes.WinDLL("kernel32"), _Mem(n=ctypes.sizeof(_Mem)), _Mine(n=ctypes.sizeof(_Mine))
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    k.GlobalMemoryStatusEx(ctypes.byref(a))
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(b), b.n)
    return b.now / 1e9, b.peak / 1e9, a.free / 1e9, a.all / 1e9


def mem(own: bool = True) -> str:
    try:
        now, peak, free, _ = _mem()
        if not own:
            return f"内存：电脑还剩 {free:.1f} GB"
        return f"内存：这个程序占 {now * 1000:.0f} MB（最多到过 {peak * 1000:.0f}），电脑还剩 {free:.1f} GB"
    except (OSError, AttributeError):
        return "内存：读不到"


def about() -> str:
    """这台电脑和这个版本，查问题要对得上"""
    v = HERE / "版本.txt"                               # 打包给朋友时写进去的
    out = ["版本 " + (v.read_text("utf-8", "replace").strip()[:60] if v.is_file() else time.strftime("%Y-%m-%d %H:%M（没打包的那份，按文件时间）", time.localtime(max(p.stat().st_mtime for p in HERE.glob("*.py")))))]
    try:
        w = sys.getwindowsversion()
        out += [f"Windows {w.major}.{w.minor}.{w.build}"]
    except AttributeError:
        pass
    out += [f"Python {sys.version.split()[0]}", f"处理器 {os.cpu_count()} 线程"]
    try:
        out += [f"内存 {_mem()[3]:.0f} GB，还剩 {_mem()[2]:.1f} GB"]
    except (OSError, AttributeError):
        pass
    try:
        out += [f"这个盘还剩 {shutil.disk_usage(HERE).free / 1e9:.0f} GB"]
    except OSError:
        pass
    return " · ".join(out)


def _char(m: re.Match) -> str:
    """faulthandler 把中文写成 \\u6d82 这样，变回来：不然看不懂，中文的用户名也去不掉"""
    n = int(m[1] or m[2] or m[3], 16)
    return chr(n) if n < 0x110000 else m[0]


def gather(d: Path, code: int | None = None) -> None:
    """把硬崩时写的东西收进日志。还开着的那个涂装管家正占着它自己的文件，删不掉，就跳过"""
    for p in sorted(d.glob("日志_硬崩_*.tmp")):
        try:
            s = re.sub(r"\\(?:x([0-9a-f]{2})|u([0-9a-f]{4})|U([0-9a-f]{8}))", _char, p.read_text("utf-8", "replace").strip())
            p.unlink()
        except OSError:
            continue
        if s:
            say(f"编号 {p.stem.rsplit('_', 1)[-1]} 停掉之前，Python 最后写下的（File 那几行，最上面的就是停在哪）", s)


def _bye(why: str) -> None:
    """正常关掉。日志里只有打开、没有这一行的，就是突然没了"""
    if not _dump:
        return
    say(f"关掉了（{why}）  编号 {os.getpid()}")
    f = _dump.pop()
    try:
        faulthandler.disable()
        n = f.tell() or os.fstat(f.fileno()).st_size
        f.close()
        if not n:
            os.unlink(f.name)
    except (OSError, ValueError):
        pass


def _watch_window() -> None:
    """点黑色小窗口的 ×、关机、注销时 Windows 会先通知一声，趁这时候记一行"""
    names = {2: "关了黑色小窗口", 5: "注销", 6: "关机"}
    kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint32)

    def told(n: int) -> int:
        if n in names:
            _bye(names[n])
        return 0                                        # 0 = 接着按 Windows 平时的来
    _hook.append(kind(told))                            # 要一直留着，不然被回收了就崩
    k = ctypes.WinDLL("kernel32")
    k.SetConsoleCtrlHandler.argtypes = [kind, ctypes.c_int]
    k.SetConsoleCtrlHandler(_hook[0], 1)


def start(d: Path = TOP, side: Path | None = None) -> None:
    """开始记。d：日志放在哪；side：上一本和硬崩时写的那个放哪，不给就放一起"""
    side = side or d
    try:
        side.mkdir(exist_ok=True)
    except OSError:
        side = d
    f = d / "日志.txt"
    try:
        if f.is_file() and f.stat().st_size > BIG:
            f.replace(side / "日志_旧.txt")
    except OSError:
        pass
    _at[:] = [f]
    for x in dict.fromkeys((d, side)):
        gather(x)
    try:
        with open(f, "a", encoding="utf-8") as h:
            h.write("\n")
    except OSError:
        pass
    say(f"======== {time.strftime('%Y-%m-%d')} 打开涂装管家  编号 {os.getpid()} ========", about())
    try:
        _dump.append(open(side / f"日志_硬崩_{os.getpid()}.tmp", "w", encoding="utf-8"))  # noqa: SIM115
        faulthandler.enable(_dump[0])
    except (OSError, RuntimeError):
        pass

    def crash(t, e, tb):
        if not issubclass(t, KeyboardInterrupt):
            _why[0] = "出错停的"
            bad("程序停了", f"{t.__name__} {e}", e.with_traceback(tb))
        sys.__excepthook__(t, e, tb)

    def thread(a):
        if a.exc_type is not SystemExit:
            bad("后台在做的事", f"{a.exc_type.__name__} {a.exc_value}", a.exc_value)
    sys.excepthook, threading.excepthook = crash, thread
    atexit.register(lambda: _bye(_why[0]))
    try:
        _watch_window()
    except (OSError, AttributeError):
        pass


def end(code: int, d: Path = TOP, side: Path | None = None) -> str:
    """涂装管家.cmd 发现程序不是正常停的，叫这里收尾。返回给人看的话"""
    code &= 0xFFFFFFFF
    _at[:] = [d / "日志.txt"]
    gather(side or d)
    why = CODES.get(code, "")
    say(f"【程序停了】退出码 {code if code < 1000 else f'0x{code:08X}'}{f'：{why}' if why else ''}", mem(False))
    return f"\n涂装管家出错停了{f'（{why}）' if why else ''}。经过记在这个文件里，找人看的时候发它就行：\n{_at[0]}\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        n = int(sys.argv[1])
    except (IndexError, ValueError):
        n = 1
    print(end(n, TOP, DATA))
