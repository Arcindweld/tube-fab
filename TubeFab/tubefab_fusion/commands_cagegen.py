"""Auto Cage: generate a rulebook / purpose-specific base cage that fits a scan.

One dialog: pick the scan, choose what the car is for, click near the B-pillar,
tick Preview to see the tubes, OK to build.  Everything runs locally in the
add-in (no internet, no AI service)."""
import json
import math
import queue
import threading
import time
import traceback

import adsk.core
import adsk.fusion

from . import fusion_io as F
from . import fusion_ext as X
from .commands import ui, load_lib, _hook, _len, _mm, _dropdown, _sel, HANDLERS
from .commands_rules import (AXES, _ax_name, _default_frame, load_rules, save_rules, show_rule_graphics,
                             report_html)
from ..tubefab_core.vec import V3, v3
from ..tubefab_core.cagegen import generate, CageOptions, PURPOSES
from ..tubefab_core.rules.roles import sample_cl
from ..tubefab_core.tube import TubeGeometry

CM = 0.1
LEVELS = {"Roll bar (main hoop, backstays, diagonal, harness bar)": "rollbar",
          "Cage (front hoop, roof rails, door bars)": "cage",
          "Full cage (every recommended bar)": "full"}
MATS = ["Auto (per rulebook)", "DOM 1020", "4130 chromoly", "E355", "Docol R8"]
_PREV = []
AUTO_ATTR = "autocage"


def scan_points(entities, max_points=1500000):
    """World points (mm) from mesh bodies or B-Rep bodies (tessellated)."""
    out = []
    for ent in entities:
        mesh = None
        if isinstance(ent, adsk.fusion.MeshBody):
            mesh = ent.displayMesh if ent.displayMesh else ent.mesh
        elif isinstance(ent, adsk.fusion.BRepBody):
            calc = ent.meshManager.createMeshCalculator()
            calc.setQuality(adsk.fusion.TriangleMeshQualityOptions.NormalQualityTriangleMesh)
            mesh = calc.calculate()
        if mesh is None:
            continue
        c = mesh.nodeCoordinatesAsDouble
        m = None
        try:
            occ = ent.assemblyContext
            if occ is not None:
                m = occ.transform2
        except Exception:
            m = None
        step = 3 * max(1, len(c) // 3 // max_points + 1)
        for i in range(0, len(c) - 2, step):
            x, y, z = c[i] / CM, c[i + 1] / CM, c[i + 2] / CM
            if m is not None:
                p = adsk.core.Point3D.create(c[i], c[i + 1], c[i + 2]); p.transformBy(m)
                x, y, z = p.x / CM, p.y / CM, p.z / CM
            out.append((x, y, z))
    return out


def _pt_sel(inp, id_, name, tip, lo, hi):
    """Point pick: a sketch / construction point or a vertex.  (Clicking the scan itself would
    deselect it from the Scan field, so the main hoop position has a drag arrow instead.)"""
    s = inp.addSelectionInput(id_, name, tip)
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        s.addSelectionFilter(f)
    s.setSelectionLimits(lo, hi)
    return s


def _points(inp, id_):
    s = inp.itemById(id_)
    out = []
    for i in range(s.selectionCount):
        sel = s.selection(i)
        try:
            out.append(list(F.world_point(sel.entity)))
        except Exception:
            p = sel.point                      # where the scan / face was clicked (cm)
            out.append([p.x / CM, p.y / CM, p.z / CM])
    return out


_OPACITY = {}


def _see_through(ents, on):
    """Make the scan see-through while the dialog is open so the tubes inside show."""
    for e in ents:
        try:
            if on:
                if e.entityToken not in _OPACITY:
                    _OPACITY[e.entityToken] = (e, e.opacity)
                e.opacity = 0.25
        except Exception:
            pass
    if not on:
        for tok, (e, op) in list(_OPACITY.items()):
            try:
                e.opacity = op
            except Exception:
                pass
        _OPACITY.clear()


def _auto_forward(pts, up):
    """Longest horizontal extent of the scan = the car's length (sign: keep +)."""
    best, name = -1, "+Y"
    for k, a in AXES.items():
        if k.startswith("-") or abs(sum(x * y for x, y in zip(a, up))) > 0.5:
            continue
        vals = [p[0] * a[0] + p[1] * a[1] + p[2] * a[2] for p in pts[::50]]
        ext = max(vals) - min(vals) if vals else 0
        if ext > best:
            best, name = ext, k
    return name


def clear_preview():
    for g in _PREV:
        try:
            g.deleteMe()
        except Exception:
            pass
    _PREV.clear()


def draw_preview(res, lib):
    clear_preview()
    root = F.design().rootComponent
    grp = root.customGraphicsGroups.add()
    _PREV.append(grp)
    for t in res.tubes:
        g = TubeGeometry(t, lib)
        coords = []
        for p in sample_cl(g, 15.0):
            coords += [p[0] * CM, p[1] * CM, p[2] * CM]
        cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(coords), [], True)
        gap = res.clearance.get(t.id, 99)
        col = (220, 30, 30) if gap < 0 else (0, 140, 255)
        cg.color = adsk.fusion.CustomGraphicsSolidColorEffect.create(adsk.core.Color.create(*col, 255))
        cg.weight = 4
    adsk.core.Application.get().activeViewport.refresh()


