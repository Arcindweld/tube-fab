"""TubeFab commands for the Fusion Design workspace (Solid tab > TubeFab panel).

  Tube from Lines / Points  - build walled round tubes on your dies
  Die Library               - edit dies, springback and guided calibration
  Cope, Check & Order       - assembly order, copes/miters cut in the model, design check
  Export Shop Files         - packet PDF, 1:1 wraps, DXF, G-code, STEP/IGES, project file
"""
import json
import math
import os
import traceback

import adsk.core
import adsk.fusion

from . import fusion_io as F
from ..tubefab_core.dies import Die, DieLibrary, MATERIAL_DENSITY_G_CC, solve_calibration
from ..tubefab_core.tube import Tube
from ..tubefab_core.chains import chains_from_segments
from ..tubefab_core.project import solve
from ..tubefab_core.exporter import export_all
from ..tubefab_core.gcode import PostConfig
from ..tubefab_core.units import inch

HANDLERS = []
PANEL_ID = "TubeFabPanel"
RES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")


def ui():
    return adsk.core.Application.get().userInterface


def lib_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TubeFab", "dies.json")


def load_lib():
    p = lib_path()
    if not os.path.exists(p):
        lib = DieLibrary()
        lib.save(p)
        return lib
    return DieLibrary.load(p)


def _safe(fn):
    def wrapper(args):
        try:
            fn(args)
        except Exception:
            ui().messageBox("TubeFab error:\n" + traceback.format_exc())
    return wrapper


class _Created(adsk.core.CommandCreatedEventHandler):
    def __init__(self, fn):
        super().__init__(); self.fn = _safe(fn)

    def notify(self, args):
        self.fn(args)


class _Exec(adsk.core.CommandEventHandler):
    def __init__(self, fn):
        super().__init__(); self.fn = _safe(fn)

    def notify(self, args):
        self.fn(args)


class _Changed(adsk.core.InputChangedEventHandler):
    def __init__(self, fn):
        super().__init__(); self.fn = _safe(fn)

    def notify(self, args):
        self.fn(args)


def _hook(cmd, execute, changed=None):
    h = _Exec(execute); cmd.execute.add(h); HANDLERS.append(h)
    if changed:
        c = _Changed(changed); cmd.inputChanged.add(c); HANDLERS.append(c)


def _len(inputs, id_, name, mm_value):
    return inputs.addValueInput(id_, name, "in", adsk.core.ValueInput.createByReal(mm_value / 10.0))


def _mm(inputs, id_):
    return inputs.itemById(id_).value * 10.0        # Fusion internal cm -> mm


def _dropdown(inputs, id_, name, items, selected=None):
    dd = inputs.addDropDownCommandInput(id_, name, adsk.core.DropDownStyles.TextListDropDownStyle)
    for it in items:
        dd.listItems.add(it, it == selected, "")
    if selected is None and dd.listItems.count:
        dd.listItems.item(0).isSelected = True
    return dd


def _sel(inputs, id_):
    dd = inputs.itemById(id_)
    return dd.selectedItem.name if dd.selectedItem else None


def _report(title, issues, extra=""):
    lines = [str(i) for i in issues]
    msg = (extra + "\n\n" if extra else "") + ("\n".join(lines[:40]) if lines else "No issues found.")
    if len(lines) > 40:
        msg += f"\n... and {len(lines) - 40} more (see the design check file on export)."
    ui().messageBox(msg, title)


# ===========================================================================
# 1. Tube from lines / points
# ===========================================================================

