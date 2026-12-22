"""防滑纹：找得准不准，「压平防滑纹」按下去别的动没动。外形和贴图都是现做的，不要游戏"""
import json
import struct

import pytest

np = pytest.importorskip("numpy")
import grain as G  # noqa: E402
import server as V  # noqa: E402
import stick as T  # noqa: E402
from test_server import web  # noqa: E402, F401

BLK = 'name:t="user"\n\nreplace_tex{\n  from:t="tank_body_c*"\n  to:t="body.tga"\n}\n\nreplace_tex{\n  from:t="tank_body_n*"\n  to:t="body_n.tga"\n}\n'


def quad(u0, v0, u1, v1, up, curved=False):
    """一块四边形：贴图上占 (u0,v0)–(u1,v1)，up=1 平躺、0 竖着。curved：顶点法线往外撇（管子那种）"""
    p = np.array([[0, 0, 0], [0, 0, 1], [1, 0, 1], [1, 0, 0]], float) if up else np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    n = np.cross(p[1] - p[0], p[2] - p[0])
    n = np.tile(n / np.linalg.norm(n), (4, 1))
    if curved:
        n = n + [[.6, 0, 0], [.6, 0, 0], [-.6, 0, 0], [-.6, 0, 0]]
        n /= np.linalg.norm(n, axis=1, keepdims=True)
    return p, n, np.array([[u0, v0], [u0, v1], [u1, v1], [u1, v0]], float), np.array([[0, 1, 2], [0, 2, 3]])


def shape(*qs):
    """拼成 look.pack 那种格式"""
    ps, ns, us, ts, k = [], [], [], [], 0
    for p, n, u, t in qs:
        ps, ns, us, ts, k = ps + [p], ns + [n], us + [u], ts + [t + k], k + 4
    blob, at = b"", []
    n4 = np.zeros((k, 4), np.int8)
    n4[:, :3] = np.round(np.concatenate(ns) * 127)
    for a in (np.concatenate(ps).astype("<f4"), n4, np.concatenate(us).astype("<f4"), np.concatenate(ts).astype("<u4").reshape(-1)):
        at.append(len(blob))
        blob += a.tobytes()
    h = json.dumps({"mats": [{"cls": "dynamic_masked_tank", "t": {"0": "tank_body_c", "2": "tank_body_n"}}], "parts": [{"mat": 0, "n": k, "tri": len(qs) * 2, "p": at[0], "nm": at[1], "u0": at[2], "i": at[3]}]}).encode()
    h += b" " * (-len(h) % 4)
    return struct.pack("<I", len(h)) + h + blob


# 贴图四等分：左上 = 车顶，右上 = 侧面，左下 = 拖车绳，右下 = 车顶但是平的
CAR = shape(quad(.02, .02, .48, .48, 1), quad(.52, .02, .98, .48, 0), quad(.02, .52, .48, .98, 1, True), quad(.52, .52, .98, .98, 1))


