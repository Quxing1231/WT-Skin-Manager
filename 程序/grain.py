"""找出画上透出来的防滑纹，压平。原厂的凹凸在 _n 贴图的 G、A 两个通道里，换了颜色它还在，进游戏就看见一片麻点。
只圈朝上的面上又密又浅的那种（防滑纹）；轮胎、格栅、网、螺丝的起伏大得多，不圈。只用外形和贴图的数字算，不开浏览器。"""
from __future__ import annotations

import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import stick
import works

SIDE = 2048                                             # 都换算到这么大来看，纹路的粗细才能比
UP, THICK, LOW, HIGH, BEND = .3, .5, 13, 34, .97        # 多朝上；多密；起伏的下限和上限（拿一辆车手工圈的三版对出来的）；多弯
CUT = re.compile(r"track|wheel|(?:^|_)net_|^mg_|_mg_|barrel|grid_|rope|antenna")     # 履带、轮子、网架、机枪、绳子：不管


def blur(a: np.ndarray, k: int) -> np.ndarray:
    """每个像素周围 (2k+1)² 的平均。圈小直接加，圈大先累加再相减"""
    n = 2 * k + 1
    if k < 3:
        p = np.pad(a.astype(np.float32), k, mode="edge")
        r = sum(p[i:i + len(a)] for i in range(n))
        return np.maximum(sum(r[:, i:i + a.shape[1]] for i in range(n)) / np.float32(n * n), 0)
    p = np.pad(a, (k + 1, k), mode="edge").astype(np.float64)
    r = np.cumsum(p, 0, out=p)
    r = r[n:] - r[:-n]
    r = np.cumsum(r, 1, out=r)
    return np.maximum((r[:, n:] - r[:, :-n]) / (n * n), 0).astype(np.float32)      # 减出来的零头可能是 -1e-13，后面要开方


def pairs(shape: bytes) -> dict[str, set[str]]:
    """车上每张 _n 贴图 → 和它一起用的颜色贴图"""
    n = int.from_bytes(shape[:4], "little")
    out: dict[str, set[str]] = {}
    for m in json.loads(shape[4:4 + n])["mats"]:
        t = {int(k): v.lower() for k, v in m["t"].items()}
        if t.get(2, "").endswith("_n") and t.get(0):
            out.setdefault(t[2], set()).add(t[0])
    return out


