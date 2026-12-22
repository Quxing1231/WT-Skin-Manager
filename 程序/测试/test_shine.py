"""换质感：只动画过的地方的光滑和金属。假游戏借 test_grain.py 里现做的那个"""
import pytest

np = pytest.importorskip("numpy")
import grain as G  # noqa: E402
import server as V  # noqa: E402
import shine as M  # noqa: E402
import stick as T  # noqa: E402
from test_grain import Look, pink, pixels, tga  # noqa: E402, F401
from test_server import web  # noqa: E402, F401


def one(style, c, n=(130, 120, 70, 90), **k):
    """整张一个颜色的画 → 换完以后的 _n"""
    a = np.zeros((256, 1024, 4), np.uint8)
    a[...] = n
    p = np.zeros((256, 1024, 4), np.uint8)
    p[:, :300] = (20, 20, 40, 255)                      # 左边总有一片深色，右边才是要看的颜色
    p[:, 300:] = (*c, 255)
    if "line" in k:
        p[128:130] = (*k.pop("line"), 255)
    on = np.zeros((256, 1024), bool)
    on[:, :900] = True
    o, was = M.tune(a, p, on, style, **k), a.copy()
    T.feel(a, {"x": 0, "y": 0, "w": 1024, "h": 256, "px": o.tobytes()})
    assert (a[..., [1, 3]] == was[..., [1, 3]]).all() and (a[:, 903:] == was[:, 903:]).all()       # 凹凸、没画过的地方一个数都没动
    return a[:, 400:800].astype(int)


def test_metal_is_brightest_on_dark_and_soft_on_white_and_skin():
    navy, white, face = (one("金属", c)[60, 60] for c in ((18, 22, 50), (240, 240, 245), (245, 215, 195)))
    assert navy[0] > white[0] + 40 and navy[2] > white[2] + 70 and face[2] < white[2]


def test_thin_lines_shine_most_unless_told_not_to():
    a, b = one("金属", (18, 22, 50), line=(230, 235, 250)), one("金属", (18, 22, 50), line=(230, 235, 250), lines=False)
    assert a[128, 80, 0] > a[60, 80, 0] + 10 and a[128, 80, 2] > 210 and b[128, 80, 2] < a[128, 80, 2] - 30


def test_all_pink_tank_still_turns_metallic():
    n, c = np.zeros((256, 256, 4), np.uint8), np.zeros((256, 256, 4), np.uint8)
    n[...], c[...] = (100, 127, 60, 127), (240, 170, 200, 255)
    o = M.tune(n, c, np.ones((256, 256), bool), "金属")
    assert o[128, 128, 0] > 180 and o[128, 128, 1] > 130


def test_what_is_already_a_mirror_stays():
    assert (one("金属", (240, 240, 245), n=(240, 127, 250, 127))[..., [0, 2]] >= (239, 249)).all()


def test_gloss_keeps_metal_and_matte_kills_both():
    g, m = one("亮漆", (200, 30, 30)), one("哑光", (200, 30, 30))
    assert (g[..., 2] == 70).all() and g[60, 60, 0] > 195 and m[60, 60, 0] < 70 and m[60, 60, 2] == 0


def test_rubber_on_a_metal_airframe_stays_rubber():
    n = np.zeros((256, 256, 4), np.uint8)
    n[...] = (140, 127, 80, 127)
    n[40:80, 40:80] = (20, 127, 0, 127)
    c = np.zeros((256, 256, 4), np.uint8)
    c[...] = (20, 20, 60, 255)
    o = M.tune(n, c, np.ones((256, 256), bool), "金属")
    assert o[60, 60, 3] == 0 and o[150, 150, 3] == 255


def test_only_painted_textures(tmp_path, tga):  # noqa: F811
    assert M.layers(V.scan.folder(pink(tmp_path / "a", 0), {}), "ussr_bmpt_72", Look, tmp_path) == ([], [])
    s = V.scan.folder(pink(tmp_path / "b"), {})
    (y,), (r,) = M.layers(s, "ussr_bmpt_72", Look, tmp_path, "matte")
    assert (y["t"], r["file"], y["w"]) == ("tank_body_n", "body_n.tga", 2048)
    assert M.layers(s, "ussr_bmpt_72", Look, tmp_path, skip=["BODY"]) == ([], [])
    with pytest.raises(T.Stop, match="metal"):
        M.layers(s, "ussr_bmpt_72", Look, tmp_path, "木头")


def test_button_saves_a_new_version(web, tga, monkeypatch):  # noqa: F811
    monkeypatch.setattr(V, "looker", lambda: Look)
    d = pink(web.desk / "Pink_v1")
    was = {p.name: p.read_bytes() for p in d.iterdir()}
    i = web("/api/state")[1]["new"][0]["vers"][0]["id"]
    code, r = web("/api/shine", {"id": i, "style": "gloss"})
    out = web.desk / "Pink_v2"
    assert code == 200 and "Pink_v2" in r["ok"] and "亮漆" in r["ok"] and r["path"] == str(out), r
    assert {p.name: p.read_bytes() for p in d.iterdir()} == was and (out / "body.tga").read_bytes() == was["body.tga"]
    new, old = pixels(out / "body_n.tga"), pixels(d / "body_n.tga")
    assert (new[..., [1, 2, 3]] == old[..., [1, 2, 3]]).all() and (new[..., 0] > old[..., 0]).mean() > .2
    assert web("/api/shine", {"id": i, "style": "木头"})[0] == 400 and not (web.desk / "Pink_v3").exists()


def test_from_a_downloaded_zip(web, tga, monkeypatch):  # noqa: F811
    """下载来还没解开的压缩包也能换，存在桌面，压缩包不动"""
    import zipfile
    monkeypatch.setattr(V, "looker", lambda: Look)
    d = pink(web.desk.parent / "临时" / "Pink_v1")
    z = web.desk / "Pink_v1.zip"
    with zipfile.ZipFile(z, "w") as f:
        for p in d.iterdir():
            f.write(p, f"Pink_v1/{p.name}")
    was = z.read_bytes()
    v = web("/api/state")[1]["new"][0]["vers"][0]
    code, r = web("/api/shine", {"id": v["id"], "style": "matte"})
    assert v["kind"] == "zip" and code == 200 and z.read_bytes() == was, r
    from pathlib import Path
    n = pixels(Path(r["path"]) / "body_n.tga")
    assert (n[..., 0] == 62).mean() > .2 and (n[..., 2] == 0).mean() > .2
