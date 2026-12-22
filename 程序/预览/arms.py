"""飞机能挂什么、挂在哪、用哪张贴图。只读游戏文件。
坦克的导弹换不了贴图（材质里没有 camo_skin_tex，用户进游戏试过两种写法），所以只管飞机。"""
from __future__ import annotations

import csv
import io
import re
import struct
from pathlib import Path

import dagor as D

BAD = (D.Bad, IndexError, ValueError, KeyError, struct.error, D.zstandard.ZstdError)
KIND = {"rocketguns": "导弹 / 火箭", "bombguns": "炸弹", "torpedoes": "鱼雷", "mines": "水雷", "drop_tank": "副油箱", "payloadguns": "投放物", "containers": "挂架 / 发射巢", "equipment": "吊舱"}
_open: dict = {}


class Book:
    """游戏的说明书（aces.vromfs.bin）：按文件名取一份，读过的记着"""
    def __init__(self, game: Path):
        self.raw, self.files, self.shared = D.cards(game)
        self.got: dict[str, dict | None] = {}

    def __call__(self, path: str) -> dict | None:
        k = path.lower().replace("\\", "/")
        if k not in self.got:
            o, n = self.files.get(k, (0, 0))
            try:
                self.got[k] = D.blk(self.raw[o:o + n], self.shared) if n else None
            except BAD:
                self.got[k] = None
        return self.got[k]


def book(game: Path) -> Book:
    f = game / "aces.vromfs.bin"
    key = (str(f), f.stat().st_mtime if f.is_file() else 0)
    if _open.get("key") != key:
        _open.clear()
        _open.update(key=key, book=Book(game))
    return _open["book"]


def kids(r: dict, x: dict, name: str) -> list[dict]:
    return [y for y in r["sub"](x) if y["name"].lower() == name.lower()]


def every(x: dict, key: str) -> list[str]:
    """同一个名字写了几遍的参数（node、emitter）"""
    return [v.lower() for k, v in x["p"] if k == key and isinstance(v, str)]


def guns(r: dict, x: dict) -> list[dict]:
    out = []
    for w in kids(r, x, "Weapon"):
        p = dict(w["p"])
        if isinstance(p.get("blk"), str) and re.search(r"weapons/(?:%s)/" % "|".join(KIND), p["blk"], re.I):
            out.append({"blk": p["blk"].lower().replace("\\", "/"), "at": (p.get("emitter") or "").lower()})
    return out


def read(game: Path, car: str) -> dict:
    """{"hide": 平时不露出来的挂架零件, "slots": {第几个挂点: {挂法: {show, hide, guns}}}, "sets": [{name, picks, guns}]}。没有挂载的车返回空的"""
    b = book(game)
    r = b(f"gamedata/flightmodels/{car.lower()}.blk")
    out: dict = {"hide": [], "slots": {}, "sets": []}
    if not r:
        return out
    for w in kids(r, r, "WeaponSlots"):
        for h in kids(r, w, "HideNodes"):
            out["hide"] += every(h, "node")
        for s in kids(r, w, "WeaponSlot"):
            one = out["slots"].setdefault(dict(s["p"]).get("index", 0), {})
            for p in kids(r, s, "WeaponPreset"):
                q = {"show": [], "hide": [], "guns": guns(r, p)}
                for k in ("show", "hide"):
                    for n in kids(r, p, k + "Nodes"):
                        q[k] += every(n, "node")
                one[dict(p["p"]).get("name", "")] = q
    for w in kids(r, r, "weapon_presets"):
        for p in kids(r, w, "preset"):
            d = dict(p["p"])
            x = b(d.get("blk") or "")
            if x:
                q = {"name": d.get("name") or "", "picks": [], "guns": guns(x, x)}
                for y in kids(x, x, "Weapon"):
                    z = dict(y["p"])
                    if "slot" in z and z.get("preset"):
                        q["picks"].append((z["slot"], z["preset"]))
                out["sets"].append(q)
    return out


def weapon(game: Path, path: str) -> dict:
    """一种弹 / 一种挂架：{mesh 挂着的样子, open 飞出去的样子, inner 里面装的, at 里面的挂在哪几个点, fmt 按编号的点}"""
    r = book(game)(path)
    p = dict(r["p"]) if r else {}
    s = lambda k: (p.get(k) or "").lower() if isinstance(p.get(k), str) else ""  # noqa: E731
    box = bool(p.get("container"))
    return {"mesh": s("mesh"), "open": s("mesh_deployed"), "inner": s("blk").replace("\\", "/") if box else "", "at": every(r, "emitter") if box and r else [], "fmt": s("emitterGenFmt") if box else "", "n": p.get("bullets") if isinstance(p.get("bullets"), int) else 1}