def _options(inp, pts, progress=None):
    r = load_rules()
    pid = PACK_OF[_sel(inp, "purpose")]
    wt = inp.itemById("wt").value
    wl = (wt * (2.2046226218 if _sel(inp, "wtu") == "kg" else 1.0)) if wt > 0 else None
    up = AXES[_sel(inp, "up")]
    fwd_sel = _sel(inp, "fwd")
    fwd = AXES[_auto_forward(pts, up)] if fwd_sel.startswith("auto") else AXES[fwd_sel]
    mp = _points(inp, "bpillar")
    st = inp.itemById("station")
    if not mp and st is not None and st.isVisible and STATION.get("origin") is not None:
        o = STATION["origin"]
        mp = [[o[0] + STATION["dir"][0] * st.value / CM, o[1] + STATION["dir"][1] * st.value / CM,
               o[2] + STATION["dir"][2] * st.value / CM]]
    hp = _points(inp, "helmet")
    sp = _points(inp, "shoulder")
    mat = _sel(inp, "mat")
    return CageOptions(
        pack=pid, level=LEVELS[_sel(inp, "level")], weight_lb=wl, gap_mm=_mm(inp, "gap"), up=up, forward=fwd,
        driver_side=_sel(inp, "drv"), main_point=mp[0] if mp else None,
        helmets=hp or [h["center"] for h in r.get("helmets", [])], shoulder_point=sp[0] if sp else
        r.get("shoulder_point"), seats=inp.itemById("seats").value,
        material=None if mat.startswith("Auto") else mat, structural=inp.itemById("struct").value,
        stock="mm" if _sel(inp, "stock").startswith("metric") else "in",
        station_offset_mm=_mm(inp, "nudge"), progress=progress)


PACK_OF = {v: k for k, v in PURPOSES.items()}
STATION = {}          # drag-arrow origin / direction for the main hoop position


