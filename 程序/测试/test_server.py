"""涂装管家 server.py 的测试：真的开本机服务，假游戏、假桌面"""
import json
import struct
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import ops as O
import scan as S
import server as V

BLK = 'name:t="user"\nreplace_tex{ from:t="bmpt_72_body_c*" to:t="body.dds" }\n'


def dds(c):
    return b"DDS " + struct.pack("<7I", 124, 0x1007, 64, 64, 0, 0, 0) + b"\0" * 44 + struct.pack("<II4s5I", 32, 4, b"DXT5", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0) + (b"\xff" * 8 + struct.pack("<HH", c, c) + b"\0" * 4) * 256


def skin(d: Path, c=0xF800, car="ussr_bmpt_72"):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{car}.blk").write_text(BLK, encoding="utf-8")
    (d / "body.dds").write_bytes(dds(c))
    return d


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "USER", tmp_path / "U")
    monkeypatch.setattr(S, "STEAM", [tmp_path / "Steam"])
    monkeypatch.setattr(S, "_cache", lambda: tmp_path / "crc.json")
    monkeypatch.setattr(S, "names", lambda: {"ussr_bmpt_72": "BMPT-72"})
    monkeypatch.setattr(V, "MEMO", tmp_path / "记录.json")
    monkeypatch.setattr(V, "PICS", tmp_path / "pics")
    monkeypatch.setattr(V, "SHOTS", tmp_path / "存的图")
    monkeypatch.setattr(V, "running", lambda: False)
    (tmp_path / "U/Desktop").mkdir(parents=True)
    g = tmp_path / "Steam/steamapps/common/War Thunder"
    (g / "UserSkins").mkdir(parents=True)
    s, url = V.serve()
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(p, b=None, raw=None, head=None):
        r = urllib.request.Request(url + p, data=raw if raw is not None else None if b is None else json.dumps(b).encode(), headers={"Content-Type": "application/json", **(head or {})})
        try:
            with urllib.request.urlopen(r, timeout=10) as f:
                d = f.read()
                return f.status, json.loads(d) if "json" in f.headers["Content-Type"] else d
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    call.g, call.desk, call.url = g, tmp_path / "U/Desktop", url
    yield call
    s.shutdown()
    s.server_close()


def test_saved_picture_goes_to_one_known_folder(web, monkeypatch):
    from urllib.parse import quote
    png, o, opened = b"\x89PNG\r\n\x1a\nxx", {"Origin": web.url.rstrip("/")}, []
    monkeypatch.setattr(V.os, "startfile", opened.append, raising=False)
    assert web("api/open", {"what": "shots"})[0] == 400                                      # 还没存过
    put = lambda n, raw=png, head=o: web("api/shot?name=" + quote(n), raw=raw, head=head)  # noqa: E731
    assert put("惠惠_展示图.png") == (200, {"ok": "惠惠_展示图.png"}) and put("惠惠_展示图.png", png + b"2")[1] == {"ok": "惠惠_展示图 (2).png"}      # 不盖掉
    assert (V.SHOTS / "惠惠_展示图.png").read_bytes() == png
    assert put("..\\..\\a/b:c")[1] == {"ok": "_.._a_b_c.png"} and put("")[1] == {"ok": "涂装.png"} and len(list(V.SHOTS.iterdir())) == 4             # 跑不出这个文件夹
    assert put("x", b"GIF")[0] == 403 and put("x", png, {})[0] == 403
    assert web("api/open", {"what": "shots"})[0] == 200 and opened == [V.SHOTS]


def test_swap_flow_and_pictures(web):
    skin(web.g / "UserSkins/P_v1", 1)
    skin(web.desk / "涂装/P_v1", 1)
    skin(web.desk / "涂装/P_v2", 2)
    f = web.desk.parent / "Documents/My Games/WarThunder/Saves/last/production/global.blk"
    f.parent.mkdir(parents=True)
    f.write_text('userSkins{\n  ussr_bmpt_72:t="P_v1"\n}\n', encoding="utf-8")
    _, s = web("api/state")
    assert s["on"][0]["use"] == ["BMPT-72"] and [v["as"] for v in s["new"][0]["vers"]] in (["", "P_v1"], ["P_v1", ""])
    v = next(v for v in s["new"][0]["vers"] if not v["as"])
    c, png = web(f"api/pic?id={v['id']}&n=0&s=160")
    assert c == 200 and png[:4] == b"\x89PNG" and len(list(V.PICS.glob("*.png"))) == 1
    assert web(f"api/pic?id={v['id']}&n=0&s=160")[1] == png
    assert web(f"api/pic?id={v['id']}&n=9")[0] == 404 and web("api/pic?id=zzz&n=0")[0] == 404
    c, r = web("api/install", {"id": v["id"], "swap": True})
    assert c == 200 and "装好了「P_v2」" in r["ok"] and "重新选" in r["ok"]
    assert sorted(x.name for x in (web.g / "UserSkins").iterdir()) == ["P_v2"]
    _, s = web("api/state")
    assert s["new"][0]["vers"] and [x["dir"] for x in s["off"]] == ["P_v1"]
    assert web("api/switch", {"id": s["off"][0]["id"], "on": True})[0] == 200
    assert (web.g / "UserSkins/P_v1/body.dds").is_file()


