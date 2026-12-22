"""涂装管家 scan.py 的测试：全用临时目录里的假游戏、假下载，不碰真的 War Thunder"""
import os
import zipfile
from pathlib import Path

import pytest

import scan as S

CN = {"f_14a_early": "F-14A 早期型", "su_30sm": "苏-30SM", "su_30sm2": "苏-30SM2", "ussr_bmpt_72": "BMPT-72", "f_15a": "F-15A", "f_15j": "F-15J"}
BLK = 'name:t="user"\nreplace_tex{\n  from:t="body_c*"\n  to:t="body.dds"\n}\n'


def put(p: Path, data=b"x", t=None):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    if t:
        os.utime(p, (t, t))
    return p


def skin(d: Path, body=b"x", car="ussr_bmpt_72", t=None):
    put(d / f"{car}.blk", BLK, t)
    put(d / "body.dds", body, t)
    return d


@pytest.fixture
def g(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "USER", tmp_path / "U")
    monkeypatch.setattr(S, "_cache", lambda: tmp_path / "crc.json")
    (tmp_path / "U/Desktop").mkdir(parents=True)
    (tmp_path / "U/Downloads").mkdir()
    return tmp_path / "WT"


def test_installed_reads_cars_and_checks(g):
    skin(g / "UserSkins/Yuuka", car="f_14a_early")
    put(g / "UserSkins/Two/su_30sm.blk", BLK)
    put(g / "UserSkins/Two/su_30sm2.blk", BLK.replace("body.dds", "wing.dds"))
    put(g / "UserSkins/Two/body.dds")
    skin(g / "UserSkins/Deep/inner", car="f_14a_early")
    s = {x["dir"]: x for x in S.installed(g, CN)}
    assert [c["cn"] for c in s["Yuuka"]["cars"]] == ["F-14A 早期型"] and not s["Yuuka"]["miss"] and not s["Yuuka"]["deep"] and s["Yuuka"]["tex"] == ["body.dds"]
    assert sorted(c["id"] for c in s["Two"]["cars"]) == ["su_30sm", "su_30sm2"] and s["Two"]["miss"] == ["wing.dds"]
    assert [c["id"] for c in s["Deep"]["cars"]] == ["f_14a_early"] and [d["rel"] for d in s["Deep"]["deep"]] == ["inner"]


def test_old_and_new_versions_of_same_car(g):
    for d in ("Aris", "Aris_v2", "Other"):
        skin(g / f"UserSkins/{d}")
    skin(g / "UserSkins/Aris v3", car="su_30sm")                    # 名字像，但不是同一辆车
    s = {x["dir"]: x for x in S.installed(g, CN)}
    assert s["Aris"]["older"] == ["Aris_v2"] and s["Aris_v2"]["older"] == ["Aris"]
    assert s["Other"]["older"] == [] and s["Aris v3"]["older"] == []


@pytest.mark.parametrize("a,b,yes", [("BMPT72_Plana", "BMPT72_Plana_v4_Light", True), ("BMPT72_Plana_v3_Duo", "BMPT72_Plana_v4_Duo", True), ("X (2)", "X", True), ("SU30SM2&Theresa+(2)", "SU30SM2&Theresa", True),
                                     ("Arisu4k", "Arisu8k", True), ("F15A", "F15C", False), ("BMPT72_Plana", "BMPT72_Aris", False), ("SU-25 Kokona", "SU-25+Tendou+Arisu", False), ("雪地版2", "雪地", True), ("v2", "v3", False),
                                     ("Silver2", "Sil", False), ("Fox_ver2", "Fox ver.3", True), ("X_v1.2", "X_v1.10", True), ("Su30SM2", "Su30SM", False), ("Tiger V", "Tiger", False), ("雪地 第2版", "雪地 第3版", True)])
def test_base_groups_versions_only(a, b, yes):
    assert (S.base(a) == S.base(b)) is yes, (S.base(a), S.base(b))


def test_unknown_car_id(g):
    skin(g / "UserSkins/Typo", car="f_14a_eraly")
    assert S.installed(g, CN)[0]["unknown"] == ["f_14a_eraly"]


def test_preview_picks_body_not_normals_or_tracks(g):
    d = g / "UserSkins/T"
    put(d / "ussr_bmpt_72.blk", "".join(f'replace_tex{{ from:t="{a}*" to:t="{b}" }}\n' for a, b in (("bmpt_72_body_n", "n.dds"), ("ussr_t_90a_phys_track_c", "track.dds"), ("bmpt_72_turret_c", "turret.dds"), ("bmpt_72_body_c", "hull.dds"))))
    for n in ("n.dds", "track.dds", "turret.dds", "hull.dds"):
        put(d / n, b"1" * 50)
    assert S.installed(g, CN)[0]["tex"] == ["hull.dds", "turret.dds", "track.dds"]


