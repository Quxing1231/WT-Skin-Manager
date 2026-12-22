"""接缝错位：两块贴图拼成一块板，画是同一幅。接上了不报，挪开了要报、报得准、说得出往哪挪"""
import pytest

np = pytest.importorskip("numpy")
import seam as M  # noqa: E402

S = 1024
R = np.random.default_rng(2)
K, PH, MIX = R.normal(size=(20, 2)) * np.geomspace(3, 30, 20)[:, None], R.uniform(0, 6, 20), R.normal(size=(20, 3))


def art(x, z):
    """一幅画：板上每个位置什么颜色（米）"""
    return np.clip(128 + 40 * np.sin(np.stack([x, z], -1) @ K.T + PH) @ MIX, 0, 255).astype(np.float32)


# 板：x 0–4 米，z -1–1 米。左半（z<0）用贴图 a，右半用贴图 b。a：u = x/5，v = z/5+.5；b：u = .9 - x/5（反着放），v = z/5+.2
def uv(x, z):
    left = z < 0
    return np.where(left, x / 5, .9 - x / 5), np.where(left, z / 5 + .5, z / 5 + .2), np.where(left, 0, 1)


def tex(cm=0.0, scale=1.0, other=False):
    v, u = (np.mgrid[:S, :S] + .5) / S
    xb = (.9 - u) * 5
    im = {"a_c": art(u * 5, (v - .5) * 5), "b_c": art((xb - 2) / scale + 2 - cm / 100, (v - .2) * 5 + (50 if other else 0))}
    return lambda n: im.get(n)


def view(w, h, one, dx=0.0):
    """正上方看：一格 one 米"""
    j, i = np.mgrid[:h, :w]
    x, z = i * one + dx, (j - h / 2) * one
    on = (x > 0) & (x < 4) & (np.abs(z) < 1)
    u, v, m = uv(x, z)
    k = j * w + i
    return {"w": w, "h": h, "px": np.stack([k, u, v, m, x, np.zeros_like(x), z], -1)[on].astype("<f4")}


VIEWS = [view(500, 260, .01), view(420, 220, .0115, -.2), view(500, 260, .0095, -.1)]


def test_接上的不报():
    r, = M.look(VIEWS, ["a_c", "b_c"], tex())
    assert r["sure"] and not r["bad"] and abs(r["k"]) <= 1 and r["best"] < .4 * r["usual"]


@pytest.mark.parametrize("cm", [6, -6, 15])
def test_挪开的要报_还要说准(cm):
    r, = M.look(VIEWS, ["a_c", "b_c"], tex(cm))
    assert r["bad"] and abs(r["cm"] - abs(cm)) < 1.5
    t = M.tell(r, lambda n: (4096, 2048, n[0] + ".dds"), np.array([0, 0, -1.]), np.array([4, 1, 1.]))
    here = t["那边"]
    assert t["错开"].endswith("厘米") and here["贴图"] == "b.dds" and "b.dds" in M.say([t])
    for now, should in zip(*([[int(x) for x in s.split(",")] for s in here[k]] for k in ("该在那里的画现在在", "缝两头的像素"))):      # b 上每 5 米 = 4096 像素，左右是反的
        assert abs((should[0] - now[0]) - cm / 500 * 4096) < 14 and abs(should[1] - now[1]) < 6


def test_两头往相反方向错_是比例不对():
    r, = M.look(VIEWS, ["a_c", "b_c"], tex(scale=1.06))
    assert r["bad"] and abs(r["scale"] - 1 / 1.06) < .015
    t = M.tell(r, lambda n: (1024, 1024, n), np.array([0, 0, -1.]), np.array([4, 1, 1.]))
    assert "方向相反" in t["错开"] and "0.9" in t["比例"]


def test_两幅不同的画_纯色_没换过的_都不报():
    assert not any(r["bad"] for r in M.look(VIEWS, ["a_c", "b_c"], tex(other=True)))
    assert M.look(VIEWS, ["a_c", "b_c"], lambda n: np.full((8, 8, 3), 90, np.float32)) == []
    im = tex(15)
    assert M.look(VIEWS, ["a_c", "b_c"], lambda n: im(n) if n == "a_c" else None) == [] == M.look(VIEWS, ["a_c", ""], im)


def test_只有一个角度这么说_不报():
    """遮挡边换个角度量出来就不一样，所以要两个角度一致"""
    r, = M.look(VIEWS[:1], ["a_c", "b_c"], tex(15))
    assert not r["sure"] and not r["bad"]


def test_label_和一个一个连的一样():
    r = np.random.default_rng(1)
    cx, cy = r.random((12, 14)) < .6, r.random((11, 15)) < .5
    lab = np.full((12, 15), -1)
    for k, s in enumerate(np.ndindex(12, 15)):          # 笨办法：一格一格往外走
        todo = [s] if lab[s] < 0 else []
        while todo:
            y, x = todo.pop()
            if lab[y, x] < 0:
                lab[y, x] = k
                todo += [q for q, c in (((y, x + 1), x < 14 and cx[y, min(x, 13)]), ((y, x - 1), x > 0 and cx[y, x - 1]), ((y + 1, x), y < 11 and cy[min(y, 10), x]), ((y - 1, x), y > 0 and cy[y - 1, x])) if c]
    got = M.label(cx, cy)
    assert len(np.unique(got)) == len(np.unique(lab)) and all(len(np.unique(got[lab == k])) == 1 for k in np.unique(lab))


def test_spot():
    lo, hi = np.array([-8, -1, -7.]), np.array([12, 3, 7.])
    assert M.spot([0, 0, -2.4], lo, hi) == "中部左侧" and M.spot([-7, 2.9, 3], lo, hi) == "后部右侧上面" and M.spot([11, -1, 0], lo, hi) == "前部中间下面"