def tube_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    sel = inp.addSelectionInput("sel", "Centreline",
                                "Select sketch lines (wireframe) or points in path order")
    for f in ("SketchLines", "SketchPoints", "ConstructionPoints", "Vertices", "LinearEdges"):
        sel.addSelectionFilter(f)
    sel.setSelectionLimits(1, 0)
    names = [d.name for d in lib.dies.values()]
    default = lib.dies[lib.default_id].name if lib.default_id in lib.dies else names[0]
    _dropdown(inp, "die", "Die", names, default)
    d0 = next(d for d in lib.dies.values() if d.name == default)
    _len(inp, "od", "Tube OD", d0.od_mm)
    _len(inp, "wall", "Wall", d0.wall_mm or 3.05)
    _dropdown(inp, "mat", "Material", list(MATERIAL_DENSITY_G_CC), d0.material)
    inp.addStringValueInput("tid", "Tube ID (blank = auto)", "")
    inp.addStringValueInput("tname", "Name", "")
    inp.addBoolValueInput("split", "Lines: one tube per chain (split at junctions)", True, "", True)
    inp.addTextBoxCommandInput("info", "", "Points: picked order = END A to END B. Lines: each "
                               "connected chain becomes one tube; corners use the die radius.", 3, True)

    def changed(a):
        if a.input.id == "die":
            lib2 = load_lib()
            d = next(x for x in lib2.dies.values() if x.name == _sel(inp, "die"))
            inp.itemById("od").value = d.od_mm / 10.0
            if d.wall_mm:
                inp.itemById("wall").value = d.wall_mm / 10.0

    def execute(a):
        lib2 = load_lib()
        die = next(x for x in lib2.dies.values() if x.name == _sel(inp, "die"))
        od, wall = _mm(inp, "od"), _mm(inp, "wall")
        s = inp.itemById("sel")
        ents = [s.selection(i).entity for i in range(s.selectionCount)]
        lines = [e for e in ents if isinstance(e, (adsk.fusion.SketchLine, adsk.fusion.BRepEdge))]
        pts = [e for e in ents if not isinstance(e, (adsk.fusion.SketchLine, adsk.fusion.BRepEdge))]
        if lines and pts:
            raise ValueError("Select either lines or points, not both.")
        if lines:
            segs = [F.line_segment(e) for e in lines]
            chains = chains_from_segments(segs) if inp.itemById("split").value else \
                chains_from_segments(segs, tol=0.01)
        else:
            chains = [[tuple(F.world_point(e)) for e in pts]]
        issues = []
        base_id = inp.itemById("tid").value.strip()
        made = []
        for k, ch in enumerate(chains):
            tid = (base_id if len(chains) == 1 else f"{base_id}{k + 1}") if base_id else F.next_tube_id()
            t = Tube(tid, list(ch), od, wall, die_ids=[die.id], material=_sel(inp, "mat"),
                     name=inp.itemById("tname").value.strip())
            occ, geom = F.build_tube(t, lib2)
            issues += geom.issues
            made.append(tid)
        _report("TubeFab - tubes built", issues, f"Built: {', '.join(made)}")

    _hook(cmd, execute, changed)


# ===========================================================================
# 2. Die library + calibration
# ===========================================================================

NEW = "<new die>"


