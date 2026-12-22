"""腾地方：真的在硬盘上压、还原（测试文件夹里的假贴图），假游戏、假桌面"""
import os
import random
import time
from pathlib import Path

import pytest

import room as R
import scan as S
import server as V
from test_server import BLK, web  # noqa: F401

pytestmark = pytest.mark.skipif(not R._win(), reason="这台电脑的 Windows 不支持")
MB = 1 << 20


def art(p: Path, mb=2, old=True, noise=False) -> bytes:
    """一张假贴图。noise = 压不小的"""
    p.parent.mkdir(parents=True, exist_ok=True)
    b = random.Random(p.name).randbytes(mb * MB) if noise else (p.name.encode() + bytes(range(200))) * (mb * MB // (200 + len(p.name.encode())))
    p.write_bytes(b)
    if old:
        os.utime(p, (time.time() - 9999,) * 2)
    return b


def wait(j, t=20):
    end = time.time() + t
    while j.on():
        assert time.time() < end
        time.sleep(.01)


def test_press_and_loose_keep_every_byte_and_the_time(tmp_path):
    p = tmp_path / "很长的名字 (1) ＆.tga"
    b, t = art(p), None
    t = p.stat().st_mtime_ns
    assert R.able(tmp_path) and not R.packed(p) and R.disk(p) >= len(b)
    assert R.press(p) and R.packed(p) and R.disk(p) < len(b) / 2
    assert p.read_bytes() == b and p.stat().st_mtime_ns == t and p.stat().st_size == len(b)
    assert R.loose(p) and not R.packed(p) and R.disk(p) >= len(b) and p.read_bytes() == b and p.stat().st_mtime_ns == t


def test_writing_to_a_pressed_file_just_works(tmp_path):
    p = tmp_path / "a.dds"
    b = art(p)
    q = tmp_path / "b.dds"
    q.write_bytes(b)
    assert R.press(p)
    with open(p, "r+b") as f:
        f.seek(5)
        f.write(b"XY")
    assert p.read_bytes() == b[:5] + b"XY" + b[7:] and not R.packed(p) and q.read_bytes() == b      # 只改了这一份


def test_someone_writing_or_cannot_shrink(tmp_path):
    p, n = tmp_path / "a.tga", tmp_path / "n.tga"
    art(p)
    b = art(n, noise=True)
    with open(p, "r+b"):
        assert not R.press(p)
        with pytest.raises(OSError):
            R.Job.shrink(str(p))
    with open(p, "rb"):                                                 # 别人只是在看：照样能压
        assert R.press(p)
    assert R.Job.shrink(str(n)) == 0 and n.read_bytes() == b and not R.packed(n)
    assert not R.look([tmp_path])["todo"]


def test_which_files(tmp_path):
    for n in ("a.dds", "b.TGA", "工程/c.tga.bin", "工程/深/d.raw", "e.png", "f.zip", "g.bin", "ai勿看/x.dds", "工程/隐私/y.dds"):
        art(tmp_path / n, 1)
    (tmp_path / "small.dds").write_bytes(b"0" * 1000)
    got = {Path(p).relative_to(tmp_path).as_posix() for p, _, _ in R.files([tmp_path, tmp_path / "工程"])}
    assert got == {"a.dds", "b.TGA", "工程/c.tga.bin", "工程/深/d.raw"}


def test_links_are_not_followed(tmp_path):
    import subprocess
    art(tmp_path / "别处/x.dds", 1)
    (tmp_path / "涂装").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(tmp_path / "涂装/过去"), str(tmp_path / "别处")], check=True, capture_output=True)
    assert not list(R.files([tmp_path / "涂装"]))


def test_roots_only_recognized_skins(tmp_path, monkeypatch):
    """桌面和下载里只碰认出来的那几套，旁边的文件夹、同一个文件夹里别的东西都不碰"""
    monkeypatch.setattr(S, "USER", tmp_path)
    d = tmp_path / "Desktop"
    for n in ("涂装/甲/P_v1", "涂装/乙", "单独一套", "涂装/照片"):
        (d / n).mkdir(parents=True)
    for n in ("涂装/甲/P_v1", "涂装/乙", "单独一套"):
        (d / n / "x.blk").write_text("", encoding="utf-8")
    (tmp_path / "WT/UserSkins").mkdir(parents=True)
    sets = [{"path": str(d / "涂装/甲/P_v1"), "kind": "dir"}, {"path": str(d / "涂装/乙"), "kind": "dir"}, {"path": str(d / "单独一套"), "kind": "dir"}, {"path": str(d / "涂装/没了"), "kind": "dir"},
            {"path": str(d / "学校/x.zip"), "kind": "zip"}, {"path": str(tmp_path / "WT/UserSkins/甲")}]
    assert R.roots(sets, [tmp_path / "WT/UserSkins", tmp_path / "没有"]) == [tmp_path / "WT/UserSkins", d / "涂装/甲/P_v1", d / "涂装/乙", d / "单独一套"]


