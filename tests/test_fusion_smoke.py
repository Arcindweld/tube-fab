"""Smoke test of the Fusion layer against a mocked `adsk` API: imports,
command registration, and the centreline path that build_tube draws
(lines/arcs must connect end-to-end and match the core geometry)."""
import sys, types, math, json
from unittest import mock
import pytest


class P3:
    def __init__(self, x, y, z): self.x, self.y, self.z = x, y, z
    def transformBy(self, m): pass


def make_adsk():
    adsk = types.ModuleType("adsk"); core = mock.MagicMock(); fusion = mock.MagicMock()
    core.Point3D.create = lambda x, y, z: P3(x, y, z)
    class Handler:          # event handler base classes must be real classes
        def __init__(self): pass
    core.CommandCreatedEventHandler = Handler
    core.CommandEventHandler = Handler
    core.InputChangedEventHandler = Handler
    core.KeyboardEventHandler = Handler
    core.HTMLEventHandler = Handler
    core.CustomEventHandler = Handler
    for n in ("SketchLine", "SketchPoint", "ConstructionPoint", "BRepVertex", "BRepEdge"):
        setattr(fusion, n, type(n, (), {}))
    adsk.core, adsk.fusion = core, fusion
    return adsk


@pytest.fixture
def fake_adsk(monkeypatch):
    adsk = make_adsk()
    monkeypatch.setitem(sys.modules, "adsk", adsk)
    monkeypatch.setitem(sys.modules, "adsk.core", adsk.core)
    monkeypatch.setitem(sys.modules, "adsk.fusion", adsk.fusion)
    import os
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    monkeypatch.setattr(sys, "path", [root] + [p for p in sys.path
                                              if os.path.basename(os.path.abspath(p)) != "TubeFab"])
    for m in [k for k in sys.modules if k.startswith("TubeFab")]:
        del sys.modules[m]
    return adsk


def test_import_and_register(fake_adsk):
    import importlib
    entry = importlib.import_module("TubeFab.TubeFab")
    from TubeFab.tubefab_fusion import commands
    entry.run(None)
    from TubeFab.tubefab_fusion.commands_ext import EXT_COMMANDS
    assert len(commands.COMMANDS) + len(EXT_COMMANDS) == 26
    assert len(commands.HANDLERS) == 26 + 1           # + the auto-cage job event
    entry.stop(None)
    assert commands.HANDLERS == []


def test_build_tube_path_is_connected(fake_adsk):
    from TubeFab.tubefab_fusion import fusion_io as F
    from TubeFab.tubefab_core.dies import DieLibrary
    from TubeFab.tubefab_core.tube import Tube
    calls = []

    class SP:
        def __init__(self, p): self.worldGeometry = p

    class Curve:
        def __init__(self, a, b, mid=None):
            self.a, self.b, self.mid = a, b, mid
            self.startSketchPoint, self.endSketchPoint = SP(a), SP(b)

    def pt(x):
        return x.worldGeometry if isinstance(x, SP) else x

    sk = mock.MagicMock()
    sk.modelToSketchSpace = lambda p: p
    sk.sketchCurves.sketchLines.addByTwoPoints = lambda a, b: calls.append(("L", pt(a), pt(b))) or Curve(pt(a), pt(b))
    sk.sketchCurves.sketchArcs.addByThreePoints = lambda a, m, b: calls.append(("A", pt(a), pt(b), m)) or Curve(pt(a), pt(b), m)
    des = mock.MagicMock()
    occ = mock.MagicMock()
    des.rootComponent.occurrences.addNewComponent.return_value = occ
    occ.component.sketches.add.return_value = sk
    with mock.patch.object(F, "design", return_value=des):
        lib = DieLibrary()
        t = Tube("T1", [(0, 0, 0), (1000, 0, 0), (1000, 800, 300), (200, 900, 900)], 44.45, 3.05,
                 die_ids=["rd-1.750x6.0"])
        occ2, geom = F.build_tube(t, lib)
    # connectivity: each curve starts where the previous ended (cm)
    for c0, c1 in zip(calls, calls[1:]):
        e, s = c0[2], c1[1]
        assert math.dist((e.x, e.y, e.z), (s.x, s.y, s.z)) < 1e-9
    kinds = "".join(c[0] for c in calls)
    assert kinds == "LALAL"
    # arc midpoints lie at R from the bend centre
    for c, b in zip([c for c in calls if c[0] == "A"], geom.bends):
        m = c[3]
        d = math.dist((m.x * 10, m.y * 10, m.z * 10), b.center)
        assert d == pytest.approx(b.radius, abs=1e-6)
    pin = occ.component.features.pipeFeatures.createInput.return_value
    assert pin.sectionThickness is not None


