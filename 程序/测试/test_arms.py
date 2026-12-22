"""arms：飞机能挂什么、挂在哪。大多用编的说明书；整机的只读用电脑上装的游戏，没装就跳过"""
import json
import struct
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "预览"))
import arms as A  # noqa: E402
import look as L  # noqa: E402

import scan as S  # noqa: E402
import server as V  # noqa: E402
import wrap as W  # noqa: E402

GAME = S.game()
real = pytest.mark.skipif(not GAME or not (GAME / "content/base/res/dynModelDesc.bin").is_file(), reason="没装 War Thunder")
AIM, RAIL, POD, FLARE = (f"gameData/Weapons/{x}.blk" for x in ("rocketGuns/us_aim", "containers/rail_x2", "rocketGuns/pod_7", "bombGuns/flare"))


def n(name, p=(), *c):
    return {"name": name, "p": list(p.items()) if isinstance(p, dict) else list(p), "c": list(c)}


def root(p=(), *c):
    return n("", p, *c) | {"sub": lambda x: x["c"]}


@pytest.fixture
def g(tmp_path, monkeypatch):
    """一架新写法的飞机（挂点 + 方案）、一架老写法的（方案里直接写弹）、一辆坦克"""
    gun = lambda blk, at: n("Weapon", {"trigger": "x", "blk": blk, "emitter": at})  # noqa: E731
    new = root({}, n("WeaponSlots", {}, n("HideNodes", [("node", "Pylon_L"), ("node", "pylon_r"), ("node", "tank_dm")]),
                     n("WeaponSlot", {"index": 1}, n("WeaponPreset", {"name": "aim"}, n("ShowNodes", {"node": "pylon_L"}), gun(AIM, "Wing_L"), n("Weapon", {"blk": "gameData/Weapons/cannonGSh.blk", "emitter": "gun"})),
                       n("WeaponPreset", {"name": "x2"}, gun(RAIL, "wing_l"))),
                     n("WeaponSlot", {"index": 2}, n("WeaponPreset", {"name": "aim"}, n("ShowNodes", {"node": "pylon_r"}), n("HideNodes", {"node": "cap"}), gun(AIM, "wing_r")))),
               n("weapon_presets", {}, *(n("preset", {"name": k, "blk": f"p/{k}.blk"}) for k in ("two", "three", "same", "flares", "lost"))))
    books = {
        "gamedata/flightmodels/new.blk": new,
        "gamedata/flightmodels/old.blk": root({}, n("weapon_presets", {}, n("preset", {"name": "o", "blk": "p/o.blk"}))),
        "gamedata/flightmodels/tank.blk": None,
        "p/two.blk": root({}, n("Weapon", {"slot": 1, "preset": "aim"}), n("Weapon", {"slot": 2, "preset": "aim"})),
        "p/three.blk": root({}, n("Weapon", {"slot": 1, "preset": "x2"}), n("Weapon", {"slot": 2, "preset": "aim"}), n("Weapon", {"slot": 9, "preset": "没有这个挂点"})),
        "p/same.blk": root({}, n("Weapon", {"slot": 2, "preset": "aim"}), n("Weapon", {"slot": 1, "preset": "aim"})),
        "p/flares.blk": root({}, gun(FLARE, "tail")),
        "p/o.blk": root({}, gun(AIM, "bomb_1"), gun(POD, "bomb_2")),
        AIM.lower(): root({"mesh": "US_AIM", "mesh_deployed": "us_aim_fly", "bullets": 1}),
        RAIL.lower(): root([("mesh", "rail"), ("container", True), ("blk", AIM.replace("/", "\\")), ("emitter", "Rail_1"), ("emitter", "rail_2")]),
        POD.lower(): root({"container": True, "mesh": "pod", "blk": "gameData/weapons/rocketguns/small.blk", "bullets": 7, "emitterGenFmt": "tube%d"}),
        "gamedata/weapons/rocketguns/small.blk": root({"mesh": "small"}),
        FLARE.lower(): root({"bullets": 60}),
    }
    monkeypatch.setattr(A, "book", lambda g: lambda p: books.get(p.lower().replace("\\", "/")))
    monkeypatch.setattr(A, "said", lambda g: {"us_aim/short": "AIM-9", "us_aim": "AIM-9 响尾蛇", "pod_7": "七管巢"})
    monkeypatch.setattr(A, "_open", {})
    tex = {"us_aim": ("", ["us_aim_c*", "us_aim_n*"]), "us_aim_fly": ("", ["us_aim_c", "us_aim_fin_c"]), "Rail": ("", ["rail_c"]), "pod": ("", ["pod_a", "glass_n"]), "small": ("", ["small_c"])}
    monkeypatch.setattr(L, "maps", lambda g: {"tex": tex})
    return tmp_path