def test_guess_is_close(tmp_path):
    p = tmp_path / "a.tga"
    r = random.Random(1)
    p.write_bytes(b"".join(bytes([r.randrange(256)]) * r.randrange(1, 9) for _ in range(500_000)))
    n = p.stat().st_size
    g = R.guess(p, n)
    assert R.press(p) and abs(g - R.disk(p)) < n * .25


def test_job_stops_for_the_game_and_on_request(tmp_path):
    ps = [tmp_path / f"{k}.dds" for k in range(30)]
    for p in ps:
        art(p, 1)
    todo = R.look([tmp_path])["todo"]
    assert len(todo) == 30
    on = [False]
    j = R.Job(lambda: on[0])
    on[0] = True
    j.go("press", todo)
    wait(j)
    assert j.now["why"] == "游戏" and not any(map(R.packed, ps))
    on[0] = False
    j.go("press", todo)
    j.stop()
    wait(j)
    n = sum(map(R.packed, ps))
    assert n < 30 and j.now["why"] == "停下了" and j.now["i"] == n
    j.go("press", R.look([tmp_path])["todo"])
    wait(j)
    assert all(map(R.packed, ps)) and j.now["why"] == "" and j.now["saved"] > 0
    j.go("loose", R.look([tmp_path])["done"])
    wait(j)
    assert not any(map(R.packed, ps)) and j.now["saved"] < 0


def test_fresh_and_vanished_are_left_alone(tmp_path):
    a, b = tmp_path / "新.dds", tmp_path / "没了.dds"
    art(a, old=False)
    art(b)
    j = R.Job()
    todo = R.look([tmp_path])["todo"]
    b.unlink()
    j.go("press", todo)
    wait(j)
    assert not R.packed(a) and j.now["skip"] == 2 and j.now["i"] == 2


def test_no_room_to_expand(tmp_path, monkeypatch):
    p = tmp_path / "a.dds"
    art(p)
    R.press(p)
    monkeypatch.setattr(R, "KEEP_FREE", 1 << 60)
    j = R.Job()
    j.go("loose", [(str(p), 0, 0)])
    wait(j)
    assert j.now["why"] == "满" and R.packed(p)


def test_web(web, monkeypatch):  # noqa: F811
    d, g = web.desk / "涂装/P_v1", web.g / "UserSkins/Q_v1"
    keep = {}
    for x in (d, g, web.desk / "涂装/工程/旧"):
        keep[x / "body.dds"] = art(x / "body.dds")
        (x / "ussr_bmpt_72.blk").write_text(BLK, encoding="utf-8")
    other, near = web.desk / "别的/大图.tga", web.desk / "涂装/照片/大图.tga"      # 没有涂装的文件夹不碰，就算它和涂装放在一起
    art(other)
    art(near)
    monkeypatch.setattr(V, "_job", R.Job(lambda: V.running()))
    s = web("api/room")[1]
    assert s["n"] == 3 and s["packed"] == 0 and s["gain"] > 3 * MB and s["job"] is None
    monkeypatch.setattr(V, "running", lambda: True)
    assert web("api/room", {"do": "press"})[0] == 400 and web("api/room", {"do": "rm"})[0] == 400
    monkeypatch.setattr(V, "running", lambda: False)
    assert web("api/room", {"do": "press"}) == (200, {"ok": 1, "n": 3})
    wait(V._job)
    s = web("api/room")[1]
    assert s["n"] == 0 and s["packed"] == 3 and s["back"] > 3 * MB and s["job"]["saved"] == s["back"] and not s["job"]["on"]
    assert all(p.read_bytes() == b and R.packed(p) for p, b in keep.items()) and not R.packed(other) and not R.packed(near)
    a = web("api/state")[1]
    i = next(v["id"] for q in a["new"] for v in q["vers"] if v["dir"] == "P_v1")
    assert web("api/install", {"id": i, "swap": False})[0] == 200 and (web.g / "UserSkins/P_v1/body.dds").read_bytes() == keep[d / "body.dds"]      # 压过的照样能装
    assert web("api/room", {"do": "loose"})[0] == 200
    wait(V._job)
    assert not any(map(R.packed, keep)) and all(p.read_bytes() == b for p, b in keep.items())


def test_moving_waits_for_the_file_being_pressed(web, monkeypatch):  # noqa: F811
    x = web.g / "UserSkins/Q_v1"
    art(x / "body.dds")
    (x / "ussr_bmpt_72.blk").write_text(BLK, encoding="utf-8")
    j = R.Job()
    monkeypatch.setattr(V, "_job", j)
    i = web("api/state")[1]["on"][0]["id"]
    import threading
    done = []
    with j.one:                                                          # 假装正在压
        t = threading.Thread(target=lambda: done.append(web("api/switch", {"id": i, "on": False})[0]))
        t.start()
        time.sleep(.3)
        assert x.is_dir() and not done
    t.join(10)
    assert done == [200] and not x.exists()