def test_install_without_swap_keeps_both(web):
    skin(web.g / "UserSkins/P_v1", 1)
    skin(web.desk / "P_v2", 2)
    _, s = web("api/state")
    web("api/install", {"id": s["new"][0]["vers"][0]["id"]})
    assert sorted(x.name for x in (web.g / "UserSkins").iterdir()) == ["P_v1", "P_v2"]


def test_edited_after_listing_installs_current_files(web):
    d = skin(web.desk / "P", 1)
    _, s = web("api/state")
    time.sleep(.02)
    (d / "body.dds").write_bytes(dds(7))
    (d / "extra.dds").write_bytes(b"e")
    assert web("api/install", {"id": s["new"][0]["vers"][0]["id"]})[0] == 200
    assert (web.g / "UserSkins/P/extra.dds").read_bytes() == b"e" and (web.g / "UserSkins/P/body.dds").read_bytes() == dds(7)


def test_bad_requests_change_nothing(web):
    skin(web.desk / "P", 1)
    _, s = web("api/state")
    i = s["new"][0]["vers"][0]["id"]
    before = sorted(p.as_posix() for p in web.g.rglob("*"))
    assert web("api/install", {"id": "../../x"})[0] == 400
    assert web("api/switch", {"id": i, "on": False})[0] == 400                     # 桌面上的原件不能「收起来」
    assert web("api/install", raw=b"[1]")[0] == 400 and web("api/install", raw=b"{")[0] == 400
    assert web("api/install", {"id": i}, head={"Origin": "http://evil.example"})[0] == 403
    assert web("api/state", head={"Host": "evil.example"})[0] == 403
    assert web("api/install")[0] == 404 and web("api/nope", {})[0] == 404
    assert web("api/game", {"path": "relative"})[0] == 400 and web("api/game", {"path": str(web.desk)})[0] == 400
    assert sorted(p.as_posix() for p in web.g.rglob("*")) == before


def test_game_typed_by_hand(web, monkeypatch, tmp_path):
    monkeypatch.setattr(S, "STEAM", [])
    assert web("api/state")[1]["game"] == ""
    o = tmp_path / "Other/WT"
    (o / "win64").mkdir(parents=True)
    (o / "aces.vromfs.bin").write_bytes(b"")
    assert web("api/game", {"path": f'"{o / "win64"}"'})[0] == 200
    assert web("api/state")[1]["game"] == str(o)


def test_pack_over_http(web):
    skin(web.desk / "涂装/狐狸_v1")
    i = web("api/state")[1]["new"][0]["vers"][0]["id"]
    code, r = web("api/pack", {"id": i})
    assert code == 200 and "打包好了" in r["ok"] and (web.desk / "涂装/狐狸_v1.zip").is_file()
    assert "一模一样" in web("api/pack", {"id": i})[1]["ok"]
    assert web("api/pack", {"id": "nope"})[0] == 400


def test_fix_and_lift_over_http(web):
    d = skin(web.g / "UserSkins/A")
    (d / "ussr_bmpt_72.blk").write_text(BLK.replace("body.dds", "body.tga"), encoding="utf-8")
    skin(web.g / "UserSkins/Deep/in")
    f = web.desk.parent / "Documents/My Games/WarThunder/Saves/last/production/global.blk"
    f.parent.mkdir(parents=True)
    f.write_text('userSkins{\n  ussr_bmpt_72:t="Deep/in"\n}\n', encoding="utf-8")      # 套了一层的，游戏存档里就是这么写的
    _, s = web("api/state")
    assert {x["dir"]: x["use"] for x in s["on"]} == {"A": [], "Deep": ["BMPT-72"]}
    by = {x["dir"]: x for x in s["on"]}
    assert by["A"]["near"] == {"body.tga": "body.dds"} and by["Deep"]["deep"][0]["pics"] == 1
    assert web("api/fix", {"id": by["A"]["id"]})[0] == 200 and web("api/lift", {"id": by["Deep"]["id"]})[0] == 200
    _, s = web("api/state")
    assert all(not x["near"] and not x["deep"] for x in s["on"]) and sorted(x["dir"] for x in s["on"]) == ["A", "Deep"] and s["off"] == []


