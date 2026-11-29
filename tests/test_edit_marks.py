import math, random
import pytest
from tubefab_core.dies import DieLibrary
from tubefab_core.tube import Tube, TubeGeometry
from tubefab_core import edit as E
from tubefab_core import marks as MK
from tubefab_core.project import solve, Project, Settings
from tubefab_core.vec import V3
from tubefab_core.units import mm
from sample_frame import sample_project


def lib():
    return DieLibrary()


def test_point_at_cl_through_bend():
    g = TubeGeometry(Tube("T", [(0, 0, 0), (500, 0, 0), (500, 500, 0)], mm(1.75), mm(.12),
                          ["rd-1.750x6.0"]), lib())
    b = g.bends[0]
    p, d = E.point_at_cl(g, b.cl_start + b.arc_cl / 2)
    assert (p - b.center).norm() == pytest.approx(b.radius)
    assert d.dot(V3(1, 1, 0).unit()) == pytest.approx(1.0)
    assert (E.point_at_cl(g, 1e9)[0] - V3(500, 500, 0)).norm() < 1e-9


def test_mirror_and_refresh():
    t = Tube("L", [(0, 100, 0), (0, 300, 400)], 38.1, 3.05, ["rd-1.500x5.5"])
    m = E.mirror_tube(t, "R", "XZ")
    assert m.points[1] == V3(0, -300, 400)
    t.points[1] = V3(10, 310, 400)
    E.refresh_mirror(t, m)
    assert m.points[1] == V3(10, -310, 400)


def test_closed_hoop():
    t = Tube("H", [(0, 0, 0), (1000, 0, 0), (1000, 800, 0), (0, 800, 0)], mm(1.75), mm(.12),
             ["rd-1.750x6.0"], closed=True)
    g = TubeGeometry(t, lib())
    assert len(g.bends) == 4
    assert (g.apex[0] - g.apex[-1]).norm() < 1e-9            # seam
    assert g.cl_length == pytest.approx(2 * 1000 + 2 * 800 - 8 * g.bends[0].tangent + 4 * g.bends[0].arc_cl)


def test_split_crossings_and_project():
    lb = lib()
    a = Tube("A", [(-500, 0, 0), (500, 0, 0)], 38.1, 3.05, ["rd-1.500x5.5"])
    b = Tube("B", [(0, -500, 0), (0, 500, 0)], 38.1, 3.05, ["rd-1.500x5.5"])
    sol = solve(Project(tubes=[a, b], lib=lb, assembly_order=["A", "B"]))
    assert set(sol.geoms) == {"A", "Ba", "Bb"}
    assert sol.results["Ba"].cut_b.hosts == ["A"] and sol.results["Bb"].cut_a.hosts == ["A"]


def test_groups_do_not_cope_each_other():
    proj = sample_project()
    proj.assembly_order = ["MH", "RL+RR", "DG", "XB"]
    sol = solve(proj)
    assert sol.results["RL"].step == sol.results["RR"].step == 2


def test_joint_override_square():
    proj = sample_project()
    proj.joint_overrides = [{"tube": "DG", "end": "A", "kind": "square"}]
    sol = solve(proj)
    assert sol.results["DG"].cut_a.kind == "square"


def test_hosted_brace_slides_along_host():
    proj = sample_project()
    mh = solve(proj).geoms["MH"]
    rl = next(t for t in proj.tubes if t.id == "RL")
    st, d = E.host_station(mh, rl.points[0])
    assert d < 1e-6
    rl.hosted = {"A": {"host": "MH", "station": st + 100.0}}
    sol = solve(proj)
    p = sol.geoms["RL"].apex[0]
    assert (p - E.point_at_cl(mh, st + 100.0)[0]).norm() < 1e-9
    assert sol.results["RL"].cut_a.hosts == ["MH"]


