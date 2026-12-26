import math, random
import pytest
from sample_frame import sample_project
from tubefab_core import benddata as BD, weldest as W
from tubefab_core.dies import Die, DieLibrary
from tubefab_core.project import Project, solve
from tubefab_core.tube import Tube, TubeGeometry


def lib(clr=100.0, od=40.0, **k):
    return DieLibrary([Die("d", "d", od, clr, clamp_len_mm=0, **k)], "d")


def dists(p):
    """All pair distances + handedness: equal means same shape, not mirrored."""
    d = [(a - b).norm() for i, a in enumerate(p) for b in p[:i]]
    vol = [(p[i+1]-p[i]).cross(p[i+2]-p[i+1]).dot(p[i+3]-p[i+2]) for i in range(len(p)-3)]
    return d, vol


def test_lra_hand_calc():
    # 90 deg, 100 CLR: apex at 200+100, end 100+300 up
    t, = BD.parse("L,R,A\n200,0,90\n300,,", units="mm", default_clr_mm=100)
    assert [tuple(round(v, 6) for v in p) for p in t.points] == [(0, 0, 0), (300, 0, 0), (300, 400, 0)]
    # +90 about +Y (A->B) turns the next inside (-X) toward +Z
    t, = BD.parse("L,R,A\n200,0,90\n300,90,90\n50,0,0", units="mm", default_clr_mm=100)
    assert tuple(round(v, 6) for v in t.points[-1]) == (300, 500, 150)
    t, = BD.parse("L,R,A\n200,0,90\n300,90,90\n50,0,0", units="mm", default_clr_mm=100, flip_rotation=True)
    assert tuple(round(v, 6) for v in t.points[-1]) == (300, 500, -150)


def test_lra_round_trip_random():
    rnd = random.Random(4)
    for _ in range(60):
        rows = [(rnd.uniform(5, 400), rnd.uniform(-179, 179), rnd.uniform(3, 165)) for _ in range(5)]
        txt = "L_mm,R,A\n" + "\n".join("%r,%r,%r" % r for r in rows) + "\n77,0,0"
        t, = BD.parse(txt, default_clr_mm=100)
        got = BD.lra_rows(TubeGeometry(Tube("t", t.points, 40, 2), lib()))
        for i, (a, b) in enumerate(zip(rows, got)):
            assert a[0] == pytest.approx(b[0], abs=1e-6) and a[2] == pytest.approx(b[2], abs=1e-6)
            if i:
                assert a[1] == pytest.approx(b[1], abs=1e-5)
        assert got[-1][0] == pytest.approx(77)


def test_exported_csv_reads_back():
    sol = solve(sample_project())
    xyz = {t.name: t for t in BD.parse(BD.xyz_csv(sol))}
    lra = {t.name: t for t in BD.parse(BD.lra_csv(sol))}
    assert set(xyz) == set(lra) == set(sol.geoms)
    for tid, g in sol.geoms.items():
        assert max((a - b).norm() for a, b in zip(xyz[tid].points, g.apex)) < 1e-3
        for a, b in zip(dists(lra[tid].points)[0], dists(g.apex)[0]):
            assert a == pytest.approx(b, abs=0.01)


@pytest.mark.parametrize("txt,units", [
    ("0,0,0\n12 1/2,0,0\n12-1/2\",10,0", "in"),
    ("1\t0\t0\t0\n2\t12.5\t0\t0\n3\t12.5\t10\t0", "in"),
    ("0;0;0\n317,5;0;0\n317,5;254;0", "mm"),
    ("  0 0 0\n317.5 0 0\n317.5 254 0", "mm")])
def test_formats(txt, units):
    t, = BD.parse(txt, "xyz", units)
    assert [round(v, 6) for v in t.points[-1]] == [317.5, 254, 0]


@pytest.mark.parametrize("txt,kw,msg", [
    ("1,2,3\n4,5,6", dict(units="mm"), "XYZ points or LRA"),
    ("X,Y,Z\n1,2,3\n4,5,6", {}, "units"),
    ("X,Y,Z\n1,,3\n4,5,6", dict(units="mm"), "line 2"),
    ("X,Y,Z\n1,abc,3\n4,5,6", dict(units="mm"), "line 2"),
    ("L,R,A\n10,0,90", dict(units="mm", default_clr_mm=50), "final row"),
    ("L,R,A\n10,0,90\n10,0,0", dict(units="mm"), "bend radius"),
    ("L,R,A\n10,0,0\n10,0,45\n5,0,0", dict(units="mm", default_clr_mm=50), "last row"),
    ("X,Y,Z\n1,2,3\n4,5,6", dict(units="mm", kind="lra"), "header"),
    ("", dict(units="mm"), "No bend data")])
def test_bad_input_is_explained(txt, kw, msg):
    with pytest.raises(ValueError, match=msg):
        BD.parse(txt, **kw)


