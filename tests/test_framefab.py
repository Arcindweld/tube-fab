import csv, io, math, os, sys, json, random
import pytest
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "FrameFab"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from framefab_core.frame import Frame, Member, Settings, solve, corner_key
from framefab_core.profiles import default_profiles, KG_M_PER_LB_FT, Profile
from framefab_core import outputs as O
from framefab_core.sample import sample_frame

SQ, W2 = "rt-2x2x0.12in", 50.8


def fr(*ms, **s):
    return Frame([Member(n, a, b, *r) for n, a, b, *r in ms], Settings(**s))


def test_shared_copies_are_current():
    import sync_shared
    assert sync_shared.main(check=True) == []


def test_section_areas_against_nominal_weights():
    lib = default_profiles()
    for p in lib.values():
        assert p.area > 0
        if p.lb_ft:             # drawn without fillets: within 6 % of the nominal weight
            assert p.area * 7.85e-3 == pytest.approx(p.lb_ft * KG_M_PER_LB_FT, rel=.06), p.name
    # 2 x 2 x .120 tube is listed at 2.94-3.07 lb/ft; sch 40 2 in pipe at 3.66; L2x2x1/4 at 3.19
    lb = lambda i: lib[i].kg_per_m(7.85) / KG_M_PER_LB_FT
    assert 2.9 < lb(SQ) < 3.1
    assert lb("ro-2.375x0.154in") == pytest.approx(3.66, abs=.02)
    assert lb("L2x2x0.25") == pytest.approx(3.19, abs=.05)


def test_corner_rules_hand_numbers():
    a, b = ("A", (0, 0, 0), (1000, 0, 0), SQ), ("B", (1000, 0, 0), (1000, 500, 0), SQ)
    s = solve(fr(a, b))
    assert s.saw_length("A") == pytest.approx(1025.4) and min(s.lengths("A")) == pytest.approx(974.6)
    assert s.ends["A", "B"].angle_deg(s.geo["A"].d) == pytest.approx(45)
    f = fr(a, b); f.corners[corner_key("B", "A")] = "butt1"
    s = solve(f)
    assert (s.saw_length("A"), s.saw_length("B")) == (pytest.approx(1025.4), pytest.approx(474.6))
    f.corners[corner_key("A", "B")] = "butt2"
    s = solve(f)
    assert (s.saw_length("A"), s.saw_length("B")) == (pytest.approx(974.6), pytest.approx(525.4))
    # 60 deg included corner: 30 deg off the member = 60 deg off square cut
    c = ("B", (1000, 0, 0), (1000 - 500 * math.cos(math.pi / 3), 500 * math.sin(math.pi / 3), 0), SQ)
    s = solve(fr(a, c))
    assert s.ends["A", "B"].angle_deg(s.geo["A"].d) == pytest.approx(60)
    assert s.saw_length("A") == pytest.approx(1000 + 25.4 * math.tan(math.radians(60)))


def test_weld_gap():
    a, b = ("A", (0, 0, 0), (1000, 0, 0), SQ), ("B", (500, 0, 0), (500, 400, 0), SQ)
    assert solve(fr(a, b, weld_gap_mm=2)).saw_length("B") == pytest.approx(400 - 25.4 - 2)
    m = ("B", (1000, 0, 0), (1000, 500, 0), SQ)
    f0, f2 = solve(fr(a, m)), solve(fr(a, m, weld_gap_mm=2))
    n = f0.ends["A", "B"].normal
    d = (f0.ends["A", "B"].point - f2.ends["A", "B"].point).dot(n)
    assert d == pytest.approx(1)               # half the gap from each side


def test_round_cope_matches_cylinder():
    s = solve(fr(("H", (-300, 0, 0), (300, 0, 0), "ro-2x0.12in"), ("B", (0, 0, 0), (0, 0, 300), "ro-1x0.12in")))
    e = s.ends["B", "A"]
    assert e.kind == "cope"
    R, r = 25.4, 12.7
    for (x, y), v in zip(s.geo["B"].prof.vertices(), e.s):
        across = (s.geo["B"].u * x + s.geo["B"].v * y).y        # offset from the host axis
        assert v == pytest.approx(-math.sqrt(R * R - across * across), abs=1e-6)