def pick(a: dict, load: str) -> tuple[set[str], set[str], list[dict]]:
    """一套挂法 → (露出来的挂架零件, 另外要藏的, [弹])。load = 方案名，或者「挂点:挂法,挂点:挂法」"""
    one = next((s for s in a["sets"] if s["name"] == load), None)
    if one:
        picks, gs = one["picks"], list(one["guns"])
    else:
        picks, gs = [(int(k), v) for k, _, v in (x.strip().partition(":") for x in load.split(",")) if k.isdigit()], []
    show, hide = set(), set()
    for k, n in picks:
        if q := a["slots"].get(k, {}).get(n):
            show |= set(q["show"])
            hide |= set(q["hide"])
            gs += q["guns"]
    return show, hide, gs


def label(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".blk")


def kind(path: str) -> str:
    return KIND.get(path.split("/")[2] if path.count("/") > 2 else "", "")


def said(game: Path) -> dict[str, str]:
    """弹的代号 → 游戏里写的名字（中文版），短的优先"""
    if "said" not in _open or _open.get("lang") != str(game):
        out: dict[str, str] = {}
        try:
            raw, files, _ = D.cards(game, "lang.vromfs.bin")
            o, n = files["lang/units_weaponry.csv"]
            rows = csv.reader(io.StringIO(raw[o:o + n].decode("utf-8", "replace")), delimiter=";")
            at = next(rows).index("<Chinese>")
            for x in rows:
                if len(x) > at and x[0].startswith("weapons/") and x[at]:
                    out[x[0][8:].lower()] = re.sub(r"[\u200b\u2060\ufeff]", "", x[at]).replace("\u00a0", " ").strip()
        except (*BAD, OSError, StopIteration):
            pass
        _open.update(said=out, lang=str(game))
    return _open["said"]


def name(game: Path, path: str) -> str:
    n, t = label(path), said(game)
    return t.get(n + "/short") or t.get(n) or n


def loads(game: Path, path: str, deep: int = 0) -> list[str]:
    """挂上这个以后真正看得见的都有哪几种（挂架和它里面的弹）"""
    w = weapon(game, path)
    return [path] + (loads(game, w["inner"], deep + 1) if w["inner"] and deep < 4 else [])


def skins(game: Path, path: str) -> list[str]:
    """这种弹（挂着的、飞出去的）用哪几张颜色贴图。没有外形的（热焰弹）给空的"""
    import look as L
    t, w = _lows(game), weapon(game, path)
    out: list[str] = []
    for n in (w["mesh"], w["open"]):
        for x in L.maps(game)["tex"][t[n]][1] if n in t else []:
            x = x.split("*")[0].lower()
            if x.endswith(("_c", "_a")) and x not in out:       # 老炸弹的颜色贴图叫 _a
                out.append(x)
    return out


def _lows(game: Path) -> dict[str, str]:
    """模型名：小写 → 原来的写法"""
    import look as L
    if _open.get("lows_of") != str(game):
        _open.update(lows={k.lower(): k for k in L.maps(game)["tex"]}, lows_of=str(game))
    return _open["lows"]


def model(game: Path, path: str) -> str:
    """挂着的样子是哪个模型。没有外形的给空的"""
    return _lows(game).get(weapon(game, path)["mesh"], "")


def tally(game: Path, gs: list[dict]) -> dict[str, int]:
    """这些挂的东西里各有几枚：{弹的说明书: 几枚}。挂架、发射巢按里面装的算"""
    out: dict[str, int] = {}
    for g in gs:
        path, n = g["blk"], 1
        for _ in range(4):
            w = weapon(game, path)
            if not w["inner"]:
                break
            n *= len(w["at"]) or max(w["n"], 1)
            path = w["inner"]
        if weapon(game, path)["mesh"]:
            out[path] = out.get(path, 0) + n
    return out


def menu(game: Path, car: str) -> list[dict]:
    """给人挑的挂载方案：[{name 方案名, title「R-77-1 ×12」, tex 弹用的颜色贴图}]。内容一样的只留一个"""
    a, out, seen = read(game, car), [], set()
    for s in a["sets"]:
        n = tally(game, pick(a, s["name"])[2])
        said_: dict[str, int] = {}
        for p, k in n.items():
            said_[name(game, p)] = said_.get(name(game, p), 0) + k
        title = "、".join(f"{t} ×{k}" if k > 1 else t for t, k in said_.items())
        if title and title not in seen:
            seen.add(title)
            out.append({"name": s["name"], "title": title, "tex": sorted({t for p in n for t in skins(game, p)})})
    return out


def armory(game: Path, car: str) -> dict[str, dict]:
    """这架飞机能挂的每一种（不管哪个挂点）：{说明书: {name, kind, models, tex}}"""
    a, out = read(game, car), {}
    gs = [g for s in a["slots"].values() for q in s.values() for g in q["guns"]] + [g for s in a["sets"] for g in s["guns"]]
    for g in gs:
        for p in loads(game, g["blk"]):
            if p not in out and (m := model(game, p)):
                w = weapon(game, p)
                out[p] = {"name": name(game, p), "kind": "挂架 / 发射巢" if w["inner"] else kind(p), "models": [x for x in dict.fromkeys((m, _lows(game).get(w["open"], ""))) if x], "tex": skins(game, p)}
    return out
