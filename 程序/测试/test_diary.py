"""diary.py（日志）的测试：都写在临时文件夹里"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import diary as D
import ops
import server as V

APP = Path(D.__file__).resolve().parent


@pytest.fixture
def log(tmp_path, monkeypatch):
    """只开记的那一半：不接 faulthandler 和全局的钩子，免得影响别的测试"""
    monkeypatch.setattr(D, "_at", [tmp_path / "日志.txt"])
    monkeypatch.setattr(D, "_seen", {})
    monkeypatch.setattr(D, "_said", {})
    return lambda: (tmp_path / "日志.txt").read_text("utf-8") if (tmp_path / "日志.txt").is_file() else ""


@pytest.fixture
def web(tmp_path, monkeypatch, log):
    monkeypatch.setattr(V, "MEMO", tmp_path / "记录.json")
    monkeypatch.setattr(V, "book", {"i1": {"dir": "惠惠_v3", "path": str(tmp_path / "没有")}})
    s = V.Server(("127.0.0.1", 0), V.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}"

    def call(p, b=None, org=url):
        r = urllib.request.Request(url + p, data=None if b is None else b if isinstance(b, bytes) else json.dumps(b).encode(), headers={"Origin": org} if org else {})
        try:
            with urllib.request.urlopen(r, timeout=10) as f:
                return f.status, f.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    yield call
    s.shutdown()
    s.server_close()


def test_nothing_is_written_until_started(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_at", [])
    monkeypatch.chdir(tmp_path)
    D.say("x")
    D.bad("a", "b", ValueError("c"))
    D.once("k", "v")
    assert not list(tmp_path.iterdir()) and not (APP / "日志.txt").exists() and not list(APP.glob("日志*"))


@pytest.mark.parametrize("s", [r"C:\Users\Zhang San\Desktop\a.txt", r"'C:\\Users\\张三\\Desktop\\a.txt'", "c:/users/张三/Desktop/a.txt", r"D:\Users\ZHANGS~1\AppData\a", r'File "C:\Users\张三\x.py", line 3'])
def test_user_name_is_taken_out(s):
    t = D.clean(s)
    assert "<用户>" in t and not any(x in t for x in ("Zhang", "张三", "ZHANGS")) and t.endswith(s[-3:])


def test_own_home_is_taken_out_wherever_it_is(monkeypatch):
    monkeypatch.setenv("USERPROFILE", r"E:\我的资料\lisi")
    assert D.clean(r"打不开 E:\我的资料\lisi\Desktop\a.dds") == r"打不开 <用户>\Desktop\a.dds"
    assert D.clean(r"D:\SteamLibrary\steamapps\common\War Thunder") == r"D:\SteamLibrary\steamapps\common\War Thunder"


def test_error_keeps_the_real_reason_and_repeats_are_counted(log):
    def fail():
        try:
            try:
                {}["外形"]
            except KeyError as e:
                raise ops.Stop("这辆车的外形读不出来") from e
        except ops.Stop as e:
            D.bad("读车的外形 惠惠_v3", str(e), e)
    for _ in range(9):
        fail()
    t = log()
    assert "【出错】读车的外形 惠惠_v3：这辆车的外形读不出来" in t and "KeyError: '外形'" in t and "in fail" in t and "MB" in t
    assert t.count("Traceback") == 1 and [f"第 {n} 次" in t for n in (2, 3, 4, 8, 9)] == [True, False, True, True, False]


def test_plain_refusal_is_one_line(log):
    D.bad("删掉", "只能删在这里存出来的", ops.Stop("只能删在这里存出来的"))
    assert len(log().splitlines()) == 1 and "没做成" in log()


def test_server_logs_what_was_going_on(web, log, monkeypatch):
    def boom(q):
        raise MemoryError("Unable to allocate 1.00 GiB")
    monkeypatch.setattr(V, "shine", boom)
    monkeypatch.setattr(V, "running", lambda: False)
    c, b = web("/api/shine", {"id": "i1", "style": "metal", "sign": "我写的字"})
    assert c == 500 and "MemoryError" in json.loads(b)["err"]
    t = log()
    assert t.index("换质感 惠惠_v3 style=metal") < t.index("【出错】换质感 惠惠_v3") < t.index("in boom") and "我写的字" not in t


def test_error_outside_the_usual_catch_still_answers(web, log, monkeypatch):
    def boom(q, raw):
        raise MemoryError("大图")
    monkeypatch.setattr(V, "keep_layer", boom)
    c, b = web("/api/stick?sid=1&i=%7B%7D", b"x")           # 以前这里直接断线，网页说「黑色小窗口是不是关掉了」
    assert c == 500 and "大图" in json.loads(b)["err"] and "in boom" in log()


def test_missing_pictures_are_not_errors(web, log):
    assert web("/api/pic?id=zz&n=0")[0] == 404 and web("/nope")[0] == 404 and log() == ""


def test_page_reports(web, log):
    d = {"at": "/look?id=i1&car=su_35s", "kind": "出错", "text": "显卡把画面收走了\x00\x1b[31m", "more": "at a\nat b"}
    assert web("/api/oops", d, org="http://evil.example")[0] == 403 and web("/api/oops", d, org=None)[0] == 403
    assert "显卡" not in log()
    assert web("/api/oops", d)[0] == 200
    t = log()
    assert "【网页出错】  看车 惠惠_v3 car=su_35s：显卡把画面收走了" in t and "\n          at b" in t and "\x1b" not in t and "\x00" not in t
    for _ in range(3):
        web("/api/oops", {"at": "/look", "kind": "显卡", "text": "RTX", "more": "16384"})
    assert log().count("显卡 RTX") == 1
    n = len(log())
    assert web("/api/oops", b"[1]")[0] == 200 and web("/api/oops", b"\xff{")[0] == 200 and len(log()) == n      # 乱的不记，也不出错
    web("/api/oops", {"at": "/", "kind": "出错", "text": "x" * 9000, "more": "y" * 9000})
    assert len(log()) - n < 5200


def test_pages_load_the_reporter(web):
    assert web("/diary.js")[0] == 200
    for p in ("/", "/edit", "/look"):
        assert b'src="/diary.js"' in web(p)[1]


def test_reporter_is_silent_for_the_ai_tool():
    """skin.py 开看车页干活时把收到的任何 POST 都当成画好了：网址里有 job= 就不能发"""
    s = (APP / "diary.js").read_text("utf-8")
    assert s.index("[?&]job=") < s.index("fetch(") and "no.err = no; return;" in s


RUN = "import sys, os, time; sys.path.insert(0, {app!r}); import diary; from pathlib import Path; d = Path({d!r}); diary.start(d)\n"


def child(d, code, **k):
    return subprocess.run([sys.executable, "-X", "utf8", "-c", RUN.format(app=str(APP), d=str(d)) + code], capture_output=True, timeout=60, **k)


@pytest.mark.skipif(os.name != "nt", reason="Windows 的事")
def test_hard_crash_leaves_where_it_stopped(tmp_path):
    d = tmp_path / "涂装 管家"
    d.mkdir()
    r = child(d, "import faulthandler, threading\ndef 压平():\n    faulthandler._read_null()\ndiary.say('压平防滑纹 惠惠')\nt = threading.Thread(target=压平); t.start(); t.join()")
    assert r.returncode & 0xFFFFFFFF == 0xC0000005
    said = D.end(-1073741819, d)
    D._at.clear()
    t = (d / "日志.txt").read_text("utf-8")
    assert "访问了不该碰的内存" in said and str(d) in said
    assert t.index("压平防滑纹 惠惠") < t.index("access violation") < t.index("in 压平") < t.index("【程序停了】退出码 0xC0000005") and "关掉了" not in t
    assert [p.name for p in d.iterdir()] == ["日志.txt"]


@pytest.mark.skipif(os.name != "nt", reason="Windows 的事")
def test_next_start_collects_what_was_left(tmp_path):
    child(tmp_path, "import faulthandler; faulthandler._read_null()")
    assert len(list(tmp_path.glob("日志_硬崩_*.tmp"))) == 1        # 窗口被直接关了，没来得及收
    assert child(tmp_path, "").returncode == 0
    t = (tmp_path / "日志.txt").read_text("utf-8")
    assert t.count("access violation") == 1 and t.count("打开涂装管家") == 2 and t.count("关掉了（正常）") == 1 and not list(tmp_path.glob("*.tmp"))


def test_two_at_once_do_not_take_each_others(tmp_path):
    child(tmp_path, f"import subprocess; subprocess.run([sys.executable, '-c', {RUN.format(app=str(APP), d=str(tmp_path))!r}]); assert len(list(d.glob('*.tmp'))) == 1; print('ok')")
    t = (tmp_path / "日志.txt").read_text("utf-8")
    assert t.count("打开涂装管家") == 2 and t.count("关掉了（正常）") == 2 and "【出错】" not in t


def test_uncaught_errors(tmp_path):
    r = child(tmp_path, "import threading\nt = threading.Thread(target=lambda: 1 / 0); t.start(); t.join()\nimport 没有这个")
    t = (tmp_path / "日志.txt").read_text("utf-8")
    assert r.returncode == 1 and b"ModuleNotFoundError" in r.stderr
    assert "ZeroDivisionError" in t and "ModuleNotFoundError" in t and "关掉了（出错停的）" in t


def test_big_log_starts_a_new_one(tmp_path):
    f = tmp_path / "日志.txt"
    f.write_text("旧" * D.BIG, "utf-8")
    child(tmp_path, "")
    assert f.stat().st_size < 2000 and (tmp_path / "日志_旧.txt").read_text("utf-8")[:1] == "旧"


def test_cannot_write_does_not_break_anything(tmp_path):
    (tmp_path / "日志.txt").mkdir()                          # 写不进去
    assert child(tmp_path, "diary.say('x'); diary.bad('a', 'b', ValueError()); print('活着')").stdout.decode().strip() == "活着"


def test_edge_window_crash(log):
    p = subprocess.Popen([sys.executable, "-c", "import os; os._exit(-1073741819)"])
    V.gone(p, time.time())
    assert "【窗口崩了】" in log() and "0xC0000005" in log()