def dies_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    _dropdown(inp, "pick", "Die", [NEW] + [d.name for d in lib.dies.values()],
              lib.dies[lib.default_id].name if lib.default_id in lib.dies else None)
    inp.addStringValueInput("name", "Name", "")
    _dropdown(inp, "kind", "Type", ["bender", "mandrel"], "bender")
    _len(inp, "od", "Tube OD", 38.1)
    _len(inp, "wall", "Wall (spec)", 3.05)
    _dropdown(inp, "mat", "Material", list(MATERIAL_DENSITY_G_CC), "DOM 1020")
    _len(inp, "clr", "Nominal CLR", 152.4)
    _len(inp, "clr_rel", "Released CLR (0 = use nominal)", 0.0)
    _len(inp, "clamp", "Clamp / grip length", 76.2)
    _len(inp, "tail", "Min tail (trailing straight)", 0.0)
    _len(inp, "between", "Min straight between bends (0 = clamp)", 0.0)
    inp.addValueInput("maxang", "Max bend angle", "deg", adsk.core.ValueInput.createByString("180 deg"))
    inp.addStringValueInput("spring", "Springback tests  dial:measured, ...", "")
    inp.addValueInput("k", "Stock consumption factor k", "", adsk.core.ValueInput.createByReal(1.0))
    inp.addValueInput("rot", "Rotation offset", "deg", adsk.core.ValueInput.createByString("0 deg"))
    _len(inp, "mark", "Start-mark offset", 0.0)
    _len(inp, "leg", "Elbow leg (mandrel)", 0.0)
    inp.addBoolValueInput("verified", "Values measured / verified", True, "", False)
    inp.addBoolValueInput("default", "Make default die", True, "", False)
    inp.addBoolValueInput("delete", "Delete this die", True, "", False)
    inp.addBoolValueInput("relink", "Rebuild tubes that use this die", True, "", True)
    g = inp.addGroupCommandInput("cal", "Guided calibration (one test bend)")
    gi = g.children
    gi.addBoolValueInput("cal_on", "Apply calibration on OK", True, "", False)
    _len(gi, "cal_blank", "Test blank length", 0.0)
    _len(gi, "cal_clr", "Measured released CLR", 0.0)
    gi.addValueInput("cal_ang", "Measured finished angle", "deg", adsk.core.ValueInput.createByString("90 deg"))
    gi.addValueInput("cal_dial", "Dial angle used (0 = skip springback)", "deg",
                     adsk.core.ValueInput.createByString("0 deg"))
    _len(gi, "cal_l1", "Leg 1: end to apex", 0.0)
    _len(gi, "cal_l2", "Leg 2: end to apex", 0.0)
    gi.addTextBoxCommandInput("cal_help", "", "Bend a straight blank once. For a 90 deg bend on a flat "
                              "table, end-to-apex = end to the far outside of the other leg minus OD/2.",
                              3, True)

    def fill(name):
        lib2 = load_lib()
        d = next((x for x in lib2.dies.values() if x.name == name), None)
        if not d:
            return
        inp.itemById("name").value = d.name
        for it in inp.itemById("kind").listItems:
            it.isSelected = it.name == d.kind
        for it in inp.itemById("mat").listItems:
            it.isSelected = it.name == d.material
        for id_, v in (("od", d.od_mm), ("wall", d.wall_mm), ("clr", d.clr_nominal_mm),
                       ("clr_rel", d.clr_released_mm or 0.0), ("clamp", d.clamp_len_mm),
                       ("tail", d.min_tail_mm), ("between", d.min_between_mm or 0.0),
                       ("mark", d.start_mark_offset_mm), ("leg", d.elbow_leg_mm)):
            inp.itemById(id_).value = v / 10.0
        inp.itemById("maxang").value = math.radians(d.max_angle_deg)
        inp.itemById("spring").value = ", ".join(f"{a:g}:{b:g}" for a, b in d.springback_points)
        inp.itemById("k").value = d.consumption_k
        inp.itemById("rot").value = math.radians(d.rotation_offset_deg)
        inp.itemById("verified").value = d.verified

    fill(_sel(inp, "pick"))

    def changed(a):
        if a.input.id == "pick":
            fill(_sel(inp, "pick"))

    def execute(a):
        lib2 = load_lib()
        pick = _sel(inp, "pick")
        old = next((x for x in lib2.dies.values() if x.name == pick), None)
        if old and inp.itemById("delete").value:
            del lib2.dies[old.id]
            lib2.save(lib_path())
            ui().messageBox(f"Deleted {old.name}")
            return
        name = inp.itemById("name").value.strip() or "New die"
        did = old.id if old else "die-" + "".join(c if c.isalnum() else "-" for c in name.lower())
        sp = []
        for part in inp.itemById("spring").value.split(","):
            if ":" in part:
                x, y = part.split(":")
                sp.append([float(x), float(y)])
        d = Die(id=did, name=name, od_mm=_mm(inp, "od"), clr_nominal_mm=_mm(inp, "clr"),
                kind=_sel(inp, "kind"), wall_mm=_mm(inp, "wall"), material=_sel(inp, "mat"),
                clr_released_mm=_mm(inp, "clr_rel") or None, max_angle_deg=math.degrees(
                    inp.itemById("maxang").value), clamp_len_mm=_mm(inp, "clamp"),
                min_tail_mm=_mm(inp, "tail"), min_between_mm=_mm(inp, "between") or None,
                springback_points=sp, consumption_k=inp.itemById("k").value,
                rotation_offset_deg=math.degrees(inp.itemById("rot").value),
                start_mark_offset_mm=_mm(inp, "mark"), elbow_leg_mm=_mm(inp, "leg"),
                verified=inp.itemById("verified").value)
        msg = f"Saved {d.name}"
        if inp.itemById("cal_on").value:
            res = solve_calibration(_mm(inp, "cal_blank"), _mm(inp, "cal_clr"),
                                    math.degrees(inp.itemById("cal_ang").value),
                                    _mm(inp, "cal_l1"), _mm(inp, "cal_l2"),
                                    math.degrees(inp.itemById("cal_dial").value) or None)
            d.clr_released_mm = _mm(inp, "cal_clr")
            d.consumption_k = res["consumption_k"]
            if res["springback_point"]:
                d.springback_points.append(res["springback_point"])
            msg += (f"\nCalibration: k = {d.consumption_k:.4f} (stock consumed "
                    f"{inch(res['consumed_arc_mm']):.3f} in vs {inch(res['nominal_arc_mm']):.3f} in "
                    f"geometric arc); released CLR {inch(d.clr_released_mm):.3f} in")
        lib2.add(d)
        if inp.itemById("default").value:
            lib2.default_id = d.id
        lib2.save(lib_path())
        if inp.itemById("relink").value and old:
            try:
                from . import fusion_ext as X
                users = [t.id for _, t in F.tube_occurrences() if d.id in (t.die_ids or [])]
                if users:
                    _, rebuilt = X.update_assembly(lib2, set(users))
                    msg += f"\nRebuilt linked tubes: {', '.join(rebuilt)}"
            except RuntimeError:
                pass            # no design open
        ui().messageBox(msg + f"\n\nLibrary: {lib_path()}", "TubeFab - die library")

    _hook(cmd, execute, changed)


