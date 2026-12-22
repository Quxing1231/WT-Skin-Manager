"""place.py：东西放在哪，以前散在最外面的怎么挪进 数据"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import place as P


@pytest.fixture
def top(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "TOP", tmp_path)
    monkeypatch.setattr(P, "DATA", tmp_path / "数据")
    return tmp_path


def tree(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in d.rglob("*") if p.is_file()}


def test_old_things_move_in_whole(top):
    for n in P.MOVED:
        p = top / n
        if p.suffix:
            p.write_text("内容" + n, "utf-8")
        else:
            (p / "里面").mkdir(parents=True)
            (p / "里面/a.bin").write_bytes(os.urandom(500))
    (top / "我的工程/一份").mkdir(parents=True)
    (top / "我的工程/一份/工程.json").write_text("{}", "utf-8")
    (top / "存的图").mkdir()
    (top / "存的图/a.png").write_bytes(b"x")
    was = tree(top)
    assert len(P.move_in()) == len(P.MOVED)
    stay = ("我的工程/", "存的图/")
    assert tree(top) == {(k if k.startswith(stay) else "数据/" + k): v for k, v in was.items()}       # 一个字节、一个时间都没变，用户自己的没动
    assert P.move_in() == [] and all(P.at(n) == top / "数据" / n for n in P.MOVED)


def test_both_places_nothing_is_overwritten(top):
    (top / "数据").mkdir()
    (top / "数据/记录.json").write_text("新", "utf-8")
    (top / "记录.json").write_text("旧", "utf-8")
    assert "没动" in P.move_in()[0]
    assert (top / "数据/记录.json").read_text("utf-8") == "新" and (top / "记录.json").read_text("utf-8") == "旧" and P.at("记录.json") == top / "数据/记录.json"


@pytest.mark.skipif(os.name != "nt", reason="别的系统开着也能挪")
def test_in_use_stays_and_moves_next_time(top):
    w = top / "窗口资料"
    w.mkdir()
    with open(w / "lockfile", "w"):                     # Edge 窗口还开着
        assert "挪不动" in P.move_in()[0]
        assert P.at("窗口资料") == w and (w / "lockfile").is_file()
    assert "挪进了" in P.move_in()[0] and P.at("窗口资料") == top / "数据/窗口资料"


def test_first_time_makes_the_folder(top):
    assert P.at("记录.json") == top / "数据/记录.json" and (top / "数据").is_dir() and P.move_in() == []


def test_everything_points_outside_the_program_folder():
    """换新版 = 整个 程序 换掉：用户的东西一样都不能放在里面"""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", "import server, stick, works, scan, place\nfor p in (server.MEMO, server.PICS, server.SHOTS, server.WIN, stick.MEMO, works.WORKS, works.MYPARTS, scan._cache()): print(p.relative_to(place.TOP).as_posix())"], cwd=P.HERE, capture_output=True, text=True, encoding="utf-8", check=True)
    assert not [x for x in r.stdout.split() if x.startswith("程序")] and len(r.stdout.splitlines()) == 8
