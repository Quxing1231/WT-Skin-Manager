"""把画绕着导弹、炸弹铺一圈。贴图上每个像素先算出它在弹体上的真实位置，再去取画上的颜色，
所以跨过贴图的接缝是连着的，两侧的字都是正的。只用外形的数字算，不开浏览器。"""
from __future__ import annotations

import math
import tempfile
import shutil
from pathlib import Path

import numpy as np

import stick

SKIP = ("dynamic_alpha_blend", "dynamic_glass")          # 格栅、玻璃罩：不画
LEAST = .06                                             # 一张贴图在这枚弹上占不到这么多面积的（引信、几家共用的小件）不画


def shape(L, game: Path, model: str) -> list[dict]:
    """一枚弹的外形：[{t 颜色贴图, p 三角形 n×3×3, uv n×3×2}]，一种材质一条。坐标：x 朝弹头，y 朝上，z 小的是左边"""
    mats, bag, _ = L.chunks(game, model)
    out = []
    for k, cs in bag.items():
        t = (mats[k]["t"].get(0) or "").split("*")[0].lower()
        if t and not mats[k]["cls"].startswith(SKIP):
            out.append({"t": t, "p": np.concatenate([c[0][c[4]] for c in cs]), "uv": np.concatenate([c[2][c[4]] for c in cs])})
    return out


def frame(parts: list[dict]) -> dict:
    """弹体的中轴、粗细、头尾：{y 轴的高低, r 半径, x0 尾, x1 头, clear 没有弹翼的最长一段（从头数，0–1）, area {贴图: 占几成}}"""
    p = np.concatenate([q["p"] for q in parts])
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    a = np.linalg.norm(n, axis=1)
    tex = np.concatenate([[k] * len(q["p"]) for k, q in enumerate(parts)])
    share: dict[str, float] = {}
    for k, q in enumerate(parts):
        share[q["t"]] = share.get(q["t"], 0) + float(a[tex == k].sum() / max(a.sum(), 1e-12))
    ok = a > 1e-12
    p, n, a = p[ok], n[ok] / a[ok, None], a[ok]
    m, x0, x1 = p.mean(1), float(p[..., 0].min()), float(p[..., 0].max())
    side = np.abs(n[:, 0]) < .3                         # 朝四周的面
    yz, nn, w = m[side][:, 1:], n[side][:, 1:], a[side]

    def out(c: float) -> tuple[np.ndarray, np.ndarray]:
        d = yz - [c, 0]
        r = np.linalg.norm(d, axis=1)
        return r, (d * nn).sum(1) / np.maximum(r, 1e-9)
    best, y = -1., 0.
    lo, hi = float(yz[:, 0].min()), float(yz[:, 0].max())
    for step in ((hi - lo) / 60, (hi - lo) / 600):      # 轴在哪个高度时，正对着轴向外的面最多（弹翼、挂钩都不算数）
        for c in (np.arange(lo, hi + step, step) if best < 0 else np.arange(y - 8 * step, y + 8 * step, step)):
            r, f = out(c)
            v = float((w * np.clip((f - .985) / .015, 0, 1) * (r < .6 * (hi - lo)) * r).sum())      # 方盒子的平面从很远看也「正对着轴」，太远的不算
            if v > best:
                best, y = v, float(c)
    r, f = out(y)
    on = (f > .97) & (r < .6 * (hi - lo))
    if not on.any():
        on = r > 0
    o = np.argsort(r[on])
    s = np.cumsum(w[on][o])
    rad = float(r[on][o][np.searchsorted(s, s[-1] * .6)])
    bins = 200                                          # 从头到尾切成 200 段：哪几段有东西伸出弹体外面
    k0, k1 = (np.clip(((x1 - v) / (x1 - x0) * bins).astype(int), 0, bins - 1) for v in (p[..., 0].max(1), p[..., 0].min(1)))
    far = np.hypot(p[..., 1] - y, p[..., 2]).max(1)
    flank = np.abs(p[..., 2]).max(1) > .5 * far         # 只看两侧：弹背上的挂钩、线槽不碍事
    fat, body = np.zeros(bins), np.zeros(bins)
    for i in range(int((k1 - k0).max()) + 1):
        j = np.minimum(k0 + i, k1)
        np.maximum.at(fat, j[flank], far[flank])
        np.maximum.at(body, j, far)
    d = m - [0, y, 0]
    lr = np.hypot(d[:, 1], d[:, 2])
    face = np.abs(d[:, 1] * n[:, 1] + d[:, 2] * n[:, 2]) / np.maximum(lr, 1e-9)      # 1 = 弹体那样朝外，0 = 弹翼那样侧着
    mid = side & (np.abs(d[:, 2]) > .7 * lr) & (lr > rad * .4)      # 写字的地方：两侧正中那一带。弹背上的挂钩、弹腹的线槽不碍事
    kb = np.clip(((x1 - m[:, 0]) / (x1 - x0) * bins).astype(int), 0, bins - 1)
    fin = np.bincount(kb[mid & (face < .5)], a[mid & (face < .5)], bins) / np.maximum(np.bincount(kb[mid], a[mid], bins), 1e-12)
    for i in np.flatnonzero(fin > .3):                  # 大三角形只记在中点那一段：它跨过的都算
        q = mid & (face < .5) & (kb == i)
        fin[k0[q].min():k1[q].max() + 1] = 1
    good = (fat < rad * 1.25) & (body > rad * .8) & (fin <= .3)
    run = at = n_ = 0
    for i, g in enumerate(good):
        n_ = n_ + 1 if g else 0
        if n_ > run:
            run, at = n_, i - n_ + 1
    q = np.flatnonzero(side & (d[:, 1] * n[:, 1] + d[:, 2] * n[:, 2] > .8 * lr) & (lr < rad * 1.15))      # 每一段弹体有多粗（尾巴会收细）：弹翼从这里开始往外接着画
    q = q[np.argsort(lr[q])]
    near, share_ = np.zeros(bins), a[q] / (k1[q] - k0[q] + 1)
    for i in range(bins):                               # 尾巴外面套着一圈环的，要里面那层
        k = (k0[q] <= i) & (k1[q] >= i)
        if k.any():
            s = np.cumsum(share_[k])
            near[i] = lr[q][k][np.searchsorted(s, s[-1] * .2)]
    has = np.flatnonzero(near > 0)
    thin = np.interp(np.arange(bins), has, near[has]) if len(has) else np.full(bins, rad)
    return {"y": y, "r": rad, "thin": thin, "x0": x0, "x1": x1, "clear": (at / bins, (at + run) / bins), "area": share, "ratio": (x1 - x0) / (math.pi * rad)}