def test_rules_commands_build_inputs(fake_adsk):
    """Run the rulebook command-created handlers against the mocked API."""
    from TubeFab.tubefab_fusion import commands_rules as CR
    from TubeFab.tubefab_fusion import fusion_io as F
    F._load_attr = lambda name, default: default
    args = mock.MagicMock()
    CR.rules_created(args)
    CR.roles_created(args)
    CR.report_created(args)
    from TubeFab.tubefab_core.rules import evaluate
    import sys as _s, os as _o
    _s.path.insert(0, _o.path.dirname(__file__))
    from sample_cage import cage_project
    rep = evaluate(cage_project())
    html = CR.report_html(rep)
    assert "NOT COMPLIANT" in html and "253-8.3.3" in html


def test_autocage_job_runs_off_the_main_thread(fake_adsk, monkeypatch):
    """The solve runs on a worker thread; only the custom-event handler (main thread)
    builds tubes.  The fake app delivers fired events through a list we drain here."""
    import threading
    from TubeFab.tubefab_fusion import commands_cagegen as C
    fired = []
    app = fake_adsk.core.Application.get.return_value
    app.fireCustomEvent.side_effect = lambda *a: fired.append(threading.current_thread().name)
    C.start_jobs()
    built, threads = [], []

    class Res:
        tubes = []; order = []; rules = {}; log = []; report = None

    def fake_generate(pts, lib, o):
        threads.append(threading.current_thread().name)
        o.progress("Structural check, pass 1")
        return Res()
    monkeypatch.setattr(C, "generate", fake_generate)
    monkeypatch.setattr(C, "load_lib", lambda: None)
    monkeypatch.setattr(C.F, "tube_occurrences", lambda: [])
    monkeypatch.setattr(C.F, "_load_attr", lambda *a: [])
    monkeypatch.setattr(C, "_build", lambda *a: built.append(threading.current_thread().name))
    monkeypatch.setattr(C, "show_rule_graphics", lambda *a: None)
    monkeypatch.setattr(C, "_show_summary", lambda *a: None)
    C._start_job([(0, 0, 0)] * 600, C.CageOptions(), True)
    C.JOB["thread"].join(5)
    assert threads == ["TubeFabAutoCage"] and fired          # solve ran on the worker
    C._pump()                                                 # the event handler, main thread
    assert built == [threading.current_thread().name]
    assert C.JOB == {}                                        # progress closed, job cleared
    C.stop_jobs()


class _In:
    """Minimal command-inputs stand-in: dropdowns, bools and angle values by id."""
    def __init__(self, **kw):
        self.items = {}
        for k, v in kw.items():
            it = types.SimpleNamespace()
            if isinstance(v, str):
                it.selectedItem = types.SimpleNamespace(name=v)
            else:
                it.value = v
            self.items[k] = it

    def itemById(self, k):
        return self.items.get(k)


def test_addin_scan_frame_auto_orients_and_trims(fake_adsk):
    """The add-in reads the scan with the same auto orient as the standalone app: a Y-up scan
    comes out level with the right front; Flip and the Turn/Tip/Roll trims act on top."""
    import math as m
    from TubeFab.tubefab_fusion import commands_cagegen as C
    sys.path.insert(0, __import__("os").path.dirname(__file__))
    from synthetic_cabin import cabin_points
    pts = [(x, z, -y) for x, y, z in cabin_points(25.0)]          # Z-up cabin saved Y-up
    cache = {"key": 1}
    up, fwd, _ = C.scan_frame(_In(up=C.AUTO_UP, fwd=C.AUTO_FWD, flip=False, turn=0.0, tip=0.0, roll=0.0), pts, cache)
    assert max(abs(a - b) for a, b in zip(up, (0, 1, 0))) < 1e-3
    assert max(abs(a - b) for a, b in zip(fwd, (0, 0, -1))) < 1e-3
    up2, fwd2, _ = C.scan_frame(_In(up=C.AUTO_UP, fwd=C.AUTO_FWD, flip=True, turn=0.0, tip=0.0,
                                    roll=m.radians(2.0)), pts, cache)
    assert max(abs(a + b) for a, b in zip(fwd2, fwd)) < 1e-6                    # flipped
    assert abs(m.degrees(m.acos(sum(a * b for a, b in zip(up, up2)))) - 2.0) < 1e-6   # rolled 2 deg
    up3, fwd3, _ = C.scan_frame(_In(up="+Z", fwd=C.AUTO_FWD, flip=False, turn=0.0, tip=0.0, roll=0.0), pts, cache)
    assert up3 == (0.0, 0.0, 1.0)                                               # manual axis still works
    ext = C.frame_extent(pts, up, fwd)
    assert abs(ext["L"] - 3000) < 40 and abs(ext["W"] - 1440) < 40 and abs(ext["H"] - 1180) < 40