def test_挂点_方案_平时藏着的零件(g):
    a = A.read(g, "NEW")
    assert a["hide"] == ["pylon_l", "pylon_r", "tank_dm"] and set(a["slots"]) == {1, 2} and [s["name"] for s in a["sets"]] == ["two", "three", "same", "flares"]
    assert a["slots"][1]["aim"] == {"show": ["pylon_l"], "hide": [], "guns": [{"blk": AIM.lower(), "at": "wing_l"}]}      # 机炮不算挂的东西
    show, hide, gs = A.pick(a, "two")
    assert (show, hide, [x["at"] for x in gs]) == ({"pylon_l", "pylon_r"}, {"cap"}, ["wing_l", "wing_r"])
    assert [x["at"] for x in A.pick(a, "2:aim, 1:x2,坏:的,7:aim")[2]] == ["wing_r", "wing_l"] and A.pick(a, "没有这套") == (set(), set(), [])
    assert A.read(g, "tank") == A.read(g, "没这车") == {"hide": [], "slots": {}, "sets": []}


def test_挂架里的弹数得对(g):
    got = {x["name"]: x for x in A.menu(g, "new")}
    assert {k: x["title"] for k, x in got.items()} == {"two": "AIM-9 ×2", "three": "AIM-9 ×3"}      # 一样的只留一个；热焰弹看不见，不列
    assert got["two"]["tex"] == ["us_aim_c", "us_aim_fin_c"]
    assert [(x["name"], x["title"]) for x in A.menu(g, "old")] == [("o", "AIM-9、small ×7")] and A.menu(g, "tank") == []


def test_每种弹用哪几张贴图(g):
    got = A.armory(g, "new")
    assert {k.rsplit("/", 1)[1]: (v["name"], v["kind"], v["models"], v["tex"]) for k, v in got.items()} == {
        "us_aim.blk": ("AIM-9", "导弹 / 火箭", ["us_aim", "us_aim_fly"], ["us_aim_c", "us_aim_fin_c"]),
        "rail_x2.blk": ("rail_x2", "挂架 / 发射巢", ["Rail"], ["rail_c"])}
    assert A.armory(g, "old")[POD.lower()]["tex"] == ["pod_a"] and A.armory(g, "tank") == {}


def test_网页的挂弹清单(g, monkeypatch):
    monkeypatch.setattr(V, "game", lambda: g)
    monkeypatch.setattr(V, "looker", lambda: L)
    monkeypatch.setattr(V, "blk_rules", lambda i, car: [["US_AIM_c*", "a.dds"], ["*", "b.dds"]])
    assert V.arms("x", "new")["sets"][0] == {"name": "two", "title": "AIM-9 ×2", "own": 1, "all": 2}
    assert V.arms("x", "tank") == V.arms("x", "../坏") == {"sets": [], "seat": False, "cabin": []}
    monkeypatch.setattr(A, "menu", lambda *a: 1 / 0 if a[1] == "x" else (_ for _ in ()).throw(A.D.Bad("格式变了")))
    assert V.arms("x", "new") == {"sets": [], "seat": False, "cabin": []}      # 游戏改了格式：没有这个下拉，看车照旧
    monkeypatch.setattr(L, "pack", lambda *a, load="": load.encode())
    assert V.shape("x", "new", "1:aim,2:aim") == b"1:aim,2:aim" and V.shape("x", "new", "=us_aim") == b"=us_aim"
    assert V.shape("x", "new", "@") == b"@"
    for bad in ("../a", "@@", "a b", "a" * 901, "=a=b"):
        with pytest.raises(V.ops.Stop):
            V.shape("x", "new", bad)


