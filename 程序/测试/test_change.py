"""新旧对比图：改了哪几处、从哪边拍、框在哪。车是现做的一个方盒子，每一面用贴图上自己的一块"""
import pytest

np = pytest.importorskip("numpy")
import change as M  # noqa: E402

# 盒子 4 × 1 × 2 米，x 朝前。顶面用贴图左上四分之一，左侧用右上，右侧用左下
PLAN = [(90, 88), (90, 8), (-90, 8)]
MATS = [{"t": "Box_c", "all": ["Box_c", "box_n"], "hide": False, "rack": False}, {"t": "pod_c", "all": ["pod_c"], "hide": False, "rack": True}]
W, H, ONE = 600, 400, .01


def view(k, mat=0):
    j, i = np.mgrid[:H, :W]
    a, b = (i - 100) * ONE, (j - 100) * ONE             # 横着 0–4 米，竖着 0–2（顶）或 0–1（侧）
    on = (a >= 0) & (a < 4) & (b >= 0) & (b < (2 if k == 0 else 1))
    u, v = a / 8 + (.5 if k == 1 else 0), b / (4 if k == 0 else 2) + (.5 if k == 2 else 0)
    p = (a - 2, 0 * a + 1, b - 1) if k == 0 else (a - 2, 1 - b, 0 * a + (-1 if k == 1 else 1))
    return {"w": W, "h": H, "px": np.stack([j * W + i, u, v, 0 * a + mat, *p], -1)[on].astype("<f4")}


VIEWS = [view(k) for k in range(3)]


def mark(**at):
    """贴图名=[(左, 上, 右, 下, 哪一种)…]，0–1"""
    out = {}
    for n, bs in at.items():
        m = np.zeros((256, 256), np.uint8)
        for x0, y0, x1, y1, b in bs:
            m[int(y0 * 256):int(y1 * 256), int(x0 * 256):int(x1 * 256)] |= b
        out[n] = m
    return out.get


def test_顶上一小块_左边一小块():
    ss, info = M.shots(VIEWS, PLAN, MATS, mark(box_c=[(.4, .1, .48, .2, 1)], box_n=[(.55, .1, .6, .3, 4)]))
    assert [(s["yaw"], s["pit"], s["kinds"], s["tex"]) for s in ss] == [(90, 88, ["颜色"], ["box_c"]), (90, 8, ["反光"], ["box_n"])]
    top, left = ss
    assert top["at"] == "前部左侧上面" and left["at"].startswith("后部左侧")
    assert abs(top["aim"][0] - 1.52) < .1 and abs(top["aim"][2] + .4) < .1          # 对准改的那块的正中
    assert .24 < top["r"] < .28 and not info["more"] and info["part"]["box_c"] > .005


def test_整面都改了_拍全():
    ss, _ = M.shots(VIEWS, PLAN, MATS, mark(box_c=[(0, 0, 1, 1, 1)]))
    assert sorted(s["view"] for s in ss) == [0, 1, 2] and all(s["r"] > 1 for s in ss)


def test_没改_挂架上的_看不见的_不拍():
    assert M.shots(VIEWS, PLAN, MATS, lambda n: None) == ([], {})
    assert M.shots([view(0, 1)], PLAN, MATS, mark(pod_c=[(0, 0, 1, 1, 1)])) == ([], {})
    assert M.shots(VIEWS, PLAN, MATS, mark(box_c=[(.6, .6, .9, .9, 1)])) == ([], {})     # 右下那块没有一面用到


def test_太多处只放几处_说一声():
    many = [(.02 + .06 * i, .02 + .12 * j, .035 + .06 * i, .05 + .12 * j, 1) for i in range(8) for j in range(4)]
    ss, info = M.shots(VIEWS, PLAN, MATS, mark(box_c=many), limit=1)
    assert len(ss) == 1
    ss, info = M.shots(VIEWS, PLAN, MATS, mark(box_c=[(.02, .02, .06, .1, 1), (.44, .4, .48, .48, 1), (.6, .1, .65, .2, 1)]), limit=1)
    assert len(ss) == 1 and info["more"]


def test_marks_哪一种():
    r = np.random.default_rng(1)
    a = r.integers(60, 180, (64, 64, 4)).astype(np.uint8)
    noise = (a.astype(int) + r.integers(-6, 7, a.shape)).astype(np.uint8)
    assert not M.marks(noise, a, False).any() and not M.marks(noise, a, True).any()      # 重新压缩的误差不算
    b = a.copy()
    b[10:20, 10:20, 0] += 40
    b[40:50, 40:50, 3] += 40
    b[5, 50, 1] += 60                                                                    # 孤零零一点
    c, n = M.marks(b, a, False), M.marks(b, a, True)
    assert set(np.unique(c)) == {0, 1, 2} and c[15, 15] == 1 and c[45, 45] == 2 and c[5, 50] == 0
    assert n[15, 15] == 4 and n[45, 45] == 8


def test_frames():
    a = np.full((280, 420, 3), 90, np.uint8)
    b = a.copy()
    assert M.frames(a, b) == (0, [])
    b[56:84, 140:182] = 200
    b[200:210, 300:310] += 5                                                             # 差一点点的不框
    part, box = M.frames(a, b)
    assert box == [(135, 51, 187, 89)] and abs(part - 28 * 42 / (280 * 420)) < 1e-6
    assert M.frames(a, 255 - a)[1] == [] and M.frames(a, 255 - a)[0] > .9                # 全变了不框


def test_clumps_斜着挨着也算一片():
    assert M.clumps(np.array([[0, 0, 0], [1, 1, 1], [3, 3, 3], [3, 4, 3]])).tolist() == [0, 0, 1, 1]