def fill(t: np.ndarray, side: int) -> np.ndarray:
    """三角形盖住 side × side 图上的哪些像素（碰到一点就算）。t：三角形数 × 3 × 2（像素，x 在前）。伸出边的绕回另一边"""
    line = np.zeros((side, 3 * side + 1), np.int32)     # 每一行：从哪列开始 +1，到哪列结束 -1，最后累加
    lo, hi = np.floor(t[..., 1].min(1)).astype(int), np.floor(t[..., 1].max(1)).astype(int)
    for k in np.array_split(np.arange(len(t)), int((hi - lo + 1).sum()) // 1_000_000 + 1):
        n = hi[k] - lo[k] + 1
        q = np.repeat(k, n)                             # 一个三角形占几行就拆成几条
        r = lo[q] + np.arange(len(q)) - np.repeat(np.cumsum(n) - n, n)
        l, h = np.full(len(q), np.inf), np.full(len(q), -np.inf)
        for j in range(3):                              # 每条边落在这一行里的那截，最左到最右
            (x0, y0), (x1, y1) = t[q, j].T, t[q, (j + 1) % 3].T
            d = np.where(y1 == y0, 1, y1 - y0)
            u, v = np.clip((r - y0) / d, 0, 1), np.clip((r + 1 - y0) / d, 0, 1)
            v = np.where(y1 == y0, 1, v)
            on = (np.minimum(y0, y1) <= r + 1) & (np.maximum(y0, y1) >= r)
            for w in (u, v):
                x = x0 + (x1 - x0) * w
                l, h = np.where(on, np.minimum(l, x), l), np.where(on, np.maximum(h, x), h)
        a, b = (np.clip(np.floor(z).astype(int) + side, 0, 3 * side - 1) for z in (l, h))
        np.add.at(line, (r % side, a), 1)
        np.add.at(line, (r % side, b + 1), -1)
    return (np.cumsum(line[:, :-1], 1) > 0).reshape(side, 3, side).any(1)


def upward(shape: bytes, tex: str, side: int = SIDE) -> np.ndarray:
    """这张 _n 贴图的每个像素贴在什么面上：1 = 朝上的，0 = 竖着、朝下的，-9 = 车上没用到。一处用在几个面上，有一个朝上就算；
    弯的面（拖车绳、管子：顶点法线和面的朝向对不上）当成竖着的 —— 绳子也是细细密密的，压平就成了塑料管"""
    n = int.from_bytes(shape[:4], "little")
    h, o, bag = json.loads(shape[4:4 + n]), 4 + n, []
    for q in h["parts"]:
        if h["mats"][q["mat"]]["t"].get("2", "").lower() != tex:
            continue
        uv, p = (np.frombuffer(shape, "<f4", q["n"] * k, o + q[c]).reshape(-1, k) for c, k in (("u0", 2), ("p", 3)))
        i = np.frombuffer(shape, "<u4", q["tri"] * 3, o + q["i"]).reshape(-1, 3)
        nm = np.frombuffer(shape, np.int8, q["n"] * 4, o + q["nm"]).reshape(-1, 4)[:, :3] / 127.
        f = np.cross(p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]])
        f /= np.maximum(np.linalg.norm(f, axis=1, keepdims=True), 1e-12)
        flat = (nm[i] * f[:, None]).sum(2).min(1) > BEND
        t = uv[i].astype(float)
        bag.append((flat & (f[:, 1] > UP), (t - np.floor(t.mean(1, keepdims=True))) * side))
    if not bag:
        return np.full((side, side), -9, np.float32)
    y, t = (np.concatenate(z) for z in zip(*bag))
    ok = np.isfinite(t).all((1, 2)) & (np.ptp(t, axis=1).max(1) <= side)     # 一个三角形铺满好几遍的是平铺的小花纹，不是画
    return np.where(fill(t[ok & y], side), np.float32(1), np.where(fill(t[ok], side), np.float32(0), np.float32(-9)))


def find(normal: np.ndarray, up: np.ndarray, drawn: np.ndarray | None = None) -> np.ndarray:
    """哪些像素是该压平的防滑纹（0–1，边上慢慢变淡）。normal：_n 贴图 SIDE × SIDE × 4；drawn：颜色换过的地方"""
    d = np.zeros(normal.shape[:2], np.float32)
    for c in (1, 3):
        a = normal[..., c].astype(np.float32)
        d = np.maximum(d, np.abs(a - blur(a, 6)))
    m = (up > UP) & (blur((d > 6).astype(np.float32), 6) > THICK)
    r = np.sqrt(blur(d * d, 6))
    may = (up > UP) & (r < HIGH) & (True if drawn is None else drawn)
    m &= may & (r > LOW)
    m = blur(m.astype(np.float32), 6) > .5              # 零星的点去掉，小洞补上
    m |= may & (blur(m.astype(np.float32), 10) > .6)    # 纹路稀一点的小片，四周都要压就一起压，不然平地上留几撮麻点
    m &= blur(m.astype(np.float32), 20) > .2            # 孤零零的小块也不要：手指大的一块平的，比麻点还显眼
    return blur(m.astype(np.float32), 3) * (up > -5)


def bumps(normal: np.ndarray, mask: np.ndarray) -> float:
    """圈里现在有多糙（起伏的均方根），报给人看"""
    d = [normal[..., c].astype(np.float32) for c in (1, 3)]
    k = mask > .5
    return float(np.sqrt(np.mean([((a - blur(a, 6))[k] ** 2).mean() for a in d]))) if k.any() else 0.0


