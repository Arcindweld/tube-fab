"""Cope / miter / notcher checks against analytic geometry."""
import math
import pytest
from tubefab_core.dies import Die, DieLibrary
from tubefab_core.tube import Tube, TubeGeometry
from tubefab_core import cope as C
from tubefab_core.vec import V3, perp_component
from tubefab_core.units import mm

OD = mm(1.5); W = mm(0.12)


def lib():
    return DieLibrary([Die(id="d", name="d", od_mm=OD, clr_nominal_mm=mm(6), wall_mm=W,
                           clamp_len_mm=0)], default_id="d")


def geo(tid, pts, od=OD, wall=W):
    return TubeGeometry(Tube(tid, pts, od, wall), lib())


def test_perpendicular_equal_od_profile_analytic():
    host = geo("H", [(-500, 0, 0), (500, 0, 0)])
    br = geo("B", [(0, 0, 400), (0, 0, 0)])          # END B lands on host axis
    cut = C.cope_end(br, "B", [host], profile="od")
    P, a, u, v = br.end_frame("B")
    R = OD / 2
    worst = 0
    for t, s in zip(cut.thetas, cut.s_od):
        rd = u * math.cos(t) + v * math.sin(t)
        # analytic: s = -sqrt(R^2 - (rd.y * r)^2) where y is host-perp horizontal
        lateral = (rd * R).y
        s_exp = -math.sqrt(max(R * R - lateral * lateral, 0))
        worst = max(worst, abs(s - s_exp))
    assert worst < 1e-9
    assert cut.depth_mm == pytest.approx(R, abs=1e-3)        # equal OD: depth = R
    n = cut.notcher
    assert n["included_deg"] == pytest.approx(90.0)
    assert n["offset_mm"] == pytest.approx(0.0, abs=1e-9)
    assert n["feasible"]


@pytest.mark.parametrize("ang", [30, 45, 60, 75])
@pytest.mark.parametrize("offset", [0.0, 3.0])
def test_angled_contacts_lie_on_host_and_are_first_contact(ang, offset):
    host = geo("H", [(-800, 0, 0), (800, 0, 0)], od=mm(1.75))
    a = math.radians(ang)
    start = V3(-400 * math.cos(a), offset, 400 * math.sin(a))
    br = geo("B", [start, (0, offset, 0)])
    cut = C.cope_end(br, "B", [host], profile="od")
    P, ax, u, v = br.end_frame("B")
    R = mm(1.75) / 2; r = OD / 2
    for t, s in zip(cut.thetas, cut.s_od):
        q = P + (u * math.cos(t) + v * math.sin(t)) * r
        X = q + ax * s
        d = math.hypot(X.y, X.z)
        assert d == pytest.approx(R, abs=1e-6)
        Y = q + ax * (s - 0.01)                       # just before: outside host
        assert math.hypot(Y.y, Y.z) > R
    n = cut.notcher
    assert n["included_deg"] == pytest.approx(ang, abs=1e-6)
    assert abs(n["offset_mm"]) == pytest.approx(offset, abs=1e-6)


def test_fit_profile_has_no_interference():
    host = geo("H", [(-500, 0, 0), (500, 0, 0)])
    br = geo("B", [(0, 0, 400), (0, 0, 0)])
    cut = C.cope_end(br, "B", [host], profile="fit")
    P, a, u, v = br.end_frame("B")
    ri = OD / 2 - W; R = OD / 2
    for t, s in zip(cut.thetas, cut.s_fit):
        rd = u * math.cos(t) + v * math.sin(t)
        for r in (OD / 2, ri, (OD / 2 + ri) / 2):      # whole wall stays outside host
            X = P + rd * r + a * (s - 1e-9)
            assert math.hypot(X.y, X.z) >= R - 1e-6
    assert cut.gap_gain_mm > 0


def test_miter_right_angle_corner():
    t1 = geo("T1", [(-400, 0, 0), (0, 0, 0)])
    t2 = geo("T2", [(0, 400, 0), (0, 0, 0)])
    c = C.miter_end(t1, "B", t2, "B")
    r = OD / 2
    # OD trace of a 45 deg miter spans +-r along the axis
    assert max(c.s_od) == pytest.approx(r, abs=1e-6)
    assert min(c.s_od) == pytest.approx(-r, abs=1e-6)


def test_tab_and_slot():
    host = geo("H", [(-500, 0, 0), (500, 0, 0)])
    br = geo("B", [(0, 0, 400), (0, 0, 0)])
    cut = C.cope_end(br, "B", [host])
    tab = C.add_tab(cut, br, host)
    assert tab["reach_mm"] > W * 0.99                 # passes through the host wall
    assert len(tab["slot_outline"]) >= 4


def test_multicope_cluster_takes_first_contact():
    h1 = geo("H1", [(-500, 0, 0), (500, 0, 0)])
    h2 = geo("H2", [(0, -500, 0), (0, 500, 0)])        # crossing at the node
    br = geo("B", [(200, 200, 400), (0, 0, 0)])
    cut = C.cope_end(br, "B", [h1, h2])
    single = C.cope_end(br, "B", [h1])
    assert all(m <= s1 + 1e-9 for m, s1 in zip(cut.s_fit, single.s_fit))
    assert cut.notcher is None


def test_offset_too_large_is_flagged():
    host = geo("H", [(-800, 0, 0), (800, 0, 0)], od=mm(1.75))
    br = geo("B", [(-300, 8.0, 300), (0, 8.0, 0)])
    cut = C.cope_end(br, "B", [host])
    assert any(code == "MISSES_HOST" for _, code, _ in cut.issues)
    assert not cut.notcher["feasible"]