# ===========================================================================
# 3. Cope, check & order
# ===========================================================================

def cope_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    proj = F.current_project(lib)
    if not proj.tubes:
        raise RuntimeError("No TubeFab tubes in this design yet - use 'Tube from Lines / Points'.")
    s = proj.settings
    order = solve(proj).order
    inp.addStringValueInput("order", "Assembly order (base first)", ", ".join(order))
    inp.addTextBoxCommandInput("oh", "", "Later tubes are coped to earlier tubes they meet. Edit the "
                               "list to change who fits to whom.", 2, True)
    _len(inp, "gap", "Fit-up gap", s.fitup_gap_mm)
    _dropdown(inp, "profile", "Cope profile", ["fit (no interference)", "od (outside only)"],
              "fit (no interference)" if s.cope_profile == "fit" else "od (outside only)")
    inp.addBoolValueInput("miter", "Miter two-tube corners", True, "", s.miter_corners)
    inp.addBoolValueInput("tabs", "Tabs & slots", True, "", s.tabs)
    _len(inp, "relief", "Tip relief (0 = off)", s.tip_relief_mm)
    inp.addBoolValueInput("split", "Split crossing members", True, "", s.split_crossings)
    _len(inp, "tabw", "Tab width", s.tab_width_mm)
    _dropdown(inp, "feed", "Bend feed", ["auto", "A>B", "B>A"], s.feed)
    inp.addBoolValueInput("apply", "Cut the tubes in the model", True, "", True)

    def execute(a):
        lib2 = load_lib()
        proj2 = F.current_project(lib2)
        st = proj2.settings
        st.fitup_gap_mm = _mm(inp, "gap")
        st.cope_profile = "fit" if _sel(inp, "profile").startswith("fit") else "od"
        st.miter_corners = inp.itemById("miter").value
        st.tabs = inp.itemById("tabs").value
        st.tab_width_mm = _mm(inp, "tabw")
        st.feed = _sel(inp, "feed")
        st.tip_relief_mm = _mm(inp, "relief")
        st.split_crossings = inp.itemById("split").value
        order = [x.strip() for x in inp.itemById("order").value.split(",") if x.strip()]
        proj2.assembly_order = order
        F.save_settings(st)
        F.save_order(order)
        sol = solve(proj2)
        extra = f"Assembly order: {', '.join(sol.order)}"
        if inp.itemById("apply").value:
            from . import fusion_ext as X
            X.capture_hosts(sol)
            done = X.apply_cuts_ext(sol, lib2)
            extra += f"\nCut in model: {', '.join(done) or 'none'}"
            if st.tabs:
                extra += "\nTabs kept on the branches and slots cut in the hosts."
        _report("TubeFab - design check", sol.issues, extra)

    _hook(cmd, execute)


