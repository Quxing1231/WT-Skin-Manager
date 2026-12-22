"""涂装管家：双击 涂装管家.cmd 打开本机网页（只有这台电脑能连，127.0.0.1）。关掉黑色窗口就停。
不上网。只在 War Thunder 的 UserSkins 和旁边的 涂装管家_收起来的 里放 / 挪文件，别人的涂装从不删除、从不覆盖；桌面和下载里的原件只读；只有点了「压小」才会换一种存法（room.py），内容一个字节不变，也不删。
只有这里自己存出来的那几套（记录.json 的 made）才能「换掉上次存的」和「删掉」，都是进回收站。"""
from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import diary
import place

if __name__ == "__main__":
    diary.start(place.TOP, place.DATA)                  # 要在下面这些之前：它们加载不起来也得记下来
    for x in place.move_in():
        diary.say(x)
import ops
import pic
import room
import scan
import works

HERE = Path(__file__).resolve().parent
MEMO = place.at("记录.json")
PICS = place.at("小图缓存")


def memo() -> dict:
    try:
        return json.loads(MEMO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def keep(k: str, v) -> None:
    MEMO.write_text(json.dumps({**memo(), k: v}, ensure_ascii=False), encoding="utf-8")


def made() -> dict[str, str]:
    """这里存出来的涂装：文件夹 → 哪份工程存的。以前的「涂装编辑器」导出的也算自己的"""
    m = memo().get("made")
    return {**works.old_made(), **(m if isinstance(m, dict) else {})}


def own(p: Path, work: str) -> None:
    m = memo().get("made")
    keep("made", {**{k: v for k, v in (m if isinstance(m, dict) else {}).items() if Path(k).is_dir()}, str(p): work})


def game() -> Path | None:
    g = memo().get("game")
    if g and (Path(g) / "UserSkins").is_dir():
        return Path(g)
    return scan.game()


_run = [0.0, False]


def running() -> bool:
    if time.time() - _run[0] > 5:
        try:
            o = subprocess.run(["tasklist", "/NH", "/FO", "CSV", "/FI", "IMAGENAME eq aces*"], capture_output=True, text=True, errors="replace", creationflags=0x08000000).stdout
        except OSError:
            o = ""
        _run[:] = [time.time(), bool(re.search(r'^"aces(?:_be)?\.exe"', o, re.M | re.I))]
    return _run[1]


# 网页只拿到编号，编号 → 那一套在哪：网页传不了任意路径进来
book: dict[str, dict] = {}


def state() -> dict:
    global book
    g, cn = game(), scan.names()
    on = scan.installed(g, cn) if g else []
    off = scan.installed(g, cn, ops.shelf(g)) if g else []
    wait = scan.waiting(g, cn)
    groups = scan.lines(wait, on)
    use: dict[str, list[str]] = {}
    for car, d in scan.chosen().items():
        use.setdefault(d.lower(), []).append(cn.get(car, "") or car)
    scan.crc_save()
    new: dict[str, dict] = {}
    ours = {k.lower() for k in made()}

    def slim(s: dict, kind: str) -> dict:
        """给网页的那份：不带文件清单，带编号和几张预览图"""
        i = s.get("id") or scan.hashlib.sha1(f"{kind}|{s['path']}".encode()).hexdigest()[:12]
        new[i] = s
        return {k: s[k] for k in ("dir", "cars", "size", "t", "miss", "near", "unknown", "baked", "where", "as", "drop", "kind", "older", "also", "rel", "prev") if k in s} | {"id": i, "pics": len(s["tex"]), "stamp": f"{int(s['t'])}{'c' if (car := shot(s).is_file()) else ''}", "shot": car, "made": not s.get("from") and s["path"].lower() in ours}

    def full(s: dict, kind: str) -> dict:
        us = [s["dir"], *(f"{s['dir']}/{d['rel']}" for d in s["deep"])]      # 套了一层的，游戏存档里写成「外层/里层」
        return slim(s, kind) | {"deep": [slim(d, kind) for d in s["deep"]], "use": [c for u in us for c in use.get(u.lower(), [])] if kind == "on" else [], "in": s["in"]}
    out = {"game": str(g) if g else "", "running": running(), "on": [full(s, "on") for s in on], "off": [full(s, "off") for s in off],
           "new": [{k: q[k] for k in ("name", "cars", "on", "done")} | {"vers": [slim(v, "wait") for v in chain(q["vers"])]} for q in groups], "tpl": [slim(s, "wait") for s in wait if s["tpl"]], "works": works.listing(cn)}
    book = new
    diary.once("游戏", f"游戏 {g or '没找到'}，装着 {len(on)} 套，收起来 {len(off)} 套，桌面和下载里 {len(groups)} 组")
    return out


def chain(vs: list[dict]) -> list[dict]:
    """每一版记下「上一版」是谁：同一组里比它早的、最近的那个（作废的不算上一版）"""
    for v in vs:
        older = [o for o in vs if o is not v and scan.when(o) < scan.when(v) and not o["drop"]]
        v["prev"] = max(older, key=scan.when)["id"] if older else ""
    return vs


_seen: dict[tuple, list] = {}


def compared(i: str) -> dict:
    """第 i 版和它的上一版比，改了哪几张贴图"""
    a = book.get(i)
    b = book.get(a.get("prev", "")) if a else None
    if not a or not b:
        return {"prev": "", "list": []}
    k = tuple(json.dumps(s["files"], sort_keys=True) + s["path"] for s in (a, b))
    if k not in _seen:
        with _slow:
            _seen[k] = scan.changes(a, b)
            scan.crc_save()
    return {"prev": b["dir"], "list": _seen[k]}


def raw(s: dict, name: str):
    """一套里的一个文件，拿来比：文件夹里的给打开着的文件，压缩包里的给内容"""
    n = next((x for x in s["files"] if x.lower() == name.lower()), None)
    if not n:
        return None
    if s.get("kind") == "zip":
        return scan.read_in(Path(s["path"]), f"{s['from']}/{n}" if s["from"] else n)
    return open(Path(s["path"]) / n, "rb")  # noqa: SIM115


def where(i: str, n: int, name: str = "") -> dict:
    """第 n 张预览图（或者叫 name 的那张贴图）和上一版的同名贴图哪里不一样"""
    a = book.get(i)
    b = book.get(a.get("prev", "")) if a else None
    if not a or not b or not (name or 0 <= n < len(a["tex"])):
        return {"boxes": []}
    name = name or a["tex"][n]
    with _slow:
        fs = [raw(a, name), raw(b, name) or raw(b, scan.twin(name))]
        try:
            r = pic.boxes(*fs) if None not in fs else None
        finally:
            for f in fs:
                if hasattr(f, "close"):
                    f.close()
    return {"boxes": r or [], "new": fs[1] is None, "cant": r is None and fs[1] is not None}


_slow = threading.Lock()


# ---------- 腾地方 ----------
_job = room.Job(lambda: running())
_looking = threading.Lock()


def tops() -> list[Path]:
    if not book:
        state()
    g = game()
    return room.roots(list(book.values()), [ops.skins(g), g / ops.OFF] if g else [])


def spots_to_press() -> dict:
    return room.look(tops())


def space() -> dict:
    """涂装的贴图占了多少地方、还能腾出多少；正在压就只说压到哪了"""
    if _job.on():
        return {"job": _job.now}
    with _looking:
        r = spots_to_press()
    return {k: r[k] for k in ("size", "disk", "gain")} | {"n": len(r["todo"]), "packed": len(r["done"]), "back": sum(n - d for _, n, d in r["done"]), "job": _job.now or None}


def heaps() -> dict:
    """一套一套列出来给人挑：多大、压了没有、还能腾出多少"""
    if _job.on():
        return {"job": _job.now}
    with _looking:
        t = tops()
        hs = room.heaps(t, room.look(t))
    g, cars = game(), {}
    for s in list(book.values()):                       # 这一堆里的涂装是给哪些车的
        p = Path(s["path"])
        for d in (p, *p.parents):
            cars.setdefault(str(d).lower(), {}).update({c.get("cn") or c["id"]: 1 for c in s["cars"]})
    at = {ops.skins(g): "装着的", g / ops.OFF: "收起来的"} if g else {}

    def spot(h: dict) -> str:
        if h["top"] in at:
            return at[h["top"]]
        p = h["path"].parent                            # 桌面\涂装；自己就是一套的说它在哪：桌面
        return "\\".join({"Desktop": "桌面", "Downloads": "下载"}.get(x, x) for x in p.relative_to(scan.USER).parts) if scan.USER in p.parents else str(p)
    return {"job": None, "list": [{"id": i, "name": h["path"].name, "at": spot(h), "cars": list(cars.get(str(h["path"]).lower(), {}))[:5], "size": h["size"], "disk": h["disk"], "gain": h["gain"],
                                   "n": len(h["todo"]), "packed": len(h["done"]), "back": sum(n - d for _, n, d in h["done"])} for i, h in hs.items()]}


def squeeze(q: dict) -> dict:
    """压小 / 还原 / 停下。only = 只动挑出来的这几套（编号）；even = 游戏开着也做"""
    what = q.get("do")
    if what == "stop":
        _job.stop()
        return {"ok": 1}
    if what not in ("press", "loose"):
        raise ops.Stop("没有这个功能")
    even, only = q.get("even") is True, q.get("only")
    if running() and not even:
        raise ops.Stop("游戏开着，先不动，免得抢硬盘。关了游戏再点")
    if _job.on():
        raise ops.Stop("上一轮还没弄完，等它完了再点")
    with _looking:
        t = tops()
        r = room.look(t)
        if only is not None:
            hs = room.heaps(t, r)
            if not isinstance(only, list) or not only or any(not isinstance(i, str) or i not in hs for i in only):
                raise ops.Stop("挑的这几套里有找不到的，可能刚挪走，重新挑一下")
            r = {k: [x for i in dict.fromkeys(only) for x in hs[i][k]] for k in ("todo", "done")}
            r["todo"].sort(key=lambda x: -x[2])
    todo = r["todo"] if what == "press" else r["done"]
    _job.go(what, todo, even)
    return {"ok": 1, "n": len(todo)}

# ---------- 装到车上看 ----------
_look: list = []


def looker():
    """读游戏外形的那部分（要 numpy）。第一次用到才加载"""
    if not _look:
        sys.path.insert(0, str(HERE / "预览"))
        try:
            import look
        except ImportError as e:
            raise ops.Stop("看车要先装 numpy：打开命令提示符，运行 py -m pip install numpy，再重新打开涂装管家" if "numpy" in str(e) else f"看车的部分坏了：{e}") from e
        _look.append(look)
    return _look[0]


def blk_rules(i: str, car: str) -> list[list[str]]:
    """第 i 套涂装给这辆车的换贴图规矩 [[游戏里的贴图, 用哪张]…]"""
    s = book.get(i)
    if not s:
        raise ops.Stop("这套涂装已经不在原来的地方了，回涂装管家刷新一下")
    r = s.get("rules", {})
    return next((r[b] for b in r if b.rsplit(".", 1)[0].lower() == car.lower()), next(iter(r.values()), []))


def about(i: str) -> dict:
    s = book.get(i)
    if not s:
        raise ops.Stop("这套涂装已经不在原来的地方了，回涂装管家刷新一下")
    mine, out, seen = {c["id"].lower() for c in s["cars"]}, [], set()
    for k, o in sorted(book.items(), key=lambda x: (x[1].get("base") != s.get("base"), -x[1].get("t", 0))):
        same = [c["id"] for c in o.get("cars", []) if c["id"].lower() in mine]
        tag = "收起来的" if ops.OFF in o.get("path", "") else "装着" if not o.get("kind") else "压缩包里" if o["kind"] == "zip" else "没装"
        if same and o.get("tex") and (o["dir"], tag) not in seen:
            seen.add((o["dir"], tag))
            out.append({"id": k, "dir": o["dir"], "cars": same, "tag": tag})
    return {"dir": s["dir"], "cars": s["cars"], "stamp": max((v[1] for v in s.get("files", {}).values()), default=0), "others": out, "prev": book[s["prev"]]["dir"] if s.get("prev") in book else ""} | goes(s)


def goes(s: dict) -> dict:
    """往车上贴图以后存到哪、叫什么"""
    try:
        import stick
        at = stick.home(s)
    except (ImportError, ops.Stop):
        return {}
    used = {o["dir"].lower() for o in book.values()}
    return {"rec": bool(stick.recall(s["dir"])), "next": stick.fresh_name(s, lambda n: n.lower() in used or (at / n).exists()), "to": "桌面" + str(at).split("Desktop", 1)[1] if "Desktop" in at.parts else "下载" + str(at).split("Downloads", 1)[1] if "Downloads" in at.parts else at.name}


_lays: dict[str, list] = {}
FILES = {"/diary.js": "diary.js", "/stick.js": "预览/stick.js", "/edit": "改图/edit.html", "/edit.js": "改图/edit.js", "/edit.css": "改图/edit.css", "/codec.js": "改图/codec.js"}


def keep_layer(q: dict, raw: bytes) -> None:
    """网页一张一张交过来的贴纸层，先放着，等说「存」"""
    try:
        i = json.loads(q.get("i", ""))
        y = {"n": int(i["n"]), "px": raw} if "n" in i else {k: int(i[k]) for k in ("x", "y", "w", "h", "W", "H", "masked")} | {"feel": int(i.get("feel", 0))} | {"t": str(i["t"])[:120], "file": str(i.get("file", ""))[:200], "cover": i.get("cover") if i.get("cover") in ("own", "set", "keep") else "", "px": raw}
        if "n" in y and raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError
    except (ValueError, KeyError, TypeError) as e:
        raise ops.Stop("贴图的数据不完整，再存一次") from e
    sid = str(q.get("sid", ""))[:40]
    for k in [k for k in _lays if k != sid]:
        del _lays[k]                                    # 上一次没存完的不留着占内存
    who = lambda v: (v.get("n"), v.get("t"), v.get("file"))            # noqa: E731
    _lays[sid] = [v for v in _lays.get(sid, []) if who(v) != who(y)] + [y]      # 网页没等到回答会再交一次：同一张只留最后一份
    if len(_lays[sid]) > 120:
        del _lays[sid]
        raise ops.Stop("贴图太多了")


_views: dict[str, dict] = {}                            # 查接缝：看车的网页一个角度一个角度交过来
_seam = threading.Lock()


def keep_view(q: dict, raw: bytes) -> dict:
    """一个角度看出去，每个像素是贴图的哪一点、在车的哪里（每个像素 7 个 float32）"""
    i, sid = str(q.get("i", "")), str(q.get("sid", ""))[:40]
    if not i.isdigit() or int(i) > 19 or len(raw) % 28:
        raise ops.Stop("数据不完整，再查一次")
    for k in [k for k in _views if k != sid]:
        _views.pop(k, None)                             # 上一次没查完的不留着占内存
    _views.setdefault(sid, {})[int(i)] = raw
    return {"ok": 1}


def views(q: dict) -> tuple[list[dict], list[dict], list[int]]:
    """网页交过来的那几个角度 → (每个角度的像素, 每个材质, 第几个角度)。交过的只用一次"""
    got = _views.pop(str(q.get("sid", "")), None)
    if not got or str(q.get("id", "")) not in book:
        raise ops.Stop("数据不完整，再查一次")
    looker()
    import numpy as np
    try:
        w, h = (int(x) for x in q["size"])
        mats = [{"t": str(m["t"]), "all": [str(x) for x in m.get("all", [])], "hide": bool(m["hide"]), "rack": bool(m["rack"])} for m in q["mats"]]
        vs = [{"w": w, "h": h, "px": np.frombuffer(got[k], "<f4").reshape(-1, 7)} for k in sorted(got)]
        if any(len(v["px"]) and not (v["px"][:, 0].max() < w * h and 0 <= v["px"][:, 3].min() and v["px"][:, 3].max() < len(mats)) for v in vs):
            raise ValueError
    except (KeyError, TypeError, ValueError) as e:
        raise ops.Stop("数据不完整，再查一次") from e
    return vs, mats, sorted(got)


def seams(q: dict) -> dict:
    """同一幅画跨过两块贴图，在车上接上没有"""
    vs, mats, nth = views(q)
    import seam
    i, car = str(q["id"]), str(q.get("car", ""))
    with _seam:
        good, bad = seam.run(vs, mats, lambda n: own_texture(i, car, n))
    return {"good": good, "bad": [{"at": t["在车上"], "off": t["错开"], "len": r["len"], "view": nth[r["view"]], "mid": [float(x) for x in r["mid"]]} for r, t in bad], "text": seam.say([t for _, t in bad]) if bad else ""}


def spots(q: dict) -> dict:
    """这一版和上一版不一样的地方，装在车上是哪几处、每处从哪边拍看得清楚"""
    vs, mats, nth = views(q)
    import change
    i, car = str(q["id"]), str(q.get("car", ""))
    b = str(book[i].get("prev", ""))
    if b not in book:
        raise ops.Stop("没找到上一版")
    try:
        plan = [[float(x) for x in q["plan"][k]] for k in nth]
        if any(len(p) != 2 for p in plan):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise ops.Stop("数据不完整，再查一次") from e
    with _seam:
        ss, info = change.run(vs, plan, mats, lambda n: car_texture(i, car, n), lambda n: car_texture(b, car, n))
    return {"prev": b, "old": book[b]["dir"], "new": book[i]["dir"], "shots": ss, "more": bool(info.get("more"))}


def install(g: Path, s: dict, swap: bool) -> str:
    """把桌面上 / 压缩包里的一套放进游戏。swap：装着的同一套旧版收起来"""
    retire = []
    if swap:
        cn = scan.names()
        on = scan.installed(g, cn)
        q0 = next((x for x in scan.lines(scan.waiting(g, cn), on) if any(v["path"] == s["path"] and v.get("from", "") == s.get("from", "") for v in x["vers"])), None)
        retire = q0["on"] if q0 else []
    was = [cn_of(c) for c, d in scan.chosen().items() if d.split("/")[0] in retire and d != s["dir"]]
    return ops.put_in(g, s, retire) + (f"。{'、'.join(was)} 在游戏里选的还是旧的那套，要重新选一下" if was else "")


def save_stick(q: dict) -> dict:
    """工作台里的「存」：出一套新的（或者换掉同一份工程上次存的），要的话直接放进游戏"""
    import stick
    s, got = book.get(str(q.get("id", ""))), _lays.pop(str(q.get("sid", "")), [])
    lays, pics = [y for y in got if "n" not in y], {y["n"]: y["px"] for y in got if "n" in y}
    if not s or not Path(s["path"]).exists():
        raise ops.Stop("这套涂装已经不在原来的地方了，回涂装管家刷新一下")
    g, name, work = game(), str(q.get("name", "")).strip(), str(q.get("work", ""))[:80]
    if ops.BAD.search(name) or name.strip(". ") != name or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):      # 带斜杠的会跑到别的文件夹去
        raise ops.Stop(f"文件夹不能叫这个名字：{name}。不要用 \\ / : * ? \" < > | 这些符号")
    out, put, mine = stick.home(s) / name, str(q.get("game", "")), {k.lower(): v for k, v in made().items()}
    again = bool(q.get("replace")) and bool(work) and out.is_dir() and mine.get(str(out).lower()) == work and out != Path(s["path"])
    inside = g / "UserSkins" / name if g else None
    if put and not g:
        raise ops.Stop("没找到 War Thunder，先回首页填一下游戏文件夹，或者先不放进游戏")
    if put and inside.exists() and mine.get(str(inside).lower()) != work:
        raise ops.Stop(f"游戏里已经有一套叫 {name} 的了，换个名字，不会覆盖")
    if name and not again and (out.exists() or any(o["dir"].lower() == name.lower() and o["path"].lower() != str(inside).lower() for o in book.values())):
        raise ops.Stop(f"已经有一套叫 {name} 的了，换个名字，不会覆盖")
    to = out.with_name(f".{name}.换") if again else out
    if again and to.exists():
        shutil.rmtree(to)                               # 上次换到一半剩下的，是自己建的
    with _slow:
        r = stick.build(s, str(q.get("car", "")), to, lays, lambda t: looker().original(g, t.lower()) if g else None, (lambda c, t: looker().uses(g, c, t)) if g else None)
    if again:
        if not works.recycle(out):
            shutil.rmtree(to, ignore_errors=True)
            raise ops.Stop(f"上次存的「{name}」挪不进回收站，是不是有程序开着它？这次先换个名字存")
        ops.mv(to, out)
    if work:
        own(out, work)
    r2 = q.get("rec")
    if isinstance(r2, dict) and isinstance(r2.get("list"), list) and pics:
        try:
            stick.remember(name, s, str(q.get("car", "")), {"list": r2["list"], "opt": r2.get("opt", {}), "skip": r2.get("skip", [])}, pics)
        except OSError:
            pass                                        # 记不下来不影响涂装
    said = {"ok": "存好了", "dir": name, "path": str(out), "n": len(r["改了"]) + len(r["新加"]), "again": again, "game": False}
    if put:
        item = scan.label(scan.folder(out, scan.names()), name) | {"kind": "dir", "from": ""}
        try:
            if inside.is_dir():                         # 上次存的就装在那里：换成这次的，游戏里不用重新选
                gone = ops.renew(g, item, name)
                works.recycle(gone)
                said["say"] = f"游戏里的「{name}」也换成这次的了"
            else:
                said["say"] = install(g, item, put == "swap")
            own(inside, work)
            said["game"] = True
        except (ops.Stop, OSError) as e:
            said["warn"] = f"涂装存好了，但是没放进游戏：{e if isinstance(e, ops.Stop) else '游戏或者别的程序正开着那个文件夹'}。回首页点「换上这版」再试"
    state()                                             # 底子可能被收起来、换了地方：编号重新数一遍
    said["base"] = works.find_base({"path": s["path"], "from": s.get("from", ""), "dir": s["dir"]}, book)
    said["id"] = next((k for k, o in book.items() if o["path"].lower() == str(out).lower()), "")
    return said


