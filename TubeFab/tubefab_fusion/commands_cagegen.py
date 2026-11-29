"""Auto Cage: generate a rulebook / purpose-specific base cage that fits a scan.

One dialog: pick the scan, choose what the car is for, click near the B-pillar,
tick Preview to see the tubes, OK to build.  Everything runs locally in the
add-in (no internet, no AI service)."""
import json
import math

import adsk.core
import adsk.fusion

from . import fusion_io as F
from . import fusion_ext as X
from .commands import ui, load_lib, _hook, _len, _mm, _dropdown, _sel, HANDLERS
from .commands_rules import (AXES, _ax_name, _default_frame, load_rules, save_rules, show_rule_graphics,
                             report_html, _pt_sel, _points)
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


def autocage_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    r = load_rules()
    inp.addTextBoxCommandInput("help", "", "<b>1</b> Pick the scan &nbsp; <b>2</b> Choose what the car is for "
                               "&nbsp; <b>3</b> Click a point on the B-pillar (or behind the seat) &nbsp; "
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
    _pt_sel(inp, "bpillar", "B-pillar point", "A point at the main hoop location (B-pillar / behind the seat)", 0, 1)
    _len(inp, "nudge", "Move main hoop fore/aft", 0.0)
    _len(inp, "gap", "Gap to the car", 12.7)
    g = inp.addGroupCommandInput("more", "Occupant and vehicle (optional)")
    g.isExpanded = False
    gi = g.children
    _pt_sel(gi, "helmet", "Helmet centre", "Seated helmet centre (clearance, hoop position)", 0, 1)
    _pt_sel(gi, "shoulder", "Shoulder", "Driver shoulder point (harness bar height)", 0, 1)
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

    def get_pts():
        sel = inp.itemById("scan")
        ents = [sel.selection(i).entity for i in range(sel.selectionCount)]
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
        o = _options(inp, pts)
        o.structural = False
        res = generate(pts, load_lib(), o)
        draw_preview(res, load_lib())
        a.isValidResult = False

    from .commands_ext import _PreviewHandler
    ph = _PreviewHandler(preview)
    cmd.executePreview.add(ph); HANDLERS.append(ph)

    def destroy(a):
        clear_preview()
    from .commands import _Exec
    dh = _Exec(destroy)
    cmd.destroy.add(dh); HANDLERS.append(dh)

    def execute(a):
        clear_preview()
        u = ui()
        prog = u.createProgressDialog()
        prog.isCancelButtonShown = False
        prog.show("TubeFab - auto cage", "Reading the scan", 0, 1, 0)

        def say(msg):
            prog.message = msg
            adsk.doEvents()
        pts = get_pts()
        if len(pts) < 500:
            raise ValueError("the scan has too few points")
        lib = load_lib()
        o = _options(inp, pts, say)
        existing = {t.id for _, t in F.tube_occurrences()}
        prev_auto = set(F._load_attr(AUTO_ATTR, []))
        if inp.itemById("replace").value:
            existing -= prev_auto
        o.id_prefix = "" if not ({"MH", "FH", "HALO"} & existing) else "AC"
        res = generate(pts, lib, o)
        say("Building tubes")
        if inp.itemById("replace").value and prev_auto:
            for occ, t in list(F.tube_occurrences()):
                if t.id in prev_auto:
                    occ.deleteMe()
        built = []
        for t in res.tubes:
            F.build_tube(t, lib)
            built.append(t.id)
            adsk.doEvents()
        F.design().attributes.add(F.GROUP, AUTO_ATTR, json.dumps(built))
        order = [x for x in F.load_order() if x not in prev_auto and x not in built]
        F.save_order(res.order + order)
        rr = load_rules()
        rr.update(res.rules)
        save_rules(rr)
        say("Coping and checking")
        try:
            X.update_assembly(lib)
        except Exception as e:
            res.log.append(f"cope update: {e}")
        prog.hide()
        show_rule_graphics(res.report, res.rules)
        _show_summary(res)

    _hook(cmd, execute)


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