def test_弹摆在骨架写着的点上(monkeypatch, tmp_path):
    """飞机在原点，左翼挂点在 (1,2,-3)，挂架上又有两个点；平时藏着的挂架只露出用到的"""
    at = lambda *t: np.array([[1, 0, 0, t[0]], [0, 1, 0, t[1]], [0, 0, 1, t[2]], [0, 0, 0, 1.]])  # noqa: E731
    tri = lambda node: (np.array([[0, 0, 0], [.5, 0, 0], [0, .5, 0]], float), np.tile([0, 0, 1.], (3, 1)), np.zeros((3, 2)), np.zeros((3, 2)), np.array([[0, 1, 2]]), node)  # noqa: E731
    mat = lambda t: [{"cls": "rendinst_simple", "t": {0: t}}]  # noqa: E731
    bags = {"plane": (mat("plane_c"), {0: [tri("body"), tri("Pylon_L"), tri("pylon_r")]}, {"Wing_L": at(1, 2, -3)}),
            "rail": (mat("rail_c"), {0: [tri("rail")]}, {"Rail_1": at(0, -1, 0), "rail_2": at(0, -1, 1)}),
            "aim": (mat("aim_c"), {0: [tri("aim")]}, {})}
    monkeypatch.setattr(L, "chunks", lambda g, name, lod=0: (list(bags[name][0]), {k: list(v) for k, v in bags[name][1].items()}, bags[name][2]))
    monkeypatch.setattr(A, "read", lambda g, c: {"hide": ["pylon_l", "pylon_r"], "slots": {1: {"x2": {"show": ["pylon_l"], "hide": [], "guns": [{"blk": "rail", "at": "wing_l"}, {"blk": "aim", "at": "没有这个点"}]}}}, "sets": []})
    monkeypatch.setattr(A, "weapon", lambda g, p: {"mesh": p, "open": "", "inner": "aim" if p == "rail" else "", "at": ["rail_1", "rail_2"] if p == "rail" else [], "fmt": "", "n": 1})
    monkeypatch.setattr(A, "model", lambda g, p: p)
    mats, bag = L.hung(tmp_path, "plane", "car", "1:x2")
    assert [c[5] for c in bag[0]] == ["body", "Pylon_L"] and [m.get("arm") for m in mats] == [None, "rail", "aim"]
    first = lambda k: sorted(tuple(np.round(c[0][0] + 0., 3)) for c in bag[k])  # noqa: E731
    (x, y, z), = first(1)
    assert (x, y, abs(z)) == (1, 2, 3)
    assert [(a, b, round(abs(c - z), 3)) for a, b, c in first(2)] in ([(1, 1, 0), (1, 1, 1)], [(1, 1, 1), (1, 1, 0)])


def test_座舱_眼睛在哪(g, monkeypatch):
    books = {"gamedata/flightmodels/jet.blk": root({"model": "JET_A"}, n("cockpit", {"headPos": (5.0, 1.5, -.25)})), "gamedata/flightmodels/none.blk": root({"model": "none"}, n("cockpit", {"headPos": (1.0, 1.0, 0.0)})),
             "gamedata/flightmodels/blind.blk": root({"model": "jet_a"}, n("cockpit", {"headPos": None}))}
    monkeypatch.setattr(A, "book", lambda g: lambda p: books.get(p.lower()))
    monkeypatch.setattr(L, "maps", lambda g: {"cab": {"Jet_A_cockpit": ["d", ["jet_a_c"], "p"]}, "tex": {}})
    assert L.seat(g, "JET") == ("Jet_A_cockpit", [5.0, 1.5, .25])      # 网页是右手坐标，左右那个轴反过来
    for bad in ("none", "blind", "tank"):
        with pytest.raises(L.D.Bad, match="没有座舱"):
            L.seat(g, bad)


def test_改图时哪些是座舱里的贴图(g, monkeypatch):
    monkeypatch.setattr(L, "find_model", lambda g, car, froms=(): "jet")
    monkeypatch.setattr(L, "seat", lambda g, car: ("jet_cockpit", [0, 0, 0]))
    monkeypatch.setattr(L, "maps", lambda g: {"tex": {"jet": ["d", ["Jet_c*", "jet_n", "jet_cockpit_c", "su_gauge_a_c"]]}, "cab": {"jet_cockpit": ["d", ["jet_c", "jet_cockpit_c", "jet_cockpit_n", "su_gauge_a_c", "pylon_c"], "p"]}})
    assert L.outside(g, "jet") == {"jet_c", "jet_n"}      # 从外面透过舱盖看得见的那点座舱，还是算座舱
    assert L.cabin(g, "jet") == ["jet_cockpit_c", "pylon_c", "su_gauge_a_c"]
    monkeypatch.setattr(V, "game", lambda: g)
    monkeypatch.setattr(V, "looker", lambda: L)
    monkeypatch.setattr(V, "blk_rules", lambda i, car: [])
    r = V.arms("x", "new")
    assert r["seat"] is True and r["cabin"] == L.cabin(g, "jet")
    assert S.part("jet", "su_gauge_mfi_35_c", "x.dds") == S.part("jet", "su_k_36d_3_seat_c", "x.dds") == "座舱"