def redo(q: dict, why: str) -> tuple:
    """网页上点的那一套 → (现在的内容, 车, 读外形的, 游戏在哪)。why：要游戏外形来干什么"""
    s, g = book.get(str(q.get("id", ""))), game()
    if not s or not Path(s["path"]).exists():
        raise ops.Stop("这套涂装已经不在原来的地方了，刷新一下")
    if not g:
        raise ops.Stop(f"没找到 War Thunder，要读游戏里的外形才知道{why}")
    if not s["cars"]:
        raise ops.Stop("这套涂装里没有 .blk，不知道是哪辆车的")
    k, car = looker(), s["cars"][0]
    if s.get("kind") != "zip":                          # 可能又改过了：按现在的文件来
        s = s | {n: v for n, v in (scan.folder(Path(s["path"]), {}) or {}).items() if n in ("files", "rules", "sets")}
    return s, car, k, g


def shine(q: dict) -> dict:
    """换质感：金属漆、亮漆、哑光。只动画过的地方的反光，存成新的一版"""
    s, car, k, g = redo(q, "哪张贴图管反光")
    import shine as M
    import stick
    with _slow:
        lays, say = M.layers(s, car["id"], k, g, str(q.get("style", "")))
        if not lays:
            return {"ok": "这一套没有画过的地方，或者画的都在履带、轮子上，没有存新的"}
        to = goes(s)
        out = stick.home(s) / to["next"]
        stick.build(s, car["id"], out, lays, lambda t: k.original(g, t.lower()), lambda c, t: k.uses(g, c, t))
    own(out, "")
    state()
    return {"ok": f"存好了：{out.name}，在 {to['to']}。{'、'.join(dict.fromkeys(scan.part(car['id'], r['t'][:-2] + '_c', r['t'][:-2]) for r in say))} 换成了{M.NAMES[q['style']]}，画和凹凸没动，原来那套也没动。先点「装到车上看」转一圈",
            "dir": out.name, "path": str(out), "id": next((i for i, o in book.items() if o["path"].lower() == str(out).lower()), "")}