def test_apex_from_segments_roundtrip():
    g = TubeGeometry(Tube("T", [(0, 0, 0), (600, 0, 0), (700, 400, 100), (300, 700, 500)],
                          mm(1.5), mm(.12), ["rd-1.500x5.5"]), lib())
    segs = [(s.p0, s.p1) for s in g.straights]
    random.seed(1); random.shuffle(segs)
    segs = [(b, a) if i % 2 else (a, b) for i, (a, b) in enumerate(segs)]
    pts, radii = E.apex_from_segments(segs)
    if (pts[0] - g.apex[0]).norm() > 1:
        pts = list(reversed(pts)); radii = list(reversed(radii))
    for a, b in zip(pts, g.apex):
        assert (a - b).norm() < 1e-6
    for r in radii:
        assert r == pytest.approx(mm(5.5), abs=1e-6)


def test_fits():
    random.seed(2)
    c, R = V3(10, -20, 30), 12.7
    pts = []
    for _ in range(300):
        v = V3(random.gauss(0, 1), random.gauss(0, 1), random.gauss(0, 1)).unit()
        if v.z < -0.3:
            continue                     # partial cap, like a scanned ball on a base
        pts.append(c + v * (R + random.gauss(0, 0.02)))
    ctr, r, rms = E.fit_sphere(pts)
    assert (ctr - c).norm() < 0.02 and r == pytest.approx(R, abs=0.02)
    n = V3(1, 2, 3).unit(); u = V3(0, -3, 2).unit(); w = n.cross(u)
    ring = [c + (u * math.cos(t) + w * math.sin(t)) * 22.225 for t in [i * 0.1 for i in range(40)]]
    ctr2, r2, n2, rms2 = E.fit_circle_3d(ring)
    assert (ctr2 - c).norm() < 1e-6 and r2 == pytest.approx(22.225) and abs(abs(n2.dot(n)) - 1) < 1e-9


def test_surface_points_and_landing_3d():
    sol = solve(sample_project())
    mh = sol.results["MH"]
    g = mh.geom
    for st in (10.0, mh.blank_mm / 2, mh.blank_mm - 10):
        for th in (0.0, 1.0, 4.0):
            p = MK.surface_point(mh, st, th)
            assert g.locate(p)["dist"] == pytest.approx(g.tube.od_mm / 2, abs=1e-6)
    # theta 0 on the first leg = outside of bend 1 (-X side of the hoop)
    p0 = MK.surface_point(mh, 50.0, 0.0)
    assert p0.x == pytest.approx(mm(-20) - g.tube.od_mm / 2)
    # landing outline of RL on MH maps back onto the cope contact line
    L = next(L for L in mh.landings if L["branch"] == "RL")
    for st, th in L["outline"]:
        P = MK.surface_point(mh, st, th)
        rl = sol.geoms["RL"]
        d = rl.locate(P)["dist"]
        assert d == pytest.approx(rl.tube.od_mm / 2, abs=0.05)
    m3 = MK.marks_3d(mh)
    assert m3["outline"] and m3["bend"] and m3["id"]


def test_solve_with_v3_points_and_deepcopy():
    import copy, pickle
    v = V3(1, 2, 3)
    assert copy.deepcopy(v) == v and pickle.loads(pickle.dumps(v)) == v
    proj = sample_project()
    for t in proj.tubes:
        t.points = [V3(*p) for p in t.points]
    sol = solve(proj)
    assert len(sol.results) == 5


def test_hosted_chain_resolves_in_one_solve():
    proj = sample_project()
    s0 = solve(proj)
    by = {t.id: t for t in proj.tubes}
    st_rl, _ = E.host_station(s0.geoms["MH"], s0.geoms["RL"].end_point("A"))
    st_xb, _ = E.host_station(s0.geoms["RL"], s0.geoms["XB"].end_point("A"))
    by["RL"].hosted = {"A": {"host": "MH", "station": st_rl + 100}}
    by["XB"].hosted = {"A": {"host": "RL", "station": st_xb}}
    s1 = solve(proj)
    assert s1.geoms["RL"].locate(s1.geoms["XB"].end_point("A"))["dist"] < 1e-6
    assert (s1.geoms["XB"].end_point("A") - s0.geoms["XB"].end_point("A")).norm() > 1.0
