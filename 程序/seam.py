"""接缝错位：同一幅画跨过两块贴图，车上有没有接上；没接上的话错开多少、往哪边挪。
从几个角度看车，每个像素是哪张贴图的哪个坐标、在空间哪里（看车网页交回来的数字）→ 找「贴图上断开、车上连着」的缝 →
缝两边各取一条颜色，一条沿着缝滑，滑到哪儿最像就是错开了多少。怎么滑都不像 = 本来就是两样东西，不报。只用数字算，不看图。"""
from __future__ import annotations

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

WIN, STEP, FAR = 70, 20, 40                             # 一段一段量：每段多长、隔多远量一次、最多滑多远（都是画面上的像素）
SAME, PLAIN, OFF = .5, 12, 4                            # 滑对了的色差不到平常的一半才算同一幅画；平常的色差太小 = 纯色，量不出；错开几像素才算


TOPS = [(90, 88), (0, 35), (180, 35), (45, 35), (-45, 35), (135, 35), (-135, 35), (90, 8), (-90, 8)]     # 从哪几个角度看（水平角, 俯角）
UNDER = [(90, -88), (45, -35), (-45, -35), (135, -35), (-135, -35)]     # 飞机再加底下


def grid(px: np.ndarray, w: int, h: int, ok: np.ndarray) -> dict:
    """[第几个像素, u, v, 材质, x, y, z] → 一张张 h × w 的图。ok：哪些材质要看"""
    px = px[ok[px[:, 3].astype(int)]]
    y, x = np.divmod(px[:, 0].astype(np.int64), w)
    if len(px):                                         # 四周空着的裁掉，快一倍
        y, x = y - y.min(), x - x.min()
        h, w = int(y.max()) + 1, int(x.max()) + 1
    n, i = w * h, y * w + x
    m, uv, p = np.full(n, -1, np.int32), np.zeros((n, 2), np.float32), np.zeros((n, 3), np.float32)
    m[i], uv[i], p[i] = px[:, 3], px[:, 1:3], px[:, 4:7]
    return {"m": m.reshape(h, w), "uv": uv.reshape(h, w, 2), "p": p.reshape(h, w, 3)}


def steps(g: dict, ax: int) -> tuple[np.ndarray, np.ndarray]:
    """相邻两个像素：(贴图上连着吗, 车上连着吗)"""
    a, b = (slice(None), slice(None, -1)), (slice(None), slice(1, None))
    if ax == 0:
        a, b = a[::-1], b[::-1]
    on = (g["m"][a] >= 0) & (g["m"][b] >= 0)
    d = np.abs(g["uv"][b] - g["uv"][a]).max(2)
    r = np.linalg.norm(g["p"][b] - g["p"][a], axis=2)
    same = on & (g["m"][a] == g["m"][b])
    if not same.any():
        return same, on & False
    return same & (d < np.median(d[same]) * 8 + 5e-4), on & (r < np.median(r[on]) * 5)


def label(cx: np.ndarray, cy: np.ndarray) -> np.ndarray:
    """贴图上连着的像素编成一块一块（先按行切成段，再把上下挨着的段并起来）"""
    head = np.ones((cx.shape[0], cx.shape[1] + 1), bool)
    head[:, 1:] = ~cx
    seg = np.cumsum(head.ravel()).reshape(head.shape) - 1
    a, b = seg[:-1][cy], seg[1:][cy]
    new = np.ones(len(a), bool)
    new[1:] = (a[1:] != a[:-1]) | (b[1:] != b[:-1])     # 两段上下挨着，中间每个像素都是同一对，留一个
    e = np.stack([a[new], b[new]], 1)
    up = np.arange(seg.max() + 1)
    while True:
        a, b = up[e[:, 0]], up[e[:, 1]]
        if (a == b).all():
            return up[seg]
        np.minimum.at(up, np.maximum(a, b), np.minimum(a, b))
        while not (up[up] == up).all():
            up = up[up]