def test_two_tubes_and_u_bend():
    a, b = BD.parse("X,Y,Z\n0,0,0\n1,0,0\n\n0,0,0\n0,2,0\n", units="in")
    assert b.points[1].y == pytest.approx(50.8)
    t, = BD.parse("L,R,A,CLR\n100,0,180,50\n100,,,", units="mm")
    assert tuple(round(v, 6) for v in t.points[-1]) == (0, 100, 0) and t.warnings


def tubes(*ts, **die):
    return solve(Project(tubes=[Tube(n, p, od, w, die_ids=["d"]) for n, p, od, w in ts], lib=lib(**die)))


def test_weld_lengths():
    # equal-OD 90 deg tee: numeric integral of the saddle curve z = r|cos|... on the OD
    sol = tubes(("H", [(-300, 0, 0), (300, 0, 0)], 40, 2), ("B", [(0, 0, 0), (0, 0, 300)], 20, 0.01))
    e = W.estimate(sol)
    w, = e.welds
    n, R, r = 200000, 20.0, 10.0
    f = lambda t: (r * math.cos(t), r * math.sin(t), math.sqrt(R * R - (r * math.sin(t)) ** 2))
    ref = sum(math.dist(f(2 * math.pi * i / n), f(2 * math.pi * (i + 1) / n)) for i in range(n))
    assert w.kind == "fillet" and w.length_mm == pytest.approx(ref, rel=2e-3)
    # 90 deg corner: a 45 deg ellipse, counted once
    sol = tubes(("A", [(0, 0, 0), (300, 0, 0)], 40, 2), ("B", [(300, 0, 0), (300, 300, 0)], 40, 2))
    w, = W.estimate(sol).welds
    a, b = 20 * math.sqrt(2), 20
    ell = sum(math.dist((a * math.cos(t), b * math.sin(t)), (a * math.cos(u), b * math.sin(u)))
              for t, u in ((2 * math.pi * i / 5000, 2 * math.pi * (i + 1) / 5000) for i in range(5000)))
    assert w.kind == "butt" and w.length_mm == pytest.approx(ell, rel=1e-3)
    # in line: one butt seam
    sol = tubes(("A", [(0, 0, 0), (300, 0, 0)], 40, 2), ("B", [(300, 0, 0), (600, 0, 0)], 40, 2))
    w, = W.estimate(sol).welds
    assert w.length_mm == pytest.approx(math.pi * 40, rel=1e-4)


def test_weld_mandrel_seams_and_open_ends():
    p = [(0, 0, 0), (300, 0, 0), (300, 300, 0)]
    e = W.estimate(tubes(("A", p, 40, 2), kind="mandrel", elbow_leg_mm=25))
    assert len(e.welds) == 2 and sum("open" in n for n in e.notes) == 2
    e = W.estimate(tubes(("A", p, 40, 2), kind="mandrel", elbow_leg_mm=200))   # legs reach both ends
    assert e.welds == []


def test_weld_cost_and_settings():
    p = sample_project()
    p.settings.weld = W.WeldSettings(rate_per_h=100).to_dict()
    p = Project.from_json(p.to_json())
    e = W.estimate(solve(p))
    assert len(e.welds) == 6      # DG and XB both ends, each brace one end (the other is on the floor)
    assert e.cost["labour"] == pytest.approx(e.total("total_min") / 60 * 100)
    w = e.welds[0]
    assert w.arc_min == pytest.approx(w.length_mm / 25.4 / 3)
    assert w.filler_kg == pytest.approx(0.6 * w.wall_mm ** 2 * w.length_mm * 7.85e-6 / 0.9, rel=0.01)
    with pytest.raises(ValueError):
        W.estimate(solve(p), W.WeldSettings(travel_ipm=0))


def test_cli_bends(tmp_path):
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import tubefab_cli
    f = tmp_path / "t.csv"; f.write_text("L,R,A\n10,0,90\n12,90,45\n8,0,0\n")
    tubefab_cli.main(["bends", str(f), "--units", "in", "--od", "1.75", "--wall", ".12", "--clr", "6",
                      "-o", str(tmp_path / "o")])
    assert (tmp_path / "o" / "t_weld_estimate.pdf").exists() and (tmp_path / "o" / "t_bends_lra.csv").exists()


def test_header_letters_beat_synonyms():
    # a "Bend" column holding the bend number must not be read as the angle
    t, = BD.parse("Bend,L,R,A\n1,200,0,90\n2,300,,", units="mm", default_clr_mm=100)
    assert [tuple(round(v, 6) for v in p) for p in t.points] == [(0, 0, 0), (300, 0, 0), (300, 400, 0)]
    t, = BD.parse("Angle,L,R,A\n999,200,0,90\n0,300,,", units="mm", default_clr_mm=100)
    assert t.points[-1].y == pytest.approx(400)
    t, = BD.parse("L_in,L_mm,R,A\n7.874,200,0,90\n11.811,300,,", default_clr_mm=100)
    assert t.points[-1].y == pytest.approx(400)
