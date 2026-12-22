"""改图工作台后端的测试：工程、部位、存、换掉上次存的、直接进游戏、删进回收站。假游戏、假桌面、假回收站"""
import json
import shutil
import struct
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pytest

import ops as O
import scan as S
import server as V
import stick as K
import works as W

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40


def dds(c, n=64):
    b = (n // 4) ** 2
    return b"DDS " + struct.pack("<7I", 124, 0x1007, n, n, 0, 0, 0) + b"\0" * 44 + struct.pack("<II4s5I", 32, 4, b"DXT5", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0) + (b"\xff" * 8 + struct.pack("<HH", c, c) + b"\0" * 4) * b


def skin(d: Path, c=0xF800, car="ussr_bmpt_72", tag="replace_tex"):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{car}.blk").write_text(f'name:t="user"\n{tag}{{ from:t="bmpt_72_body_c*" to:t="body.dds" }}\nreplace_tex{{ from:t="pl_missile_c*" to:t="missile.dds" }}\n', encoding="utf-8")
    (d / "body.dds").write_bytes(dds(c))
    (d / "missile.dds").write_bytes(dds(0x07E0))
    return d


@pytest.fixture
def web(tmp_path, monkeypatch):
    for o, k, v in ((S, "USER", tmp_path / "U"), (S, "STEAM", [tmp_path / "Steam"]), (S, "_cache", lambda: tmp_path / "crc.json"), (S, "names", lambda: {"ussr_bmpt_72": "BMPT-72"}), (V, "MEMO", tmp_path / "记录.json"), (V, "PICS", tmp_path / "pics"),
                    (V, "running", lambda: False), (K, "MEMO", tmp_path / "memo"), (W, "WORKS", tmp_path / "我的工程"), (W, "MYPARTS", tmp_path / "我的部位.json"), (O, "TRIES", 1), (V, "looker", lambda: type("L", (), {"original": staticmethod(lambda g, t: dds(0x001F) if t == "bmpt_72_gun_c" else None)}))):
        monkeypatch.setattr(o, k, v)
    bin_ = tmp_path / "回收站"
    bin_.mkdir()
    monkeypatch.setattr(W, "recycle", lambda p: bool(shutil.move(str(p), str(O.free(bin_, p.name)))))
    (tmp_path / "U/Desktop/涂装").mkdir(parents=True)
    g = tmp_path / "Steam/steamapps/common/War Thunder"
    (g / "UserSkins").mkdir(parents=True)
    s, url = V.serve()
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(p, b=None, raw=None, origin=None):
        h = {"Origin": origin or url.rstrip("/")}
        r = urllib.request.Request(url + urllib.parse.quote(p, safe="/?&=%"), data=raw if raw is not None else None if b is None else json.dumps(b).encode(), headers=h)
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                d = f.read()
                return f.status, json.loads(d) if "json" in f.headers["Content-Type"] else d
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    call.g, call.desk, call.bin, call.tmp = g, tmp_path / "U/Desktop/涂装", bin_, tmp_path
    yield call
    s.shutdown()
    s.server_close()


def lay(web, sid="1", color=(0, 0, 255, 255), **k):
    i = {"t": "bmpt_72_body_c", "x": 16, "y": 16, "w": 16, "h": 16, "W": 64, "H": 64, "masked": 1, **k}
    assert web(f"api/stick?sid={sid}&i={urllib.parse.quote(json.dumps(i))}", raw=np.tile(np.array(color, np.uint8), (i["h"], i["w"], 1)).tobytes()) == (200, {"ok": 1})


def first(web, kind="tpl"):
    s = web("api/state")[1]
    return s["tpl"][0] if kind == "tpl" else s


def work(id_, name="甲_我的版", **k):
    return {"name": name, "id": id_, "car": "ussr_bmpt_72", "tex": {}, "stick": {"list": []}, "images": {}, "saved": "", **k}


def test_work_keeps_pictures_apart_and_comes_back(web):
    skin(web.desk / "template_ussr_bmpt_72")
    t = first(web)
    d = work(t["id"], tex={"body.dds": {"layers": [{"id": "a", "img": "abcd1234"}], "alpha": "auto"}}, images={"abcd1234": "图.png"}, sign="签名")
    assert web("api/work", d)[1] == {"lost": ["abcd1234"]}                       # 图还没交
    assert web("api/work_img?name=甲_我的版&id=abcd1234", raw=b"not a picture")[0] == 400
    assert web("api/work_img?name=甲_我的版&id=../../x", raw=PNG)[0] == 400
    assert web("api/work_img?name=甲_我的版&id=abcd1234", raw=PNG, origin="http://evil.test")[0] == 403
    assert web("api/work_img?name=甲_我的版&id=abcd1234", raw=PNG)[0] == 200 and web("api/work", d)[1] == {"ok": 1}
    assert web("api/work_img?name=甲_我的版&id=abcd1234")[1] == PNG
    w = web("api/state")[1]["works"]
    assert [(x["name"], x["dir"], x["cn"], x["n"]) for x in w] == [("甲_我的版", "template_ussr_bmpt_72", "BMPT-72", 1)]
    got = web("api/work?name=甲_我的版")[1]
    assert got["id"] == t["id"] and got["tex"] == d["tex"] and got["saved"] == ""
    assert web(f"api/skin?id={t['id']}&car=ussr_bmpt_72")[1]["sign"] == "签名"
    assert web("api/delete", {"works": ["甲_我的版"]})[0] == 200 and not web("api/state")[1]["works"] and (web.bin / "甲_我的版/工程.json").is_file()


def test_two_pages_on_the_same_skin_do_not_overwrite(web):
    skin(web.desk / "template_ussr_bmpt_72")
    i = first(web)["id"]
    a = web("api/work_new", {"name": "甲_我的版"})[1]["name"]
    assert a == "甲_我的版" and web("api/work_new", {"name": "甲_我的版"})[1]["name"] == a      # 占了没用的可以再用
    assert web("api/work", work(i, a, saved="第一个"))[0] == 200
    b = web("api/work_new", {"name": "甲_我的版"})[1]["name"]
    assert b == "甲_我的版2" and web("api/work", work(i, b))[0] == 200
    assert web("api/work_new", {"name": "甲_我的版"})[1]["name"] == "甲_我的版3" and web("api/work_new", {"name": "../x"})[0] == 400
    assert sorted((w["name"], w["saved"]) for w in web("api/state")[1]["works"]) == [("甲_我的版", "第一个"), ("甲_我的版2", "")]


@pytest.mark.parametrize("name", ["", "..", "a/b", "a\\b", "CON", ".藏", "x" * 81, 'a"b'])
def test_bad_work_names(web, name):
    skin(web.desk / "template_ussr_bmpt_72")
    assert web("api/work", work(first(web)["id"], name))[0] == 400 and not W.WORKS.exists()


def test_skin_lists_textures_and_files(web):
    skin(web.desk / "A_v1", tag="set_tex")
    i = web("api/state")[1]["new"][0]["vers"][0]["id"]
    k = web(f"api/skin?id={i}&car=ussr_bmpt_72")[1]
    assert [(t["file"], t["tag"], t["w"], t["fmt"]) for t in k["textures"]] == [("body.dds", "set_tex", 64, "DXT5"), ("missile.dds", "replace_tex", 64, "DXT5")] and k["next"] == "A_v2"
    assert web(f"api/file?id={i}&f=BODY.dds")[1] == dds(0xF800)
    assert web(f"api/file?id={i}&f=../x")[0] == 400 and web("api/skin?id=zz&car=x")[0] == 400


def test_save_then_replace_in_place_in_game(web):
    skin(web.desk / "template_ussr_bmpt_72")
    t, u = first(web), web.g / "UserSkins"
    q = {"id": t["id"], "car": "ussr_bmpt_72", "name": "甲_v1", "work": "甲_我的版", "game": "swap"}
    lay(web)
    c, r = web("api/stick_save", q | {"sid": "1"})
    assert c == 200 and r["game"] and not r["again"] and r["base"] == t["id"] and (u / "甲_v1/body.dds").is_file() and r["id"]
    one = (u / "甲_v1/body.dds").read_bytes()
    assert one != dds(0xF800) and (u / "甲_v1/missile.dds").read_bytes() == dds(0x07E0)
    # 同一份工程再存：桌面的、游戏里的都换掉，旧的进回收站，收起来的里不留
    lay(web, "2", (0, 255, 0, 255))
    c, r = web("api/stick_save", q | {"sid": "2", "replace": True})
    two = (u / "甲_v1/body.dds").read_bytes()
    assert c == 200 and r["again"] and "换成这次的" in r["say"] and two != one and (web.desk / "甲_v1/body.dds").read_bytes() == two
    assert sorted(p.name for p in u.iterdir()) == ["甲_v1"] and sorted(p.name for p in web.bin.iterdir()) == ["甲_v1", "甲_v1 (2)"] and not web("api/state")[1]["off"]
    # 别的工程不能换掉它，不说换掉也不行
    for k in ({"work": "乙"}, {"replace": False}):
        lay(web, "3")
        c, r = web("api/stick_save", q | {"sid": "3", "replace": True} | k)
        assert c == 400 and "不会覆盖" in r["err"]
    assert (u / "甲_v1/body.dds").read_bytes() == two


def test_same_name_of_someone_else_in_game_is_safe(web):
    skin(web.desk / "template_ussr_bmpt_72")
    skin(web.g / "UserSkins/甲_v1", 0x1234)
    t = first(web)
    lay(web)
    c, r = web("api/stick_save", {"id": t["id"], "car": "ussr_bmpt_72", "name": "甲_v1", "work": "甲", "game": "swap", "replace": True, "sid": "1"})
    assert c == 400 and "已经有一套" in r["err"] and (web.g / "UserSkins/甲_v1/body.dds").read_bytes() == dds(0x1234) and not (web.desk / "甲_v1").exists()


def test_swap_moves_base_and_work_still_opens(web):
    """底子就是游戏里装着的那套：存了新版、旧的收起来以后，编号变了，网页要拿到新的；工程也还打得开"""
    skin(web.g / "UserSkins/P_v1")
    s = web("api/state")[1]["on"][0]
    assert web("api/work", work(s["id"], "P_我的版"))[0] == 200
    lay(web)
    r = web("api/stick_save", {"id": s["id"], "car": "ussr_bmpt_72", "name": "P_v2", "work": "P_我的版", "game": "swap", "sid": "1"})[1]
    assert [p.name for p in (web.g / "UserSkins").iterdir()] == ["P_v2"] and r["base"] and r["base"] != s["id"]
    assert web(f"api/file?id={r['base']}&f=body.dds")[0] == 200 and web("api/work?name=P_我的版")[1]["id"] == r["base"]


def test_file_the_car_does_not_show_and_cover(web):
    skin(web.desk / "template_ussr_bmpt_72")
    t = first(web)
    lay(web, t="pl_missile_c", file="missile.dds", cover="keep")
    assert web("api/stick_save", {"id": t["id"], "car": "ussr_bmpt_72", "name": "弹", "sid": "1"})[0] == 200
    a, b = (np.frombuffer(x, np.uint8)[128:].reshape(16, 16, 16) for x in ((web.desk / "弹/missile.dds").read_bytes(), dds(0x07E0)))
    diff = (a != b).any(2)
    assert diff[4:8, 4:8].all() and diff.sum() == 16 and (a[4:8, 4:8, 0] == 255).all() and (web.desk / "弹/body.dds").read_bytes() == dds(0xF800)      # 透明通道没动
    lay(web, t="pl_missile_c", file="没有.dds")
    assert web("api/stick_save", {"id": t["id"], "car": "ussr_bmpt_72", "name": "弹2", "sid": "1"})[0] == 400 and not (web.desk / "弹2").exists()


def test_only_own_skins_can_be_deleted(web):
    skin(web.g / "UserSkins/别人的")
    skin(web.desk / "template_ussr_bmpt_72")
    s = web("api/state")[1]
    assert not s["on"][0]["made"] and web("api/delete", {"skins": [s["on"][0]["id"]]})[0] == 400 and (web.g / "UserSkins/别人的").is_dir()
    lay(web)
    web("api/stick_save", {"id": s["tpl"][0]["id"], "car": "ussr_bmpt_72", "name": "我的", "work": "w", "game": "add", "sid": "1"})
    on = {x["dir"]: x for x in web("api/state")[1]["on"]}
    assert on["我的"]["made"] and web("api/delete", {"skins": [on["我的"]["id"]]})[0] == 200
    assert sorted(p.name for p in (web.g / "UserSkins").iterdir()) == ["别人的"] and (web.desk / "我的").is_dir()


def test_old_editor_is_read_only_and_understood(web):
    """以前的「涂装编辑器」：工程、部位框、导出记录都认；一个字节不动它"""
    old = web.desk / "涂装编辑器"
    (old / "app").mkdir(parents=True)
    (old / "app/server.py").write_text("x", encoding="utf-8")
    skin(web.desk / "BMPT/P_v1")
    skin(web.g / "UserSkins/P_S")
    mine = [{"vehicles": ["ussr_bmpt_72"], "tex": "bmpt_72_body_c*", "name": "车头", "kind": "poly", "rot": 0, "flip": False, "pts": [[0, 0], [1, 0], [1, 1]]}]
    (old / "app/my_parts.json").write_text(json.dumps(mine), encoding="utf-8")
    (old / "app/exported.json").write_text(json.dumps({str(web.g / "UserSkins/P_S"): "P_我的版"}), encoding="utf-8")
    (old / "我的工程").mkdir()
    (old / "我的工程/P_我的版.json").write_text(json.dumps({"v": 1, "name": "P_我的版", "skin": "项目|BMPT/P_v1", "tex": {"body.dds": {"layers": [], "alpha": "auto"}}, "images": {}}), encoding="utf-8")
    was = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    s = web("api/state")[1]
    assert s["on"][0]["made"] and [(w["name"], w.get("old"), w["dir"]) for w in s["works"]] == [("P_我的版", True, "P_v1")]
    d = web("api/work?name=P_我的版&old=1")[1]
    assert d["id"] == next(v["id"] for q in s["new"] for v in q["vers"] if v["dir"] == "P_v1")
    assert web("api/parts")[1]["mine"] == mine and web("api/parts", {"mine": []})[0] == 200 and web("api/parts")[1]["mine"] == []
    assert web("api/parts", {"mine": [{"name": 1}]})[0] == 400
    assert web("api/work", work(d["id"], "P_我的版"))[0] == 200 and [w.get("old") for w in web("api/state")[1]["works"]] == [None]      # 接过来以后只剩新的
    assert was == {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}


def test_replace_failure_keeps_the_old_one(web, monkeypatch):
    skin(web.desk / "template_ussr_bmpt_72")
    t = first(web)
    q = {"id": t["id"], "car": "ussr_bmpt_72", "name": "甲", "work": "w", "sid": "1"}
    lay(web)
    web("api/stick_save", q)
    was = (web.desk / "甲/body.dds").read_bytes()
    monkeypatch.setattr(W, "recycle", lambda p: False)
    lay(web, color=(1, 2, 3, 255))
    c, r = web("api/stick_save", q | {"replace": True})
    assert c == 400 and "回收站" in r["err"] and (web.desk / "甲/body.dds").read_bytes() == was and [p.name for p in web.desk.iterdir() if p.name.startswith(".")] == []


def test_game_folder_busy_still_saves(web, monkeypatch):
    skin(web.desk / "template_ussr_bmpt_72")
    t = first(web)

    def no(*a):
        raise PermissionError(13, "busy")
    monkeypatch.setattr(O, "put_in", no)
    lay(web)
    c, r = web("api/stick_save", {"id": t["id"], "car": "ussr_bmpt_72", "name": "甲", "work": "w", "game": "swap", "sid": "1"})
    assert c == 200 and not r["game"] and "没放进游戏" in r["warn"] and (web.desk / "甲").is_dir()


def test_textures_missing_from_the_skin_are_added(web):
    """这套没换的贴图也能改：取原版来画，.blk 里多一条"""
    skin(web.desk / "template_ussr_bmpt_72")
    t = first(web)
    lay(web, t="bmpt_72_gun_c")
    assert web("api/stick_save", {"id": t["id"], "car": "ussr_bmpt_72", "name": "炮", "sid": "1"})[0] == 200
    assert (web.desk / "炮/bmpt_72_gun_c.dds").is_file() and 'from:t="bmpt_72_gun_c*"' in (web.desk / "炮/ussr_bmpt_72.blk").read_text(encoding="utf-8")