def seams(g: dict, inn: int = 1, least: int = WIN) -> list[np.ndarray]:
    """每条缝 n × 3：[缝上的像素, 这一侧往里几格的像素, 那一侧往里几格的像素]"""
    h, w = g["m"].shape
    (cx, nx), (cy, ny) = steps(g, 1), steps(g, 0)
    lab, out = label(cx, cy), []
    for dy, dx, c, n in ((0, 1, cx, nx), (1, 0, cy, ny)):
        y, x = np.nonzero(~c & n)
        ok = (y >= dy * inn) & (x >= dx * inn) & (y + dy * (1 + inn) < h) & (x + dx * (1 + inn) < w)
        y, x = y[ok], x[ok]
        a, b = (y - dy * inn, x - dx * inn), (y + dy * (1 + inn), x + dx * (1 + inn))
        la, lb = lab[y, x], lab[y + dy, x + dx]
        ok = (la != lb) & (lab[a] == la) & (lab[b] == lb)
        out.append(np.stack([la, lb, y * w + x, a[0] * w + a[1], b[0] * w + b[1]], 1)[ok])
    e = np.concatenate(out).astype(np.int64)
    f = e[:, 0] > e[:, 1]
    e[f] = e[f][:, [1, 0, 2, 4, 3]]
    k = e[:, 0] * (int(lab.max()) + 1) + e[:, 1]
    o = np.argsort(k, kind="stable")
    e, k = e[o], k[o]
    return [s[:, 2:] for s in np.split(e, np.nonzero(np.diff(k))[0] + 1) if len(s) >= least] if len(e) else []