def smooth(q: dict) -> dict:
    """把画上透出来的防滑纹压平，存成新的一版，放在原来那套旁边。原来那套不动"""
    s, car, k, g = redo(q, "哪里是防滑纹")
    import grain
    import stick
    with _slow:
        gs = grain.rough(s, car["id"], k, g)
        if not gs:
            return {"ok": "这一套不用压：画上没有透出来的防滑纹。没有存新的"}
        to = goes(s)
        out = stick.home(s) / to["next"]
        stick.build(s, car["id"], out, [grain.layer(r, grain.fit(r["mask"], r["w"], r["h"])) for r in gs], lambda t: k.original(g, t.lower()), lambda c, t: k.uses(g, c, t))
    own(out, "")
    state()
    return {"ok": f"存好了：{out.name}，在 {to['to']}。压平了 {'、'.join(dict.fromkeys(scan.part(car['id'], r['t'][:-2] + '_c', r['t'][:-2]) for r in gs))} 上的防滑纹，颜色、反光、螺丝和板缝没动，原来那套也没动" + (f"。是按 {car['cn'] or car['id']} 的外形压的" if len(s["cars"]) > 1 else ""),
            "dir": out.name, "path": str(out), "id": next((i for i, o in book.items() if o["path"].lower() == str(out).lower()), "")}


