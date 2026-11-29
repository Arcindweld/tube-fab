"""Bending checks against independent hand calculations."""
import math
import pytest
from tubefab_core.dies import Die, DieLibrary, solve_calibration
from tubefab_core.tube import Tube, TubeGeometry
from tubefab_core import bending as B
from tubefab_core.units import mm, inch


def lib_6p24(clamp_in=4.375, spring=None):
    d = Die(id="d", name="1.5 x 6.24", od_mm=mm(1.5), clr_nominal_mm=mm(6.24),
            wall_mm=mm(0.12), clamp_len_mm=mm(clamp_in),
            springback_points=spring or [])
    return DieLibrary([d], default_id="d")


def test_single_90_matches_hand_calc():
    # Apex points for a 1.5x.120 tube bent on a 6.24" CLR die (published sample):
    # start (0,0,0) apex (13.438,0,0) end (13.438,15.24,0)  [in]
    lib = lib_6p24()
    t = Tube("T1", [(0, 0, 0), (mm(13.438), 0, 0), (mm(13.438), mm(15.24), 0)],
             mm(1.5), mm(0.12))
    g = TubeGeometry(t, lib)
    b = g.bends[0]
    assert math.degrees(b.angle) == pytest.approx(90.0)
    assert inch(b.tangent) == pytest.approx(6.24)                 # R tan45
    assert inch(g.straights[0].length) == pytest.approx(7.198)    # 13.438-6.24
    assert inch(b.arc_cl) == pytest.approx(6.24 * math.pi / 2, abs=1e-6)  # 9.802
    assert inch(g.straights[1].length) == pytest.approx(9.0)
    assert inch(g.stock_length) == pytest.approx(7.198 + 9.80177 + 9.0, abs=1e-4)
    rows = B.schedule(g, lib, "A>B")
    assert inch(rows[0].feed_mm) == pytest.approx(7.198)
    assert inch(rows[0].clamp_face_from_lead_mm) == pytest.approx(7.198 - 4.375)  # 2.823
    rows_b = B.schedule(g, lib, "B>A")
    assert inch(rows_b[0].feed_mm) == pytest.approx(9.0)
    assert inch(rows_b[0].clamp_face_from_lead_mm) == pytest.approx(9.0 - 4.375)  # 4.625


def test_springback_set_angle():
    lib = lib_6p24(spring=[[92.05, 90.0]])
    assert lib.get("d").set_angle_deg(90) == pytest.approx(92.05)
    two = Die(id="x", name="x", od_mm=38, clr_nominal_mm=150,
              springback_points=[[45, 43], [90, 87]])
    a, b = two.springback_fit()
    assert a * 45 + b == pytest.approx(43) and a * 90 + b == pytest.approx(87)
    assert two.set_angle_deg(87) == pytest.approx(90)


def test_rotation_between_bends_known_case():
    # leg along +X, bend toward +Y, then a bend that turns toward +Z:
    # bend 2 plane is 90 deg rotated from bend 1 about the middle straight.
    lib = lib_6p24(clamp_in=0)
    P = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (500, 500, 500)]
    g = TubeGeometry(Tube("T", P, mm(1.5), mm(0.12)), lib)
    rows = B.schedule(g, lib, "A>B")
    assert len(rows) == 2
    assert abs(rows[1].rotate_deg) == pytest.approx(90.0, abs=1e-6)
    # same-plane S-bend (bend back toward -X... i.e. inside flips) = 180
    P2 = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (1000, 500, 0)]
    g2 = TubeGeometry(Tube("T2", P2, mm(1.5), mm(0.12)), lib)
    assert abs(B.schedule(g2, lib, "A>B")[1].rotate_deg) == pytest.approx(180.0)
    # U-ish same-direction (both bends toward the same side) = 0
    P3 = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (0, 500, 0)]
    g3 = TubeGeometry(Tube("T3", P3, mm(1.5), mm(0.12)), lib)
    assert B.schedule(g3, lib, "A>B")[1].rotate_deg == pytest.approx(0.0, abs=1e-6)


