"""两版涂装不一样的地方，装在车上是哪几处、从哪个角度看得最清楚。

用法：views 是从几个角度看出去、每个像素是贴图的哪一点在车的哪里（和查接缝同一套）；mark(贴图名) 给出那张贴图哪些地方变了。
返回一张一张该拍的照片：镜头从哪边看、对准哪里、拍多大。纯 numpy。"""
import tempfile
from pathlib import Path

import numpy as np

from seam import spot

SIDE = 1024                                             # 比的时候两张都缩到这么大：重新压缩的小误差抹掉了
KINDS = ("颜色", "透明通道", "反光", "凹凸")


def marks(new: np.ndarray, old: np.ndarray, normal: bool) -> np.ndarray:
    """两张 高×宽×4 的图哪里不一样 → 高×宽 的 uint8，每一位是一种：1 颜色、2 透明通道、4 反光（_n 的 R、B）、8 凹凸（_n 的 G、A）"""
    d = np.abs(new.astype(np.int16) - old)
    d = [d[..., [0, 2]].max(2), d[..., [1, 3]].max(2)] if normal else [d[..., :3].max(2), d[..., 3]]
    out = np.zeros(d[0].shape, np.uint8)
    for x, bit in zip(d, (4, 8) if normal else (1, 2)):
        m = x > 14
        near = sum(np.roll(m, s, a).astype(np.uint8) for s in (1, -1) for a in (0, 1))      # 孤零零的一点是压缩误差
        out[m & (near >= 2)] |= bit
    return out


def clumps(cell: np.ndarray) -> np.ndarray:
    """一堆小方格（N×3 整数，不重复）：挨着的算一片 → 每格是第几片"""
    where, out, n = {tuple(c): i for i, c in enumerate(cell.tolist())}, np.full(len(cell), -1), 0
    step = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if a or b or c]
    for s in range(len(cell)):
        todo = [s] if out[s] < 0 else []
        while todo:
            i = todo.pop()
            if out[i] < 0:
                out[i] = n
                x, y, z = cell[i].tolist()
                todo += [j for a, b, c in step if (j := where.get((x + a, y + b, z + c))) is not None and out[j] < 0]
        n = out.max() + 1
    return out


def shots(views: list[dict], plan: list, mats: list[dict], mark, limit: int = 8, shape: float = 1.5) -> tuple[list[dict], dict]:
    """mats：每个材质 {t 颜色贴图, all 全部贴图, hide, rack}；mark(贴图名) → marks() 那样的图，没变给 None；shape 照片的宽 ÷ 高。
    返回 (照片, {贴图: 车外面看得见的改动占整车的几成})"""
    got: dict[str, np.ndarray | None] = {}

    def of(n: str) -> np.ndarray | None:
        if n not in got:
            got[n] = mark(n)
        return got[n]
    use = [[] if m.get("hide") or m.get("rack") else [n.lower() for n in dict.fromkeys([m["t"], *(x for x in m.get("all", []) if x.lower().endswith("_n"))]) if n] for m in mats]

    def hit(px: np.ndarray, n: str) -> np.ndarray:
        c, on = of(n), np.isin(px[:, 3].astype(int), [j for j, u in enumerate(use) if n in u])
        out = np.zeros(len(px), np.uint8)
        if c is not None:
            out[on] = c[(px[on, 2] % 1 * c.shape[0]).astype(int) % c.shape[0], (px[on, 1] % 1 * c.shape[1]).astype(int) % c.shape[1]]
        return out
    pts, seen, total = [], {}, 0
    for vi, v in enumerate(views):
        px = v["px"]
        bits = np.zeros(len(px), np.uint8)
        for n in sorted({n for k in np.unique(px[:, 3].astype(int)) for n in use[k]}):
            if of(n) is not None:
                b = hit(px, n)
                bits |= b
                seen[n] = seen.get(n, 0) + int((b > 0).sum())
        total += len(px)
        q = np.nonzero(bits)[0]
        pts.append((q, bits[q]))
    if not sum(len(q) for q, _ in pts):
        return [], {}
    some = [v["px"][:, 4:7] for v in views if len(v["px"])]
    lo, hi = np.min([p.min(0) for p in some], 0), np.max([p.max(0) for p in some], 0)
    long = float(np.linalg.norm(hi - lo))
    step = long / 45          # 隔开这么远（车长的百分之二左右）算两处
    vox = [np.floor((views[i]["px"][q, 4:7] - lo) / step).astype(np.int64) for i, (q, _) in enumerate(pts)]
    code = [c @ np.array([1 << 40, 1 << 20, 1]) for c in vox]
    keys, first = np.unique(np.concatenate(code), return_index=True)
    lump = clumps(np.concatenate(vox)[first])
    ids = [np.searchsorted(keys, c) for c in code]
    left, out = np.ones(len(keys), bool), []
    big = np.array([np.bincount(lump[i], minlength=lump.max() + 1) for i in ids])      # 角度 × 片：看得见几个像素
    while len(out) < limit:
        vi, k = np.unravel_index(big.argmax(), big.shape)
        v = views[vi]
        if big[vi, k] < max(60, v["w"] * v["h"] * 5e-5):
            break
        on = (lump[ids[vi]] == k) & left[ids[vi]]
        q = pts[vi][0][on]
        w, i = v["w"], v["px"][:, 0].astype(np.int64)
        y, x = np.divmod(i[q], w)
        (x0, x1), (y0, y1) = np.percentile(x, (1, 99)), np.percentile(y, (1, 99))
        yy, xx = np.divmod(i, w)
        c = np.hypot(xx - (x0 + x1) / 2, yy - (y0 + y1) / 2).argmin()       # 画面正中对着车上哪一点
        near = np.nonzero(np.diff(i) == 1)[0]
        one = float(np.median(np.linalg.norm(v["px"][near + 1, 4:7] - v["px"][near, 4:7], axis=1)))
        r = max((y1 - y0) / 2, (x1 - x0) / 2 / shape) * one * 1.25
        p = v["px"][q, 4:7]
        r = float(np.clip(r, long * .05, long * .5))
        yq, xq = np.divmod(i[pts[vi][0]], w)            # 这张照片里拍到的全部改动（不只这一片）
        half = r / one
        inn = (np.abs(yq - (y0 + y1) / 2) < half) & (np.abs(xq - (x0 + x1) / 2) < half * shape)
        bits, few = pts[vi][1][inn], max(40, inn.sum() * .01)
        by = sorted(((int((hit(v["px"][pts[vi][0][inn]], n) > 0).sum()), n) for n in seen), reverse=True)
        out.append({"view": int(vi), "yaw": plan[vi][0], "pit": plan[vi][1], "aim": [float(a) for a in v["px"][c, 4:7]], "r": r, "at": spot(p.mean(0), lo, hi), "kinds": [n for b, n in enumerate(KINDS) if (bits >> b & 1).sum() >= few], "tex": [n for c_, n in by if c_ >= few], "px": int(big[vi, k])})
        left[np.unique(ids[vi][inn])] = False           # 已经拍到的不用再拍（画面外的、别的面上的还要）
        big = np.array([np.bincount(lump[i][left[i]], minlength=lump.max() + 1) for i in ids])
    return out, {"part": {n: c / total for n, c in sorted(seen.items(), key=lambda a: -a[1]) if c}, "more": len(out) == limit and bool(big.max() >= 60)}


