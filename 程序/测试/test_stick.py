"""往车上贴图（存成新的一套那部分）的测试：贴图现做，不开浏览器，不碰真的游戏"""
import struct

import pytest

np = pytest.importorskip("numpy")
import ops  # noqa: E402
import scan  # noqa: E402
import server  # noqa: E402
import stick as K  # noqa: E402

BLK = 'name:t="user"\n\nreplace_tex{\n  from:t="body_c*"\n  to:t="body.dds"\n}\n\nset_tex{\n  from:t="turret_c*"\n  to:t="turret.tga"\n  param:t="camo_skin_tex"\n}\n'


def picture(n=256, a=255, seed=1):
    r = np.random.default_rng(seed)
    im = np.repeat(np.repeat(r.integers(30, 226, (n // 16, n // 16, 4), dtype=np.uint8), 16, 0), 16, 1)
    im[..., 3] = a
    return im


def dds(px, tmp, fmt="BC3_UNORM"):
    (tmp / "q").mkdir(exist_ok=True)
    (tmp / "q/m.tga").write_bytes(K.write_tga(px))
    return K.texconv(tmp / "q/m.tga", tmp / "q/o", "-m", str(K.levels(*px.shape[1::-1])), "-ft", "dds", "-f", fmt, "-dx9", "-if", "BOX").read_bytes()


def layer(t, x, y, w, h, W, H=None, color=(255, 0, 0, 255), masked=1):
    c = np.array(color, np.uint16)
    c[:3] = c[:3] * c[3] // 255                         # 网页交过来的颜色已经乘过透明度
    return {"t": t, "x": x, "y": y, "w": w, "h": h, "W": W, "H": H or W, "masked": masked, "px": np.tile(c.astype(np.uint8), (h, w, 1)).tobytes()}


@pytest.fixture
def base(tmp_path):
    d = tmp_path / "BMPT_Test_v3_Duo"
    d.mkdir()
    (d / "car.blk").write_text(BLK, encoding="utf-8")
    (d / "body.dds").write_bytes(dds(picture(a=200), tmp_path))
    (d / "turret.tga").write_bytes(K.write_tga(picture(a=0, seed=2)))
    (d / "other_n.dds").write_bytes(b"whatever")
    return d


def back(p, tmp):
    (tmp / "r").mkdir(exist_ok=True)
    b = p.read_bytes()
    return K.decode(b, p.name, *(struct.unpack_from("<2I", b, 12)[::-1] if b[:4] == b"DDS " else struct.unpack_from("<2H", b, 12)), tmp / "r")


def test_only_painted_blocks_change(base, tmp_path):
    out = tmp_path / "New_v1"
    r = K.build(scan.folder(base, {}), "car", out, [layer("body_c", 64, 32, 64, 64, 256)], lambda t: None)
    assert r == {"改了": ["body.dds"], "新加": []}
    a, b = (np.frombuffer((d / "body.dds").read_bytes(), np.uint8) for d in (base, out))
    assert len(a) == len(b) and (a[:128] == b[:128]).all()
    d = (a[128:128 + 65536].reshape(64, 64, 16) != b[128:128 + 65536].reshape(64, 64, 16)).any(2)      # 第 0 级：64×64 个方块
    ys, xs = np.nonzero(d)
    assert (xs.min(), xs.max(), ys.min(), ys.max()) == (16, 31, 8, 23) and d.sum() == 256
    px = back(out / "body.dds", tmp_path)
    assert px[60, 90].tolist() == [255, 0, 0, 0] or (abs(px[60, 90].astype(int) - [255, 0, 0, 0]) < 6).all()      # 坦克：画到的地方透明通道清成 0
    assert px[200, 200, 3] == 200
    for n in ("turret.tga", "other_n.dds", "car.blk"):
        assert (out / n).read_bytes() == (base / n).read_bytes()


def test_set_tex_is_opaque_and_planes_keep_alpha(base, tmp_path):
    K.build(scan.folder(base, {}), "car", tmp_path / "S", [layer("turret_c", 0, 0, 32, 32, 256)], lambda t: None)
    px = back(tmp_path / "S/turret.tga", tmp_path)
    assert px[5, 5].tolist() == [255, 0, 0, 255] and px[200, 200].tolist() == picture(a=0, seed=2)[200, 200].tolist()
    K.build(scan.folder(base, {}), "car", tmp_path / "P", [layer("body_c", 0, 0, 32, 32, 256, masked=0)], lambda t: None)
    assert back(tmp_path / "P/body.dds", tmp_path)[8, 8, 3] == 200


def test_half_transparent_is_mixed(base, tmp_path):
    K.build(scan.folder(base, {}), "car", tmp_path / "H", [layer("turret_c", 0, 0, 16, 16, 256, color=(200, 100, 0, 128))], lambda t: None)
    old = picture(a=0, seed=2)[3, 3].astype(float)
    got = back(tmp_path / "H/turret.tga", tmp_path)[3, 3]
    assert (abs(got[:3] - (np.array([200, 100, 0]) * 128 / 255 + old[:3] * 127 / 255)) <= 2).all() and abs(int(got[3]) - 128) <= 1


def test_original_texture_is_added_with_a_rule(base, tmp_path):
    o = dds(picture(128, 90, 5), tmp_path)
    r = K.build(scan.folder(base, {}), "car", tmp_path / "O", [layer("gun_c", 8, 8, 16, 16, 256)], lambda t: o if t == "gun_c" else None)
    assert r == {"改了": [], "新加": ["gun_c.dds"]}
    txt = (tmp_path / "O/car.blk").read_text(encoding="utf-8")
    assert scan.rules(txt) == [("body_c*", "body.dds"), ("turret_c*", "turret.tga"), ("gun_c*", "gun_c.dds")] and BLK.strip() in txt
    b = (tmp_path / "O/gun_c.dds").read_bytes()
    assert struct.unpack_from("<2I", b, 12) == (256, 256) and b[84:88] == b"DXT5" and struct.unpack_from("<I", b, 28)[0] == 9      # 放大一倍、带全套小图


def test_feel_goes_into_the_normal_map(base, tmp_path):
    """镜面：光滑、金属换掉，凹凸压平；旁边一个字节都不动；颜色贴图不受影响"""
    n = picture(a=90, seed=7)
    (base / "other_n.dds").write_bytes(dds(n, tmp_path))
    (base / "car.blk").write_text(BLK + 'replace_tex{\n  from:t="body_n*"\n  to:t="other_n.dds"\n}\n', encoding="utf-8")
    y = layer("body_n", 32, 32, 32, 32, 256) | {"feel": 1, "px": np.tile(np.array([236, 255, 255, 255], np.uint8), (32, 32, 1)).tobytes()}
    r = K.build(scan.folder(base, {}), "car", tmp_path / "F", [y], lambda t: None)
    px = back(tmp_path / "F/other_n.dds", tmp_path)
    assert r["改了"] == ["other_n.dds"] and (abs(px[48, 48].astype(int) - [236, 127, 255, 127]) <= 8).all()
    a, b = (np.frombuffer((d / "other_n.dds").read_bytes(), np.uint8)[128:128 + 65536].reshape(64, 64, 16) for d in (base, tmp_path / "F"))
    ys, xs = np.nonzero((a != b).any(2))
    assert (xs.min(), xs.max(), ys.min(), ys.max()) == (8, 15, 8, 15)
    y["px"] = np.tile(np.array([28, 0, 0, 128], np.uint8), (32, 32, 1)).tobytes()      # 半透明的哑光：一半一半，凹凸不动
    v = K.feel(px0 := n.copy(), y)
    assert v.sum() == 1024 and px0[40, 40, 1] == n[40, 40, 1] and abs(int(px0[40, 40, 0]) - (28 + int(n[40, 40, 0]) * 127 / 255)) <= 1
    y["px"] = np.tile(np.array([0, 0, 204, 0], np.uint8), (32, 32, 1)).tobytes()        # 只压平（flat=0.8）：透明度 0，光滑、金属一点不动，凹凸拉向 127
    v = K.feel(px1 := n.copy(), y)
    assert v.sum() == 1024 and (px1[32:64, 32:64, [0, 2]] == n[32:64, 32:64, [0, 2]]).all()
    want = (n[40, 40, [1, 3]].astype(int) * 51 + 127 * 204 + 127) // 255
    assert (px1[40, 40, [1, 3]] == want).all() and (px1[:32] == n[:32]).all()


def test_dxt1_tank_texture_gets_an_alpha_channel(base, tmp_path):
    (base / "body.dds").write_bytes(dds(picture(), tmp_path, "BC1_UNORM"))
    K.build(scan.folder(base, {}), "car", tmp_path / "D", [layer("body_c", 0, 0, 64, 64, 256)], lambda t: None)
    assert (tmp_path / "D/body.dds").read_bytes()[84:88] == b"DXT5" and back(tmp_path / "D/body.dds", tmp_path)[9, 9, 3] == 0


@pytest.mark.parametrize("lays,name,say", [([], "X", "没有落在车上"), (["bad"], "X", "不完整"), (["ok"], "BMPT_Test_v3_Duo", "已经有"), (["ok"], "a/b?", "不能叫"), (["none"], "X", "没有取到")])
def test_refuses_and_leaves_nothing(base, tmp_path, lays, name, say):
    y = {"ok": layer("body_c", 0, 0, 4, 4, 256), "bad": layer("body_c", 250, 0, 16, 4, 256), "none": layer("nope_c", 0, 0, 4, 4, 256)}
    was = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(ops.Stop, match=say):
        K.build(scan.folder(base, {}), "car", tmp_path / name, [y[k] for k in lays], lambda t: None)
    assert sorted(p.name for p in tmp_path.iterdir()) == was


def test_template_made_over_another_skin_drops_the_dead_address(base, tmp_path):
    (base / "car.blk").write_text('name:t="user"\nset_tex{\n  from:t="C:\\Games\\War Thunder/UserSkins/Fox/body.dds@0x000002A9927B9960"\n  to:t="b.tga"\n  param:t="camo_skin_tex"\n}\n', encoding="utf-8")
    K.build(scan.folder(base, {}), "car", tmp_path / "T", [layer("body_c", 0, 0, 8, 8, 256)], lambda t: dds(picture(), tmp_path))
    txt = (tmp_path / "T/car.blk").read_text(encoding="utf-8")
    assert "UserSkins" not in txt and scan.rules(txt) == [("body_c*", "body_c.dds")]


@pytest.mark.parametrize("old,used,want", [("BMPT72_Plana_v7_Stage", (), "BMPT72_Plana_v8"), ("T58-Pig", (), "T58-Pig_v2"), ("A_v2", ("A_v3", "A_v4"), "A_v5"), ("template_us_rdf_lt", ("us_rdf_lt_v1",), "us_rdf_lt_v2"), ("Pack/F15A", (), "F15A_v2")])
def test_new_names(old, used, want):
    assert K.fresh_name({"dir": old}, lambda n: n in used) == want


def test_tga_both_ways():
    a = picture(64, 7)
    assert (K.read_tga(K.write_tga(a)) == a).all() and (K.read_tga(K.write_tga(a, True)) == a).all()
    with pytest.raises(ops.Stop):
        K.read_tga(K.write_tga(a)[:2] + b"\x0a" + K.write_tga(a)[3:])


def test_layers_wait_for_their_own_save():
    server._lays.clear()
    q = '{"t":"a","x":0,"y":0,"w":1,"h":1,"W":4,"H":4,"masked":1}'
    server.keep_layer({"sid": "1", "i": q}, b"1234")
    server.keep_layer({"sid": "2", "i": q}, b"1234")
    assert list(server._lays) == ["2"]                  # 上一次没存完的不留着占内存
    server.keep_layer({"sid": "2", "i": q}, b"5678")    # 同一张再交一次 = 换掉，不能叠两遍
    server.keep_layer({"sid": "2", "i": '{"n":0}'}, b"\x89PNG\r\n\x1a\n..")
    assert [v["px"][:4] for v in server._lays["2"]] == [b"5678", b"\x89PNG"]
    with pytest.raises(ops.Stop):
        server.keep_layer({"sid": "2", "i": '{"n":1}'}, b"GIF89a")
    with pytest.raises(ops.Stop):
        server.keep_layer({"sid": "2", "i": "{}"}, b"")
    server._lays.clear()


def test_remember_and_recall(base, tmp_path, monkeypatch):
    monkeypatch.setattr(K, "MEMO", tmp_path / "记录")
    s = scan.folder(base, {}) | {"dir": base.name}
    assert K.recall("New_v1") is None
    K.remember("New_v1", s, "car", {"list": [{"n": 0, "yaw": 90}], "opt": {"deep": .3}, "skip": ["gun_c"]}, {0: b"png"})
    r = K.recall("NEW_v1")                              # Windows 上大小写不分
    assert r["base"] == str(base) and r["list"][0]["yaw"] == 90 and r["skip"] == ["gun_c"] and (K.memo_dir("New_v1") / "0.png").read_bytes() == b"png"
    (K.memo_dir("New_v1") / "0.png").unlink()
    assert K.recall("New_v1") is None                   # 图没了就当没有，不要打开一半


def test_set_tex_flag_reaches_the_page(base):
    s = scan.folder(base, {})
    server.book = {"q": s | {"dir": "x"}}
    assert server.is_set("q", "car", "turret_c") and not server.is_set("q", "car", "body_c")
    server.book = {}


@pytest.mark.parametrize("w,h,fmt,mips", [(512, 128, "BC3_UNORM", 0), (128, 256, "BC1_UNORM", 0), (256, 256, "BC3_UNORM", 1), (256, 256, "BC2_UNORM", 3), (256, 256, "BC7_UNORM", 0), (256, 256, "R8G8B8A8_UNORM", 1)])
def test_every_kind_of_dds(base, tmp_path, w, h, fmt, mips):
    """非正方形、没小图、小图不全、BC7、不压缩的：画到的地方每一级都变，没画到的颜色不变"""
    px = np.full((h, w, 4), (60, 120, 180, 255), np.uint8)
    (tmp_path / "m.tga").write_bytes(K.write_tga(px))
    b = K.texconv(tmp_path / "m.tga", tmp_path / "o", "-m", str(mips), "-ft", "dds", "-f", fmt, *([] if fmt == "BC7_UNORM" else ["-dx9"])).read_bytes()
    (base / "body.dds").write_bytes(b)
    K.build(scan.folder(base, {}), "car", tmp_path / "E", [layer("body_c", 0, 0, w // 2, h, w, h, masked=0)], lambda t: None)
    new = (tmp_path / "E/body.dds").read_bytes()
    got = back(tmp_path / "E/body.dds", tmp_path)
    assert got.shape == (h, w, 4) and (abs(got[h // 2, w // 4].astype(int) - [255, 0, 0, 255]) < 8).all() and (abs(got[h // 2, w * 3 // 4].astype(int) - [60, 120, 180, 255]) < 8).all()
    if fmt in ("BC1_UNORM", "BC2_UNORM", "BC3_UNORM"):
        assert len(new) == len(b) and new[:128] == b[:128]
        bs, at = (8 if fmt == "BC1_UNORM" else 16), 128
        for lv in range(max(1, struct.unpack_from("<I", b, 28)[0])):      # 每一级：左半边的方块变了，右半边的没变
            bw, bh = (max(1, w >> lv) + 3) // 4, (max(1, h >> lv) + 3) // 4
            x, y = (np.frombuffer(z, np.uint8, bw * bh * bs, at).reshape(bh, bw, bs) for z in (b, new))
            d = (x != y).any(2)
            assert d[:, :max(1, bw // 2)].all() and not d[:, (bw + 1) // 2:].any()
            at += bw * bh * bs


def test_two_rules_on_one_file_and_odd_blk(base, tmp_path):
    """一行写完的 .blk、两张游戏贴图指到同一个文件、to 写了但文件夹里没有"""
    (base / "car.blk").write_text('name:t="user" replace_tex{to:t="body.dds" from:t="body_c*"} replace_tex{from:t="hull_c*" to:t="body.dds"} replace_tex{ from:t="gun_c*" to:t="gun.dds" }', encoding="utf-8")
    o = dds(picture(64, 255, 9), tmp_path)
    r = K.build(scan.folder(base, {}), "car", tmp_path / "两条", [layer("hull_c", 0, 0, 16, 16, 256), layer("gun_c", 0, 0, 16, 16, 64)], lambda t: o)
    assert r == {"改了": ["body.dds"], "新加": ["gun.dds"]} and scan.rules((tmp_path / "两条/car.blk").read_text(encoding="utf-8")) == [("body_c*", "body.dds"), ("hull_c*", "body.dds"), ("gun_c*", "gun.dds")]


def test_first_rule_without_its_file_falls_to_the_next(base, tmp_path):
    """真的涂装里见过：同一张写了两条，前一条的文件没带上"""
    (base / "car.blk").write_text('name:t="user"\nreplace_tex{ from:t="body_c*" to:t="缺的.dds" }\nreplace_tex{ from:t="body_c*" to:t="body.dds" }', encoding="utf-8")
    r = K.build(scan.folder(base, {}), "car", tmp_path / "两条二", [layer("body_c", 0, 0, 16, 16, 256)], lambda t: None)
    assert r == {"改了": ["body.dds"], "新加": []}


def test_from_a_zip(base, tmp_path):
    import zipfile
    with zipfile.ZipFile(tmp_path / "包.zip", "w") as z:
        for p in base.iterdir():
            z.write(p, f"内层/{p.name}")
    s = scan.pack(tmp_path / "包.zip", {})[0]
    assert K.home(s) == tmp_path
    r = K.build(s, "car", tmp_path / "Z_v2", [layer("body_c", 0, 0, 16, 16, 256)], lambda t: None)
    assert r["改了"] == ["body.dds"] and sorted(p.name for p in (tmp_path / "Z_v2").iterdir()) == sorted(p.name for p in base.iterdir())


@pytest.mark.parametrize("old", ["BMPT72_Plana_v7_Stage", "T58-Pig", "Su35S-Megumin", "槲寄生-桃绿", "Priestess v12", "izuna RDF", "Aris_v2", "歼16 (2)"])
def test_new_name_sorts_as_the_newest_of_the_same_line(old):
    n = K.next_name(old, lambda x: False)
    assert scan.base(n) == scan.base(old) and scan.version(n) > scan.version(old), n


@pytest.mark.parametrize("name", ["a/b", "..\\x", "../x", "C:\\x", "con", "NUL.txt", "x.", "."])
def test_names_cannot_leave_the_folder(base, tmp_path, name):
    server.book = {"q": scan.folder(base, {}) | {"dir": base.name, "kind": "dir", "from": ""}}
    server._lays["1"] = [layer("body_c", 0, 0, 8, 8, 256)]
    was = sorted(str(p) for p in tmp_path.rglob("*"))
    with pytest.raises(ops.Stop, match="不能叫"):
        server.save_stick({"id": "q", "sid": "1", "car": "car", "name": name})
    assert sorted(str(p) for p in tmp_path.rglob("*")) == was
    server.book = {}


@pytest.mark.parametrize("cover", ["keep", "own", "set"])
def test_mix_in_strips_is_the_same_as_all_at_once(cover):
    """高过 512 行的分条算（省内存），结果要和一次算完一个像素不差"""
    r = np.random.default_rng(3)
    px, a = r.integers(0, 256, (1300, 40, 4), dtype=np.uint8), r.integers(0, 256, (1200, 30, 1), dtype=np.uint16)
    a[r.random((1200, 30, 1)) < .4] = 0
    o = np.concatenate([r.integers(0, 256, (1200, 30, 3), dtype=np.uint16) * a // 255, a], 2)
    want, v = px.copy(), px[70:1270, 5:35].astype(int)
    al, on = a[..., 0].astype(int), np.zeros((1300, 40), bool)
    want[70:1270, 5:35, :3] = np.minimum(o[..., :3] + (v[..., :3] * (255 - a.astype(int)) + 127) // 255, 255)
    want[70:1270, 5:35, 3] = {"keep": v[..., 3], "own": (v[..., 3] * (255 - al) + 127) // 255, "set": v[..., 3] + ((255 - v[..., 3]) * al + 127) // 255}[cover]
    on[70:1270, 5:35] = al > 0
    got = K.mix(px, {"x": 5, "y": 70, "w": 30, "h": 1200, "px": o.astype(np.uint8).tobytes()}, cover)
    assert np.array_equal(px, want) and np.array_equal(got, on)


def test_new_rule_goes_into_every_nation_sharing_the_textures(base, tmp_path):
    """一套管八国的 F-35：新换一张原来没换过的贴图，规矩要写进每一国的 .blk，不然只有一国看得见"""
    italy = BLK.replace("\n", "\r\n").encode() + "\r\n// 作者写的话".encode("gbk")
    (base / "car_italy.blk").write_bytes(italy)
    (base / "car_has.blk").write_text(BLK + '\nreplace_tex{\n  from:t="wing_c*"\n  to:t="mine.dds"\n}\n', encoding="utf-8")
    (base / "other_shape.blk").write_text(BLK, encoding="utf-8")
    (base / "stranger.blk").write_text(BLK.replace("body.dds", "a.dds").replace("turret.tga", "b.tga"), encoding="utf-8")
    out = tmp_path / "New_v1"
    K.build(scan.folder(base, {}), "car", out, [layer("wing_c", 0, 0, 64, 64, 256), layer("body_c", 0, 0, 64, 64, 256)], lambda t: dds(picture(seed=5), tmp_path), lambda c, t: c != "other_shape")
    r = {f.stem: scan.rules(f.read_text(encoding="utf-8", errors="replace")) for f in out.glob("*.blk")}
    assert ("wing_c*", "wing_c.dds") in r["car"] and r["car_italy"] == r["car"]
    assert (out / "car_italy.blk").read_bytes().startswith(italy)                          # 原来的字节一个不动，只在后面接
    assert [b for a, b in r["car_has"] if a == "wing_c*"] == ["mine.dds"]                 # 那一国自己换过的不碰
    assert (out / "stranger.blk").read_bytes() == (base / "stranger.blk").read_bytes()     # 用的不是同一批贴图：不碰
    assert (out / "other_shape.blk").read_bytes() == (base / "other_shape.blk").read_bytes()     # 外形不一样、用不到这张的：不碰，写了游戏会说找不到贴图
    assert scan.sets(BLK) == scan.sets((out / "car_italy.blk").read_text(encoding="utf-8", errors="replace"))
    K.build(scan.folder(base, {}), "car", tmp_path / "New_v2", [layer("body_c", 0, 0, 64, 64, 256)], lambda t: None)
    assert (tmp_path / "New_v2/car_italy.blk").read_bytes() == (base / "car_italy.blk").read_bytes()                # 没有新规矩：一个字节不动
