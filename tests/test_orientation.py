"""Scan orientation: auto orient, floor-plane levelling, arbitrary up/forward vectors, and the
guards that refuse a mis-oriented scan instead of building a wrong cage."""
import math
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "TubeFab"))
sys.path.insert(0, HERE)

from tubefab_core import scanio, autocage_job as J        # noqa: E402
from tubefab_core.cagegen import CageOptions, generate     # noqa: E402
from synthetic_cabin import cabin_points, MAIN_POINT        # noqa: E402


def rot(ax, a):
    c, s = math.cos(a), math.sin(a)
    return {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
            "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[ax]


def mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mv(a, v):
    return tuple(sum(a[i][k] * v[k] for k in range(3)) for i in range(3))


def ang(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, scanio._dot(scanio._unit(a), scanio._unit(b))))))


PTS = cabin_points(25.0)


def test_eig3_matches_known_matrix():
    vals, vecs = scanio._eig3([[4.0, 1.0, 0.0], [1.0, 3.0, 0.0], [0.0, 0.0, 1.0]])
    for lam, v in zip(vals, vecs):
        av = mv([[4.0, 1.0, 0.0], [1.0, 3.0, 0.0], [0.0, 0.0, 1.0]], v)
        assert max(abs(av[i] - lam * v[i]) for i in range(3)) < 1e-9


def test_auto_orient_any_rotation():
    rng = random.Random(3)
    cases = [rot("z", 0), rot("x", -math.pi / 2), mm(rot("y", math.pi), rot("z", math.pi)),
             mm(rot("z", math.pi / 2), rot("x", 0.07))]
    cases += [mm(rot("z", rng.uniform(-3.2, 3.2)), mm(rot("x", rng.uniform(-3.2, 3.2)),
                                                    rot("y", rng.uniform(-3.2, 3.2)))) for _ in range(10)]
    for r in cases:
        up, fwd, _ = scanio.auto_orient([mv(r, p) for p in PTS])
        assert ang(up, mv(r, (0, 0, 1))) < 1.0
        assert ang(fwd, mv(r, (0, 1, 0))) < 1.0


def test_floor_pick_levels_and_fixes_upside_down():
    r = mm(rot("z", 0.4), rot("x", math.pi + 0.05))          # upside down and tilted
    pts = [mv(r, p) for p in PTS]
    n, rms, count = scanio.fit_plane(pts, mv(r, (-300, 400, 0)), 150, all_pts=pts)
    assert ang(n, mv(r, (0, 0, 1))) < 0.1 and rms < 1.0 and count > 20


def test_resolve_axes_vectors_and_auto():
    up, fwd = J.resolve_axes({"up": [0, 0, 2], "forward": [0, 1, 0.3]})
    assert ang(up, (0, 0, 1)) < 1e-6 and ang(fwd, (0, 1, 0)) < 1e-6
    r = rot("x", -math.pi / 2)
    pts = [mv(r, p) for p in PTS]
    up, fwd = J.resolve_axes({"up": "auto"}, pts)
    assert ang(up, mv(r, (0, 0, 1))) < 1 and ang(fwd, mv(r, (0, 1, 0))) < 1
    with pytest.raises(ValueError):
        J.resolve_axes({"up": [0, 0, 1], "forward": [0, 0, 1]})


def test_cage_is_identical_in_any_orientation(tmp_path):
    lib = J.load_lib(str(tmp_path / "dies.json"))
    r = mm(rot("z", 0.576), mm(rot("x", 0.157), rot("y", -0.105)))
    off = (250.0, -120.0, 40.0)
    o0 = CageOptions(pack="scca-tt-2026-cage", weight_lb=2800, main_point=MAIN_POINT, structural=False)
    a = generate(PTS, lib, o0)
    rp = [tuple(x + y for x, y in zip(mv(r, p), off)) for p in PTS]
    o1 = CageOptions(pack="scca-tt-2026-cage", weight_lb=2800, up=mv(r, (0, 0, 1)), forward=mv(r, (0, 1, 0)),
                     main_point=tuple(x + y for x, y in zip(mv(r, MAIN_POINT), off)), structural=False)
    b = generate(rp, lib, o1)
    assert sorted(t.id for t in a.tubes) == sorted(t.id for t in b.tubes)
    rt = [[r[j][i] for j in range(3)] for i in range(3)]
    for ta in a.tubes:
        tb = next(t for t in b.tubes if t.id == ta.id)
        for p, q in zip(ta.points, tb.points):
            back = mv(rt, tuple(x - y for x, y in zip(q, off)))
            assert math.dist(p, back) < 0.5


def test_mis_oriented_scan_is_refused_not_half_built(tmp_path):
    lib = J.load_lib(str(tmp_path / "dies.json"))
    r = rot("x", -math.pi / 2)                                  # Y-up export read as Z-up
    pts = [mv(r, p) for p in PTS]
    o = J.options({"pack": "fd-pro-2026", "weight": 2800, "up": "+Z", "forward": "auto",
                   "structural": False, "station_mm": 1260}, pts)
    with pytest.raises(ValueError):
        generate(pts, lib, o)