def test_template_made_on_top_of_another_skin_is_flagged(g):
    t = g.parent / "U/Desktop/涂装/template_ussr_bmpt_72"
    put(t / "ussr_bmpt_72.blk", 'set_tex{\n from:t="C:\\Games\\War Thunder/UserSkins/Aris/body.dds@0x000002A9927B9960"\n to:t="body.tga"\n param:t="camo_skin_tex"\n}')
    put(t / "body.tga")
    t2 = g.parent / "U/Desktop/涂装/template_f_15a"
    put(t2 / "f_15a.blk", 'replace_tex{ from:t="f_15a_c*" to:t="f_15a.tga" }')
    put(t2 / "f_15a.tga")
    w = {s["dir"]: s for s in S.waiting(g, CN)}
    assert all(s["tpl"] for s in w.values()) and w["template_ussr_bmpt_72"]["baked"] and not w["template_f_15a"]["baked"]
    assert S.lines(list(w.values()), []) == []


def test_waiting_groups_versions_and_marks_the_installed_one(g):
    d = g.parent / "U/Desktop/涂装/普拉娜"
    for k, n in enumerate(("P", "P_v2", "P_v3_Duo", "P_v4_Light")):
        skin(d / n, f"body{k}".encode(), t=1e9 + k * 100)
        with zipfile.ZipFile(d / f"{n}.zip", "w") as z:                    # 每一版旁边还有一份压缩包
            z.writestr(f"{n}/ussr_bmpt_72.blk", BLK)
            z.writestr(f"{n}/body.dds", f"body{k}".encode())
    skin(d / "工程/已撤回_Gloss/P_v4_Gloss", b"gloss", t=2e9)
    skin(g / "UserSkins/P_v3_Duo", b"body2", t=3e9)
    on = S.installed(g, CN)
    w = S.waiting(g, CN)
    assert len(w) == 5 and all(s["kind"] == "dir" for s in w) and sum(len(s.get("also", [])) for s in w) == 4
    [q] = S.lines(w, on)
    assert [v["dir"] for v in q["vers"]] == ["P_v4_Light", "P_v3_Duo", "P_v2", "P", "P_v4_Gloss"]      # 撤回的排最后
    assert [v["as"] for v in q["vers"]] == ["", "P_v3_Duo", "", "", ""]
    assert q["on"] == ["P_v3_Duo"] and not q["done"] and q["vers"][0]["where"] == "桌面\\涂装\\普拉娜"


def test_same_size_different_content_is_not_the_same(g):
    skin(g.parent / "U/Desktop/P", b"aaaa", t=1e9)
    skin(g / "UserSkins/P", b"bbbb", t=2e9)
    [q] = S.lines(S.waiting(g, CN), S.installed(g, CN))
    assert q["vers"][0]["as"] == "" and q["on"] == ["P"]                    # 同名、改过：能换上
    put(g / "UserSkins/P/body.dds", b"aaaa", t=2.5e9)
    [q] = S.lines(S.waiting(g, CN), S.installed(g, CN))
    assert q["vers"][0]["as"] == "P" and q["done"]


def test_installed_nested_counts_as_installed(g):
    skin(g.parent / "U/Desktop/F15/F15J", b"j", "f_15j")
    skin(g / "UserSkins/F15 Pack/F15J", b"j", "f_15j")
    [q] = S.lines(S.waiting(g, CN), S.installed(g, CN))
    assert q["vers"][0]["as"] == "F15 Pack\\F15J" and q["on"] == []


def test_zip_with_two_skins_ignores_maps_and_broken(g):
    dl = g.parent / "U/Downloads"
    with zipfile.ZipFile(dl / "Duo.zip", "w") as z:
        z.writestr("A/ussr_bmpt_72.blk", BLK)
        z.writestr("A/body.dds", b"1" * 10)
        z.writestr("B\\ussr_bmpt_72.blk", BLK)
        z.writestr("B\\body.dds", b"2" * 20)
    with zipfile.ZipFile(dl / "map.zip", "w") as z:                         # 任务地图：有 .blk 和图，但不换贴图
        z.writestr("my_mission.blk", "mission_settings{}")
        z.writestr("preview.jpg", b"j")
    put(dl / "bad.zip", b"not a zip")
    put(dl / "maps/my_mission.blk", "mission_settings{}")
    w = S.waiting(g, CN)
    assert sorted((p["dir"], p["size"]) for p in w) == [("A", 10 + len(BLK)), ("B", 20 + len(BLK))]
    assert all(p["where"] == "下载\\Duo.zip" and p["cars"][0]["cn"] == "BMPT-72" for p in w)


