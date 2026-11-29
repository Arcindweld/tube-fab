"""Auto cage generator and the structural pushover."""
import math

import pytest

from synthetic_cabin import cabin_points, MAIN_POINT, HELMET, SHOULDER, wall_u
from tubefab_core.cagegen import generate, CageOptions, Cloud, Cabin
from tubefab_core.dies import DieLibrary, default_dies
from tubefab_core.rules.roles import Frame
from tubefab_core.tube import TubeGeometry
from tubefab_core import structure as S
from tubefab_core.vec import V3

LIB = DieLibrary(default_dies())
PTS = cabin_points()


def gen(pack, **kw):
    o = dict(pack=pack, weight_lb=2600, main_point=MAIN_POINT, helmets=[HELMET], shoulder_point=SHOULDER,
             structural=False)
    o.update(kw)
    return generate(PTS, LIB, CageOptions(**o))


def by_id(res):
    return {t.id: t for t in res.tubes}


def checks(res):
    return {c.id: c for c in res.report.checks}


# ---------------------------------------------------------------- the FE core

def test_cantilever_matches_beam_theory():
    """Tip deflection of a cantilever = P L^3 / 3 E I (one element is exact for Euler-Bernoulli)."""
    od, wall, L, P = 38.1, 2.41, 1000.0, 500.0
    A, I, J, Z = S._section(od, wall)
    k = S._k_local(S.E_STEEL, S.G_STEEL, A, I, J, L)
    K = S._Band(6, 5)
    for i in range(6):
        for j in range(i + 1):
            K.add(i, j, k[6 + i][6 + j])
    K.factor()
    u = K.solve([0, P, 0, 0, 0, 0])
    assert u[1] == pytest.approx(P * L ** 3 / (3 * S.E_STEEL * I), rel=1e-9)
    u = K.solve([P, 0, 0, 0, 0, 0])
    assert u[0] == pytest.approx(P * L / (S.E_STEEL * A), rel=1e-9)


def test_condensed_hinge_carries_no_moment():
    A, I, J, Z = S._section(38.1, 2.41)
    k = S._condense(S._k_local(S.E_STEEL, S.G_STEEL, A, I, J, 500.0), {1})
    for i in (10, 11):
        assert all(abs(v) < 1e-6 for v in k[i])


# ---------------------------------------------------------------- cabin reading

def test_cabin_reading():
    fr = Frame((0, 0, 1), (0, 1, 0))
    cab = Cabin(Cloud(PTS, fr), MAIN_POINT[1])
    assert cab.floor == pytest.approx(0.0, abs=1.0)          # not the tunnel top
    assert cab.roof == pytest.approx(1180.0, abs=10.0)
    assert cab.wall(MAIN_POINT[1], 40, 300, -1) == pytest.approx(720.0, abs=8.0)
    assert cab.floor_at(MAIN_POINT[1], -685.0) == pytest.approx(0.0, abs=1.0)   # floor, not the wall


# ---------------------------------------------------------------- FIA cage

def test_fia_cage_fits_tight_and_complies():
    res = gen("fia-253-8-2020")
    t = by_id(res)
    for k in ("MH", "FH", "RLL", "RLR", "BSL", "BSR", "DG1", "HB", "D1L", "D2L", "D1R", "D2R", "RX", "BSD"):
        assert k in t, k
    for tid, tube in t.items():
        assert not [i for i in TubeGeometry(tube, LIB).issues if i.severity == "error"], tid
    # tight: hoops hold the gap and are within a few mm of it at the walls / roof
    for k in ("MH", "FH"):
        assert 12.7 - 1.0 <= res.clearance[k] <= 12.7 + 6.0, (k, res.clearance[k])
    # main hoop legs follow the wall: 720 mm wall - (OD/2 + gap)
    mh = t["MH"]
    c = mh.od_mm / 2 + 12.7
    assert abs(abs(mh.points[0][0]) - (wall_u(0) - c)) < 4.0
    ch = checks(res)
    assert not [x for x in res.report.checks if x.status == "FAIL"], [x.title for x in res.report.checks
                                                                       if x.status == "FAIL"]
    assert ch["req_basic"].status == "PASS" and ch["req_bs_diag"].status == "PASS"
    assert ch["dgu_DG1"].status == "PASS" and ch["feet"].status == "PASS"
    assert res.rules["pack"] == "fia-253-8-2020" and res.order[0] == "MH"


def test_fia_material_and_sizes_auto():
    res = gen("fia-253-8-2020")
    t = by_id(res)
    assert t["MH"].material == "E355"                          # FIA: cold drawn seamless
    assert t["MH"].od_mm >= 44.4 and t["DG1"].od_mm >= 38.0


# ---------------------------------------------------------------- other purposes

def test_roll_bar_level():
    res = gen("scca-tt-2026-bar", level="rollbar")
    assert set(by_id(res)) == {"MH", "BSL", "BSR", "DG1", "HB"}


def test_drift_layout():
    res = gen("fd-pro-2026")
    t = by_id(res)
    for k in ("LHL", "LHR", "WSB", "DSH", "AI1L", "AI2L", "AI1R", "AI2R"):
        assert k in t, k
    ch = checks(res)
    assert ch["feet"].status == "PASS"                        # 8 mounting points
    assert all(x.status != "FAIL" for x in res.report.checks if x.group == "Required members")
    assert t["DG1"].od_mm == t["MH"].od_mm and t["HB"].od_mm == t["MH"].od_mm   # FD same-OD rule


def test_weight_required_for_weight_tables():
    with pytest.raises(ValueError):
        generate(PTS, LIB, CageOptions(pack="scca-tt-2026-cage", weight_lb=None, main_point=MAIN_POINT))


def test_two_seats_double_diagonal_for_ma():
    res = gen("ma-schedule-j-2026", seats=2)
    assert "DG2" in by_id(res)


# ---------------------------------------------------------------- structure

def test_structural_sizing_fia_passes():
    res = gen("fia-253-8-2020", structural=True)
    st = res.structure
    assert st is not None and st.ok, st.text()
    for c in st.cases:
        assert c.deflection_mm <= c.limit_mm


def test_bracing_helps_main_hoop():
    from sample_cage import cage_project
    bare = cage_project(material="E355")
    bare.tubes = [t for t in bare.tubes if t.id == "MH"]
    r_bare = S.analyze(bare, cases=["main_side"])
    r_full = S.analyze(cage_project(material="E355"), cases=["main_side"])
    assert r_full.cases[0].deflection_mm < r_bare.cases[0].deflection_mm