def test_rect_on_rect_never_overlaps_and_touches():
    """Random T joints: sampled branch corners lie on or outside the host, and one touches."""
    rnd = random.Random(7)
    for _ in range(200):
        d = [rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(.5, 1)]
        k = 400 / math.sqrt(sum(x * x for x in d))
        f = Frame([Member("H", (-900, 0, 0), (900, 0, 0), "rt-2x4x0.12in", rot_deg=rnd.uniform(0, 90)),
                   Member("B", (0, 0, 0), tuple(x * k for x in d), "rt-1x1x0.12in", rot_deg=rnd.uniform(0, 90))])
        s = solve(f)
        h, g, e = s.geo["H"], s.geo["B"], s.ends["B", "A"]
        out = []
        for r, v in zip(g.section_points(), e.s):
            q = g.a0 + r - g.d * v
            out.append(max(abs(q.dot(h.u)) - h.prof.w / 2, abs(q.dot(h.v)) - h.prof.h / 2))
        if any(i.code in ("COPE_MISS", "OVERHANG", "SHALLOW") for i in s.issues):
            continue
        assert min(out) > -1e-6 and min(out) < 1e-6


def test_plane_volume_matches_integration():
    s = solve(fr(("A", (0, 0, 0), (300, 0, 0), "L3x2x0.25"), ("B", (300, 0, 0), (420, 160, 0), "L3x2x0.25")))
    g, e = s.geo["A"], s.ends["A", "B"]
    p, n, tot, N = g.prof, 0, 0.0, 400
    for i in range(N):
        for j in range(N):
            x, y = (i + .5) / N * p.w, (j + .5) / N * p.h
            if x < p.t or y < p.t:
                r = g.u * (x - p.w / 2) + g.v * (y - p.h / 2)
                tot += 300 + (e.point - (g.a1 + r)).dot(e.normal) / g.d.dot(e.normal)
                n += 1
    assert s.volume("A") == pytest.approx(tot / n * p.area, rel=2e-3)


def test_sample_groups_and_outputs(tmp_path):
    f = sample_frame()
    s = solve(f)
    assert not [i for i in s.issues if i.severity == "error"]
    groups = {tuple(p.members) for p in s.pieces}
    assert ("M05", "M06", "M07", "M08") in groups and ("M12", "M13") in groups and ("M01", "M03") in groups
    out = O.export_all(s, str(tmp_path))
    rows = list(csv.DictReader(open(out["cut_csv"], encoding="utf-8")))
    assert sum(int(r["Qty"]) for r in rows) == len(f.members)
    leg = next(r for r in rows if "M05" in r["Members"])
    assert leg["Length_in"] == "33.000" and leg["Length_nearest_16th"] == '33"'
    import ezdxf
    for u, k in (("in", 1), ("mm", 25.4)):
        d = ezdxf.readfile(out[f"caps_{u}"])
        e = d.modelspace().query("POLYLINE")[0]
        xs = [v.dxf.location[0] for v in e.vertices]
        assert max(xs) - min(xs) == pytest.approx(1.875 * k, abs=1e-3)
    from pypdf import PdfReader
    t = "".join(p.extract_text() for p in PdfReader(out["pdf"]).pages)
    assert "Cut list" in t and "in (" in t and "mm" in t
    g = Frame.from_dict(json.load(open(out["project"], encoding="utf-8")))
    assert [p.members for p in solve(g).pieces] == [p.members for p in s.pieces]


def test_stock_plan_holds_every_piece_once():
    s = solve(sample_frame())
    sticks, left = s.stock_plan()
    assert not left and sum(len(x.parts) for x in sticks) == 15
    for x in sticks:
        end = 0
        for _, a, L in x.parts:
            assert a >= end; end = a + L
        assert end <= x.length_mm