def delete(q: dict) -> dict:
    """删进回收站：没做完的工程、这里自己存出来的涂装。别人的涂装不给删"""
    todo, ours = [], {k.lower() for k in made()}
    for n in q.get("works", []):
        p = works.where(n)
        if p.is_dir():
            todo.append((f"没做完的「{n}」", p))
    for i in q.get("skins", []):
        s = book.get(str(i))
        if not s or s.get("from") or s["path"].lower() not in ours:
            raise ops.Stop("只能删在这里存出来的涂装。别人的，点「收起来」就行")
        todo.append((f"「{s['dir']}」", Path(s["path"])))
    bad = [n for n, p in todo if p.exists() and not works.recycle(p)]
    if bad:
        raise ops.Stop(f"{'、'.join(bad)} 没删掉，是不是游戏或者别的程序正开着？关掉再试")
    return {"ok": f"{'、'.join(n for n, _ in todo)} 移到回收站了" if todo else "已经没有了"}


def shape(i: str, car: str, load: str = "") -> bytes:
    g, k = game(), looker()
    if not g:
        raise ops.Stop("没找到 War Thunder")
    if not re.fullmatch(r"[\w.\-]{1,80}", car) or not re.fullmatch(r"@|=?[\w.\-:,]{0,900}", load):
        raise ops.Stop("车辆代号不对")
    with _slow:
        try:
            return k.pack(g, car, [f for f, _ in blk_rules(i, car)], load=load)
        except k.D.Bad as e:
            raise ops.Stop(f"{e}（游戏刚大更新过的话，可能是改了格式）") from e
        except (KeyError, IndexError, ValueError, TypeError, OSError, k.struct.error, k.D.zlib.error) as e:
            raise ops.Stop(f"这辆车的外形读不出来（{type(e).__name__}）。可能是游戏更新改了格式，不影响装涂装") from e


