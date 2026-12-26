import math, os, sys
import pytest
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "FrameFab"))
from framefab_core.frame import Frame, Member, Settings, solve
from framefab_core.analysis import Loads, run, MATERIALS
from framefab_core.sections import props
from framefab_core.profiles import default_profiles, rect_tube

LIB = default_profiles()
E = MATERIALS["A500 steel tube"]["E"]


def one(p0, p1, prof, **kw):
    return solve(Frame([Member("A", p0, p1, prof)], Settings(stock_length_mm=1e6, **kw)))


def test_section_properties():
    # 2 x 2 x 0.120 tube: AISC lists A = 0.840 in2, I = 0.486 in4 (design wall 0.93 t, outside r = 2 t)
    # here the nominal wall is used: thin-wall check against the sharp-corner formula instead
    p = rect_tube(2, 3, 0.25, r=0)
    s = props(p)
    b, h, t = 2 * 25.4, 3 * 25.4, .25 * 25.4
    assert s.A == pytest.approx(b * h - (b - 2 * t) * (h - 2 * t))
    assert s.Iy == pytest.approx((b * h ** 3 - (b - 2 * t) * (h - 2 * t) ** 3) / 12)
    assert s.Iz == pytest.approx((h * b ** 3 - (h - 2 * t) * (b - 2 * t) ** 3) / 12)
    r = props(LIB["ro-2x0.12in"])
    ro, ri = 25.4, 25.4 - 3.048
    assert r.Iy == pytest.approx(math.pi / 4 * (ro ** 4 - ri ** 4)) and r.J == pytest.approx(2 * r.Iy)
    # unequal angle (no principal-axis symmetry): compare with a brute-force integral over a fine grid
    for pid in ("L2x2x0.25", "L3x2x0.25"):
        pr = LIB[pid]
        a = props(pr)
        n = 600
        cells = []
        for i in range(n):
            for j in range(n):
                x, y = (i + .5) / n * pr.w, (j + .5) / n * pr.h
                if x < pr.t or y < pr.t:
                    cells.append((x, y))
        dA = pr.w * pr.h / n / n
        A = len(cells) * dA
        cx = sum(x for x, _ in cells) / len(cells); cy = sum(y for _, y in cells) / len(cells)
        Ixx = sum((y - cy) ** 2 for _, y in cells) * dA
        Iyy = sum((x - cx) ** 2 for x, _ in cells) * dA
        Ixy = sum((x - cx) * (y - cy) for x, y in cells) * dA
        avg, rad = (Ixx + Iyy) / 2, math.hypot((Ixx - Iyy) / 2, Ixy)
        assert a.A == pytest.approx(A, rel=1e-9)
        assert max(a.Iy, a.Iz) == pytest.approx(avg + rad, rel=1e-3)
        assert min(a.Iy, a.Iz) == pytest.approx(avg - rad, rel=1e-3)
    assert abs(abs(props(LIB["L2x2x0.25"]).theta) - math.pi / 4) < 1e-9
    # wide flange with square corners: Ix = (bf d^3 - (bf - tw)(d - 2 tf)^3) / 12
    w = LIB["W8x31"]
    assert props(w).Iy == pytest.approx((w.w * w.h ** 3 - (w.w - w.t) * (w.h - 2 * w.tf) ** 3) / 12)


def test_cantilever_tip_load():
    L, P = 1000.0, 1000.0
    s = one((0, 0, 0), (L, 0, 0), "rt-2x2x0.12in")
    c = run(s, Loads(self_weight=False, supports="custom", custom_supports=[{"at": (0, 0, 0)}],
                     point_loads=[{"at": (L, 0, 0), "force_N": (0, 0, -P)}]))
    I = props(LIB["rt-2x2x0.12in"]).Iy
    assert c.max_disp[0] == pytest.approx(P * L ** 3 / (3 * E * I), rel=1e-6)
    r = c.members["A"]
    assert r.M == pytest.approx(P * L, rel=1e-6)
    assert r.stress == pytest.approx(P * L / props(LIB["rt-2x2x0.12in"]).Sy, rel=1e-6)
    assert c.total_reaction()[2] == pytest.approx(P, rel=1e-9)
    assert c.alpha_cr == math.inf


def test_uniform_load_fixed_fixed():
    L, q = 2000.0, 1.0                         # N/mm via payload
    s = one((0, 0, 0), (L, 0, 0), "rt-2x3x0.12in")
    c = run(s, Loads(self_weight=False, payload_kg=q * L / 9.80665, payload_members=["A"], supports="custom",
                     custom_supports=[{"at": (0, 0, 0)}, {"at": (L, 0, 0)}], elements_per_member=4))
    I = props(LIB["rt-2x3x0.12in"]).Iy
    assert c.max_disp[0] == pytest.approx(q * L ** 4 / (384 * E * I), rel=1e-6)
    assert c.members["A"].M == pytest.approx(q * L ** 2 / 12, rel=1e-6)     # at the fixed ends