def test_星号是名字的记号_不是后面随便什么():
    """su_35s_c* 只管 su_35s_c。以前按前缀认，机身那张会盖到座舱上"""
    import stick as T
    assert T.hits("su_35s_c*", "SU_35S_c") and T.hits("su_35s_c", "su_35s_c") and not T.hits("su_35s_c*", "su_35s_cockpit_c") and not T.hits("*", "x")


@real
def test_真的座舱():
    b = L.pack(GAME, "su_35s", load="@")
    h = json.loads(b[4:4 + struct.unpack("<I", b[:4])[0]])
    assert h["model"] == "su_35s_cockpit" and np.allclose(h["eye"], [7.88, 1.097, 0], atol=.01)
    q = [p for p in h["parts"] if h["mats"][p["mat"]]["t"].get("0") == "su_35s_cockpit_labels_c"]
    assert {h["mats"][p["mat"]]["t"].get("0"): h["mats"][p["mat"]].get("out", False) for p in h["parts"]}.items() >= {"su_35s_c": True, "su_35s_cockpit_c": False, "su_35s_cockpit_labels_c": False}.items()
    assert q and all(np.hypot(*(np.array(p["lo"]) - h["eye"])[[0, 2]]) < 1.5 for p in q)      # 标牌就在眼睛周围
    assert L.uses(GAME, "su_35s", "su_35s_cockpit_labels_c") and not L.uses(GAME, "f_35a", "su_35s_cockpit_labels_c") and L.find_model(GAME, "su_35s") == "su_35s"
    with pytest.raises(L.D.Bad):
        L.pack(GAME, "ussr_t_80u", load="@")


@real
def test_真的飞机_挂上去的位置对():
    m = A.menu(GAME, "su_35s")
    s = next(x for x in m if x["title"].startswith("R-77-1 ×12"))
    assert s["tex"] == ["su_r_77_1_missile_c"] and len(m) > 30
    model = next(v["models"][0] for v in A.armory(GAME, "su_35s").values() if v["name"] == "R-77-1")
    b = L.pack(GAME, "su_35s", load=s["name"])
    k = struct.unpack("<I", b[:4])[0]
    h = json.loads(b[4:4 + k])
    p = np.concatenate([np.frombuffer(b, "<f4", q["n"] * 3, 4 + k + q["p"]).reshape(-1, 3) for q in h["parts"] if h["mats"][q["mat"]].get("arm") == model])
    one = json.loads((c := L.pack(GAME, "su_35s", load="=" + model))[4:4 + struct.unpack("<I", c[:4])[0]])
    assert len(p) == 12 * sum(q["n"] for q in one["parts"]) and h["load"] == s["name"]
    assert abs(p[:, 2].min() + p[:, 2].max()) < .3 and 4 < p[:, 2].max() < 8 and p[:, 1].max() < 1.5      # 左右对称，都在翼下面


@real
def test_真的飞机_贴图和弹体对得上():
    got = A.armory(GAME, "f_35a")
    p, v = next((p, v) for p, v in got.items() if v["name"].startswith("AIM-120D"))
    ps = W.shape(L, GAME, v["models"][0])
    f = W.frame(ps)
    assert .085 < f["r"] < .095 and 3.4 < f["x1"] - f["x0"] < 3.9 and set(f["area"]) <= set(v["tex"])      # 真的直径 178 毫米、长 3.66 米
    t = max(f["area"], key=f["area"].get)
    q = W.place(ps, f, t, 512, 512)
    assert q["both"] < .05 and .3 < q["on"].mean() <= 1 and q["s"][q["on"]].min() >= 0 and q["s"][q["on"]].max() <= 1
    assert A.armory(GAME, "ussr_t_80u") == {}
