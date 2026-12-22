"""给画好的涂装换一层质感：金属漆、亮漆、哑光。只动画过的地方的 _n 贴图里 R（光滑）、B（金属），凹凸（G、A）和没画过的地方不动。
深色的地方最亮；大块的白和皮肤不当镜子（一反光就发黑、发灰）；深底上的细线、小标志最闪。"""
from __future__ import annotations

import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import grain
import stick
import works

# 每种：深色处的 (光滑, 金属)、浅色处的 (光滑, 金属)、细线的 (光滑, 金属)。None = 照原来的
STYLES = {"金属": ((205, 175), (153, 77), (232, 227)), "亮漆": ((212, None), (200, None), (225, None)), "哑光": ((62, 0), (62, 0), (62, 0))}
NAMES = {"metal": "金属", "gloss": "亮漆", "matte": "哑光"}
MOST = 4096


def ramp(a: np.ndarray, lo: float, hi: float) -> np.ndarray:
    p = np.clip((a - lo) / (hi - lo), 0, 1)
    return p * p * (3 - 2 * p)


def tune(n: np.ndarray, c: np.ndarray, drawn: np.ndarray, style: str, lines: bool = True, amount: float = 1) -> np.ndarray:
    """n：_n 贴图，c：画（缩到一样大），drawn：画过的地方。返回 stick.feel 认的一层（R·透明度、B·透明度、0、透明度）"""
    h, w = drawn.shape
    rad, out = max(2, w // 340), np.zeros((h, w, 4), np.uint8)
    dark_, pale_, line_ = STYLES[style]
    b0 = n[..., 2][drawn]
    metal = b0.size and np.median(b0[::97]) > 40       # 原厂蒙皮就是金属的（飞机）：里面不金属的是橡胶、管子、防滑条，留着
    some = c[::9, ::9, :3][drawn[::9, ::9]].astype(np.float32) @ np.float32([.3, .59, .11])
    lo = max(35.0, float(np.percentile(some, 10)) - 30) if some.size else 35.0      # 整辆都是浅色（粉的、白的）：按它自己最深的地方算，不然等于没换

    def strip(y: int) -> None:                          # 一条一条来，省内存；四条一起算，快一半多
        e = min(h, y + 256)
        a, b = max(0, y - 4 * rad), min(h, e + 4 * rad)
        on = drawn[a:b]
        if not on[y - a:e - a].any():
            return
        rgb, r0, m0 = c[a:b, :, :3].astype(np.float32), n[a:b, :, 0].astype(np.float32), n[a:b, :, 2].astype(np.float32)
        lum, hue = rgb @ np.float32([.3, .59, .11]), np.ptp(rgb, axis=2)
        near = grain.blur(lum, rad)
        dark = 1 - ramp(near * .7 + lum * .3, lo, lo + 100)
        skin = ramp(rgb[..., 0] - rgb[..., 2], 15, 60) * ramp(lum, 120, 180) * (lo == 35)
        fine = np.maximum(ramp(lum - near, 38, 100), ramp(hue - grain.blur(hue, rad), 45, 105)) * (1 - ramp(near, 95, 150)) if lines else 0
        t = ramp(grain.blur(on.astype(np.float32), 1), .4, 1) * amount
        if metal and style == "金属":
            t = t * np.maximum(ramp(m0, 6, 37) * ramp(r0, 34, 99), fine)
        k, v = np.s_[y - a:e - a], []
        for i, old in ((0, r0), (1, m0)):
            if dark_[i] is None:
                x = old
            else:
                x = pale_[i] + (dark_[i] - pale_[i]) * dark
                if i:
                    x = x * (1 - .5 * skin)
                x = x + (line_[i] - x) * fine
                if style == "金属":
                    x = np.maximum(x, old)              # 原来就更亮的（别的地方特意做的镜面）不压下去
                if not i:
                    x = x + .15 * (old - grain.blur(old, rad))       # 原厂的细小起伏留一点，不然像塑料
            v.append(np.clip(x, 0, 255)[k])
        al = np.rint(t[k] * 255)
        for i in (0, 1):
            out[y:e, :, i] = np.rint(v[i] * al / 255)
        out[y:e, :, 3] = al
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(strip, range(0, h, 256)))
    return out


def layers(s: dict, car: str, L, g, style: str = "金属", lines: bool = True, amount: float = 1, skip=()) -> tuple[list[dict], list[dict]]:
    """整套涂装 → (stick.build 认的层, 每张动了多少)。L：读游戏外形的 look，g：游戏"""
    style = NAMES.get(style, style)
    if style not in STYLES:
        raise stick.Stop("质感写 " + " / ".join(f"{e}（{c}）" for e, c in NAMES.items()))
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

    def px(b: bytes | None, name: str, w: int, h: int):
        if not b:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            return stick.decode(b, name, w, h, Path(tmp))

    def one(j: tuple[str, list[str]]):
        n, cs = j
        f = mine(n)
        b = stick.take(s, f) if f else L.original(g, n)
        size = works.head(b, f or n + ".dds") if b else None
        if not size or min(size[:2]) < 64:
            return None
        w, h = size[0], size[1]
        art, drawn = None, np.zeros((h, w), bool)
        for c in cs:
            x, y = px(stick.take(s, mine(c)), mine(c), w, h), px(L.original(g, c), c + ".dds", w, h)
            if x is None or y is None:
                continue
            d = np.zeros((h, w), bool)
            for i in range(0, h, 512):
                d[i:i + 512] = np.abs(x[i:i + 512, :, :3].astype(np.int16) - y[i:i + 512, :, :3]).max(2) > 12
            d = grain.blur(d.astype(np.float32), 2) > .5
            if art is None:
                art = x
            else:
                art = np.where((d & ~drawn)[..., None], x, art)
            drawn |= d
        if art is None or drawn.mean() < .002:
            return None
        o = tune(px(b, f or n + ".dds", w, h), art, drawn, style, lines, amount)
        if not o[..., 3].any():
            return None
        return ({"t": n, "file": "", "x": 0, "y": 0, "w": w, "h": h, "W": w, "H": h, "masked": 0, "feel": 1, "px": o.tobytes()},
                {"t": n, "file": f, "占": float((o[..., 3] > 127).mean())})
    jobs = [(n, sorted(c for c in cs if mine(c))) for n, cs in sorted(grain.pairs(shape).items()) if not grain.CUT.search(n) and not any(x.lower() in n for x in skip)]
    with ThreadPoolExecutor(2) as ex:
        got = [r for r in ex.map(one, [j for j in jobs if j[1]]) if r]
    return [a for a, _ in got], [b for _, b in got]
