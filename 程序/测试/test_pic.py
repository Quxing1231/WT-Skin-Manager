"""pic.py 的测试：自己造的假贴图；能用 Pillow 的话再和它解出来的逐点对"""
import io
import random
import struct
import zlib

import pytest

import pic as P


def unpng(b):
    """自己写的 PNG 都是 filter 0、RGB：解回来"""
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", b[16:24])
    i, d = 8, b""
    while i < len(b):
        n, k = struct.unpack(">I4s", b[i:i + 8])
        if k == b"IDAT":
            d += b[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(d)
    return w, h, [[tuple(raw[y * (w * 3 + 1) + 1 + x * 3:][:3]) for x in range(w)] for y in range(h)]


def dds(w, h, four, data, mips=0, bits=0, masks=(0, 0, 0, 0), dx=None):
    head = b"DDS " + struct.pack("<7I", 124, 0x1007, h, w, 0, 0, mips) + b"\0" * 44 + struct.pack("<I", 32)
    head += struct.pack("<I4sI4I", 4 if four else 0x41, four or b"\0" * 4, bits, *masks) + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    assert len(head) == 128
    return head + (struct.pack("<5I", dx, 3, 0, 1, 0) if dx else b"") + data


def flat(rgb565, four=b"DXT5"):
    c = struct.pack("<HH", rgb565, rgb565) + b"\0" * 4
    return c if four == b"DXT1" else b"\xff" * 8 + c


RED, GREEN, BLUE = 0xF800, 0x07E0, 0x001F


@pytest.mark.parametrize("four", [b"DXT1", b"DXT3", b"DXT5"])
def test_dxt_quadrants_keep_place_and_colour(four):
    bl = [flat(RED if y < 8 and x < 8 else GREEN if y < 8 else BLUE, four) for y in range(16) for x in range(16)]
    w, h, px = unpng(P.small(dds(64, 64, four, b"".join(bl)), "a.DDS", 16)[0])
    assert (w, h) == (16, 16)
    assert px[2][2] == (255, 0, 0) and px[2][13] == (0, 255, 0) and px[13][2] == (0, 0, 255)


def test_mip_level_is_used_and_truncated_file_is_refused():
    big = b"".join(flat(RED) for _ in range(64 * 64))
    data, w = big, 128
    while w >= 4:
        data += b"".join(flat(BLUE) for _ in range((w // 4) ** 2))
        w //= 2
    f = dds(256, 256, b"DXT5", data, mips=7)
    assert unpng(P.small(f, "a.dds", 16)[0])[2][5][5] == (0, 0, 255)       # 用的是小的那一级
    assert P.small(dds(256, 256, b"DXT5", big[:100]), "a.dds", 16) is None


def test_uncompressed_bgra_and_rgb24():
    px = [struct.pack("<I", 0x80FF0000 if x < 4 else 0x800000FF) for y in range(8) for x in range(8)]
    got = unpng(P.small(dds(8, 8, None, b"".join(px), bits=32, masks=(0xFF0000, 0xFF00, 0xFF, 0xFF000000)), "a.dds", 8)[0])
    assert got[2][0][0] == (255, 0, 0) and got[2][0][7] == (0, 0, 255)
    got = unpng(P.small(dds(4, 4, b"DX10", b"\x01\x02\x03\xff" * 16, dx=28), "a.dds", 4)[0])
    assert got[2][1][1] == (1, 2, 3)
    assert P.small(dds(4, 4, b"DX10", b"\0" * 16, dx=98), "a.dds", 4) is None      # BC7：不会解，不给图


@pytest.mark.parametrize("rle", [False, True])
def test_tga_both_origins(rle):
    W, H = 6, 4
    rows = [[(y * 40, x * 30, 7) for x in range(W)] for y in range(H)]            # (r, g, b)，第 0 行在上
    for top in (False, True):
        body = b""
        for r in rows if top else rows[::-1]:
            if rle:
                body += b"".join(b"\x80" + bytes(c[::-1]) for c in r[:3]) + bytes([2]) + b"".join(bytes(c[::-1]) for c in r[3:])
            else:
                body += b"".join(bytes(c[::-1]) for c in r)
        f = struct.pack("<BBBHHBHHHHBB", 3, 0, 10 if rle else 2, 0, 0, 0, 0, 0, W, H, 24, 32 if top else 0) + b"abc" + body
        w, h, px = unpng(P.small(f, "a.tga", 64)[0])
        assert (w, h) == (W, H) and px == rows


def test_garbage_gives_none():
    for n in ("a.dds", "a.tga", "a.psd"):
        assert P.small(b"", n, 64) is None
        assert P.small(b"DDS " + b"\xff" * 200, n, 64) is None
        assert P.small(dds(16384, 16384, b"DXT5", b""), n, 64) is None and P.small(dds(64, 64, b"DX10", b""), n, 64) is None
    random.seed(3)
    for _ in range(300):
        b = random.randbytes(200)
        P.small(b, "a.tga", 8)
        P.small(b"DDS " + b, "a.dds", 8)


def test_random_blocks_match_pillow():
    Image = pytest.importorskip("PIL.Image")
    random.seed(7)
    for four, n in ((b"DXT1", 8), (b"DXT3", 16), (b"DXT5", 16)):
        f = dds(32, 32, four, b"".join(random.randbytes(n) for _ in range(64)))
        want = Image.open(io.BytesIO(f)).convert("RGBA")
        w, h, px = unpng(P.small(f, "a.dds", 8)[0])
        for y in range(8):
            for x in range(8):
                four_px = [want.getpixel((x * 4 + i, y * 4 + j)) for i in range(4) for j in range(4)]
                if four == b"DXT1":                      # 透明的那种点我们不算进平均
                    four_px = [p for p in four_px if p[3]] or four_px
                avg = [sum(p[c] for p in four_px) / len(four_px) for c in range(3)]
                assert all(abs(a - b) < 4 for a, b in zip(avg, px[y][x])), (four, x, y, avg, px[y][x])


def test_boxes_find_changed_places():
    bl = [flat(RED)] * 1024                                   # 128×128
    a = dds(128, 128, b"DXT5", b"".join(bl))
    assert P.boxes(a, a) == []
    for y in range(4, 8):
        for x in range(8, 16):
            bl[y * 32 + x] = flat(GREEN)
    bl[31 * 32 + 31] = flat(BLUE)
    b = dds(128, 128, b"DXT5", b"".join(bl))
    assert P.boxes(a, b, 32) == [[.25, .125, .25, .125], [31 / 32, 31 / 32, 1 / 32, 1 / 32]]
    assert P.boxes(a, b, 64)[0] == [.25, .125, .25, .125]
    assert P.boxes(a, dds(64, 64, b"DXT5", b"".join(bl[:256]))) is None and P.boxes(a, b"") is None and P.boxes(b"x" * 300, b"x" * 300) is None
    px = bytearray(b"\1\2\3\4" * 64 * 64)
    c = dds(64, 64, None, bytes(px), bits=32, masks=(0xFF0000, 0xFF00, 0xFF, 0xFF000000))
    px[(10 * 64 + 20) * 4] = 9
    assert P.boxes(c, dds(64, 64, None, bytes(px), bits=32, masks=(0xFF0000, 0xFF00, 0xFF, 0xFF000000))) == [[20 / 64, 10 / 64, 1 / 64, 1 / 64]]


@pytest.mark.parametrize("up", [0, 32])
def test_boxes_in_plain_tga(up):
    """AI 出的涂装多半是没压缩的 tga，从下往上存：红框要在看到的那个位置"""
    def tga(px, w=64, h=32, bits=32):
        return b"\0\0\2" + bytes(9) + struct.pack("<2H2B", w, h, bits, 8 | up) + bytes(px)
    a = bytearray(64 * 32 * 4)
    b = bytearray(a)
    row = 4 if up else 31 - 4                           # 看到的第 4 行
    b[(row * 64 + 48) * 4] = 9
    assert P.boxes(tga(a), tga(a)) == [] and P.boxes(tga(b), tga(a)) == [[48 / 64, 4 / 32, 1 / 64, 1 / 32]]
    assert P.boxes(tga(b), tga(a[:64 * 16 * 4], h=16)) is None and P.boxes(tga(b), dds(64, 64, b"DXT5", bytes(4096))) is None