def test_heaps_by_project_not_by_version(tmp_path):
    a, b, c = tmp_path / "UserSkins", tmp_path / "涂装", tmp_path / "单独一套"
    for p in (a / "外层/里层/x.dds", a / "甲/x.dds", b / "工程/v1/x.dds", b / "工程/v2/x.tga", b / "散着的.tga", c / "x.dds", c / "旧/x.dds"):
        art(p, 1)
    art(a / "甲/压不小.dds", 1, noise=True)
    (c / "x.blk").write_text("", encoding="utf-8")
    R.press(a / "甲/x.dds")
    tops = [a, b, c]
    hs = {h["path"].relative_to(tmp_path).as_posix(): h for h in R.heaps(tops, R.look(tops)).values()}
    assert {k: (len(h["todo"]), len(h["done"])) for k, h in hs.items()} == {"UserSkins/外层": (1, 0), "UserSkins/甲": (0, 1), "涂装/工程": (2, 0), "涂装": (1, 0), "单独一套": (2, 0)}
    assert hs["UserSkins/甲"]["size"] == sum(p.stat().st_size for p in (a / "甲").iterdir()) and hs["UserSkins/甲"]["disk"] < hs["UserSkins/甲"]["size"]


def test_go_on_while_the_game_is_open_only_when_told(tmp_path):
    p = tmp_path / "a.dds"
    art(p)
    j = R.Job(lambda: True)
    j.go("press", R.look([tmp_path])["todo"])
    wait(j)
    assert j.now["why"] == "游戏" and not R.packed(p)
    j.go("press", R.look([tmp_path])["todo"], True)
    wait(j)
    assert R.packed(p) and not j.now["why"]
    j.go("loose", R.look([tmp_path])["done"])                           # 上次点过头的不带到这次
    wait(j)
    assert j.now["why"] == "游戏" and R.packed(p)


def test_web_only_the_picked_ones(web, monkeypatch):  # noqa: F811
    ps = {k: x / "body.dds" for k, x in (("P", web.desk / "涂装/工程P/P_v1"), ("P2", web.desk / "涂装/工程P/P_v2"), ("O", web.desk / "涂装/工程O"), ("Q", web.g / "UserSkins/Q_v1"))}
    keep = {k: art(p) for k, p in ps.items()}
    for p in ps.values():
        (p.parent / "ussr_bmpt_72.blk").write_text(BLK, encoding="utf-8")
    monkeypatch.setattr(V, "_job", R.Job(lambda: V.running()))
    monkeypatch.setattr(V, "running", lambda: False)
    on = lambda: {k for k, p in ps.items() if R.packed(p)}  # noqa: E731
    ls = lambda: {h["name"]: h for h in web("api/heaps")[1]["list"]}  # noqa: E731
    web("api/state")
    a = ls()
    assert {n: (h["at"], h["n"], h["packed"]) for n, h in a.items()} == {"P_v1": ("桌面\\涂装\\工程P", 1, 0), "P_v2": ("桌面\\涂装\\工程P", 1, 0), "工程O": ("桌面\\涂装", 1, 0), "Q_v1": ("装着的", 1, 0)}
    assert all(h["cars"] for h in a.values()) and str(web.desk) not in str(a)                                  # 网页只拿到编号和名字
    for bad in ([], ["没有这个"], "P_v1", [a["P_v1"]["id"], 3], [str(web.desk)]):
        assert web("api/room", {"do": "press", "only": bad})[0] == 400
    assert not V._job.on() and not on()
    assert web("api/room", {"do": "press", "only": [a["P_v1"]["id"], a["P_v2"]["id"]] * 2}) == (200, {"ok": 1, "n": 2})
    wait(V._job)
    assert on() == {"P", "P2"}
    b = ls()
    assert all(b[k]["packed"] == 1 and b[k]["n"] == 0 and b[k]["back"] > MB for k in ("P_v1", "P_v2")) and b["Q_v1"]["packed"] == 0
    assert web("api/room", {"do": "press", "only": [a["Q_v1"]["id"], a["P_v1"]["id"], a["P_v2"]["id"]]})[1]["n"] == 1             # 压过的不再压
    wait(V._job)
    assert on() == {"P", "P2", "Q"}
    monkeypatch.setattr(V, "running", lambda: True)
    assert web("api/room", {"do": "loose", "only": [a["P_v1"]["id"], a["P_v2"]["id"]]})[0] == 400 and on() == {"P", "P2", "Q"}
    assert web("api/room", {"do": "loose", "only": [a["P_v1"]["id"], a["P_v2"]["id"]], "even": True})[0] == 200                   # 游戏开着，用户点过头
    wait(V._job)
    assert on() == {"Q"} and all(p.read_bytes() == keep[k] for k, p in ps.items())