def raster(uv: np.ndarray, p: np.ndarray, w: int, h: int):
    """三角形铺到 w × h 的贴图上。一批一批给出 (像素号, 那一点在弹上的位置 n×3, 第几个三角形, 是不是正好在里面)。碰到一点就算，接缝不留白"""
    t = uv * [w, h]
    lo, hi = np.floor(t[..., 1].min(1)).astype(np.int64), np.floor(t[..., 1].max(1)).astype(np.int64)
    e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    keep = np.flatnonzero((np.abs(det) > 1e-9) & (hi - lo < 4 * h))
    box = ((hi - lo + 1) * (np.ptp(t[..., 0], axis=1) + 2))[keep]
    for k in np.array_split(keep, int(box.sum()) // 3_000_000 + 1):
        n = hi[k] - lo[k] + 1
        q = np.repeat(k, n)                             # 一个三角形占几行就拆成几条
        r = lo[q] + np.arange(len(q)) - np.repeat(np.cumsum(n) - n, n)
        a, b = np.full(len(q), np.inf), np.full(len(q), -np.inf)
        for j in range(3):                              # 每条边落在这一行里的那截，最左到最右
            (x0, y0), (x1, y1) = t[q, j].T, t[q, (j + 1) % 3].T
            d = np.where(y1 == y0, 1, y1 - y0)
            u, v = np.clip((r - y0) / d, 0, 1), np.where(y1 == y0, 1, np.clip((r + 1 - y0) / d, 0, 1))
            on = (np.minimum(y0, y1) <= r + 1) & (np.maximum(y0, y1) >= r)
            for z in (u, v):
                x = x0 + (x1 - x0) * z
                a, b = np.where(on, np.minimum(a, x), a), np.where(on, np.maximum(b, x), b)
        a, b = np.floor(a).astype(np.int64), np.floor(b).astype(np.int64)
        m = b - a + 1
        c = np.repeat(np.arange(len(q)), m)             # 一条拆成一个个像素
        x = a[c] + np.arange(len(c)) - np.repeat(np.cumsum(m) - m, m)
        q, r = q[c], r[c]
        dx, dy = x + .5 - t[q, 0, 0], r + .5 - t[q, 0, 1]
        s1 = (dx * e2[q, 1] - dy * e2[q, 0]) / det[q]
        s2 = (e1[q, 0] * dy - e1[q, 1] * dx) / det[q]
        g = np.stack([1 - s1 - s2, s1, s2], 1)
        full = g.min(1) > -1e-6
        g = np.clip(g, 0, 1)
        g /= g.sum(1, keepdims=True)
        yield (r % h) * w + x % w, np.einsum("ij,ijk->ik", g, p[q]), q, full


def place(parts: list[dict], f: dict, tex: str, w: int, h: int) -> dict:
    """贴图上每个像素：s 从头到尾 0–1，t 从弹背到弹腹 0–1（弹翼上顺着往外接），right 在右边，on 用没用到；both 左右共用同一块的占几成。
    同一块贴图用在弹上好几处的，以最靠弹头、左边的那处为准，别处跟着它（不挑一处的话会花成一块一块）"""
    s, t, right = np.zeros(w * h, np.float32), np.zeros(w * h, np.float32), np.zeros(w * h, bool)
    best, seen = np.full(w * h, 99, np.float32), np.zeros((2, w * h), bool)
    n_ = len(f["thin"])
    for q in parts:
        if q["t"] != tex:
            continue
        n = np.cross(q["p"][:, 1] - q["p"][:, 0], q["p"][:, 2] - q["p"][:, 0])[:, 1:]
        c = q["p"].mean(1)[:, 1:] - [f["y"], 0]
        body = (n * c).sum(1) > .8 * np.linalg.norm(n, axis=1) * np.linalg.norm(c, axis=1)      # 朝外的面是弹体：收细、鼓起来都照角度画，只有弹翼才往外接
        for at, p, k, full in raster(q["uv"], q["p"], w, h):
            z = c[k, 1] >= 0
            v = ((f["x1"] - p[:, 0]) / (f["x1"] - f["x0"])).astype(np.float32)
            key = v + z * np.float32(1e-3) + ~full * np.float32(10)      # 只碰到边的排在最后
            np.minimum.at(best, at, key)
            o = np.flatnonzero(key <= best[at])
            seen[0, at[~z]] = seen[1, at[z]] = True
            at, p, k, v = at[o], p[o], k[o], v[o]
            y, r = p[:, 1] - f["y"], np.hypot(p[:, 1] - f["y"], p[:, 2])
            a = np.arctan2(np.abs(p[:, 2]), y) / math.pi
            more = np.maximum(r - np.interp(v * n_ - .5, np.arange(n_), f["thin"]) * 1.06, 0) * ~body[k] / (math.pi * f["r"])      # 弹翼：从根部开始接着画往外走，不然是一条条拉长的
            u = np.where(a < .5, a - more, a + more) % 2
            s[at], t[at], right[at] = v, np.where(u > 1, 2 - u, u), z[o]
    on, twin = seen.any(0), seen.all(0)
    return {"s": s, "t": t, "right": right, "on": on, "twin": twin, "both": float(twin.sum() / max(on.sum(), 1))}


def merge(ps: list[dict]) -> dict:
    """几种弹（或者折起来、张开的两个样子）共用一张贴图：前面的没用到的像素，照后面的补上，不然那种弹上会露出原版"""
    a = {k: ps[0][k].copy() for k in ("s", "t", "right", "on", "twin")}
    for b in ps[1:]:
        z = b["on"] & ~a["on"]
        for k in a:
            a[k][z] = b[k][z]
    return a


def broken(ps: list[dict], box: tuple[float, float]) -> str:
    """字写在 box（从头数几成到几成，弹体两侧正中）里会不会坏。ps = 用同一张贴图的几种弹各自的 place（同样大小）。返回 ""、"反"、"断" """
    a = merge(ps)
    zone = lambda q: q["on"] & (q["s"] > box[0]) & (q["s"] < box[1]) & (np.abs(q["t"] - .5) < .22)  # noqa: E731
    least = max(12, a["on"].sum() * .004)
    for b in ps:
        z = b["on"] & (zone(a) | zone(b))
        if (z & b["twin"]).sum() > max(least, z.sum() * .08):
            return "反"
        off = (np.abs(a["s"] - b["s"]) > .02) | (np.abs(a["t"] - b["t"]) > .05) | (a["right"] != b["right"])
        if (z & off).sum() > max(least, z.sum() * .08):
            return "断"
    return ""


def sample(im: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """图上取颜色，四个像素之间平滑"""
    h, w = im.shape[:2]
    x, y = np.clip(x * w - .5, 0, w - 1.001), np.clip(y * h - .5, 0, h - 1.001)
    i, j = x.astype(np.int64), y.astype(np.int64)
    u, v = (x - i)[:, None], (y - j)[:, None]
    p = im.reshape(-1, im.shape[2]).astype(np.float32)
    k, i1, j1 = j * w + i, np.minimum(i + 1, w - 1) - i, (np.minimum(j + 1, h - 1) - j) * w
    return (p[k] * (1 - u) + p[k + i1] * u) * (1 - v) + (p[k + j1] * (1 - u) + p[k + j1 + i1] * u) * v


def lines(old: np.ndarray, much: float = .6) -> np.ndarray:
    """原版贴图上的缝、螺丝、脏：每个像素比周围亮多少、暗多少。乘到新画上，看着还是一枚弹，不是塑料棍"""
    import grain
    g = old[..., :3].astype(np.float32).mean(2)
    return np.clip(((g + 12) / (grain.blur(g, 12) + 12)) ** much, .55, 1.25)


def layer(place_: dict, w: int, h: int, left: np.ndarray, right: np.ndarray, old: np.ndarray | None = None, much: float = .6) -> dict:
    """画 → 贴图上的一层（给 stick.build）。left / right：站在弹的左边 / 右边看过去的整条侧面图，上边是弹背，下边是弹腹"""
    at = np.flatnonzero(place_["on"])
    s, t, r = place_["s"][at], place_["t"][at], place_["right"][at]
    c = np.where(r[:, None], sample(right, 1 - s, t), sample(left, s, t))      # 站右边看，头在右手
    if old is not None and much:
        c = c * lines(old, much).reshape(-1)[at][:, None]
    px = np.zeros((h * w, 4), np.uint8)
    px[at, :3], px[at, 3] = np.clip(c + .5, 0, 255), 255
    px = px.reshape(h, w, 4)
    for _ in range(4):                                  # 往外多铺几个像素，远看时接缝不发白
        no = px[..., 3] == 0
        for ax, d in ((0, 1), (0, -1), (1, 1), (1, -1)):
            q = np.roll(px, d, ax)
            k = no & (px[..., 3] == 0) & (q[..., 3] > 0)
            px[k] = q[k]
    return {"x": 0, "y": 0, "w": w, "h": h, "W": w, "H": h, "masked": False, "px": px.tobytes()}


def density(parts: list[dict], tex: str, w: int, h: int) -> float:
    """贴图上一米大约多少个像素"""
    a = b = 0.
    for q in parts:
        if q["t"] == tex:
            e, f = q["uv"][:, 1] - q["uv"][:, 0], q["uv"][:, 2] - q["uv"][:, 0]
            a += float(np.abs(e[:, 0] * f[:, 1] - e[:, 1] * f[:, 0]).sum()) * w * h
            b += float(np.linalg.norm(np.cross(q["p"][:, 1] - q["p"][:, 0], q["p"][:, 2] - q["p"][:, 0]), axis=1).sum())
    return math.sqrt(a / b) if b else 0


def pixels(b: bytes, name: str, w: int, h: int) -> np.ndarray:
    t = Path(tempfile.mkdtemp())
    try:
        return stick.decode(b, name, w, h, t).copy()
    finally:
        shutil.rmtree(t, ignore_errors=True)