def autocage_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    r = load_rules()
    inp.addTextBoxCommandInput("help", "", "<b>1</b> Pick the scan &nbsp; <b>2</b> Choose what the car is for "
                               "&nbsp; <b>3</b> Drag the arrow to the B-pillar (behind the seat) &nbsp; "
                               "<b>4</b> Tick Preview &nbsp; <b>5</b> OK builds, sizes and checks the cage.", 3, True)
    s = inp.addSelectionInput("scan", "Scan", "Mesh or solid bodies of the car interior")
    s.addSelectionFilter("MeshBodies"); s.addSelectionFilter("Bodies")
    s.setSelectionLimits(1, 0)
    labels = list(PURPOSES.values())
    cur = PURPOSES.get(r.get("pack"), labels[0])
    _dropdown(inp, "purpose", "Built for", labels, cur)
    _dropdown(inp, "level", "Structure", list(LEVELS), list(LEVELS)[1])
    inp.addValueInput("wt", "Vehicle weight", "", adsk.core.ValueInput.createByReal(r.get("weight_lb") or 2800.0))
    _dropdown(inp, "wtu", "Weight units", ["lb", "kg"], "lb")
    st = inp.addDistanceValueCommandInput("station", "Main hoop position", adsk.core.ValueInput.createByReal(0.0))
    st.isVisible = False
    st.tooltip = "Drag the arrow to the B-pillar (behind the seat); the preview follows"
    _pt_sel(inp, "bpillar", "or B-pillar point", "Optional: a sketch / construction point at the B-pillar", 0, 1)
    _len(inp, "nudge", "Move main hoop fore/aft", 0.0)
    _len(inp, "gap", "Gap to the car", 12.7)
    g = inp.addGroupCommandInput("more", "Occupant and vehicle (optional)")
    g.isExpanded = False
    gi = g.children
    _pt_sel(gi, "helmet", "Helmet centre", "Seated helmet centre point (clearance, hoop position)", 0, 1)
    _pt_sel(gi, "shoulder", "Shoulder", "Driver shoulder point, or click the seat at shoulder height", 0, 1)
    gi.addIntegerSpinnerCommandInput("seats", "Seats", 1, 2, 1, int(r.get("occupants", 1)))
    up0, fw0 = _default_frame()
    _dropdown(gi, "up", "Up axis", list(AXES), _ax_name(r.get("up"), up0))
    _dropdown(gi, "fwd", "Forward axis", ["auto (longest axis)"] + list(AXES),
              _ax_name(r.get("forward"), "auto (longest axis)") if r.get("forward") else "auto (longest axis)")
    _dropdown(gi, "drv", "Driver side", ["left", "right"], r.get("driver_side", "left"))
    _dropdown(gi, "mat", "Material", MATS, MATS[0])
    _dropdown(gi, "stock", "Tube stock", ["inch", "metric"], "inch")
    gi.addBoolValueInput("struct", "Structural sizing (FIA load-case pushover)", True, "", True)
    gi.addBoolValueInput("replace", "Replace the previous auto cage", True, "", True)
    inp.addBoolValueInput("preview", "Preview", True, "", False)
    cache = {}

    def scan_ents():
        sel = inp.itemById("scan")
        return [sel.selection(i).entity for i in range(sel.selectionCount)]

    def get_pts():
        ents = scan_ents()
        key = tuple(id(e) for e in ents)
        if cache.get("key") != key:
            cache["key"] = key
            cache["pts"] = scan_points(ents)
        return cache["pts"]

    def preview(a):
        if not inp.itemById("preview").value or not inp.itemById("scan").selectionCount:
            clear_preview()
            return
        pts = get_pts()
        _see_through(scan_ents(), True)      # preview only: a model change in inputChanged would
        o = _options(inp, pts)               # clear the selection
        o.structural = False
        res = generate(pts, load_lib(), o)
        draw_preview(res, load_lib())
        a.isValidResult = False

    def changed(a):
        if a.input.id not in ("scan", "up", "fwd") or not inp.itemById("scan").selectionCount:
            return
        pts = get_pts()
        up = AXES[_sel(inp, "up")]
        fs = _sel(inp, "fwd")
        fwd = AXES[_auto_forward(pts, up)] if fs.startswith("auto") else AXES[fs]
        side = [up[1] * fwd[2] - up[2] * fwd[1], up[2] * fwd[0] - up[0] * fwd[2], up[0] * fwd[1] - up[1] * fwd[0]]
        def proj(p, d):
            return p[0] * d[0] + p[1] * d[1] + p[2] * d[2]
        sample = pts[::20] or pts
        fv = [proj(p, fwd) for p in sample]
        sv = [proj(p, side) for p in sample]
        hv = [proj(p, up) for p in sample]
        f0, s0, h0 = min(fv), (min(sv) + max(sv)) / 2, max(hv) + 50.0
        origin = [fwd[i] * f0 + side[i] * s0 + up[i] * h0 for i in range(3)]
        STATION["origin"], STATION["dir"] = origin, list(fwd)
        st_ = inp.itemById("station")
        st_.setManipulator(adsk.core.Point3D.create(*(c * CM for c in origin)),
                           adsk.core.Vector3D.create(*fwd))
        if not st_.isVisible:
            st_.value = 0.42 * (max(fv) - f0) * CM
        st_.isVisible = True

    from .commands_ext import _PreviewHandler
    ph = _PreviewHandler(preview)
    cmd.executePreview.add(ph); HANDLERS.append(ph)

    def destroy(a):
        clear_preview()
        _see_through([], False)
    from .commands import _Exec
    dh = _Exec(destroy)
    cmd.destroy.add(dh); HANDLERS.append(dh)

    def execute(a):
        clear_preview()
        if JOB:
            ui().messageBox("An auto cage is still being generated - wait for it to finish.")
            return
        # read every selection BEFORE anything changes the model: switching a Part Design to
        # Hybrid (or any edit) clears the dialog's selections
        pts = get_pts()
        if len(pts) < 500:
            raise ValueError("pick the scan first (it has too few points)")
        o = _options(inp, pts)
        replace = inp.itemById("replace").value
        F.ensure_multi_component()
        _start_job(pts, o, replace)

    _hook(cmd, execute, changed)



# ---------------------------------------------------------------------------
# background job.  The solve is pure Python and takes tens of seconds, so it runs on a
# worker thread; the worker never touches the Fusion API except fireCustomEvent (thread
# safe).  Everything that edits the model runs on Fusion's main thread in the custom event
# handler.  No adsk.doEvents(): pumping the UI inside a command's execute lets dialog
# events re-enter mid-edit, which can take Fusion down.
# ---------------------------------------------------------------------------
JOB_EVENT = "TubeFab_AutoCageJob"
JOB = {}
_EVENT = {}