def test_compared_with_previous_version(web):
    import os
    for k in (1, 2, 3):
        d = skin(web.desk / f"P_v{k}", 1 if k < 3 else 2)
        for f in d.iterdir():
            os.utime(f, (1e9 + k, 1e9 + k))
    _, s = web("api/state")
    v3, v2, v1 = s["new"][0]["vers"]
    assert v3["prev"] == v2["id"] and v2["prev"] == v1["id"] and v1["prev"] == ""
    assert web("api/changes?id=" + v3["id"])[1] == {"prev": "P_v2", "list": [{"file": "body.dds", "part": "车身", "how": "改了"}]}
    assert web("api/changes?id=" + v2["id"])[1] == {"prev": "P_v1", "list": []} and web("api/changes?id=" + v1["id"])[1]["prev"] == "" and web("api/changes?id=zz")[0] == 200
    assert web(f"api/where?id={v3['id']}&n=0")[1]["boxes"] == [[0, 0, 1, 1]] and web(f"api/where?id={v2['id']}&n=0")[1]["boxes"] == []
    assert web(f"api/where?id={v3['id']}&f=BODY.dds")[1]["boxes"] == [[0, 0, 1, 1]] and web(f"api/where?id={v3['id']}&f=no.dds")[1]["boxes"] == []
    assert web(f"api/about?id={v3['id']}")[1]["prev"] == "P_v2" and web(f"api/about?id={v1['id']}")[1]["prev"] == ""


def test_car_thumbnail_replaces_the_flat_one(web):
    d = skin(web.desk / "P", 1)
    v = web("api/state")[1]["new"][0]["vers"][0]
    png = b"\x89PNG\r\n\x1a\n" + b"car"
    o = {"Origin": web.url.rstrip("/")}
    assert web(f"api/thumb?id={v['id']}", raw=png)[0] == 403 and web(f"api/thumb?id={v['id']}", raw=b"GIF", head=o)[0] == 403 and web("api/thumb?id=zz", raw=png, head=o)[0] == 403
    assert not v["shot"] and web(f"api/thumb?id={v['id']}", raw=png, head=o)[0] == 200
    w = web("api/state")[1]["new"][0]["vers"][0]
    assert w["shot"] and w["stamp"] != v["stamp"] and web(f"api/pic?id={v['id']}&n=0&s=160")[1] == png and web(f"api/pic?id={v['id']}&n=0&s=480")[1] != png
    time.sleep(.02)
    (d / "body.dds").write_bytes(dds(5))                                  # 改过了：旧的不能再用
    assert not web("api/state")[1]["new"][0]["vers"][0]["shot"]