def arms(i: str, car: str) -> dict:
    """这架飞机能挂什么（看车网页的「挂弹」），有没有座舱能坐进去看。坦克、读不出来的给空的"""
    g, k = game(), looker()
    if not g or not re.fullmatch(r"[\w.\-]{1,80}", car):
        return {"sets": [], "seat": False, "cabin": []}
    import arms as A
    with _slow:
        try:
            cab = k.cabin(g, car)
            seat = True
        except (*A.BAD, OSError, TypeError, AttributeError):
            cab, seat = [], False
        try:
            out = A.menu(g, car)
        except (*A.BAD, OSError, TypeError):
            return {"sets": [], "seat": seat, "cabin": cab}
    fs = {f.lower().rstrip("*") for f, t in blk_rules(i, car)}
    hit = lambda t: t in fs  # noqa: E731
    return {"sets": [{"name": x["name"], "title": x["title"], "own": sum(map(hit, x["tex"])), "all": len(x["tex"])} for x in out], "seat": seat, "cabin": cab}


def own_texture(i: str, car: str, name: str) -> tuple[bytes, str] | None:
    """车上的一张贴图在涂装里换成了哪个文件。没换过的给 None"""
    s, low = book.get(i), name.lower()
    for f, t in blk_rules(i, car):
        if low and low == f.lower().rstrip("*"):         # 末尾的 * 是名字的记号，不是「后面随便什么」：su_35s_c* 不管 su_35s_cockpit_c
            n = next((x for x in s["files"] if x.lower() == t.lower()), None)
            if n:
                p = Path(s["path"])
                return (scan.read_in(p, f"{s['from']}/{n}" if s["from"] else n) if s.get("kind") == "zip" else (p / n).read_bytes()), n
    return None


def car_texture(i: str, car: str, name: str) -> tuple[bytes, str] | None:
    """车上的一张贴图：涂装里换了就给涂装的，没换就给游戏原版的"""
    if r := own_texture(i, car, name):
        return r
    low = name.lower()
    with _slow:
        r = looker().original(game(), low)
    return (r, "") if r else None


def is_set(i: str, car: str, name: str) -> bool:
    """这张贴图是用 set_tex 换的吗（那种的透明通道 255 = 用自己画的，和 replace_tex 反过来）"""
    s = book.get(i) or {}
    v = s.get("sets", {})
    fs = next((v[b] for b in v if b.rsplit(".", 1)[0].lower() == car.lower()), next(iter(v.values()), []))
    return any(name.lower() == f.rstrip("*").lower() for f in fs)


SHOTS = place.TOP / "存的图"


def keep_shot(name: str, png: bytes) -> str:
    """看车网页存的图。同名的不盖掉，后面加 (2)(3)。返回文件名"""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name.removesuffix(".png")).strip(" .")[:120] or "涂装"
    SHOTS.mkdir(exist_ok=True)
    p = next(p for k in range(1, 10000) if not (p := SHOTS / f"{s}{f' ({k})' if k > 1 else ''}.png").exists())
    p.write_bytes(png)
    return p.name


def cn_of(car: str) -> str:
    return scan.names().get(car, "") or car


def shot(s: dict) -> Path:
    """这套涂装「装在车上」的小图存在哪（涂装改过就换一张）"""
    return PICS / ("车_" + scan.hashlib.sha1(f"{s['path']}|{s.get('from', '')}|{sorted(map(str, s.get('files', {}).items()))}".encode()).hexdigest()[:20] + ".png")


_pic = threading.Semaphore(3)


def picture(i: str, n: int, side: int) -> tuple[bytes, str] | None:
    """第 i 套涂装的第 n 张预览图，缩到 side。算过的存在 小图缓存 里"""
    s = book.get(i)
    if not s or not 0 <= n < len(s["tex"]):
        return None
    if n == 0 and side <= 200 and shot(s).is_file():
        return shot(s).read_bytes(), "image/png"
    side, name, src = 480 if side > 200 else 160, s["tex"][n], Path(s["path"])
    f = src if s.get("kind") == "zip" else src / name
    st = f.stat()
    key = PICS / (scan.hashlib.sha1(f"{f}|{s.get('from', '')}|{name}|{st.st_mtime_ns}|{st.st_size}|{side}".encode()).hexdigest()[:20] + ".png")
    if key.is_file():
        return key.read_bytes(), "image/png"
    with _pic:
        if s.get("kind") == "zip":
            r = pic.small(scan.read_in(f, f"{s['from']}/{name}" if s["from"] else name), name, side)
        else:
            with open(f, "rb") as h:
                r = pic.small(h, name, side)
    if r and r[1] == "image/png" and not name.lower().endswith(".png"):
        try:
            PICS.mkdir(exist_ok=True)
            t = key.with_suffix(f".{threading.get_ident()}.tmp")
            t.write_bytes(r[0])
            t.replace(key)
        except OSError:
            pass
    return r


def tidy() -> None:
    """小图缓存太多时把最久没用的清掉（只清自己生成的小图）"""
    fs = sorted(PICS.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True) if PICS.is_dir() else []
    for p in fs[800:]:
        p.unlink(missing_ok=True)


# 日志里记哪些：点了会动文件的、要算一阵的。小图、贴图、自动保存、隔一会问一次的不记（出了错都记）
DOES = {"GET /look": "装到车上看", "GET /edit": "改图", "GET /api/shape": "读车的外形", "GET /api/work": "打开没改完的", "GET /api/heaps": "列出每套多大",
        "POST /api/install": "放进游戏", "POST /api/pack": "打包发人", "POST /api/room": "压小、还原", "POST /api/smooth": "压平防滑纹", "POST /api/shine": "换质感", "POST /api/stick_save": "存成涂装",
        "POST /api/delete": "删掉", "POST /api/switch": "收起、放回", "POST /api/lift": "分成几套", "POST /api/fix": "改好贴图名", "POST /api/game": "填游戏文件夹", "POST /api/seams": "查接缝", "POST /api/spots": "新旧对比图", "POST /api/shot": "存图片"}