# ===========================================================================
# 4. Export
# ===========================================================================

def export_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    s = F.load_settings()
    inp.addStringValueInput("job", "Job name", s.job_name)
    _dropdown(inp, "units", "Primary units", ["in", "mm"], s.units)
    _len(inp, "stock", "Stock stick length", s.stock_length_mm)
    _len(inp, "kerf", "Saw kerf", s.kerf_mm)
    _len(inp, "trim", "Stick end trim", s.end_trim_mm)
    inp.addBoolValueInput("cad", "STEP + IGES per tube", True, "", True)
    g = inp.addGroupCommandInput("cam", "Rotary G-code (generic post - verify on scrap)")
    gi = g.children
    gi.addBoolValueInput("gcode", "Write G-code", True, "", False)
    from ..tubefab_core.gcode import POSTS
    _dropdown(gi, "post", "Post", list(POSTS))
    gi.addBoolValueInput("marks", "Marking operations (IDs, saddles, bend ticks)", True, "", False)
    _dropdown(gi, "rot", "Rotary axis", ["A (degrees)", "Y (wrapped distance)"])
    _dropdown(gi, "gunits", "Machine units", ["mm", "in"])
    gi.addValueInput("feedrate", "Cut feed (units/min)", "", adsk.core.ValueInput.createByReal(2000))
    gi.addValueInput("kerfc", "Torch kerf (mm)", "", adsk.core.ValueInput.createByReal(1.5))
    gi.addBoolValueInput("usez", "Controlled Z axis", True, "", True)
    gi.addBoolValueInput("g93", "Inverse-time feed (G93)", True, "", False)

    def execute(a):
        dlg = ui().createFolderDialog()
        dlg.title = "TubeFab - choose an output folder"
        if dlg.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        folder = dlg.folder
        lib2 = load_lib()
        proj = F.current_project(lib2)
        st = proj.settings
        st.job_name = inp.itemById("job").value.strip() or "Untitled"
        st.units = _sel(inp, "units")
        st.stock_length_mm = _mm(inp, "stock")
        st.kerf_mm = _mm(inp, "kerf")
        st.end_trim_mm = _mm(inp, "trim")
        F.save_settings(st)
        sol = solve(proj)
        from ..tubefab_core.gcode import preset
        post = preset(_sel(inp, "post"), units=_sel(inp, "gunits"),
                      rotary="A" if _sel(inp, "rot").startswith("A") else "Y",
                      feed=inp.itemById("feedrate").value, kerf=inp.itemById("kerfc").value,
                      use_z=inp.itemById("usez").value, inverse_time=inp.itemById("g93").value,
                      cut_marks=inp.itemById("marks").value, id_style=st.etch_style,
                      id_scale=st.etch_scale)
        from . import fusion_ext as X
        files = export_all(sol, folder, post, write_gcode=inp.itemById("gcode").value,
                           gussets=X.stored_gussets())
        n = len(files)
        if inp.itemById("cad").value:
            occ_by_id = {t.id: o for o, t in F.tube_occurrences()}
            cad, notes = F.export_cad(sol, occ_by_id, folder)
            cad += export_developed(sol, folder)
            n += len(cad)
            if notes:
                folder += "\n" + "; ".join(notes)
        _report("TubeFab - export", [i for i in sol.issues if i.severity != "info"],
                f"Wrote {n} files to:\n{folder}\n\nPrint the wrap PDF at 100 % and check the scale bars.")

    _hook(cmd, execute)