def test_euler_cantilever_column():
    L = 2000.0
    s = one((0, 0, 0), (0, 0, L), "ro-1.5x0.12in")
    P = 1000.0
    c = run(s, Loads(self_weight=False, supports="custom", custom_supports=[{"at": (0, 0, 0)}],
                     point_loads=[{"at": (0, 0, L), "force_N": (0, 0, -P)}]))
    I = props(LIB["ro-1.5x0.12in"]).Iy
    assert c.alpha_cr == pytest.approx(math.pi ** 2 * E * I / (4 * L * L) / P, rel=2e-3)


def test_portal_frame_equilibrium_and_symmetry():
    sq = "rt-2x2x0.12in"
    W, H = 1500.0, 1000.0
    f = Frame([Member("L1", (0, 0, 0), (0, 0, H), sq), Member("B", (0, 0, H), (W, 0, H), sq),
               Member("L2", (W, 0, H), (W, 0, 0), sq)])
    c = run(solve(f), Loads(payload_kg=200, payload_members=["B"], side_push_pct=0))
    assert len(c.support_nodes) == 2
    Fz = c.total_load()[2]
    assert c.total_reaction()[2] == pytest.approx(-Fz, rel=1e-8)
    assert c.members["L1"].N == pytest.approx(c.members["L2"].N, rel=1e-6)
    assert c.members["L1"].N_signed < 0                 # legs in compression
    # side push moves it sideways and the reactions still balance
    c2 = run(solve(f), Loads(payload_kg=200, payload_members=["B"], side_push_pct=5))
    assert c2.total_reaction()[0] == pytest.approx(-c2.total_load()[0], rel=1e-8)
    assert c2.total_load()[0] == pytest.approx(-0.05 * c2.total_load()[2], rel=1e-9)


def test_t_joint_splits_host_and_unsupported_frame_is_reported():
    sq = "rt-2x2x0.12in"
    f = Frame([Member("H", (0, 0, 500), (1000, 0, 500), sq), Member("P", (500, 0, 0), (500, 0, 500), sq)])
    c = run(solve(f), Loads(point_loads=[{"at": (0, 0, 500), "force_N": (0, 0, -100)}]))
    # one support: the post foot.  The beam is held only through the T joint at its middle
    assert len(c.support_nodes) == 1 and not c.errors
    assert c.total_reaction()[2] == pytest.approx(-c.total_load()[2], rel=1e-8)
    c = run(solve(f), Loads(supports="custom", custom_supports=[{"at": (0, 0, 500), "type": "pinned"}]))
    assert c.errors and "move" in c.errors[0]


def test_sample_table_passes():
    from framefab_core.sample import sample_frame
    s = solve(sample_frame())
    c = run(s, Loads(payload_kg=300, payload_members=["M01", "M02", "M03", "M04"]))
    assert not c.errors and c.passed and c.alpha_cr > 10
    assert c.total_reaction()[2] == pytest.approx(-c.total_load()[2], rel=1e-8)


def test_principal_axes_have_no_cross_term():
    for pid in ("L3x2x0.25", "L4x4x0.375", "C6x8.2"):
        pr = LIB[pid]
        s = props(pr)
        # numeric cross product of inertia in the reported axes
        n, tot = 400, 0.0
        c, si = math.cos(s.theta), math.sin(s.theta)
        from framefab_core.sections import _poly, _ccw
        A, Sx, Sy, Ixx, Iyy, Ixy = _poly(_ccw(pr.vertices()))
        cx, cy = Sy / A, Sx / A
        Ixx -= A * cy * cy; Iyy -= A * cx * cx; Ixy -= A * cx * cy
        cross = -c * si * Iyy + c * si * Ixx + (c * c - si * si) * Ixy
        assert abs(cross) < 1e-6 * (Ixx + Iyy)


def test_weld_lengths():
    from framefab_core.outputs import weld_estimate
    sq = "rt-2x2x0.12in"
    # square tee: the branch outline is a 2 in square, 8 in of weld; the sharp-corner outline is used
    f = Frame([Member("H", (0, 0, 0), (1000, 0, 0), sq), Member("B", (500, 0, 0), (500, 0, 400), sq)])
    rows = weld_estimate(solve(f))
    assert len(rows) == 1 and rows[0][1] == pytest.approx(8 * 25.4)
    # 90 deg miter: 2 x (2 in) + 2 x (2 in x sqrt 2), counted once
    f = Frame([Member("A", (0, 0, 0), (1000, 0, 0), sq), Member("B", (1000, 0, 0), (1000, 500, 0), sq)])
    rows = weld_estimate(solve(f))
    assert len(rows) == 1 and rows[0][1] == pytest.approx((4 + 4 * math.sqrt(2)) * 25.4)
    assert rows[0][4] == pytest.approx(rows[0][1] / 25.4 / 3)


def test_report_pdf(tmp_path):
    from framefab_core.sample import sample_frame
    from framefab_core import checkreport
    from pypdf import PdfReader
    c = run(solve(sample_frame()), Loads(payload_kg=300, payload_members=["M01", "M03"], side_push_pct=2.5))
    p = tmp_path / "c.pdf"
    checkreport.build(c, str(p), "Sample")
    t = "".join(x.extract_text() for x in PdfReader(str(p)).pages)
    assert "PASSES" in t and "ksi" in t and "MPa" in t and "EN 1993-1-1" in t and "mill certificate" in t