def named(path: str, q: dict | None = None) -> str:
    """网页要的东西说成人话，写日志用：哪一套、哪辆车、选了什么"""
    a = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(path).query)) | {k: v for k, v in (q or {}).items() if isinstance(v, (str, int, float)) and k != "sign"}
    s = book.get(str(a.get("id", "")))
    if s:
        a["id"] = s["dir"]
    return " ".join(str(v)[:80] if k == "id" else f"{k}={str(v)[:80]}" for k, v in a.items() if v not in ("", None, False) and k not in ("sid", "v", "s"))


def oops(raw: bytes) -> None:
    """网页（diary.js）交过来的一条：看车画面断了、网页里的程序出错、打开和离开"""
    try:
        q = json.loads(raw[:20000].decode("utf-8", "replace"))
        at, kind, text, more = (re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(q.get(k, ""))) for k in ("at", "kind", "text", "more"))
    except (ValueError, AttributeError):
        return
    page = {"/": "首页", "/look": "看车", "/edit": "改图"}.get(urllib.parse.urlparse(at).path, "网页")
    where_ = f"{page} {named(at)}".strip()
    if kind == "显卡":
        return diary.once("显卡", f"显卡 {text[:300]}，{more[:100]}")
    diary.say(f"{'【网页出错】' if kind == '出错' else '网页'}{kind if kind != '出错' else ''}  {where_}{'：' if text else ''}{text[:1000]}", more[:4000])