def fit(m: np.ndarray, w: int, h: int) -> np.ndarray:
    """圈（0–1）缩放到贴图真正的大小"""
    for n in (h, w):                                    # 先竖后横，各做一遍再转置
        s = len(m)
        if n < s and s % n == 0:
            m = m.reshape(n, s // n, -1).mean(1)
        elif n != s:
            x = np.clip((np.arange(n) + .5) * s / n - .5, 0, s - 1)
            i = np.minimum(x.astype(int), s - 2)
            f = (x - i).astype(np.float32)[:, None]
            m = m[i] * (1 - f) + m[i + 1] * f
        m = m.T
    return m


def rough(s: dict, car: str, L, g, skip=(), least: float = 0, small: int = 0) -> list[dict]:
    """s 这套涂装的画上，哪里还透着防滑纹：[{t 游戏里的 _n 贴图, file 用的哪个文件（空 = 原版）, w, h, mask, 糙, 占}]。
    只算朝上的面，颜色换过、纹路还是密密麻麻的才算。least：占这张贴图不到这么多的不报；small：边长不到这么多的贴图不看。L：读游戏外形的 look，g：游戏在哪"""
    have = {n.lower(): n for n in stick.files(s)}
    rs = next((r for b, r in s.get("rules", {}).items() if b.lower() == car.lower() + ".blk"), None)
    if rs is None:
        raise stick.Stop(f"这套涂装里没有 {car}.blk")
    try:
        shape = L.pack(g, car, [f for f, _ in rs])
    except L.D.Bad as e:
        raise stick.Stop(str(e)) from e

    def mine(t: str) -> str:
        return next((have[to.lower()] for f, to in rs if stick.hits(f, t) and to.lower() in have), "")

    def px(b: bytes | None, name: str) -> np.ndarray | None:
        if not b:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            return stick.decode(b, name, SIDE, SIDE, Path(tmp))

    def one(j: tuple[str, list[str]]) -> dict | None:
        n, cs = j
        f = mine(n)
        b = stick.take(s, f) if f else L.original(g, n)
        size = works.head(b, f or n + ".dds") if b else None
        if not size or min(size[:2]) < small:
            return None
        a, up = px(b, f or n + ".dds"), upward(shape, n)
        whole = max(int((up > -5).sum()), 1)
        r = find(a, up)
        if (r > .5).sum() < max(whole * least, 1):      # 本来就没有防滑纹（飞机大多这样），颜色贴图不用解了
            return None
        drawn = np.zeros(up.shape, bool)
        for c in cs:                                    # 颜色一点没换的地方不管：原版本来就该有防滑纹
            x, y = px(stick.take(s, mine(c)), mine(c)), px(L.original(g, c), c + ".dds")
            if x is not None and y is not None:
                drawn |= blur((np.abs(x[..., :3].astype(np.int16) - y[..., :3]).max(2) > 12).astype(np.float32), 12) > .3
        m = r * drawn
        k = int((m > .5).sum())
        return {"t": n, "file": f, "w": size[0], "h": size[1], "mask": m, "糙": bumps(a, m), "占": k / whole} if k >= max(whole * least, 1) else None
    jobs = [(n, sorted(c for c in cs if mine(c))) for n, cs in sorted(pairs(shape).items()) if not CUT.search(n) and not any(x.lower() in n for x in skip)]
    with ThreadPoolExecutor(3) as ex:
        return [r for r in ex.map(one, [j for j in jobs if j[1]]) if r]


def layer(r: dict, mask: np.ndarray, amount: float = 1) -> dict:
    """一处防滑纹 → stick.build 认的一层：只压凹凸，光滑和金属不动。mask 是 h × w 的 0–1"""
    px = np.zeros((r["h"], r["w"], 4), np.uint8)
    px[..., 2] = np.round(np.clip(mask * amount, 0, 1) * 255)
    return {"t": r["t"], "file": "", "x": 0, "y": 0, "w": r["w"], "h": r["h"], "W": r["w"], "H": r["h"], "masked": 0, "feel": 1, "px": px.tobytes()}