def test_look_page_and_its_errors(web, tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr(V.looker(), "CACHE", tmp_path / "shapes")
    skin(web.desk / "P", 1)
    _, s = web("api/state")
    i = s["new"][0]["vers"][0]["id"]
    assert web(f"look?id={i}")[0] == 200 and web(f"api/about?id={i}")[1]["cars"] == [{"id": "ussr_bmpt_72", "cn": "BMPT-72"}]
    skin(web.g / "UserSkins/P_v0", 3)
    web("api/state")
    assert [(o["dir"], o["tag"]) for o in web(f"api/about?id={i}")[1]["others"]] == [("P_v0", "装着"), ("P", "没装")]
    assert web("api/about?id=zz")[0] == 400 and web(f"api/shape?id={i}&car=../x")[0] == 400
    c, r = web(f"api/shape?id={i}&car=ussr_bmpt_72")                     # 假游戏文件夹里没有外形：说清楚，不是崩掉
    assert c == 400 and r["err"]
    assert web(f"api/tex?id={i}&car=ussr_bmpt_72&t=bmpt_72_body_c")[1] == dds(1)      # 涂装换了的用涂装的


def test_seams_over_http(web, monkeypatch):
    """看车的网页一个角度一个角度交，最后说「算」：挪开 12 厘米的说得出，没查完的、别的网页来的不理"""
    pytest.importorskip("numpy")
    import stick
    import test_seam as F
    o, d = {"Origin": web.url.rstrip("/")}, web.desk / "P"
    d.mkdir()
    (d / "ussr_bmpt_72.blk").write_text('replace_tex{ from:t="a_c*" to:t="a.tga" }\nreplace_tex{ from:t="b_c*" to:t="b.tga" }\n', encoding="utf-8")
    for n in "ab":
        (d / f"{n}.tga").write_bytes(stick.write_tga(F.np.dstack([F.tex(12)(n + "_c").astype("u1"), F.np.full((F.S, F.S), 255, "u1")])))
    i = web("api/state")[1]["new"][0]["vers"][0]["id"]
    q = {"sid": "s1", "id": i, "car": "ussr_bmpt_72", "size": [500, 260], "mats": [{"t": "a_c", "hide": False, "rack": False}, {"t": "b_c", "hide": False, "rack": False}]}
    vs = [F.view(500, 260, .01), F.view(500, 260, .0115, -.2), F.view(500, 260, .0095, -.1)]
    send = lambda: [web(f"api/seam_view?sid=s1&i={k}", raw=v["px"].tobytes(), head=o)[0] for k, v in enumerate(vs)]      # noqa: E731
    assert send() == [200] * 3
    c, r = web("api/seams", q, head=o)
    assert c == 200 and [b["off"] for b in r["bad"]] in (["12 厘米"], ["11 厘米"], ["13 厘米"]) and "b.tga" in r["text"] and r["bad"][0]["view"] in (0, 1, 2)
    assert web("api/seams", q, head=o)[0] == 400                                       # 交过的只算一次
    send()
    assert web("api/seams", q | {"mats": q["mats"][:1]}, head=o)[0] == 400 and not V._views
    assert web("api/seam_view?sid=s1&i=0", raw=b"123", head=o)[0] == 400 == web("api/seam_view?sid=s1&i=99", raw=b"", head=o)[0]
    assert web("api/seam_view?sid=s1&i=0", raw=b"")[0] == 403 == web("api/seams", q, head={"Origin": "http://evil.example"})[0]
    web("api/seam_view?sid=s1&i=0", raw=b"", head=o)
    web("api/seam_view?sid=s2&i=0", raw=b"", head=o)
    assert list(V._views) == ["s2"]                                                    # 没查完的不留着占内存


def test_spots_over_http(web):
    """对比图：只改了左侧一小块，说得出从左边拍；没有上一版的说清楚"""
    pytest.importorskip("numpy")
    import os

    import stick
    import test_change as F
    o = {"Origin": web.url.rstrip("/")}
    for k in (1, 2):
        d = web.desk / f"P_v{k}"
        d.mkdir()
        (d / "ussr_bmpt_72.blk").write_text('replace_tex{ from:t="box_c*" to:t="b.tga" }\n', encoding="utf-8")
        px = F.np.full((512, 512, 4), 99, "u1")
        px[60:120, 290:340, 0] += 100 * (k - 1)
        (d / "b.tga").write_bytes(stick.write_tga(px))
        for f in d.iterdir():
            os.utime(f, (1e9 + k, 1e9 + k))
    v2, v1 = web("api/state")[1]["new"][0]["vers"]
    mats = [m | {"all": m["all"][:1]} for m in F.MATS]                                  # 假游戏里没有原版的 _n
    q = {"sid": "s", "id": v2["id"], "car": "ussr_bmpt_72", "size": [F.W, F.H], "plan": F.PLAN, "mats": mats}
    send = lambda: [web(f"api/seam_view?sid=s&i={k}", raw=v["px"].tobytes(), head=o)[0] for k, v in enumerate(F.VIEWS)]      # noqa: E731
    send()
    c, r = web("api/spots", q, head=o)
    assert c == 200 and (r["prev"], r["old"], r["new"]) == (v1["id"], "P_v1", "P_v2")
    assert [(s["yaw"], s["pit"], s["kinds"]) for s in r["shots"]] == [(90, 8, ["颜色"])]
    send()
    assert web("api/spots", q | {"plan": F.PLAN[:1]}, head=o)[0] == 400
    send()
    c, r = web("api/spots", q | {"id": v1["id"]}, head=o)
    assert c == 400 and "上一版" in r["err"]


def test_show_opens_own_edge_window(monkeypatch, tmp_path):
    """单独的 Edge 窗口：自己的资料夹、关掉鼠标手势（右键拖平移不被抢）、不自动登录不同步；没有 Edge 就用默认浏览器"""
    got, web = [], []
    monkeypatch.setattr(V.subprocess, "Popen", lambda a, **k: got.append(a) or type("P", (), {"wait": lambda _: 0})())
    monkeypatch.setattr(V.webbrowser, "open", web.append)
    monkeypatch.setattr(V, "edge", lambda: tmp_path / "msedge.exe")
    V.show("http://127.0.0.1:5/")
    a = got[0]
    assert a[-1] == "--app=http://127.0.0.1:5/" and f"--user-data-dir={V.WIN}" in a and V.WIN.parent == V.place.DATA and not web
    off = next(x for x in a if x.startswith("--disable-features=")).split("=", 1)[1].split(",")
    assert {"msEdgeMouseGestureSupported", "msImplicitSignin", "msBrowserSyncConfirmationSupported"} <= set(off)
    assert "--disable-component-update" in a                              # 不让新资料夹自己下几百 MB 组件
    monkeypatch.setattr(V, "edge", lambda: None)
    V.show("http://127.0.0.1:6/")
    assert web == ["http://127.0.0.1:6/"] and len(got) == 1
