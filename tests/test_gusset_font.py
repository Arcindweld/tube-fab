import math
import pytest
from tubefab_core import gusset as GU
from tubefab_core import strokefont as SF
from tubefab_core.vec import V3


def test_flat_gusset_right_angle():
    g = GU.flat_gusset(V3(0, 0, 0), V3(1, 0, 0), V3(0, 1, 0), 19.05, 19.05, 100, 100, 3.0)
    c, p1, p2 = g["poly3d"]
    assert (c - V3(19.05, 19.05, 0)).norm() < 1e-9
    assert p1.y == pytest.approx(19.05) and p2.x == pytest.approx(19.05)
    assert g["angle_deg"] == pytest.approx(90)


def test_flat_gusset_acute_edges_tangent():
    a1, a2 = V3(1, 0, 0), V3(math.cos(1.0), math.sin(1.0), 0)
    g = GU.flat_gusset(V3(0, 0, 0), a1, a2, 19.05, 22.225, 120, 120, 3.0)
    c, p1, p2 = g["poly3d"]
    # edge c-p1 lies 19.05 from tube-1 axis, edge c-p2 lies 22.225 from tube-2 axis
    for q in (c, p1):
        assert abs(q.y) == pytest.approx(19.05)
    for q in (c, p2):
        d = (q - a2 * q.dot(a2)).norm()
        assert d == pytest.approx(22.225)


def test_taco_flat_pattern_has_bend():
    g = GU.taco_gusset(V3(0, 0, 0), V3(1, 0, 0), V3(0, 1, 0), 19.05, 19.05, 100, 100, 2.0, lip=12)
    assert g["bend_lines"] and len(g["flat2d"]) == 5
    assert g["bend_allowance"] == pytest.approx(math.pi / 2 * (2.0 + 0.44 * 2.0))
    assert all(p.z == pytest.approx(19.05 + 1.0) for p in g["poly3d"])


def test_font():
    s = SF.text_strokes("MH B1", 6.0)
    assert len(s) > 5
    xs = [x for st in s for x, _ in st]
    assert max(xs) <= SF.text_width("MH B1", 6.0) + 1e-9
    assert len(SF.stencil(s, 0.8)) >= len(s)