class Handler(http.server.BaseHTTPRequestHandler):
    lock = threading.Lock()
    said, ask = None, None                              # 日志：正在做哪一件、从什么时候开始；网页交过来的内容

    def log_message(self, *a):
        pass

    def what(self) -> str:
        p = f"{self.command} {urllib.parse.urlparse(self.path).path}"
        return f"{DOES.get(p, p)} {named(self.path, self.ask)}".strip()

    def tell(self, q: dict | None = None) -> None:
        """开始做一件事，先记一行：做到一半崩了，日志里最后一行就是它"""
        self.ask = q
        if f"{self.command} {urllib.parse.urlparse(self.path).path}" in DOES:
            self.said = (self.what(), time.time())
            diary.say(self.said[0])

    def work(self, f) -> None:
        """做网页要的一件事。没接住的错也要记下来、告诉网页，不能让它干等"""
        try:
            f()
        except ConnectionError:                         # 网页自己走开了
            pass
        except Exception as e:  # noqa: BLE001
            self.send({"err": f"出错了：{type(e).__name__} {e}"}, code=500)
        if self.said and time.time() - self.said[1] > 2:
            diary.say(f"  做完了，{time.time() - self.said[1]:.0f} 秒：{self.said[0]}", diary.mem())

    def send(self, body, kind="application/json; charset=utf-8", code=200, extra=None):
        if code >= 400 and isinstance(body, dict) and (code != 404 or sys.exc_info()[1]):
            self.said = None
            diary.bad(self.what(), str(body.get("err", "")), sys.exc_info()[1])
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(b))), ("Cache-Control", "max-age=86400" if kind.startswith("image/") else "no-store"), ("X-Content-Type-Options", "nosniff"), *(extra or {}).items()):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def need(self) -> Path:
        g = game()
        if not g:
            raise ops.Stop("没找到 War Thunder，先在上面填一下游戏文件夹")
        return g

    def one(self, q: dict, g: Path) -> str:
        """按编号找到 UserSkins / 收起来的 里的一套，返回它第一层的文件夹名"""
        s = book.get(str(q.get("id", "")))
        if not s or s.get("kind") or not Path(s["path"]).is_dir():
            raise ops.Stop("这套涂装已经不在原来的地方了，刷新一下")
        return s["dir"]

    def run(self, q: dict):
        p = urllib.parse.urlparse(self.path).path
        if p == "/":
            return self.send((HERE / "page.html").read_bytes(), "text/html; charset=utf-8")
        if p == "/api/state":
            return self.send(state())
        if self.command != "POST":
            return self.send({"err": "没有这个页面"}, code=404)
        if p == "/api/game":
            g = Path(str(q.get("path", "")).strip().strip('"'))
            g = next((x for x in (g, *g.parents) if (x / "UserSkins").is_dir() or (x / "aces.vromfs.bin").is_file()), None) if g.is_absolute() else None
            if not g:
                raise ops.Stop("这个文件夹不像 War Thunder 的游戏文件夹（里面没有 UserSkins）。Steam 里右键 War Thunder → 管理 → 浏览本地文件，把地址栏复制过来")
            (g / "UserSkins").mkdir(exist_ok=True)
            keep("game", str(g))
            return self.send({"ok": "找到了"})
        if p == "/api/install":
            g, s = self.need(), book.get(str(q.get("id", "")))
            if not s or s.get("kind") not in ("dir", "zip") or not Path(s["path"]).exists():
                raise ops.Stop("这一套不在原来的地方了，刷新一下")
            if s["kind"] == "dir":                      # 可能又改过了：按现在的文件装
                now = scan.folder(Path(s["path"]), {})
                if not now:
                    raise ops.Stop("这个文件夹里现在没有 .blk 了，刷新一下")
                s = s | {"files": now["files"]}
            return self.send({"ok": install(g, s, bool(q.get("swap")))})
        if p == "/api/pack":
            s = book.get(str(q.get("id", "")))
            if not s:
                raise ops.Stop("这套涂装已经不在原来的地方了，刷新一下")
            z, new = ops.pack(s)
            return self.send({"ok": (f"打包好了：{z}" if new else f"已经有一份一模一样的：{z}") + f"（{z.stat().st_size / 1e6:.0f} MB）。发给别人，对方解压到游戏的 UserSkins 里就能用"})
        if p == "/api/room":
            return self.send(squeeze(q))
        if p == "/api/smooth":
            return self.send(smooth(q))
        if p == "/api/shine":
            return self.send(shine(q))
        if p == "/api/stick_save":
            return self.send(save_stick(q))
        if p == "/api/delete":
            return self.send(delete(q))
        if p == "/api/parts":
            works.save_parts(q.get("mine"))
            return self.send({"ok": 1})
        if p == "/api/work_new":
            return self.send({"name": works.claim(q.get("name", ""))})
        if p == "/api/work":
            lost = works.save(q, book.get(str(q.get("id", ""))))
            if isinstance(q.get("sign"), str) and q["sign"].strip() and q["sign"] != memo().get("sign"):
                keep("sign", q["sign"].strip()[:60])    # 上次写的字，下次「写字」直接用
            return self.send({"lost": lost.split("|")[1:]} if lost else {"ok": 1})
        if p in ("/api/switch", "/api/lift", "/api/fix"):
            g = self.need()
            name = self.one(q, g)
            return self.send({"ok": ops.switch(g, name, bool(q.get("on"))) if p == "/api/switch" else ops.lift(g, name) if p == "/api/lift" else ops.fix(g, name, scan.names())})
        if p == "/api/open":
            g, s = game(), book.get(str(q.get("id", "")))
            d = SHOTS if q.get("what") == "shots" else {"skins": ops.skins(g), "off": g / ops.OFF}.get(q.get("what")) if g else None
            if s:
                d = Path(s["path"])
                d = d if d.is_dir() else d.parent
            if d and d.is_dir():
                os.startfile(d)  # noqa: S606
                return self.send({"ok": 1})
            raise ops.Stop("还没有这个文件夹")
        return self.send({"err": "没有这个功能"}, code=404)

    def studio(self, p: str, a: dict):
        """工作台要的东西"""
        if p == "/api/parts":
            return self.send(works.parts())
        if p == "/api/work_img":
            b = works.pic_at(a.get("name", ""), a.get("id", "")).read_bytes()
            return self.send(b, works.kind(b[:8]) or "application/octet-stream", extra={"Cache-Control": "no-store"})
        if not book:
            state()                                     # 工作台的网页一直开着、黑色小窗口重开过：编号要重新数一遍
        if p == "/api/work":
            d = works.load(a.get("name", ""), book, game(), bool(a.get("old")))
            d["saved"] = d.get("saved") if any(Path(k).name == d.get("saved") and v == d["name"] and Path(k).is_dir() for k, v in made().items()) else ""
            return self.send(d)
        s = book.get(a.get("id", ""))
        if not s:
            raise ops.Stop("这套涂装已经不在原来的地方了，回涂装管家刷新一下")
        if p == "/api/skin":
            return self.send({"dir": s["dir"], "cars": s["cars"], "textures": works.textures(s, a.get("car", "")), "baked": s.get("baked", False), "game": bool(game()), "sign": memo().get("sign", "")} | goes(s))
        import stick
        n = next((x for x in s["files"] if x.lower() == a.get("f", "").lower()), None)
        if not n:
            raise ops.Stop(f"这套涂装里没有 {a.get('f', '')}")
        return self.send(stick.take(s, n), "application/octet-stream")

    def go(self, body: dict):
        host, org = self.headers.get("Host", ""), self.headers.get("Origin")
        if host != f"127.0.0.1:{self.server.server_port}" or org not in (None, f"http://{host}"):
            return self.send({"err": "不允许"}, code=403)
        u = urllib.parse.urlparse(self.path)
        self.tell(body)
        try:
            if self.command == "GET" and u.path == "/api/pic":                        # 图不排队等别的操作
                a = dict(urllib.parse.parse_qsl(u.query))
                r = picture(a.get("id", ""), int(a.get("n", "0")), int(a.get("s", "160")))
                return self.send(r[0], r[1]) if r else self.send({"err": "没有预览"}, code=404)
            if self.command == "GET" and u.path in ("/api/stick_rec", "/api/stick_pic"):
                import stick
                a = dict(urllib.parse.parse_qsl(u.query))
                s = book.get(a.get("id", ""))
                r = stick.recall(s["dir"]) if s else None
                if not r:
                    raise ops.Stop("没有找到上次贴图的记录")
                if u.path == "/api/stick_pic":
                    return self.send((stick.memo_dir(s["dir"]) / f"{int(a.get('n', '0'))}.png").read_bytes(), "image/png", extra={"Cache-Control": "no-store"})
                b = next((k for k, o in book.items() if o["path"] == r["base"] and o.get("from", "") == r["from"]), "")
                if not b:
                    raise ops.Stop(f"上次是在「{r['dir']}」上贴的，那一套已经不在原来的地方了，只能在现在这一套上接着贴")
                return self.send({"base": b, **{k: r.get(k) for k in ("list", "opt", "skip", "car")}})
            if self.command == "GET" and u.path in FILES:
                return self.send((HERE / FILES[u.path]).read_bytes(), f"text/{ {'.js': 'javascript', '.css': 'css'}.get(u.path[u.path.rfind('.'):], 'html')}; charset=utf-8")
            if self.command == "GET" and u.path in ("/api/skin", "/api/file", "/api/parts", "/api/work", "/api/work_img"):
                return self.studio(u.path, dict(urllib.parse.parse_qsl(u.query)))
            if self.command == "GET" and u.path in ("/look", "/api/about", "/api/shape", "/api/tex", "/api/arms"):
                a = dict(urllib.parse.parse_qsl(u.query))
                i, car = a.get("id", ""), a.get("car", "")
                if u.path == "/look":
                    return self.send((HERE / "预览/look.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/api/about":
                    return self.send(about(i))
                if u.path == "/api/shape":
                    return self.send(shape(i, car, a.get("load", "")), "application/octet-stream")
                if u.path == "/api/arms":
                    return self.send(arms(i, car))
                r = car_texture(i, car, a.get("t", ""))
                return self.send(r[0], "application/octet-stream", extra={"X-From": urllib.parse.quote(r[1]), "X-Part": urllib.parse.quote(scan.part(car, a.get("t", ""), a.get("t", "")))} | ({"X-Set": "1"} if r[1] and is_set(i, car, a.get("t", "")) else {})) if r else self.send({"err": "没有这张贴图"}, code=404)
            if self.command == "GET" and u.path in ("/api/room", "/api/heaps"):
                return self.send(space() if u.path == "/api/room" else heaps())
            if self.command == "GET" and u.path in ("/api/changes", "/api/where"):
                a = dict(urllib.parse.parse_qsl(u.query))
                return self.send(compared(a.get("id", "")) if u.path == "/api/changes" else where(a.get("id", ""), int(a.get("n", "0")), a.get("f", "")))
            if self.command == "POST" and u.path != "/api/room":
                with Handler.lock, _job.one:            # 正在压一个文件的时候挪不动它在的文件夹：等它压完这一个（不到一秒）
                    return self.run(body)
            with Handler.lock:
                self.run(body)
        except ops.Stop as e:
            self.send({"err": str(e)}, code=400)
        except PermissionError as e:
            self.send({"err": f"Windows 不让动这个文件：{Path(e.filename or '').name}。是不是游戏或者别的程序正开着它？一个都没有动"}, code=400)
        except ConnectionError:
            pass
        except Exception as e:  # noqa: BLE001
            self.send({"err": f"出错了：{type(e).__name__} {e}"}, code=500)

    def do_GET(self):
        self.work(lambda: self.go({}))

    def do_POST(self):
        self.work(self.post)

    def post(self):
        n = str(self.headers.get("Content-Length", ""))
        u = urllib.parse.urlparse(self.path)
        if not n.isdigit() or int(n) > {"/api/stick": 8192 * 8192 * 4, "/api/work_img": 200_000_000, "/api/work": 50_000_000, "/api/seam_view": 2400 * 1600 * 28, "/api/shot": 100_000_000}.get(u.path, 1_000_000):
            return self.send({"err": "请求不对：没有长度"}, code=400)
        raw = self.rfile.read(int(n))
        if u.path == "/api/oops":                       # 网页那边出的错：不排队，别的事卡住了也要记得下来
            host, org = self.headers.get("Host", ""), self.headers.get("Origin")
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}":
                return self.send({"err": "不允许"}, code=403)
            oops(raw)
            return self.send({"ok": 1})
        if u.path == "/api/stick":                      # 往车上贴图：烘焙好的一张贴纸层
            host, org = self.headers.get("Host", ""), self.headers.get("Origin")
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}":
                return self.send({"err": "不允许"}, code=403)
            try:
                keep_layer(dict(urllib.parse.parse_qsl(u.query)), raw)
            except ops.Stop as e:
                return self.send({"err": str(e)}, code=400)
            return self.send({"ok": 1})
        if u.path in ("/api/seam_view", "/api/seams", "/api/spots"):      # 查接缝、对比图：算十来秒，不占着别的操作
            host, org = self.headers.get("Host", ""), self.headers.get("Origin")
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}":
                return self.send({"err": "不允许"}, code=403)
            try:
                if u.path != "/api/seam_view":
                    self.tell(json.loads(raw))
                return self.send(keep_view(dict(urllib.parse.parse_qsl(u.query)), raw) if u.path == "/api/seam_view" else (seams if u.path == "/api/seams" else spots)(json.loads(raw)))
            except (ops.Stop, OSError, ValueError) as e:
                return self.send({"err": str(e) if isinstance(e, ops.Stop) else "这套涂装的文件读不出来，刷新一下再试"}, code=400)
        if u.path == "/api/work_img":                   # 工程里用到的原图，一张一张交
            host, org, a = self.headers.get("Host", ""), self.headers.get("Origin"), dict(urllib.parse.parse_qsl(u.query))
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}":
                return self.send({"err": "不允许"}, code=403)
            try:
                works.save_pic(a.get("name", ""), a.get("id", ""), raw)
            except (ops.Stop, OSError) as e:
                return self.send({"err": str(e)}, code=400)
            return self.send({"ok": 1})
        if u.path == "/api/shot":                       # 看车网页存的图：放在固定的地方，不进「下载」里找
            host, org = self.headers.get("Host", ""), self.headers.get("Origin")
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}" or raw[:8] != b"\x89PNG\r\n\x1a\n":
                return self.send({"err": "不允许"}, code=403)
            self.tell()
            try:
                return self.send({"ok": keep_shot(dict(urllib.parse.parse_qsl(u.query)).get("name", ""), raw)})
            except OSError as e:
                return self.send({"err": f"存不进去：{e}"}, code=400)
        if u.path == "/api/thumb":                      # 看车的网页把画好的小图交回来
            host, org = self.headers.get("Host", ""), self.headers.get("Origin")
            s = book.get(dict(urllib.parse.parse_qsl(u.query)).get("id", ""))
            if host != f"127.0.0.1:{self.server.server_port}" or org != f"http://{host}" or not s or raw[:8] != b"\x89PNG\r\n\x1a\n":
                return self.send({"err": "不允许"}, code=403)
            PICS.mkdir(exist_ok=True)
            shot(s).write_bytes(raw)
            return self.send({"ok": 1})
        try:
            b = json.loads(raw.decode("utf-8")) if len(raw) == int(n) else None
        except ValueError:
            b = None
        if not isinstance(b, dict):
            return self.send({"err": "请求不对：不是完整的 JSON 对象"}, code=400)
        self.go(b)