def test_rotation_sign_consistency_between_feeds():
    lib = lib_6p24(clamp_in=0)
    P = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (500, 500, 500), (900, 700, 600)]
    g = TubeGeometry(Tube("T", P, mm(1.5), mm(0.12)), lib)
    ab = B.schedule(g, lib, "A>B"); ba = B.schedule(g, lib, "B>A")
    assert sum(r.arc_mm for r in ab) == pytest.approx(sum(r.arc_mm for r in ba))
    # total of feeds + arcs + last straight = developed length, both ways
    for rows in (ab, ba):
        tot = sum(r.feed_mm + r.arc_mm for r in rows) + rows[-1].straight_after_mm
        assert tot == pytest.approx(g.stock_length)
    # magnitudes of rotations are direction independent
    assert sorted(abs(r.rotate_deg) for r in ab) == pytest.approx(
        sorted(abs(r.rotate_deg) for r in ba))


def _rebuild(rows, P, d, inside):
    from tubefab_core.vec import V3, rotate
    pos = V3(*P[0]); pts = [pos]
    for r in rows:
        if r.seq > 1:
            inside = rotate(inside, d, math.radians(r.rotate_deg))
        R = r.clr_mm; th = math.radians(r.angle_deg); T = R * math.tan(th / 2)
        apex = pos + d * (r.feed_mm + T)
        pts.append(apex)
        nrm = d.cross(inside).unit()
        d2 = rotate(d, nrm, th)
        inside = rotate(inside, nrm, th)
        pos = apex + d2 * T; d = d2
    pts.append(pos + d * rows[-1].straight_after_mm)
    return pts


def test_rebuild_reverse_feed():
    from tubefab_core.vec import V3
    lib = lib_6p24(clamp_in=0)
    P = [(0, 0, 0), (600, 0, 0), (700, 400, 100), (300, 700, 500), (600, 900, 900)]
    g = TubeGeometry(Tube("T", P, mm(1.5), mm(0.12)), lib)
    rows = B.schedule(g, lib, "B>A")
    Pr = list(reversed(P))
    pts = _rebuild(rows, Pr, -g.dirs[-1], g.bends[-1].inside_out)
    for a, b in zip(pts, [V3(*p) for p in Pr]):
        assert (a - b).norm() == pytest.approx(0, abs=1e-6)


def test_rebuild_tube_from_schedule():
    """Independent check: simulate the bender (feed / rotate / bend) and
    confirm the apex points come back - proves feed, rotation sign and angle."""
    from tubefab_core.vec import V3, rotate
    lib = lib_6p24(clamp_in=0)
    P = [(0, 0, 0), (600, 0, 0), (700, 400, 100), (300, 700, 500), (600, 900, 900)]
    g = TubeGeometry(Tube("T", P, mm(1.5), mm(0.12)), lib)
    rows = B.schedule(g, lib, "A>B")
    # Rebuild in the tube's own frame starting from END A.
    pos = V3(*P[0]); d = g.dirs[0]; inside = g.bends[0].inside_in
    pts = [pos]
    for r in rows:
        if r.seq > 1:
            # rotation is of the TUBE; equivalently the die-centre direction
            # moves by -rot relative to the tube -> next inside = rotate(prev_inside_out, d, +rot)
            inside = rotate(inside, d, math.radians(r.rotate_deg))
        R = r.clr_mm; th = math.radians(r.angle_deg); T = R * math.tan(th / 2)
        apex = pos + d * (r.feed_mm + T)
        pts.append(apex)
        nrm = d.cross(inside).unit()
        d2 = rotate(d, nrm, th)
        inside_out = rotate(inside, nrm, th)
        pos = apex + d2 * T; d = d2; inside = inside_out
    pts.append(pos + d * rows[-1].straight_after_mm)
    for a, b in zip(pts, [V3(*p) for p in P]):
        assert (a - b).norm() == pytest.approx(0, abs=1e-6)


def test_calibration_solver_roundtrip():
    R = mm(6.24); th = 90.0; k_true = 1.03
    T = R * math.tan(math.radians(th) / 2)
    L1, L2 = mm(12.0), mm(14.0)            # legs to apex
    blank = (L1 - T) + (L2 - T) + k_true * R * math.radians(th)
    out = solve_calibration(blank, R, th, L1, L2, dial_angle_deg=92.0)
    assert out["consumption_k"] == pytest.approx(k_true)
    assert out["springback_point"] == [92.0, 90.0]


def test_bend_fit_error():
    lib = lib_6p24()
    t = Tube("T", [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], mm(1.5), mm(0.12))
    g = TubeGeometry(t, lib)
    assert any(i.code == "BEND_FIT" for i in g.issues)
