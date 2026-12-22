"""wrap：把画绕着弹体铺。弹是现做的（一根圆管加四片弹翼），不用装游戏"""
import math

import pytest

np = pytest.importorskip("numpy")
import wrap as W  # noqa: E402

R, L0, L1, Y = .1, -1., 2., -.15                         # 半径、尾、头、轴比挂点低多少


def tube(n=48, m=30, share=False):
    """圆管：贴图上半张是左边（z<0），下半张是右边；share = 左右用同一块"""
    p, uv = [], []
    for right in (False, True):
        for i in range(m):
            for j in range(n // 2):
                q = []
                for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    s, t = (i + a) / m, (j + b) / (n // 2)
                    z = math.sin(t * math.pi) * R * (1 if right else -1)
                    q.append(((L1 - s * (L1 - L0), Y + math.cos(t * math.pi) * R, z), (.02 + s * .8, .02 + t * .4 + (.5 if right and not share else 0))))
                for k in ((0, 1, 2), (0, 2, 3)) if right else ((0, 2, 1), (0, 3, 2)):
                    p.append([q[x][0] for x in k])
                    uv.append([q[x][1] for x in k])
    return p, uv


def fins(x0=-.95, x1=-.35, out=.25):
    p, uv = [], []
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        c = [(x, Y + math.cos(a) * r, math.sin(a) * r) for x, r in ((x0, R), (x1, R), (x1, out), (x0, out))]
        g = [(.85, .1 + k * .2), (.95, .1 + k * .2), (.95, .2 + k * .2), (.85, .2 + k * .2)]
        for t in ((0, 1, 2), (0, 2, 3)):
            p.append([c[i] for i in t])
            uv.append([g[i] for i in t])
    return p, uv


def bomb(share=False, wing=True):
    p, uv = tube(share=share)
    if wing:
        a, b = fins()
        p, uv = p + a, uv + b
    return [{"t": "m_c", "p": np.array(p, float), "uv": np.array(uv, float)}]


def test_轴线_粗细_空的一段():
    f = W.frame(bomb())
    assert abs(f["y"] - Y) < .004 and abs(f["r"] - R) < .003 and (f["x0"], f["x1"]) == (L0, L1)
    a, b = f["clear"]                                   # 弹翼从头数 78% 开始
    assert a < .02 and .74 < b < .8 and abs(f["ratio"] - 3 / (math.pi * R)) < .4 and f["area"] == {"m_c": 1}
    assert W.frame(bomb(wing=False))["clear"][1] > .98


def test_每个像素在弹上的哪里():
    ps = bomb()
    q = W.place(ps, W.frame(ps), "m_c", 512, 512)
    s, t, right, on = (q[k].reshape(512, 512) for k in ("s", "t", "right", "on"))
    x, y = round((.02 + .5 * .8) * 512), round((.02 + .25 * .4) * 512)
    assert abs(s[y, x] - .5) < .01 and abs(t[y, x] - .25) < .02 and on[y, x] and not right[y, x]
    assert abs(s[y + 256, x] - .5) < .01 and abs(t[y + 256, x] - .25) < .02 and right[y + 256, x]
    assert not on[5, 250] and not on[250, 480] and q["both"] < .02
    root, tip = t[round(.105 * 512), round(.9 * 512)], t[round(.14 * 512), round(.9 * 512)]      # 右上的弹翼：越往外，取的画越往上走，不是一条颜色拉到底
    assert abs(root - .25) < .06 and root - tip > .12


def test_弹体收细的地方画不会错开():
    """尾巴是一整条长三角形收下去的（FAB-500 就是）：以前当成弹翼往外推，字中间断开"""
    a = bomb(wing=False)[0]
    q = a["p"].copy()
    k = np.clip((q[..., 0] - L0) / 1.5, .3, 1)          # 尾巴那一半越来越细
    q[..., 1:] = (q[..., 1:] - [Y, 0]) * k[..., None] + [Y, 0]
    ps = [a | {"p": q}]
    f = W.frame(ps) | {"thin": np.full(200, .04)}       # 就算粗细量小了，弹体上也不动
    got = W.place(ps, f, "m_c", 512, 512)["t"].reshape(512, 512)
    y = round((.02 + .25 * .4) * 512)
    assert np.abs(got[y, 20:400] - .25).max() < .03


def test_左右共用一块的认得出来():
    ps = bomb(share=True, wing=False)
    assert W.place(ps, W.frame(ps), "m_c", 256, 256)["both"] > .9


def test_两边的画各归各_字不会反():
    ps = bomb(wing=False)
    q = W.place(ps, W.frame(ps), "m_c", 512, 512)
    ramp = np.zeros((50, 400, 3), np.float32)
    ramp[..., 0] = np.linspace(0, 250, 400)             # 站在左边、右边看过去都是从左到右变亮
    y = W.layer(q, 512, 512, ramp, ramp)
    px = np.frombuffer(y["px"], np.uint8).reshape(512, 512, 4)
    a, b = round((.02 + .1 * .8) * 512), round((.02 + .9 * .8) * 512)      # 靠头、靠尾
    assert px[100, a, 0] < 40 and px[100, b, 0] > 210                      # 左边看：头在左手
    assert px[356, a, 0] > 210 and px[356, b, 0] < 40                      # 右边看：头在右手
    assert px[100, a, 3] == 255 and px[250, 480, 3] == 0 and (y["W"], y["H"], y["masked"]) == (512, 512, False)


def test_接缝往外多铺几个像素():
    ps = bomb(wing=False)
    q = W.place(ps, W.frame(ps), "m_c", 256, 256)
    red = np.full((20, 100, 3), 200, np.float32)
    px = np.frombuffer(W.layer(q, 256, 256, red, red)["px"], np.uint8).reshape(256, 256, 4)
    on = q["on"].reshape(256, 256)
    e = np.flatnonzero(on[:, 100])[0]
    assert (px[e - 4:e, 100, :3] == 200).all() and px[e - 5, 100, 3] == 0


def test_原版的缝留着_关掉就是纯的():
    ps = bomb(wing=False)
    q = W.place(ps, W.frame(ps), "m_c", 256, 256)
    old = np.full((256, 256, 4), 150, np.uint8)
    old[:, 100] = 40
    c = np.full((20, 100, 3), 180, np.float32)
    got = np.frombuffer(W.layer(q, 256, 256, c, c, old, .6)["px"], np.uint8).reshape(256, 256, 4)
    assert got[50, 100, 0] < 130 and abs(int(got[50, 60, 0]) - 180) <= 1
    flat = np.frombuffer(W.layer(q, 256, 256, c, c, old, 0)["px"], np.uint8).reshape(256, 256, 4)
    assert flat[50, 100, 0] == 180


def test_贴图坐标写在旁边格子里的绕回来():
    a = bomb(wing=False)
    b = [a[0] | {"uv": a[0]["uv"] + [1, -2]}]
    f = W.frame(a)
    x, y = (W.place(p, f, "m_c", 128, 128) for p in (a, b))
    assert (x["on"] == y["on"]).mean() > .99 and np.abs(x["s"] - y["s"])[x["on"] & y["on"]].max() < .02


def test_方盒子也量得出():
    c = [(x, y, z) for x in (-1, 1) for y in (-.5, 0) for z in (-.2, .2)]
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    p = np.array([[c[i] for i in t] for a, b, d, e in q for t in ((a, b, d), (a, d, e))], float)
    f = W.frame([{"t": "m", "p": p, "uv": np.zeros((len(p), 3, 2))}])
    assert -.5 <= f["y"] <= 0 and .15 < f["r"] < .35


def test_字会不会坏():
    a, b = bomb(wing=False), bomb(share=True, wing=False)
    f = W.frame(a)
    pa, pb = W.place(a, f, "m_c", 256, 256), W.place(b, f, "m_c", 256, 256)
    long = [a[0] | {"p": a[0]["p"] * [1.3, 1, 1]}]      # 同一张贴图，套在长短不一样的弹上：头对头比，位置还是一样
    slid = [a[0] | {"uv": a[0]["uv"] + [.1, 0]}]        # 同一张贴图，画的位置不一样
    assert W.broken([pa], (.2, .6)) == "" and W.broken([pb], (.2, .6)) == "反"
    assert W.broken([pa, W.place(long, W.frame(long), "m_c", 256, 256)], (.2, .6)) == "" and W.broken([pa, W.place(slid, f, "m_c", 256, 256)], (.2, .6)) == "断"


def test_同一块贴图用两遍的以靠弹头的为准():
    """前半截、后半截用同一块（GBU-38 就是）：以前谁最后写算谁，弹身上花成一块深一块浅"""
    a = bomb(wing=False)[0]
    back = a["p"][..., 0].mean(1) < .5
    uv = a["uv"].copy()
    uv[back, :, 0] = .84 - uv[back, :, 0]               # 后半截照前半截镜像
    for order in (np.arange(len(uv)), np.arange(len(uv))[::-1]):
        ps = [a | {"p": a["p"][order], "uv": uv[order]}]
        q = W.place(ps, W.frame(ps), "m_c", 256, 256)
        s = q["s"].reshape(256, 256)[round(.12 * 256), round(.03 * 256):round(.4 * 256)]
        assert (np.diff(s) > -1e-3).all() and s[-1] < .52, s