def test_walk_skips_this_tool_and_the_game(g, monkeypatch):
    desk = g.parent / "U/Desktop"
    skin(desk / "111/样品/S")
    put(desk / "111/给你看.md", "x")
    skin(desk / "node_modules/S2")
    skin(desk / ".hid/S3")
    skin(desk / "a/b/c/d/S4")
    skin(desk / "a/b/c/d/e/S5")
    assert [s["dir"] for s in S.waiting(g, CN)] == ["S4"]


def test_chosen_reads_save(g):
    assert S.chosen() == {}
    put(g.parent / "U/Documents/My Games/WarThunder/Saves/last/production/global.blk", 'a{\n  b:t="x"\n}\nuserSkins{\n  ussr_bmpt_72:t="P_v3"\n  F_15a:t=""\n  bf-109e-1:t="BF (2)"\n}\nuserSkins2{\n z:t="no"\n}\n')
    assert S.chosen() == {"ussr_bmpt_72": "P_v3", "bf-109e-1": "BF (2)"}


def test_crc_cache_survives_and_notices_changes(g):
    p = put(g / "a.dds", b"abc", 1e9)
    v = S.crc(p)
    S.crc_save()
    assert S._cache().is_file()
    S._crc.clear()
    S._dirty[1] = None
    S.crc_load()
    assert S._crc[str(p)][2] == v
    put(p, b"abd", 1.1e9)
    assert S.crc(p) != v


def test_game_finds_userskins_under_local_appdata(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "STEAM", [])
    monkeypatch.setattr(S, "USER", tmp_path)
    assert S.game() is None
    (tmp_path / "AppData/Local/WarThunder/UserSkins").mkdir(parents=True)
    assert S.game() == tmp_path / "AppData/Local/WarThunder"


def test_changes_between_versions(g):
    d = g.parent / "U/Desktop"
    blk = "".join(f'replace_tex{{ from:t="{a}*" to:t="{b}" }}\n' for a, b in (("bmpt_72_body_c", "body.dds"), ("bmpt_72_body_n", "body_n.dds"), ("bmpt_72_turret_c", "turret.dds"), ("su_9m120_c", "roof.dds"), ("ussr_camo_green", "camo.dds")))
    for v, t in (("P_v1", 1e9), ("P_v2", 1.1e9)):
        put(d / v / "ussr_bmpt_72.blk", blk, t)
        for n in ("body", "body_n", "turret", "roof", "camo"):
            put(d / v / f"{n}.dds", f"{n}{v if n in ('body_n', 'roof') else ''}", t)
    put(d / "P_v2/new.dds", b"n", 1.1e9)
    (d / "P_v2/camo.dds").unlink()
    a, b = (S.label(S.folder(d / v, CN), v) for v in ("P_v2", "P_v1"))
    assert [(c["how"], c["file"], c["part"]) for c in S.changes(a, b)] == [("改了", "body_n.dds", "车身的反光材质"), ("少了", "camo.dds", "迷彩花纹"), ("多了", "new.dds", ""), ("改了", "roof.dds", "导弹 / 炸弹")]
    assert S.changes(a, a) == []


def test_changes_knows_the_same_texture_in_another_format(g):
    """12-22 F-35 那两版：_n 从 dds 换成 tga，8 份 .blk 跟着改后缀。以前列出「多了、少了」外加 8 行「换贴图的规矩」"""
    d = g.parent / "U/Desktop"
    blk = 'replace_tex{{ from:t="f_35a_c*" to:t="f_35a_c.tga" }}\nreplace_tex{{ from:t="f_35a_n*" to:t="f_35a_n.{}" }}\n'
    for v, x, t in (("M_v1", "dds", 1e9), ("M_v2", "tga", 1.1e9)):
        for c in ("f_35a", "f_35a_italy"):
            put(d / v / f"{c}.blk", blk.format(x), t)
        put(d / v / "f_35a_c.tga", b"c", t)
        put(d / v / f"f_35a_n.{x}", x, t)
    a, b = (S.label(S.folder(d / v, CN), v) for v in ("M_v2", "M_v1"))
    assert [(c["how"], c["file"]) for c in S.changes(a, b)] == [("改了", "f_35a_n.tga")]
    put(d / "M_v2/f_35a_italy.blk", blk.format("tga") + "// 多写了一句", 1.1e9)
    assert [(c["how"], c["file"]) for c in S.changes(S.label(S.folder(d / "M_v2", CN), "M_v2"), b)] == [("改了", "f_35a_italy.blk"), ("改了", "f_35a_n.tga")]


@pytest.mark.parametrize("car,frm,want", [("j_16", "j_16_c*", "整个机身"), ("j_16", "j_16_n*", "整个机身的反光材质"), ("ussr_bmpt_72", "bmpt_72_gun_c*", "炮"), ("ussr_bmpt_72", "bmpt_2a42_twingun_n*", "炮的反光材质"), ("ussr_bmpt", "bmpt_side_bags_era_c*", "附加装甲"),
                                          ("su_30sm", "su_27_pylon_c*", "挂架"), ("f_15a", "us_610gal_drop_tank_iaf*", "副油箱"), ("x", "strange_thing_c*", "t")])