def export_developed(sol, folder):
    """Developed (straight) blanks as STEP (one temporary component each),
    falling back to STL where the licence blocks STEP."""
    from . import fusion_ext as X
    des = F.design()
    em = des.exportManager
    root = des.rootComponent
    parametric = des.designType == adsk.fusion.DesignTypes.ParametricDesignType
    files = []
    for tid in sol.order:
        occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
        try:
            comp = occ.component
            comp.name = f"{tid} developed (temporary)"
            b = X.developed_body(sol.results[tid], sol)
            if parametric:
                bf = comp.features.baseFeatures.add(); bf.startEdit()
                comp.bRepBodies.add(b, bf); bf.finishEdit()
                body = bf.bodies.item(0)
            else:
                body = comp.bRepBodies.add(b)
            body.name = f"{tid} developed"
            p = os.path.join(folder, f"{tid}_developed.step")
            try:
                em.execute(em.createSTEPExportOptions(p, comp))
            except RuntimeError:
                p = os.path.join(folder, f"{tid}_developed.stl")
                o = em.createSTLExportOptions(body, p)
                o.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
                em.execute(o)
            files.append(p)
        finally:
            occ.deleteMe()
    return files


# ===========================================================================
# registration
# ===========================================================================

COMMANDS = [
    ("TubeFab_Tube", "Tube from Lines / Points", "Build walled round tubes on your dies", "tube", tube_created),
    ("TubeFab_Dies", "Die Library", "Dies, springback and guided calibration", "dies", dies_created),
    ("TubeFab_Cope", "Cope, Check and Order", "Assembly order, copes/miters and design check", "cope", cope_created),
    ("TubeFab_Export", "Export Shop Files", "Packet, 1:1 wraps, DXF, G-code, STEP/IGES", "export", export_created),
]


def start():
    from .commands_ext import EXT_COMMANDS
    from .commands_cagegen import start_jobs
    start_jobs()
    u = ui()
    ws = u.workspaces.itemById("FusionSolidEnvironment")
    tab = ws.toolbarTabs.itemById("SolidTab")
    panel = tab.toolbarPanels.itemById(PANEL_ID) or tab.toolbarPanels.add(PANEL_ID, "TubeFab")
    for cid, name, tip, icon, fn in COMMANDS + EXT_COMMANDS:
        old_ctrl = panel.controls.itemById(cid)
        if old_ctrl:
            old_ctrl.deleteMe()        # left over from a previous run / crash
        cd = u.commandDefinitions.itemById(cid)
        if cd:
            cd.deleteMe()
        res = os.path.join(RES, icon)
        cd = u.commandDefinitions.addButtonDefinition(cid, name, tip, res if os.path.isdir(res) else "")
        h = _Created(fn)
        cd.commandCreated.add(h)
        HANDLERS.append(h)
        ctrl = panel.controls.addCommand(cd)
        ctrl.isPromoted = cid in ("TubeFab_Palette", "TubeFab_AutoCage", "TubeFab_Tube", "TubeFab_Cope",
                                  "TubeFab_Export")


def stop():
    from .commands_ext import EXT_COMMANDS, PALETTE_ID
    from .commands_cagegen import stop_jobs
    stop_jobs()
    u = ui()
    pal = u.palettes.itemById(PALETTE_ID)
    if pal:
        pal.deleteMe()
    ws = u.workspaces.itemById("FusionSolidEnvironment")
    tab = ws.toolbarTabs.itemById("SolidTab")
    panel = tab.toolbarPanels.itemById(PANEL_ID)
    for cid, *_ in COMMANDS + EXT_COMMANDS:
        if panel:
            c = panel.controls.itemById(cid)
            if c:
                c.deleteMe()
        cd = u.commandDefinitions.itemById(cid)
        if cd:
            cd.deleteMe()
    if panel:
        panel.deleteMe()
    HANDLERS.clear()