WIN = place.at("窗口资料")                               # 涂装管家自己那个 Edge 窗口的资料，和平时用的 Edge 分开
# 关掉：鼠标手势（右键拖会被抢）；新资料夹自动用 Windows 账号登录、开始同步（不能把用户的浏览数据同步进 111）
# --disable-component-update：新资料夹会自己下几百 MB 的 Edge 组件（广告过滤表、购物、语言模型……），这里一样都用不上
OFF = "msEdgeMouseGestureSupported,msEdgeMouseGestureDefaultEnabled,msImplicitSignin,msBrowserSyncConfirmationSupported,msSeamlessWebToBrowserSignIn,msEnableWebToBrowserSignIn,msEnableAADWebToBrowserSignIn"


def edge() -> Path | None:
    for b in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = Path(b) / "Microsoft" / "Edge" / "Application" / "msedge.exe" if b else None
        if p and p.is_file():
            return p
    return None


def show(url: str) -> None:
    """单独开一个 Edge 窗口，在这个窗口里关掉鼠标手势：右键拖是平移，不能被手势抢走。不登录、不同步，平时用的 Edge 不受影响。没有 Edge 就用默认浏览器"""
    e = edge()
    if e:
        try:
            p = subprocess.Popen([str(e), f"--user-data-dir={WIN}", "--no-first-run", "--no-default-browser-check", f"--disable-features={OFF}", "--disable-component-update", "--start-maximized", f"--app={url}"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            threading.Thread(target=gone, args=(p, time.time()), daemon=True).start()
            return
        except OSError as x:
            diary.bad("开 Edge 窗口", str(x), x)
    diary.say("没用上 Edge，用默认浏览器打开的")
    webbrowser.open(url)


def gone(p: subprocess.Popen, t: float) -> None:
    """等那个 Edge 窗口关掉，记下是正常关的还是崩的。窗口本来就开着时，新开的这个把网址交给它，自己马上就停"""
    n = p.wait() & 0xFFFFFFFF
    diary.say(f"【窗口崩了】Edge 的退出码 0x{n:08X}" if n >= 0x80000000 else f"Edge 窗口关了（开了 {time.time() - t:.0f} 秒，退出码 {n}）")


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128                            # 默认只排 5 个：网页一口气要几十张贴图时会被拒

    def handle_error(self, request, client_address):
        if not isinstance(e := sys.exc_info()[1], ConnectionError):
            diary.bad("回答网页", f"{type(e).__name__} {e}", e)
            super().handle_error(request, client_address)


def serve():
    s = Server(("127.0.0.1", 0), Handler)
    return s, f"http://127.0.0.1:{s.server_port}/"


if __name__ == "__main__":
    for st in (sys.stdout, sys.stderr):
        st.reconfigure(encoding="utf-8", errors="replace")
    tidy()
    works.forget_tmp()
    srv, url = serve()
    print(f"涂装管家已经打开：{url}\n不用了就关掉这个窗口。", flush=True)
    if not os.environ.get("NO_OPEN"):
        show(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