def bins(t: np.ndarray, x: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """按缝上的位置一格一格取平均"""
    k = np.round(t).astype(int)
    s, c = np.zeros((n, x.shape[1])), np.zeros(n)
    np.add.at(s, k, x)
    np.add.at(c, k, 1)
    return s / np.maximum(c, 1)[:, None], c > 0


def near(on: np.ndarray, at: float) -> int:
    """离 at 最近的、有数的那一格"""
    k = np.nonzero(on)[0]
    return int(k[np.abs(k - at).argmin()])


def slide(a: np.ndarray, b: np.ndarray, oa: np.ndarray, ob: np.ndarray) -> list[tuple[int, int, float, float, float]]:
    """一段一段量：[(在缝上哪儿, b 要滑几格, 滑对了的色差, 原地的色差, 平常的色差)]，只留说得准的"""
    out, n = [], len(a)
    ks = np.arange(-FAR, FAR + 1)
    for lo in range(0, max(n - WIN, 0) + 1, STEP):
        i = np.arange(lo, min(lo + WIN, n))
        j = i + ks[:, None]
        ok = (j >= 0) & (j < n)
        j = np.clip(j, 0, n - 1)
        ok &= oa[i] & ob[j]
        c = ok.sum(1)
        if c.min() < WIN * .5:                          # 缝的两头：滑出去的算不了，只算得了一部分
            if c[FAR] < WIN * .5:
                continue
        e = np.where(c >= WIN * .5, (np.abs(a[i] - b[j]).mean(2) * ok).sum(1) / np.maximum(c, 1), np.nan)
        k = int(np.nanargmin(e))
        usual = float(np.nanmedian(e))
        far = np.abs(ks - ks[k]) > 12
        if usual < PLAIN or e[k] > usual * SAME or not np.isfinite(e[far]).any() or np.nanmin(e[far]) < e[k] * 1.5 or k in (0, 2 * FAR):
            continue
        out.append((lo + WIN // 2, int(ks[k]), float(e[k]), float(e[FAR]), usual))
    return out


def steady(win: list[tuple]) -> list[tuple]:
    """挨着的几段量出来差不多，才信：最长的一串"""
    best, run = [], []
    for x in win:
        run = [*run, x] if run and x[0] - run[-1][0] <= STEP * 2 and abs(x[1] - run[-1][1]) <= 4 else [x]
        if len(run) > len(best):
            best = run
    return best if len(best) > 1 else []


def look(views: list[dict], names: list[str], tex, paint=None) -> list[dict]:
    """views：[{w, h, px}]；names：每个材质的颜色贴图（空 = 不看）；tex(贴图名) → 高×宽×3，没换过的给 None。
    返回每条说得准的缝：k 错开画面上几格、cm、bad 要不要报。paint：测试用，直接按空间位置上色"""
    got = {n: tex(n) for n in sorted(set(names)) if n}
    ok = np.array([got.get(n) is not None for n in names] + [False])

    def one_view(vi: int) -> list[dict]:
        v, out = views[vi], []
        g = grid(v["px"], v["w"], v["h"], ok)
        if (g["m"] >= 0).sum() < 2000:
            return out
        m, uv, p = g["m"].ravel(), g["uv"].reshape(-1, 2), g["p"].reshape(-1, 3)
        dx = np.linalg.norm(np.diff(g["p"], axis=1), axis=2)[(g["m"][:, 1:] >= 0) & (g["m"][:, :-1] >= 0)]
        one = float(np.median(dx))                      # 画面上一格是几米

        def col(q: np.ndarray) -> np.ndarray:
            c = np.zeros((len(q), 3), np.float32)
            for k in np.unique(m[q]):
                z, im = m[q] == k, got[names[k]]
                h, w = im.shape[:2]
                c[z] = im[(uv[q[z], 1] % 1 * h).astype(int) % h, (uv[q[z], 0] % 1 * w).astype(int) % w]
            return c
        for s in seams(g):
            q = p[s[:, 0]]
            mid = q.mean(0)
            _, _, d = np.linalg.svd(q - mid, full_matrices=False)
            t = (q - mid) @ d[0] / one
            t -= t.min()
            n = int(t.max()) + 2
            ca, cb = paint(p[s[:, 1]], p[s[:, 2]], uv[s[:, 1]].mean(0), uv[s[:, 2]].mean(0), d[0]) if paint else (col(s[:, 1]), col(s[:, 2]))
            (a, oa), (b, ob) = bins(t, ca, n), bins(t, cb, n)
            w = steady(slide(a, b, oa, ob))
            if w:
                r = {"view": vi, "n": len(s), "mid": mid, "one": one, "len": n * one, "win": w, "ta": names[m[s[0, 1]]], "tb": names[m[s[0, 2]]], "way": d[0], "bend": float(np.percentile(np.abs((q - mid) @ d[1]), 90) / one)}
                x, k, best, was, usual = (np.array(z, float) for z in zip(*w))
                f = np.polyfit(x, k, 1) if len(w) > 3 else (0, np.median(k))        # 一头错一头不错、两头往相反的方向错 = 比例不对
                r["ends"], r["scale"] = [], 1 / (1 + f[0])
                (uva, ha), (uvb, hb), (at, hq) = bins(t, uv[s[:, 1]], n), bins(t, uv[s[:, 2]], n), bins(t, q, n)
                for e in (x[0], x[-1]):                 # 两头各说一次：a 那边是贴图的哪一点，b 那边和它对上的画现在在哪、应该在哪
                    o = float(np.polyval(f, e))
                    r["ends"].append({"off": o, "p": at[near(hq, e)], "a": uva[near(ha, e)], "b": uvb[near(hb, e)], "now": uvb[near(hb, e + o)]})
                r["k"] = max((float(np.polyval(f, e)) for e in (x[0], x[-1])), key=abs)      # 错得最多的那头
                r["to"] = np.median(k) * one * d[0]     # 整条缝平均错开多少（米，有方向），和别的角度对答案用
                far = np.abs(k) >= min(OFF, np.abs(k).max())
                r["was"], r["best"], r["usual"] = (float(np.median(z[far])) for z in (was, best, usual))
                r["ua"], r["ub"] = uv[s[:, 1]].mean(0), uv[s[:, 2]].mean(0)
                out.append(r)
        return out
    with ThreadPoolExecutor(3) as ex:
        out = [r for rs in ex.map(one_view, range(len(views))) for r in rs]
    out.sort(key=lambda r: -len(r["win"]) * 1000 - r["n"])
    keep: list[dict] = []
    for r in out:                                       # 同一条缝从几个角度都看得见：留看得最全的，别的角度用来对答案
        for o in keep:
            if {r["ta"], r["tb"]} == {o["ta"], o["tb"]} and np.linalg.norm(r["mid"] - o["mid"]) < max(.4 * o["len"], .2):
                x, y = np.abs(r["ua"] - o["ua"]).max() + np.abs(r["ub"] - o["ub"]).max(), np.abs(r["ua"] - o["ub"]).max() + np.abs(r["ub"] - o["ua"]).max()
                if min(x, y) < .1:
                    to = r["to"] if x <= y else -r["to"]
                    o["seen"].append(bool(np.linalg.norm(to - o["to"]) < max(2 * max(r["one"], o["one"]), .25 * np.linalg.norm(o["to"]))))
                    break
        else:
            keep.append(r | {"seen": []})
    for r in keep:
        r["sure"] = sum(r["seen"]) >= 1 and sum(r["seen"]) * 2 >= len(r["seen"])        # 遮挡边（垂尾挡着机背）换个角度量出来就不一样
        r["cm"] = abs(r["k"]) * r["one"] * 100
        wide = abs(r["ends"][0]["off"] - r["ends"][1]["off"]) >= 6 and len(r["win"]) >= 8       # 中间对上了、两头往相反方向错：画的比例不对
        r["bad"] = r["sure"] and (abs(r["k"]) >= OFF or wide) and r["was"] - r["best"] > max(.4 * r["best"], .15 * r["usual"]) and len(r["win"]) >= 1.5 + abs(r["k"]) / 10     # 错得越多，要越长的一串都这么说才信：一条板缝碰巧像另一条很常见
    return keep


def spot(p: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> str:
    """空间里的一点说成人话。x 朝车头，y 朝上，z 小的那边是左"""
    f = (np.asarray(p) - lo) / np.maximum(hi - lo, 1e-6)
    return ("前部" if f[0] > .67 else "后部" if f[0] < .33 else "中部") + ("左侧" if f[2] < .4 else "右侧" if f[2] > .6 else "中间") + ("上面" if f[1] > .6 else "下面" if f[1] < .25 else "")


def tell(r: dict, size, lo: np.ndarray, hi: np.ndarray) -> dict:
    """一条错开的缝说清楚：在哪、错多少、哪张贴图上的哪一点该挪到哪。size(游戏贴图名) → (宽, 高, 涂装里的文件名)"""
    def dot(uv, t: str) -> str:
        w, h, _ = size(t)
        return f"{uv[0] % 1 * w:.0f},{uv[1] % 1 * h:.0f}"
    e = r["ends"]
    cm = [abs(x["off"]) * r["one"] * 100 for x in e]
    skew = abs(e[0]["off"] - e[1]["off"]) >= 6
    return {"在车上": spot(r["mid"], lo, hi), "缝长": f"{r['len']:.1f} 米",
            "错开": f"一头 {cm[0]:.0f} 厘米、另一头 {cm[1]:.0f} 厘米" + ("，方向相反" if e[0]["off"] * e[1]["off"] < 0 else "") if skew else f"{max(cm):.0f} 厘米",
            "这边": {"贴图": size(r["ta"])[2], "缝两头的像素": [dot(x["a"], r["ta"]) for x in e]},
            "那边": {"贴图": size(r["tb"])[2], "缝两头的像素": [dot(x["b"], r["tb"]) for x in e], "该在那里的画现在在": [dot(x["now"], r["tb"]) for x in e]},
            **({"比例": f"那边的画沿着缝方向大约要缩放到 {r['scale']:.3f} 倍"} if skew else {})}


HOW = "「那边」的画从「该在那里的画现在在」挪到「缝两头的像素」就接上了（两头各给一点；只动那块翼面里的画，别动整张）。反过来只动「这边」也行"


def say(ts: list[dict]) -> str:
    """复制给 AI 的话"""
    return "\n".join([f"这套涂装有 {len(ts)} 条缝两边的画没接上（在车上量出来的，像素是涂装文件里的 横,竖）："]
                     + [f"{k}. {t['在车上']}，缝长 {t['缝长']}，错开 {t['错开']}。这边 {t['这边']['贴图']} 缝两头在 {' 和 '.join(t['这边']['缝两头的像素'])}；那边 {t['那边']['贴图']} 缝两头在 {' 和 '.join(t['那边']['缝两头的像素'])}，该在那里的画现在在 {' 和 '.join(t['那边']['该在那里的画现在在'])}" + (f"。{t['比例']}" if "比例" in t else "") for k, t in enumerate(ts, 1)] + [HOW])


def run(views: list[dict], mats: list[dict], get) -> tuple[int, list[tuple[dict, dict]]]:
    """mats：每个材质 {t 颜色贴图, hide, rack}；get(游戏贴图名) → (文件内容, 文件名)，没换过的给 None。返回 (接上了几条, [(量出来的, 说成人话的)])"""
    import stick
    import works
    size: dict[str, tuple] = {}

    def tex(n: str) -> np.ndarray | None:
        f = get(n)
        if not f:
            return None                                 # 还是游戏原版的：不是画，不看
        h = works.head(f[0], f[1])
        size[n] = (*(h[:2] if h else (4096, 4096)), f[1])
        with tempfile.TemporaryDirectory() as t:
            return stick.decode(f[0], f[1], min(size[n][0], 2048), min(size[n][1], 2048), Path(t))[..., :3].astype(np.float32)
    rs = look(views, [m["t"].lower() if not m.get("hide") and not m.get("rack") and m["t"].lower().endswith("_c") else "" for m in mats], tex)
    some = [v["px"][:, 4:7] for v in views if len(v["px"])]
    return sum(r["sure"] and not r["bad"] for r in rs), [(r, tell(r, size.get, np.min([p.min(0) for p in some], 0), np.max([p.max(0) for p in some], 0))) for r in rs if r["bad"]]
