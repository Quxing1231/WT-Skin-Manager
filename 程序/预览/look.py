"""把一辆车的外形打包给网页画：几何一个二进制块 + 材质表。算过的存在 外形缓存/，第二次打开不用再读游戏文件。"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import numpy as np

import dagor as D

HERE = Path(__file__).resolve().parent
CACHE = HERE / "外形缓存"
VER = 6


_maps: dict[str, dict] = {}


def maps(game: Path) -> dict:
    """游戏里哪个模型在哪个包、用哪些贴图。第一次要十来秒，记在 外形缓存/模型在哪.json；游戏更新了会重做"""
    f = CACHE / "模型在哪.json"
    if _maps.get("game") != str(game):
        _maps.clear()
        gs = sorted(p for top in ("content", "patch", "content.hq") if (game / top).is_dir() for p in (game / top).rglob("*.grp"))
        ds = D.descs(game)
        stamp = [VER, "座舱", str(game), len(gs), int(max((p.stat().st_mtime for p in gs + ds + [game / "aces.vromfs.bin"] if p.is_file()), default=0))]
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            j = {}
        if j.get("stamp") != stamp:
            where: dict[str, str] = {}
            inside: dict[str, str] = {}                 # 座舱单独记：按贴图猜车的时候不能算进去
            for p in gs:
                for n in D.models_in(p):
                    if not OTHER.search(n):
                        where[n] = p.relative_to(game).as_posix()
                    elif n.endswith("_cockpit"):
                        inside[n] = p.relative_to(game).as_posix()
            tex: dict[str, list] = {}
            cab: dict[str, list] = {}
            for p in reversed(ds):
                for n, ts in D.used_textures(p).items():
                    if n in where:
                        tex[n] = [p.relative_to(game).as_posix(), sorted(set(ts))]
                    elif n in inside:
                        cab[n] = [p.relative_to(game).as_posix(), sorted(set(ts)), inside[n]]
            try:
                cars = D.units(game)
            except (D.Bad, OSError, ValueError, IndexError, D.struct.error, D.zstandard.ZstdError):
                cars = {}                               # 读不出来就靠名字和贴图去猜
            j = {"stamp": stamp, "where": where, "tex": tex, "cab": cab, "cars": {c: low[n] for low in [{x.lower(): x for x in tex}] for c, n in cars.items() if n in low}}
            CACHE.mkdir(exist_ok=True)
            f.write_text(json.dumps(j), encoding="utf-8")
        _maps.update(j, game=str(game))
    return _maps


OTHER = re.compile(r"_(?:dmg|xray|dm|cockpit|crash|hangar|destr)\b|_(?:dmg|xray|dm|cockpit|crash)$")


def plain(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^(?:us|ussr|germ|uk|jp|cn|it|fr|sw|il)_(?=.*[a-z0-9])", "", s.lower()))


def find_model(game: Path, car: str, froms: list[str] = ()) -> str:
    """车辆代号 → 整车模型的名字。名字对得上最好；对不上就看涂装换的贴图哪个模型用得最多"""
    m = maps(game)
    if car.lower() in m.get("cars", {}):
        return m["cars"][car.lower()]
    for n in (car, re.sub(r"^(?:us|ussr|germ|uk|jp|cn|it|fr|sw|il)_", "", car)):
        if n in m["tex"]:
            return n
    same = [n for n in m["tex"] if plain(n) == plain(car)]
    if same:
        return same[0]
    want = {f.rstrip("*").lower() for f in froms if not re.search(r"camo", f)}
    best = max(m["tex"], key=lambda n: (len(want & set(m["tex"][n][1])), len(_common(plain(n), plain(car))), -len(m["tex"][n][1])), default="")
    if best and want & set(m["tex"][best][1]):
        return best
    raise D.Bad(f"没找到 {car} 的外形")


def _common(a: str, b: str) -> str:
    k = 0
    while k < min(len(a), len(b)) and a[k] == b[k]:
        k += 1
    return a[:k]


def chunks(game: Path, name: str, lod: int = 0) -> tuple[list[dict], dict[int, list], dict]:
    """一个模型 → (材质表, {第几个材质: [(顶点, 法线, 两套贴图坐标, 三角形, 结点名)]}, 骨架)。坐标已经翻成网页用的右手"""
    j = maps(game)
    src, desc = (game / j["cab"][name][2], j["cab"][name][0]) if name in j.get("cab", {}) else (game / j["where"][name], j["tex"][name][0])
    got = D.one(src, {(name, D.MODEL), (name + "_skeleton", D.TREE)})
    m, mats = D.model(got[name, D.MODEL], lod), D.materials(game / desc, name)
    tr = D.tree(got[name + "_skeleton", D.TREE]) if (name + "_skeleton", D.TREE) in got else {}
    rigid = sum(not x["skin"] for x in mats)
    bag: dict[int, list] = {}
    whole: dict[int, tuple] = {}

    def channels(b: dict) -> tuple:
        """一个顶点组整个解一次（几百个零件共用几个顶点组）"""
        if id(b) not in whole:
            n = len(b["v"])
            t, a = D.field(b, 1, 0)
            z = np.zeros((n, 2))
            u0, u1 = D.uv(b, 0), D.uv(b, 1)
            whole[id(b)] = (D.position(b, m), a[:, [2, 1, 0]] / 127.5 - 1 if t == 4 else np.tile([0., 1., 0.], (n, 1)), z if u0 is None else u0, z if u1 is None else u1)
        return whole[id(b)]
    for node, sk, vd, el in m["parts"]:
        tm = np.eye(4) if sk else tr.get(node, np.eye(4))
        for mat, v, first, n, base in el:
            mat += rigid if sk else 0
            b = vd[v]
            ix = b["i"][first:first + 3 * n].astype(np.int64) + base
            use, inv = np.unique(ix, return_inverse=True)
            p0, n0, u0, u1 = channels(b)
            p, nm = p0[use] @ tm[:3, :3].T + tm[:3, 3], n0[use]
            try:
                nm = nm @ np.linalg.inv(tm[:3, :3])
            except np.linalg.LinAlgError:
                pass
            nm /= np.maximum(np.linalg.norm(nm, axis=1, keepdims=True), 1e-9)
            p, nm = p * [1, 1, -1], nm * [1, 1, -1]     # 游戏是左手坐标，网页是右手：翻一个轴，三角形的绕法跟着倒
            tri = inv.reshape(-1, 3)[:, [0, 2, 1]]
            f = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
            side = np.sign((f * nm[tri].sum(1)).sum(1))
            if (side < 0).sum() > (side > 0).sum():     # 少数零件原来就是反的：看法线，朝里的整块翻过来
                tri = tri[:, [0, 2, 1]]
            bag.setdefault(mat, []).append((p, nm, u0[use], u1[use], tri, node))
    return mats, bag, tr


def hung(game: Path, name: str, car: str, load: str, lod: int = 0) -> tuple[list[dict], dict[int, list]]:
    """整车 + 挂上一套东西：平时藏着的挂架只露出这套用到的，弹摆在骨架上写着的那个点。load = 方案名，或者「挂点:挂法,挂点:挂法」"""
    import arms as A
    a = A.read(game, car)
    show, hide, guns = A.pick(a, load)
    mats, bag, tr = chunks(game, name, lod)
    low = {k.lower(): v for k, v in tr.items()}
    gone = (set(a["hide"]) | hide) - show
    bag = {k: [c for c in v if c[5].lower() not in gone] for k, v in bag.items()}
    flip = np.diag([1., 1., -1., 1.])
    ready: dict[str, tuple] = {}

    def put(path: str, at: np.ndarray, deep: int = 0) -> None:
        w, n = A.weapon(game, path), A.model(game, path)
        if not n:
            return
        if n not in ready:
            ms, bs, ts = chunks(game, n, lod)
            ready[n] = (len(mats), bs, {k.lower(): v for k, v in ts.items()})
            mats.extend(m | {"arm": n} for m in ms)
        first, bs, ts = ready[n]
        e = flip @ at @ flip
        turn = np.linalg.det(e[:3, :3]) < 0
        inv = np.linalg.inv(e[:3, :3]) if abs(np.linalg.det(e[:3, :3])) > 1e-9 else np.eye(3)
        for k, v in bs.items():
            for p, nm, u0, u1, tri, node in v:
                q = nm @ inv
                bag.setdefault(first + k, []).append((p @ e[:3, :3].T + e[:3, 3], q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9), u0, u1, tri[:, [0, 2, 1]] if turn else tri, node))
        if w["inner"] and deep < 4:
            for x in w["at"] or [k for k in ts if w["fmt"] and re.fullmatch(re.escape(w["fmt"]).replace("%d", r"\d+").replace("%02d", r"\d+").replace("%03d", r"\d+"), k)]:
                if x in ts:
                    put(w["inner"], at @ ts[x], deep + 1)
    for g in guns:
        if g["at"] in low:
            put(g["blk"], low[g["at"]])
    return mats, {k: v for k, v in bag.items() if v}


def seat(game: Path, car: str) -> tuple[str, list[float]]:
    """飞机的座舱：(模型名, 飞行员眼睛在哪，网页的坐标)。没有座舱的（坦克、无人机、几架老飞机）报 Bad"""
    import arms as A
    r = A.book(game)(f"gamedata/flightmodels/{car.lower()}.blk")
    n = str(dict(r["p"]).get("model") or car).lower() + "_cockpit" if r else ""
    low = {k.lower(): k for k in maps(game).get("cab", {})}
    eye = next((dict(x["p"]).get("headPos") for x in (A.kids(r, r, "cockpit") if r else [])), None)
    if n not in low or not isinstance(eye, tuple) or len(eye) != 3:
        raise D.Bad(f"{car} 没有座舱可以看")
    return low[n], [eye[0], eye[1], -eye[2]]


INSIDE = re.compile(r"interior|cockpit|_seat_|pilot|gauge")


def outside(game: Path, name: str) -> set[str]:
    """整车外形上的蒙皮用哪些贴图（透过座舱盖看得见的那点座舱不算）"""
    return {x for t in maps(game)["tex"][name][1] if not INSIDE.search(x := t.split("*")[0].lower())}


def cabin(game: Path, car: str) -> list[str]:
    """只有座舱里才有的颜色贴图：改图时点到这些，要坐进去才看得见"""
    out = outside(game, find_model(game, car))
    return sorted({x for t in maps(game)["cab"][seat(game, car)[0]][1] if (x := t.split("*")[0].lower()).endswith("_c") and x not in out})


def pack(game: Path, car: str, froms: list[str] = (), lod: int = 0, load: str = "") -> bytes:
    """网页要的整块：4 字节说明长度 + JSON 说明 + 顶点 / 索引（都按 4 字节对齐）。load = 挂上哪一套（见 hung）；「=模型名」= 不要飞机，单独一枚弹；「@」= 座舱，说明里多一个 eye"""
    name = find_model(game, car, froms)
    src = game / maps(game)["where"][name]
    key = CACHE / f"{name}_{lod}_{VER}_{int(src.stat().st_mtime)}.bin"
    if not load and key.is_file():
        return key.read_bytes()
    eye = None
    if load == "@":
        skin = outside(game, name)
        name, eye = seat(game, car)
        mats, bag = chunks(game, name, lod)[:2]
    elif load.startswith("="):
        if load[1:] not in maps(game)["tex"]:
            raise D.Bad(f"没有 {load[1:]} 这个外形")
        mats, bag = chunks(game, load[1:], lod)[:2]
    else:
        mats, bag = hung(game, name, car, load, lod) if load else chunks(game, name, lod)[:2]
    out, blob = [], []
    at = 0

    def put(a: np.ndarray) -> int:
        nonlocal at
        b = a.tobytes()
        b += b"\0" * (-len(b) % 4)
        blob.append(b)
        at += len(b)
        return at - len(b)
    cut = 2 if any("_tank" in x["cls"] for x in mats) else .05          # 坦克的天线不算进构图；飞机的机头要算
    for k in sorted(bag):
        ps, ns, us, vs, ts, cnt = [], [], [], [], [], 0
        for p, nm, u0, u1, tri, _ in bag[k]:
            ps.append(p)
            ns.append(nm)
            us.append(u0)
            vs.append(u1)
            ts.append(tri + cnt)
            cnt += len(p)
        p, t = np.concatenate(ps), np.concatenate(ts)
        n4 = np.zeros((cnt, 4), np.int8)
        n4[:, :3] = np.round(np.concatenate(ns) * 127)
        out.append({"mat": k, "lo": np.percentile(p, cut, 0).tolist(), "hi": np.percentile(p, 100 - cut, 0).tolist(), "n": cnt, "tri": int(len(t)), "p": put(p.astype("<f4")), "nm": put(n4), "u0": put(np.concatenate(us).astype("<f4")), "u1": put(np.concatenate(vs).astype("<f4")), "i": put(t.astype("<u4").reshape(-1))})
    head = json.dumps({"car": car, "model": name, "mats": [{"cls": x["cls"], "two": x["two"], "t": x["t"], "cut": "atest" in x["cls"] or "atest=" in x["par"]} | ({"arm": x["arm"]} if x.get("arm") else {}) | ({"out": True} if eye and str(x["t"].get(0) or "").split("*")[0].lower() in skin else {}) for x in mats], "parts": out} | ({"load": load} if load else {}) | ({"eye": eye} if eye else {}), ensure_ascii=False).encode("utf-8")
    head += b" " * (-len(head) % 4)
    r = struct.pack("<I", len(head)) + head + b"".join(blob)
    if load:
        return r
    CACHE.mkdir(exist_ok=True)
    for old in CACHE.glob(f"{name}_{lod}_*.bin"):
        old.unlink(missing_ok=True)                     # 只清自己生成的旧缓存（游戏更新了）
    key.write_bytes(r)
    for old in sorted(CACHE.glob("*.bin"), key=lambda p: -p.stat().st_mtime)[15:]:
        old.unlink(missing_ok=True)                     # 一辆车二三十 MB，只留最近 15 辆
    return r


def uses(game: Path, car: str, tex: str) -> bool:
    """这辆车的外形（飞机连座舱）用不用这张贴图。认不出这辆车就当不用"""
    try:
        if tex.lower() in {t.split("*")[0].lower() for t in maps(game)["tex"][find_model(game, car)][1]}:
            return True
        return tex.lower() in {t.split("*")[0].lower() for t in maps(game)["cab"][seat(game, car)[0]][1]}
    except (D.Bad, KeyError, IndexError, ValueError, OSError):
        return False


def paintable(game: Path, car: str) -> tuple[str, list[dict]]:
    """这辆车外面能换的贴图：[{from 用的名字, dds 内容, 是不是法线}]。座舱、玻璃、尾焰、挂架不算"""
    name = find_model(game, car)
    out, seen = [], set()
    for m in D.materials(game / maps(game)["tex"][name][0], name):
        if re.search(r"glass|weapon_fire|propeller_side", m["cls"]):
            continue
        for k, t in sorted(m["t"].items()):
            if t in seen or not (k == 0 or (k == 1 and "_camo" in t) or (k == 2 and t.endswith("_n"))) or re.search(r"glass|interior|cockpit|inside|_seat_|flame|gunfire|pylon|launcher|adapter|_pod|drop_tank|fuel_tank|missile|bomb|rocket|aku_58|dz_um", t):
                continue
            seen.add(t)
            b = original(game, t)
            if b:
                out.append({"tex": t, "dds": b, "normal": k == 2})
    if not out:
        raise D.Bad(f"{car} 没有找到能换的贴图")
    return name, out


_index: dict[str, list] = {}


def names(game: Path) -> dict[str, int]:
    """游戏里所有贴图的名字 → 在哪个包。第一次要把所有贴图包的目录过一遍，记在 贴图在哪.json"""
    f = CACHE / "贴图在哪.json"
    if _index.get("game") != str(game):
        _index.clear()
        ps = sorted(D.packs(game), key=lambda p: ("patch" in p.relative_to(game).parts, "content.hq" in p.relative_to(game).parts))
        stamp = [str(game), len(ps), int(max((p.stat().st_mtime for p in ps), default=0))]
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            j = {}
        if j.get("stamp") != stamp:
            idx: dict[str, int] = {}
            for i, p in enumerate(ps):
                for n in D.dxp_names(p):
                    idx[n.split("*")[0]] = i
            j = {"stamp": stamp, "packs": [p.relative_to(game).as_posix() for p in ps], "tex": idx}
            CACHE.mkdir(exist_ok=True)
            f.write_text(json.dumps(j), encoding="utf-8")
        _index.update(j, game=str(game))
    return _index["tex"]


def original(game: Path, tex: str) -> bytes | None:
    """一张原版贴图（游戏里的名字，不带 *）→ dds；优先高清版"""
    idx = names(game)
    for n in (tex + "$hq", tex):
        i = idx.get(n)
        if i is None:
            continue
        p = game / _index["packs"][i]
        for full, (head, at, size) in D.dxp_names(p).items():
            if full.split("*")[0] == n:
                try:
                    return D.texture(p, head, at, size)
                except D.Bad:
                    break
    return None