class _JobEvent(adsk.core.CustomEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            _pump()
        except Exception:
            _finish_job()
            ui().messageBox("TubeFab auto cage failed:\n" + traceback.format_exc())


def start_jobs():
    app = adsk.core.Application.get()
    try:
        app.unregisterCustomEvent(JOB_EVENT)      # left over from a previous run
    except Exception:
        pass
    ev = app.registerCustomEvent(JOB_EVENT)
    h = _JobEvent()
    ev.add(h)
    HANDLERS.append(h)
    _EVENT.update(app=app, ev=ev, h=h)


def stop_jobs():
    JOB.clear()
    app = _EVENT.get("app")
    if app:
        try:
            _EVENT["ev"].remove(_EVENT["h"])
        except Exception:
            pass
        try:
            app.unregisterCustomEvent(JOB_EVENT)
        except Exception:
            pass
    _EVENT.clear()


def _start_job(pts, o, replace):
    app = _EVENT["app"]
    prog = ui().createProgressDialog()
    prog.isCancelButtonShown = False
    prog.show("TubeFab - auto cage", "Reading the scan", 0, 1, 0)
    q = queue.Queue()
    lib = load_lib()
    existing = {t.id for _, t in F.tube_occurrences()}
    prev_auto = set(F._load_attr(AUTO_ATTR, []))
    if replace:
        existing -= prev_auto
    o.id_prefix = "" if not ({"MH", "FH", "HALO"} & existing) else "AC"
    last = [0.0]

    def say(msg):                      # worker thread
        q.put(("msg", msg))
        now = time.time()
        if now - last[0] > 0.25:
            last[0] = now
            app.fireCustomEvent(JOB_EVENT, "")

    def work():                        # worker thread: pure Python only
        try:
            o.progress = say
            q.put(("done", generate(pts, lib, o)))
        except Exception:
            q.put(("error", traceback.format_exc()))
        app.fireCustomEvent(JOB_EVENT, "")

    JOB.update(q=q, prog=prog, lib=lib, replace=replace, prev_auto=prev_auto,
               doc=app.activeDocument)
    t = threading.Thread(target=work, name="TubeFabAutoCage", daemon=True)
    JOB["thread"] = t
    t.start()


def _finish_job():
    prog = JOB.get("prog")
    if prog:
        try:
            prog.hide()
        except Exception:
            pass
    JOB.clear()


def _pump():
    """Main thread: drain the worker's messages; build when the result arrives."""
    q = JOB.get("q")
    if q is None:
        return
    while True:
        try:
            kind, val = q.get_nowait()
        except queue.Empty:
            return
        if kind == "msg":
            JOB["prog"].message = val
        elif kind == "error":
            _finish_job()
            ui().messageBox("TubeFab auto cage failed:\n" + val)
            return
        elif kind == "done":
            job = dict(JOB)
            app = _EVENT["app"]
            if app.activeDocument != job["doc"]:
                _finish_job()
                ui().messageBox("The document changed while the cage was being generated - "
                                "switch back to it and run Auto Cage again.")
                return
            job["prog"].message = "Building tubes and copes"
            try:
                _build(val, job["lib"], job["replace"], job["prev_auto"])
            finally:
                _finish_job()
            show_rule_graphics(val.report, val.rules)
            _show_summary(val)
            return


def _build(res, lib, replace, prev_auto):
    if replace and prev_auto:
        for occ, t in list(F.tube_occurrences()):
            if t.id in prev_auto:
                occ.deleteMe()
    built = []
    for t in res.tubes:
        F.build_tube(t, lib)
        built.append(t.id)
    F.design().attributes.add(F.GROUP, AUTO_ATTR, json.dumps(built))
    order = [x for x in F.load_order() if x not in prev_auto and x not in built]
    F.save_order(res.order + order)
    rr = load_rules()
    rr.update(res.rules)
    save_rules(rr)
    try:
        X.update_assembly(lib)
    except Exception as e:
        res.log.append(f"cope update: {e}")


def _show_summary(res):
    import html as H
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.normpath(os.path.join(here, "..", "resources", "autocage_report.html"))
    body = report_html(res.report) if res.report is not None else "<html><body>"
    pre = "<h3>Auto cage</h3><pre style='white-space:pre-wrap;font:11px Consolas,monospace'>" + \
        H.escape(res.summary()) + "</pre>"
    body = body.replace("<body>", "<body>" + pre, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    u = ui()
    pal = u.palettes.itemById("TubeFabRulebook")
    if pal is not None:
        pal.deleteMe()
    pal = u.palettes.add("TubeFabRulebook", "TubeFab auto cage", path.replace("\\", "/"), True, True, True, 600, 760)
    pal.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateFloating
    pal.isVisible = True


CAGEGEN_COMMANDS = [
    ("TubeFab_AutoCage", "Auto Cage from Scan", "Generate a base cage that fits the scanned car, built to the "
     "rulebook or purpose you choose, sized and structurally checked", "tube", autocage_created),
]