def test_part_names(car, frm, want):
    assert S.part(car, frm, "t.dds") == want


def test_names_认得游戏自己的车(tmp_path, monkeypatch):
    """型号表跟不上游戏更新：游戏自己的车辆表（看过车以后记在 预览/外形缓存/模型在哪.json）里有的车不算「游戏里没有」"""
    me = tmp_path / "涂装管家/程序"
    (me / "预览/外形缓存").mkdir(parents=True)
    monkeypatch.setattr(S, "HERE", me)
    monkeypatch.setattr(S, "TOP", me.parent)
    (tmp_path / "地图管家").mkdir()
    (tmp_path / "地图管家/型号表.json").write_text("坏了", encoding="utf-8")               # 坏了就用下一份
    (me / "车名.json").write_text(__import__('json').dumps({"cn": "t_80\tT-80\nj_16\t歼-16"}, ensure_ascii=False), encoding="utf-8")
    assert S.names() == {"t_80": "T-80", "j_16": "歼-16"}
    (me / "预览/外形缓存/模型在哪.json").write_text(__import__('json').dumps({"cars": {"new_jet": "new_jet", "J_16": "j_16"}}), encoding="utf-8")
    cn = S.names()
    assert cn == {"t_80": "T-80", "j_16": "歼-16", "new_jet": ""}
    d = S.describe({"new_jet.blk": "", "nope.blk": ""}, {}, cn)
    assert d["unknown"] == ["nope"] and {c["id"]: c["cn"] for c in d["cars"]} == {"new_jet": "", "nope": ""}


def test_walk_skips_private_folders(g):
    """桌面上写着「AI 勿看」「私密」的文件夹整个不进去"""
    desk = g.parent / "U/Desktop"
    skin(desk / "ai勿看/S1")
    skin(desk / "私密/S2")
    skin(desk / "a/Private/S3")
    skin(desk / "a/S4")
    assert [s["dir"] for s in S.waiting(g, CN)] == ["S4"]


def test_stock_textures_are_not_missing(monkeypatch):
    """to 写的是游戏自带的另一张（迷彩、通用贴图）：文件夹里本来就不用有，不算缺；写的是自己那张的原名、又没放进来，才算缺"""
    monkeypatch.setattr(S, "stock", lambda: {"uk_camo_green", "j_16_c", "star"})
    blk = ('replace_tex{\n  from:t="j_16_c*"\n  to:t="j_16_c.dds"\n}\n'                 # 自己的颜色图忘了放：缺
           'set_tex{\n  from:t="camo*"\n  to:t="uk_camo_green.dds"\n  param:t="camo_skin_tex"\n}\n'   # 游戏自带的迷彩：不缺
           'replace_tex{\n  from:t="j_16_decal*"\n  to:t="Star.dds"\n}\n'                  # 游戏自带的另一张（大小写不管）：不缺
           'replace_tex{\n  from:t="j_16_n*"\n  to:t="mine_n.dds"\n}\n')                   # 哪儿都没有：缺
    assert S.describe({"j_16.blk": blk}, {}, {})["miss"] == ["j_16_c.dds", "mine_n.dds"]
    monkeypatch.setattr(S, "stock", lambda: set())                                         # 没看过车、读不到名单：照旧都算缺
    assert len(S.describe({"j_16.blk": blk}, {}, {})["miss"]) == 4


@pytest.mark.parametrize("enc", ["utf-8", "gbk"])
def test_zip里没写明编码的中文名(tmp_path, enc):
    """Mac、国产压缩软件打的包：名字的字节是对的，但没写是什么编码"""
    f = tmp_path / "a.zip"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("XXXXXX/YYYY.txt" if enc == "gbk" else "XXXXXXXXX/YYYYYY.txt", b"hi")
    b = f.read_bytes().replace(b"XXXXXX" if enc == "gbk" else b"XXXXXXXXX", "露希尔".encode(enc)).replace(b"YYYY" if enc == "gbk" else b"YYYYYY", "说明".encode(enc))
    f.write_bytes(b)
    with S.unzip(f) as z:
        assert z.namelist() == ["露希尔/说明.txt"] and z.read("露希尔/说明.txt") == b"hi"


def test_zip里的欧洲字母不乱改(tmp_path):
    f = tmp_path / "a.zip"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("cafX_1.txt", b"hi")
        z.writestr("写明了.txt", b"hi")
    f.write_bytes(f.read_bytes().replace(b"cafX", b"caf\x82"))
    with S.unzip(f) as z:
        assert z.namelist() == ["café_1.txt", "写明了.txt"]