def frames(old: np.ndarray, new: np.ndarray, cell: int = 14) -> tuple[float, list[tuple[int, int, int, int]]]:
    """同一个镜头拍的旧照片和新照片：变了的占画面几成，框在哪几处（左, 上, 右, 下）。变了一大半就不框"""
    m = np.abs(old.astype(np.int16) - new).max(2) > 18  # 重新压缩过的贴图，拍出来到处差一点点，不算
    h, w = m.shape[0] // cell, m.shape[1] // cell
    n = m[:h * cell, :w * cell].reshape(h, cell, w, cell).sum((1, 3))
    y, x = np.nonzero(n >= 10)
    part = float(n[y, x].sum() / m.size)
    if not len(y) or len(y) > h * w * .4:
        return part, []
    c = np.stack([y, x, 0 * y], 1)
    at = clumps(c)
    out: list[tuple[int, int, int, int]] = []
    for q in sorted((c[at == k] for k in range(at.max() + 1)), key=lambda q: -n[q[:, 0], q[:, 1]].sum()):
        b = tuple(int(v) for v in (q[:, 1].min() * cell - 5, q[:, 0].min() * cell - 5, (q[:, 1].max() + 1) * cell + 5, (q[:, 0].max() + 1) * cell + 5))
        if (b[2] - b[0]) * (b[3] - b[1]) < m.size * .5 and not any(b[0] >= o[0] and b[1] >= o[1] and b[2] <= o[2] and b[3] <= o[3] for o in out):
            out.append(b)
    return part, out[:8]


def run(views: list[dict], plan: list, mats: list[dict], new, old, limit: int = 8) -> tuple[list[dict], dict]:
    """new / old(游戏贴图名) → (文件内容, 文件名)，没换过的也要给游戏原版的；读不出来给 None"""
    import stick

    def pic(f) -> np.ndarray:
        with tempfile.TemporaryDirectory() as t:
            return stick.decode(f[0], f[1], SIDE, SIDE, Path(t))

    def mark(n: str) -> np.ndarray | None:
        a, b = new(n), old(n)
        if not a or not b or a[0] == b[0]:
            return None
        m = marks(pic(a), pic(b), n.endswith("_n"))
        return m if m.any() else None
    return shots(views, plan, mats, mark, limit)
