"""东西放在哪。最外面只留要点的、要看的、用户自己的：涂装管家.cmd、使用说明.md、日志.txt、我的工程、存的图。
代码和网页在 程序（就是这里），缓存和记录在 数据。换新版只换 程序，别的都不用动。"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent                  # 程序
TOP = HERE.parent                                       # 涂装管家
DATA = TOP / "数据"
MOVED = ("记录.json", "我的部位.json", "贴图记录", "校验值缓存.json", "小图缓存", "窗口资料", "日志_旧.txt")      # 2026-12-23 以前散在最外面的


def at(name: str) -> Path:
    """数据里的一样东西在哪。还没挪进来的（挪的时候正被占着）先在老地方接着用"""
    new, old = DATA / name, TOP / name
    if old.exists() and not new.exists():
        return old
    try:
        DATA.mkdir(exist_ok=True)
    except OSError:
        pass
    return new


def move_in() -> list[str]:
    """把散在最外面的记录和缓存挪进 数据。两边都有的不动，挪不动的下次打开再挪。返回说的话，给日志记"""
    said = []
    for n in MOVED:
        old, new = TOP / n, DATA / n
        if not old.exists():
            continue
        if new.exists():
            said.append(f"{n} 里外都有，用 数据 里的，外面的没动")
            continue
        try:
            DATA.mkdir(exist_ok=True)
            old.rename(new)                             # 同一个盘上改个地址，不拷内容：要么挪好了，要么原样
            said.append(f"{n} 挪进了 数据")
        except OSError as e:
            said.append(f"{n} 这次挪不动，先在老地方用：{type(e).__name__}")
    return said