def normal(side=2048):
    """左上、右上、左下都是防滑纹；左上还有一片格栅"""
    r = np.random.default_rng(1)
    a = np.zeros((side, side, 4), np.uint8)
    a[...] = (150, 127, 60, 127)
    h = side // 2
    d = np.kron(r.integers(-26, 27, (side // 4, side // 4, 2)), np.ones((4, 4, 1), int))
    for y, x in ((0, 0), (0, h), (h, 0)):
        a[y:y + h, x:x + h, 1] = 127 + d[y:y + h, x:x + h, 0]
        a[y:y + h, x:x + h, 3] = 127 + d[y:y + h, x:x + h, 1]
    g = np.where(np.arange(256) // 8 % 2, 230, 24)
    a[600:856, 600:856, 1] = g                          # 格栅：起伏大得多
    a[600:856, 600:856, 3] = g[:, None]
    return a


class Look:
    """假的游戏：原版是灰的 + 有防滑纹"""
    class D:
        Bad = type("Bad", (Exception,), {})
    n, c = normal(), np.zeros((1024, 1024, 4), np.uint8)
    c[...] = (90, 95, 80, 255)

    @classmethod
    def pack(cls, g, car, froms):
        return CAR

    @classmethod
    def original(cls, g, t):
        return {"tank_body_c": T.write_tga(cls.c), "tank_body_n": T.write_tga(cls.n)}.get(t)

    @classmethod
    def uses(cls, g, car, t):
        return t.startswith("tank_body")


def pink(d, half=512):
    """一套涂装：左半边画成粉的"""
    d.mkdir(parents=True)
    (d / "ussr_bmpt_72.blk").write_text(BLK, encoding="utf-8")
    p = Look.c.copy()
    p[:, :half] = (255, 150, 200, 0)
    (d / "body.tga").write_bytes(T.write_tga(p))
    (d / "body_n.tga").write_bytes(T.write_tga(Look.n))
    return d


@pytest.fixture
def tga(monkeypatch):
    """假游戏给的是 TGA，解的时候别按 .dds 认"""
    real, head = T.decode, G.works.head
    monkeypatch.setattr(T, "decode", lambda b, name, w, h, t: real(b, "x.tga", w, h, t))
    monkeypatch.setattr(G.works, "head", lambda b, name: head(b, "x.tga"))


def pixels(p):
    return T.read_tga(p.read_bytes()).astype(int)


def test_blur_就是周围的平均():
    a = np.random.default_rng(0).random((60, 90)).astype(np.float32)
    b = G.blur(a, 3)
    assert b.shape == a.shape and abs(b[20, 40] - a[17:24, 37:44].mean()) < 1e-5
    assert abs(b[0, 0] - np.pad(a, 3, mode="edge")[:7, :7].mean()) < 1e-5


def test_fill_碰到一点就算():
    """和另一种算法（分离轴：格子和三角形在哪个方向上都分不开 = 碰到了）一个像素不差"""
    y, x = np.mgrid[:64, :64].astype(float)
    for q in np.random.default_rng(3).uniform(4, 60, (200, 3, 2)):
        hit = np.ones((64, 64), bool)
        for ax in ((1, 0), (0, 1), *((a[1] - b[1], b[0] - a[0]) for a, b in zip(q, np.roll(q, 1, 0)))):
            t, c = q @ ax, [(x + i) * ax[0] + (y + j) * ax[1] for i in (0, 1) for j in (0, 1)]
            hit &= (np.max(c, 0) >= t.min()) & (np.min(c, 0) <= t.max())
        assert (G.fill(q[None], 64) == hit).all()


def test_fill_伸出边的绕回来():
    g = G.fill(np.array([[[-8, 2], [8, 2], [8, 10]], [[60, 60], [70, 60], [70, 70]]], float), 64)
    assert g[3, 62] and g[3, 3] and g[62, 63] and g[2, 2] and not g[30].any()


def test_fit_缩放():
    m = np.zeros((64, 64), np.float32)
    m[16:32, 8:40] = 1
    for w, h in ((64, 64), (128, 32), (32, 128), (100, 50)):
        o = G.fit(m, w, h)
        assert o.shape == (h, w) and abs(o.mean() - m.mean()) < .01
        assert o[int(h * .375), int(w * .375)] == 1 and o[int(h * .8), int(w * .8)] == 0


def test_朝上的才算_弯的不算():
    u = G.upward(CAR, "tank_body_n", 256)
    assert u[64, 64] == 1 and u[64, 192] == 0 and u[192, 64] == 0 and u[192, 192] == 1 and u[128, 128] == -9
    assert G.pairs(CAR) == {"tank_body_n": {"tank_body_c"}}
    assert (G.upward(CAR, "别的_n", 64) == -9).all()


def test_只圈车顶的防滑纹():
    up = G.upward(CAR, "tank_body_n")
    m = G.find(normal(), up) > .5
    assert m[100:560, 100:560].mean() > .97             # 车顶
    assert not m[:, 1040:].any() and not m[1060:].any() # 侧面、绳子、平的车顶
    assert m[640:816, 640:816].mean() < .02             # 格栅留着
    n = normal()
    n[..., 1], n[..., 3] = 127, 127
    assert not G.find(n, up).any() and G.bumps(n, np.zeros((2048, 2048))) == 0


def test_没画过的地方不管(tmp_path, tga):
    s = V.scan.folder(pink(tmp_path / "a", 0), {})      # 颜色一点没换：原版本来就该有防滑纹
    assert G.rough(s, "ussr_bmpt_72", Look, tmp_path) == []
    s = V.scan.folder(pink(tmp_path / "b"), {})
    r, = G.rough(s, "ussr_bmpt_72", Look, tmp_path)
    assert (r["t"], r["file"], r["w"], r["h"]) == ("tank_body_n", "body_n.tga", 2048, 2048) and .15 < r["占"] < .3
    assert G.rough(s, "ussr_bmpt_72", Look, tmp_path, least=.5) == [] == G.rough(s, "ussr_bmpt_72", Look, tmp_path, skip=["BODY"]) == G.rough(s, "ussr_bmpt_72", Look, tmp_path, small=4096)
    with pytest.raises(T.Stop, match="里没有"):
        G.rough(s, "别的车", Look, tmp_path)


def test_网页点一下存成新的一版(web, tga, monkeypatch):  # noqa: F811
    monkeypatch.setattr(V, "looker", lambda: Look)
    d = pink(web.desk / "Pink_v1")
    was = {p.name: p.read_bytes() for p in d.iterdir()}
    _, st = web("/api/state")
    i = st["new"][0]["vers"][0]["id"]
    code, r = web("/api/smooth", {"id": i})
    out = web.desk / "Pink_v2"
    assert code == 200 and "Pink_v2" in r["ok"] and "车身" in r["ok"] and r["path"] == str(out)
    assert {p.name: p.read_bytes() for p in d.iterdir()} == was                           # 原来那套没动
    new, old = pixels(out / "body_n.tga"), pixels(d / "body_n.tga")
    assert (new[..., [0, 2]] == old[..., [0, 2]]).all()                                   # 光滑、金属
    top = abs(new[100:560, 100:560][..., [1, 3]] - 127)
    assert (top <= 1).mean() > .995 and top.max() < 12                                    # 车顶平了
    assert (new[:, 1040:] == old[:, 1040:]).all() and (new[1060:] == old[1060:]).all()    # 别处一个数都没动
    assert (new[660:800, 660:800] == old[660:800, 660:800]).all()                         # 格栅
    assert all((out / n).read_bytes() == was[n] for n in ("body.tga", "ussr_bmpt_72.blk"))
    _, st = web("/api/state")
    v = st["new"][0]["vers"]
    assert [x["dir"] for x in v] == ["Pink_v2", "Pink_v1"] and v[0]["id"] == r["id"] and v[0]["made"] and not v[1]["made"]     # 排在最前面，能删掉
    _, r = web("/api/smooth", {"id": r["id"]})                                            # 再点一次：没东西压，不存
    assert "不用压" in r["ok"] and not (web.desk / "Pink_v3").exists()


def test_压缩包里的也行(web, tga, monkeypatch, tmp_path):  # noqa: F811
    import zipfile
    monkeypatch.setattr(V, "looker", lambda: Look)
    d = pink(tmp_path / "Pink")
    with zipfile.ZipFile(web.desk / "Pink.zip", "w") as z:
        for p in d.iterdir():
            z.write(p, f"Pink/{p.name}")
    _, st = web("/api/state")
    code, r = web("/api/smooth", {"id": st["new"][0]["vers"][0]["id"]})
    assert code == 200 and (web.desk / "Pink_v2/body_n.tga").is_file(), r


def test_说清楚为什么不行(web, monkeypatch):  # noqa: F811
    code, r = web("/api/smooth", {"id": "没有"})
    assert code != 200 or "不在原来的地方" in r["err"]
    monkeypatch.setattr(V, "looker", lambda: Look)
    monkeypatch.setattr(Look, "pack", classmethod(lambda *a: (_ for _ in ()).throw(Look.D.Bad("读不到这辆车的外形"))))
    pink(web.desk / "Pink_v1")
    _, st = web("/api/state")
    _, r = web("/api/smooth", {"id": st["new"][0]["vers"][0]["id"]})
    assert "外形" in r["err"] and not (web.desk / "Pink_v2").exists()