def test_mirror_image_pieces():
    """An unequal angle mitred left- and right-hand is two items; a square tube is one."""
    def pair(sec):
        return fr(("A", (0, 0, 0), (300, 0, 0), sec), ("B", (300, 0, 0), (300, 300, 0), sec),
                  ("C", (0, 0, 900), (300, 0, 900), sec), ("D", (300, 0, 900), (300, -300, 900), sec))
    items = lambda f: [p.members for p in solve(f).pieces]
    assert ["A", "C"] in [g[:2] if g[:2] == ["A", "C"] else g for g in [[m for m in g if m in "AC"] for g in items(pair(SQ))]]
    assert all(not {"A", "C"} <= set(g) for g in items(pair("L3x2x0.25")))


def test_problems_are_reported():
    codes = lambda f: {i.code for i in solve(f).issues}
    assert "CROSSING" in codes(fr(("A", (0, 0, 0), (900, 900, 0), SQ), ("B", (0, 900, 0), (900, 0, 0), SQ)))
    assert "MITER_SIZE" in codes(fr(("A", (0, 0, 0), (900, 0, 0), SQ), ("B", (900, 0, 0), (900, 500, 0), "rt-3x3x0.12in")))
    assert "STOCK" in codes(fr(("A", (0, 0, 0), (7000, 0, 0), SQ)))
    assert "OVERHANG" in codes(fr(("A", (0, 0, 0), (900, 0, 0), "rt-1x1x0.12in"), ("B", (400, 0, 0), (400, 500, 0), "rt-3x3x0.12in")))
    for bad in (fr(("A", (0, 0, 0), (0, 0, 0), SQ)), fr(("A", (0, 0, 0), (9, 0, 0), "nope")), Frame()):
        with pytest.raises(ValueError):
            solve(bad)
    with pytest.raises(ValueError):
        Profile("x", "x", "x", "rect", 10, 10, 6)


def test_fusion_layer_loads_and_registers(monkeypatch):
    from test_fusion_smoke import make_adsk
    import importlib
    adsk = make_adsk()
    for n, m in (("adsk", adsk), ("adsk.core", adsk.core), ("adsk.fusion", adsk.fusion)):
        monkeypatch.setitem(sys.modules, n, m)
    monkeypatch.setattr(sys, "path", [os.path.abspath(ROOT)] + [p for p in sys.path if os.path.basename(os.path.abspath(p)) != "FrameFab"])
    for m in [k for k in sys.modules if k.split(".")[0] == "FrameFab"]:
        monkeypatch.delitem(sys.modules, m)
    entry = importlib.import_module("FrameFab.FrameFab")
    from FrameFab.framefab_fusion import commands, model
    entry.run(None)
    assert len(commands.HANDLERS) == len(commands.COMMANDS) == 9
    entry.stop(None)
    assert commands.HANDLERS == []
    # every outline coordinate of every section has a parametric expression that evaluates back to it
    from FrameFab.framefab_core.profiles import default_profiles as dp
    monkeypatch.setattr(model, "_param", lambda name, expr, unit, c: name)
    for p in dp().values():
        sec = model.Section(p)
        env = {sec.n[k]: v for k, v in (("W", p.w), ("H", p.h), ("T", p.t), ("TF", p.tf)) if k in sec.n}
        if p.kind == "round":
            continue
        for x, y in p.vertices():
            assert eval(sec.expr("x", x), {}, env) == pytest.approx(abs(x))
            assert eval(sec.expr("y", y), {}, env) == pytest.approx(abs(y))


def test_cope_remembers_host_reach():
    """An end landing along one member and at another's end keeps how far that end is taken."""
    f = fr(("H", (-300, 0, 0), (300, 0, 0), "ro-2x0.12in"), ("V", (0, 0, 0), (0, 0, 300), "ro-2x0.12in"),
           ("B", (0, 0, 0), (0, 300, 300), "ro-1x0.12in"))
    e = solve(f).ends["B", "A"]
    assert e.kind == "cope" and ("V", "A") in e.hosts and e.back == 0.0
