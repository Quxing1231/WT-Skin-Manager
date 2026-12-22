"""预览/ 的测试：小块的用现做的数据；整车的只读用电脑上装的游戏，没装就跳过"""
import json
import struct
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "预览"))
import dagor as D  # noqa: E402
import look as L  # noqa: E402

import scan as S  # noqa: E402

GAME = S.game()
real = pytest.mark.skipif(not GAME or not (GAME / "content/base/res/dynModelDesc.bin").is_file(), reason="没装 War Thunder")


def test_index_sequence_matches_a_plain_encoder():
    want = [0, 1, 2, 2, 1, 3, 100, 5, 70000, 69999, 4, 0]
    out, base = bytearray([0xD1]), [0, 0]
    for x in want:
        d = [x - b for b in base]
        k = int(abs(d[1]) < abs(d[0]))
        v = (((d[k] << 1) ^ (d[k] >> 31)) & 0xFFFFFFFF) << 1 | k
        while True:
            low, v = v & 127, v >> 7
            out.append(low | (128 if v else 0))
            if not v:
                break
        base[k] = x
    raw = bytes(out) + b"\0" * 4
    assert D.sequence(raw, len(want), True).tolist() == want
    assert D.sequence(raw, len(want), False).tolist() == [x & 0xFFFF for x in want]
    with pytest.raises(D.Bad):
        D.sequence(raw, 5, True)


def test_small_mips_first_are_turned_around(tmp_path):
    """DXT1 8×8，4 级：包里小图在前，dds 要大图在前"""
    parts = [bytes([k]) * n for k, n in ((4, 8), (3, 8), (2, 8), (1, 32))]
    (tmp_path / "p").write_bytes(b"".join(parts))
    head = b"DDSx" + struct.pack("<4sIHHBBHHBBII", b"DXT1", 0x40000, 8, 8, 4, 0, 0, 0, 0, 3, 56, 0)
    b = D.texture(tmp_path / "p", head, 0, 56)
    assert b[:4] == b"DDS " and b[84:88] == b"DXT1" and b[128:] == b"\1" * 32 + b"\2" * 8 + b"\3" * 8 + b"\4" * 8
    with pytest.raises(D.Bad):
        D.texture(tmp_path / "p", head[:8] + struct.pack("<I", 0x800) + head[12:], 0, 56)


def test_names_match_without_country_prefix():
    assert L.plain("ussr_bmpt_72") == L.plain("bmpt_72") and L.plain("ju-288c") == L.plain("ju_288c") and L.plain("f_15ex") != L.plain("f_15e")


def test_broken_oodle_is_refused():
    with pytest.raises(D.Bad):
        D.unoodle(b"\x8c\x0c" + b"\xff" * 40, 1000)


@real
@pytest.mark.parametrize("car,model,size", [("ussr_bmpt_72", "bmpt_72", (7.3, 4)), ("j_16", "j_16", (21.9, 14.9))])
def test_real_vehicle_has_the_right_shape(car, model, size, tmp_path, monkeypatch):
    monkeypatch.setattr(L, "CACHE", tmp_path)
    b = L.pack(GAME, car)
    n = struct.unpack("<I", b[:4])[0]
    h = json.loads(b[4:4 + n])
    assert h["model"] == model and sum(p["tri"] for p in h["parts"]) > 50_000
    assert any(h["mats"][p["mat"]]["t"].get("0", "").startswith(model) for p in h["parts"])
    for p in h["parts"]:
        i = np.frombuffer(b, "<u4", p["tri"] * 3, 4 + n + p["i"])
        assert i.max() < p["n"]
    own = [p for p in h["parts"] if h["mats"][p["mat"]]["t"].get("0", "").startswith(model)]      # 不算尾焰
    lo, hi = np.min([p["lo"] for p in own], 0), np.max([p["hi"] for p in own], 0)
    assert abs((hi - lo)[0] - size[0]) < 2.5 and abs((hi - lo)[2] - size[1]) < 2, hi - lo
    assert L.pack(GAME, car) == b


@real
def test_real_original_texture_and_unknown_car():
    b = L.original(GAME, "bmpt_72_body_c")
    assert b[:4] == b"DDS " and struct.unpack_from("<2I", b, 12) == (2048, 2048)
    assert L.original(GAME, "no_such_texture_c") is None
    with pytest.raises(D.Bad):
        L.find_model(GAME, "no_such_car_at_all")


@real
def test_real_car_to_model_names():
    """名字对不上的车靠游戏里的车辆说明"""
    for car, model in (("ussr_bmpt", "bmpt_terminator"), ("dh_110_sea_vixen", "dh_110"), ("ussr_t_80ue1_sm", "t_80ue1_sm_maria"), ("germ_pzkpfw_vi_ausf_b_tiger_iih", "pzkpfw_vi_ausf_b_tiger_h")):
        assert L.find_model(GAME, car).lower() == model
    assert len(L.maps(GAME)["cars"]) > 3000


@real
def test_which_textures_each_nation_uses():
    r = D.coats(GAME, {"f_35a", "f_35a_italy", "sw_t_80u"})
    assert r["f_35a"]["swap"] == {} and "f_35a_c" in r["f_35a"]["own"] and not r["f_35a"]["more"]
    assert r["f_35a_italy"]["swap"]["f_35a_c"] == "f_35a_italy_c" and "f_35a_italy_c" in r["f_35a_italy"]["own"]
    assert r["sw_t_80u"]["more"]                        # 坦克迷彩另有换法
    assert D.units(GAME)["f_35a_italy"] == D.units(GAME)["f_35a"]
