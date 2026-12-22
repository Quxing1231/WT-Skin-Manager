"""涂装管家 ops.py 的测试：临时目录里的假游戏、假压缩包"""
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

import ops as O
import scan as S

BLK = 'name:t="user"\nreplace_tex{ from:t="body_c*" to:t="body.dds" }\n'
CN = {"ussr_bmpt_72": "BMPT-72", "f_15a": "F-15A", "f_15e": "F-15E"}


def put(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return p


def snap(d: Path):
    return {x.relative_to(d).as_posix(): x.read_bytes() for x in d.rglob("*") if x.is_file()}


def mkzip(p: Path, files: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return p


@pytest.fixture
def g(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "_cache", lambda: tmp_path / "crc.json")
    monkeypatch.setattr(O, "TRIES", 1)
    (tmp_path / "WT").mkdir()
    return tmp_path / "WT"


def skin(d: Path, body: bytes, car="ussr_bmpt_72"):
    put(d / f"{car}.blk", BLK)
    put(d / "body.dds", body)
    return d


def item(d: Path):
    return S.label(S.folder(d, CN), d.name) | {"kind": "dir", "from": ""}


def test_put_in_from_zip_with_two_sets(g, tmp_path):
    z = mkzip(tmp_path / "Duo.zip", {"A/ussr_bmpt_72.blk": BLK, "A/body.dds": b"1" * 9, "B/ussr_bmpt_72.blk": BLK, "B/body.dds": b"2", "B/deep/x.txt": b"no"})
    a, b = sorted(S.pack(z, CN), key=lambda x: x["dir"])
    assert O.put_in(g, a, []) == "装好了「A」"
    put(g / "UserSkins/B/other.blk", BLK)                                  # 同名但不是同一套
    assert "加了编号" in O.put_in(g, b, [])
    assert snap(g / "UserSkins/B (2)") == {"ussr_bmpt_72.blk": BLK.encode(), "body.dds": b"2"}
    assert snap(g / "UserSkins/B") == {"other.blk": BLK.encode()}
    assert not (g / O.OFF / "正在装").exists()


def test_put_in_flat_zip_uses_zip_name(g, tmp_path):
    z = mkzip(tmp_path / "Flat (1).zip", {"f_15a.blk": BLK, "body.dds": b"b", "Sub/x.txt": "no"})
    assert O.put_in(g, S.pack(z, CN)[0], []) == "装好了「Flat」"
    assert sorted(snap(g / "UserSkins/Flat")) == ["body.dds", "f_15a.blk"]


@pytest.mark.skipif(not S.seven(), reason="没有 7-Zip")
def test_put_in_from_7z(g, tmp_path):
    skin(tmp_path / "src/套 一", b"seven")
    subprocess.run([S.seven(), "a", str(tmp_path / "x.7z"), str(tmp_path / "src/套 一")], check=True, capture_output=True)
    p = S.pack(tmp_path / "x.7z", CN)
    assert len(p) == 1 and p[0]["dir"] == "套 一" and p[0]["cars"][0]["cn"] == "BMPT-72"
    O.put_in(g, p[0], [])
    assert snap(g / "UserSkins/套 一")["body.dds"] == b"seven"
    assert S.same(p[0], S.installed(g, CN)[0])


def test_swap_version_retires_old_and_keeps_times(g, tmp_path):
    old = skin(g / "UserSkins/P_v3", b"333")
    new = skin(tmp_path / "desk/P_v4", b"444")
    os.utime(new / "body.dds", (1e9, 1e9))
    msg = O.put_in(g, item(new), ["P_v3"])
    assert "装好了「P_v4」" in msg and "「P_v3」 收起来了" in msg
    assert not old.exists() and snap(O.shelf(g) / "P_v3")["body.dds"] == b"333"
    assert (g / "UserSkins/P_v4/body.dds").stat().st_mtime == 1e9 and (new / "body.dds").is_file()


def test_swap_same_name_changed_in_place(g, tmp_path):
    skin(g / "UserSkins/P", b"old")
    src = skin(tmp_path / "desk/P", b"new")
    O.put_in(g, item(src), ["P"])
    assert snap(g / "UserSkins/P")["body.dds"] == b"new"
    kept = list(O.shelf(g).iterdir())
    assert len(kept) == 1 and kept[0].name.startswith("P（") and snap(kept[0])["body.dds"] == b"old"
    shutil.move(g / "UserSkins/P", tmp_path / "away")
    assert O.switch(g, kept[0].name, True) == "「P」放回去了"                # 原来的名字空出来了：用回原名


def test_swap_rolls_back_when_old_is_locked(g, tmp_path, monkeypatch):
    skin(g / "UserSkins/P_v2", b"2")
    skin(g / "UserSkins/P_v3", b"3")
    it = item(skin(tmp_path / "desk/P_v4", b"4"))
    before, real = snap(g), Path.replace

    def busy(self, dst):
        if self.name == "P_v3":
            raise PermissionError(13, "busy", str(self))
        return real(self, dst)
    monkeypatch.setattr(Path, "replace", busy)
    with pytest.raises(PermissionError):
        O.put_in(g, it, ["P_v2", "P_v3"])
    monkeypatch.setattr(Path, "replace", real)
    assert snap(g) == before and not (g / O.OFF / "正在装").exists()


def test_source_being_rewritten_is_refused(g, tmp_path):
    it = item(skin(tmp_path / "desk/P", b"12345"))
    put(tmp_path / "desk/P/body.dds", b"123")
    with pytest.raises(O.Stop, match="大小对不上"):
        O.put_in(g, it, [])
    assert snap(g) == {}


def test_switch_round_trip_and_never_overwrite(g):
    skin(g / "UserSkins/Aris", b"a")
    before = snap(g)
    O.switch(g, "Aris", False)
    assert not (g / "UserSkins/Aris").exists() and (O.shelf(g) / "Aris/ussr_bmpt_72.blk").is_file()
    put(g / "UserSkins/Aris/new.blk", BLK)
    with pytest.raises(O.Stop, match="已经有一个"):
        O.switch(g, "Aris", True)
    (g / "UserSkins/Aris/new.blk").unlink()
    (g / "UserSkins/Aris").rmdir()
    O.switch(g, "Aris", True)
    assert snap(g) == before
    with pytest.raises(O.Stop, match="不在原来的地方"):
        O.switch(g, "Nope", False)


def test_lift_single_and_multi(g):
    skin(g / "UserSkins/F15 Aris/F15A", b"x", "f_15a")
    put(g / "UserSkins/F15 Aris/readme.txt", "hi")
    assert O.lift(g, "F15 Aris").endswith("现在在第一层")
    assert sorted(snap(g / "UserSkins/F15 Aris")) == ["body.dds", "f_15a.blk"]
    assert snap(g / O.OFF / "外层/F15 Aris") == {"readme.txt": b"hi"}
    skin(g / "UserSkins/Two/A15", b"x", "f_15a")
    skin(g / "UserSkins/Two/E15", b"x", "f_15e")
    put(g / "UserSkins/Two/说明.txt", "t")
    put(g / "UserSkins/E15/keep.blk", BLK)                                 # 名字被占了：加编号
    msg = O.lift(g, "Two")
    assert "「A15」" in msg and "「E15 (2)」" in msg
    assert (g / "UserSkins/A15/f_15a.blk").is_file() and (g / "UserSkins/E15 (2)/f_15e.blk").is_file()
    assert not (g / "UserSkins/Two").exists() and snap(g / O.OFF / "外层/Two") == {"说明.txt": b"t"}
    with pytest.raises(O.Stop, match="已经在第一层"):
        O.lift(g, "A15")


def test_lift_rolls_back_when_locked(g, monkeypatch):
    skin(g / "UserSkins/Two/A", b"x", "f_15a")
    skin(g / "UserSkins/Two/B", b"x", "f_15e")
    before, real = snap(g), Path.replace

    def busy(self, dst):
        if self.name == "B":
            raise PermissionError(13, "busy", str(self))
        return real(self, dst)
    monkeypatch.setattr(Path, "replace", busy)
    with pytest.raises(PermissionError):
        O.lift(g, "Two")
    monkeypatch.setattr(Path, "replace", real)
    assert snap(g) == before


def test_fix_wrong_extension(g):
    d = g / "UserSkins/J"
    put(d / "f_15a.blk", BLK + 'replace_tex{ from:t="f_15a_n*" to:t="n 图.dda" }\r\nreplace_tex{ from:t="q*" to:t="none.dds" }')
    put(d / "body.dds")
    put(d / "n 图.dds")
    old = (d / "f_15a.blk").read_bytes()
    assert S.folder(d, CN)["near"] == {"n 图.dda": "n 图.dds"}
    assert "1 处" in O.fix(g, "J", CN)
    assert (d / "f_15a.blk").read_bytes() == old.replace("n 图.dda".encode(), "n 图.dds".encode())
    s = S.folder(d, CN)
    assert s["near"] == {} and s["miss"] == ["none.dds"]
    assert [p.read_bytes() for p in (g / O.OFF).rglob("f_15a.blk")] == [old]
    with pytest.raises(O.Stop, match="没有要改的"):
        O.fix(g, "J", CN)


def test_short_lock_is_waited_out(g, tmp_path, monkeypatch):
    """杀毒软件扫一下新贴图：前两次挪不动，第三次就行了"""
    monkeypatch.setattr(O, "TRIES", 5)
    real, n = Path.replace, [0]

    def busy(self, dst):
        if self.name == "套" and n[0] < 2:
            n[0] += 1
            raise PermissionError(13, "scan", str(self))
        return real(self, dst)
    monkeypatch.setattr(Path, "replace", busy)
    assert O.put_in(g, item(skin(tmp_path / "desk/P", b"1")), []) == "装好了「P」" and n[0] == 2


def test_pack_only_what_the_game_needs(tmp_path, monkeypatch):
    import zipfile
    monkeypatch.setattr(S, "USER", tmp_path / "U")
    d = tmp_path / "U/Desktop/涂装/狐狸_v2"
    (d / "工程").mkdir(parents=True)
    (d / "a.blk").write_text('name:t="user"\nreplace_tex{ from:t="a_c*" to:t="a.dds" }\nreplace_tex{ from:t="b_c*" to:t="b.png" }', encoding="utf-8")
    for n in ("a.dds", "b.png", "预览.png", "草稿.psd", "作者.txt"):
        (d / n).write_bytes(n.encode())
    s = S.folder(d, {}) | {"dir": d.name, "kind": "dir", "from": ""}
    z, new = O.pack(s)
    assert new and z == d.parent / "狐狸_v2.zip" and sorted(zipfile.ZipFile(z).namelist()) == sorted(f"狐狸_v2/{n}" for n in ("a.blk", "a.dds", "b.png", "作者.txt"))
    assert O.pack(s) == (z, False)                      # 没变过：不再做一份
    (d / "a.dds").write_bytes(b"changed")
    was = z.read_bytes()
    z2, new = O.pack(S.folder(d, {}) | {"dir": d.name, "kind": "dir", "from": ""})
    assert new and z2.name == "狐狸_v2 (2).zip" and z.read_bytes() == was and not list(d.parent.glob(".*"))
    on = tmp_path / "WT/UserSkins/外层/F15A"              # 装在游戏里的：放到桌面的 涂装
    on.mkdir(parents=True)
    (on / "f_15a.blk").write_text('replace_tex{ from:t="a_c*" to:t="a.dds" }', encoding="utf-8")
    (on / "a.dds").write_bytes(b"x")
    assert O.pack(S.folder(on, {}) | {"dir": "外层/F15A"})[0] == d.parent / "F15A.zip"
    with pytest.raises(O.Stop, match="压缩包"):
        O.pack({"path": str(z), "kind": "zip", "dir": "x"})
