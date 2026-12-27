"""Extended TubeFab commands (design & revision, tooling, joints, marking,
outputs) and the guided-workflow palette."""
import json
import math
import os

import adsk.core
import adsk.fusion

from . import fusion_io as F
from . import fusion_ext as X
from .commands import (ui, load_lib, lib_path, _hook, _len, _mm, _dropdown, _sel, _report,
                       HANDLERS, _Created, _safe)
from ..tubefab_core.tube import Tube
from ..tubefab_core.vec import V3, v3
from ..tubefab_core.project import solve
from ..tubefab_core import edit as E
from ..tubefab_core import gusset as GU
from ..tubefab_core import marks as MK
from ..tubefab_core.presets import presets, MATERIALS

PLANES = ["XZ (left/right)", "YZ (front/back)", "XY (top/bottom)"]


def _plane(sel):
    return sel.split()[0]


def _units_scale():
    """mm per document length unit."""
    um = F.design().unitsManager
    return um.convert(1.0, um.defaultLengthUnits, "mm")


def _tube_of(entity):
    """TubeFab tube id for a selected body/face/edge/occurrence."""
    comp = None
    try:
        if isinstance(entity, adsk.fusion.BRepBody):
            comp = entity.parentComponent
        elif isinstance(entity, (adsk.fusion.BRepFace, adsk.fusion.BRepEdge)):
            comp = entity.body.parentComponent
        elif isinstance(entity, adsk.fusion.Occurrence):
            comp = entity.component
    except Exception:
        comp = None
    if comp is None:
        return None
    a = comp.attributes.itemByName(F.GROUP, "tube")
    return json.loads(a.value)["id"] if a else None


def _sel_tubes(inp, id_):
    s = inp.itemById(id_)
    out = []
    for i in range(s.selectionCount):
        tid = _tube_of(s.selection(i).entity)
        if tid and tid not in out:
            out.append(tid)
    return out


def _tube_sel_input(inp, id_="tubes", name="Tubes", minimum=1, maximum=0):
    s = inp.addSelectionInput(id_, name, "Select TubeFab tubes")
    s.addSelectionFilter("Bodies")
    s.addSelectionFilter("Occurrences")
    s.setSelectionLimits(minimum, maximum)
    return s


def _update(lib, ids=None):
    sol, rebuilt = X.update_assembly(lib, ids)
    if MARKS_ON["on"]:
        X.show_marks(sol, MARKS_ON["layers"])
    return sol, rebuilt


MARKS_ON = {"on": False, "layers": list(MK.LAYERS)}


# ===========================================================================
# 3D Tube Sketch
# ===========================================================================

def sketch3d_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    k = _units_scale()
    unit = F.design().unitsManager.defaultLengthUnits
    inp.addTextBoxCommandInput("help", "", f"One point per line in {unit}: <b>x, y, z</b> (absolute), "
                               "<b>@dx, dy, dz</b> (relative), or 2 numbers = in the working plane at its "
                               "offset. Press <b>W</b> to cycle the working plane. Pick model points to "
                               "append them. Lines starting with '#' are ignored.", 4, True)
    inp.addTextBoxCommandInput("pts", "Points", "", 10, False)
    _dropdown(inp, "plane", "Working plane", ["XY", "XZ", "YZ"], "XY")
    inp.addValueInput("poff", "Plane offset", unit, adsk.core.ValueInput.createByReal(0))
    lock = _dropdown(inp, "lock", "Lock axis (relative moves)", ["none", "X", "Y", "Z"], "none")
    s = inp.addSelectionInput("ref", "Append reference point", "Pick points / vertices / scan targets")
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        s.addSelectionFilter(f)
    s.setSelectionLimits(0, 0)
    inp.addBoolValueInput("closed", "Closed loop (hoop)", True, "", False)
    _dropdown(inp, "mirror", "Mirrored twin", ["none"] + PLANES, "none")
    names = [d.name for d in lib.dies.values()]
    _dropdown(inp, "die", "Die", names, lib.dies[lib.default_id].name if lib.default_id in lib.dies else names[0])
    _dropdown(inp, "size", "Size preset", ["(from die)"] + [p[0] for p in presets()], "(from die)")
    _dropdown(inp, "mat", "Material", list(MATERIALS), "DOM 1020")
    inp.addStringValueInput("tname", "Name", "")
    cmd.setDialogMinimumSize(380, 520)

    def parse():
        pts = []
        plane = _sel(inp, "plane")
        off = inp.itemById("poff").value * 10.0
        lock = _sel(inp, "lock")
        for raw in inp.itemById("pts").text.splitlines():
            line = raw.split("#")[0].strip()
            if not line:
                continue
            rel = line.startswith("@")
            nums = [float(x) * k for x in line.lstrip("@").replace(";", ",").split(",") if x.strip()]
            if len(nums) == 2:
                a, b = nums
                nums = {"XY": [a, b, off], "XZ": [a, off, b], "YZ": [off, a, b]}[plane]
                if rel:
                    nums = {"XY": [a, b, 0], "XZ": [a, 0, b], "YZ": [0, a, b]}[plane]
            if len(nums) != 3:
                raise ValueError(f"cannot read point: {raw}")
            p = V3(*nums)
            if rel and pts:
                if lock in ("X", "Y", "Z"):
                    idx = "XYZ".index(lock)
                    p = V3(*[(p[i] if i == idx else 0.0) for i in range(3)])
                p = pts[-1] + p
            pts.append(p)
        return pts

    def changed(a):
        if a.input.id == "ref":
            s = inp.itemById("ref")
            if s.selectionCount:
                P = F.world_point(s.selection(s.selectionCount - 1).entity)
                box = inp.itemById("pts")
                box.text = (box.text.rstrip() + "\n" if box.text.strip() else "") + \
                    f"{P.x / k:.4f}, {P.y / k:.4f}, {P.z / k:.4f}"

    def keydown(a):
        if a.keyCode == adsk.core.KeyCodes.WKeyCode:
            dd = inp.itemById("plane")
            items = [dd.listItems.item(i) for i in range(dd.listItems.count)]
            cur = next(i for i, it in enumerate(items) if it.isSelected)
            items[(cur + 1) % len(items)].isSelected = True

    def preview(a):
        pts = parse()
        if len(pts) < 2:
            return
        root = F.design().rootComponent
        sk = root.sketches.add(root.xYConstructionPlane)
        prev = None
        for p0, p1 in zip(pts, pts[1:]):
            ln = sk.sketchCurves.sketchLines.addByTwoPoints(prev or sk.modelToSketchSpace(F.p3(p0)),
                                                            sk.modelToSketchSpace(F.p3(p1)))
            prev = ln.endSketchPoint

    def execute(a):
        lib2 = load_lib()
        pts = parse()
        if len(pts) < 2:
            raise ValueError("enter at least two points")
        die = next(x for x in lib2.dies.values() if x.name == _sel(inp, "die"))
        od, wall = die.od_mm, die.wall_mm or 3.05
        if _sel(inp, "size") != "(from die)":
            _, od, wall = next(p for p in presets() if p[0] == _sel(inp, "size"))
        root = F.design().rootComponent
        tid = F.next_tube_id()
        sk = root.sketches.add(root.xYConstructionPlane)
        sk.name = f"TubeFab 3D tube sketch {tid}"
        prev = None
        loop = pts + ([pts[0]] if inp.itemById("closed").value else [])
        for p0, p1 in zip(loop, loop[1:]):
            ln = sk.sketchCurves.sketchLines.addByTwoPoints(prev or sk.modelToSketchSpace(F.p3(p0)),
                                                            sk.modelToSketchSpace(F.p3(p1)))
            prev = ln.endSketchPoint
        t = Tube(tid, pts, od, wall, die_ids=[die.id], material=_sel(inp, "mat"),
                 name=inp.itemById("tname").value.strip(), closed=inp.itemById("closed").value)
        occ, g = F.build_tube(t, lib2)
        made = [tid]
        if _sel(inp, "mirror") != "none":
            m = E.mirror_tube(t, F.next_tube_id(), _plane(_sel(inp, "mirror")))
            F.build_tube(m, lib2)
            made.append(m.id)
        _report("TubeFab - 3D tube sketch", g.issues, f"Built {', '.join(made)}")

    h = _hook(cmd, execute, changed)
    pv = _PreviewHandler(preview); cmd.executePreview.add(pv); HANDLERS.append(pv)
    kd = _KeyHandler(keydown); cmd.keyDown.add(kd); HANDLERS.append(kd)


class _PreviewHandler(adsk.core.CommandEventHandler):
    def __init__(self, fn):
        super().__init__(); self.fn = fn

    def notify(self, args):
        try:
            self.fn(args)
        except Exception:
            pass        # preview must never raise


class _KeyHandler(adsk.core.KeyboardEventHandler):
    def __init__(self, fn):
        super().__init__(); self.fn = _safe(fn)

    def notify(self, args):
        self.fn(args)


# ===========================================================================
# Place points
# ===========================================================================

def place_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    unit = F.design().unitsManager.defaultLengthUnits
    _dropdown(inp, "mode", "Place", ["Offset from a reference", "Along a tube"], "Offset from a reference")
    s = inp.addSelectionInput("ref", "Reference", "Point, vertex or sketch point")
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        s.addSelectionFilter(f)
    s.setSelectionLimits(0, 1)
    for a in ("x", "y", "z"):
        inp.addValueInput(a, f"{a.upper()} offset", unit, adsk.core.ValueInput.createByReal(0))
    _dropdown(inp, "mirror", "Also mirrored about", ["none"] + PLANES, "none")
    _tube_sel_input(inp, "tube", "Tube", 0, 1)
    _dropdown(inp, "from", "Distance from", ["END A", "END B"], "END A")
    inp.addValueInput("dist", "Distance along centreline", unit, adsk.core.ValueInput.createByReal(10))

    def execute(a):
        if _sel(inp, "mode").startswith("Offset"):
            s = inp.itemById("ref")
            if not s.selectionCount:
                raise ValueError("pick a reference point")
            P = F.world_point(s.selection(0).entity)
            m = _sel(inp, "mirror")
            pts = E.place_offset(P, _mm(inp, "x"), _mm(inp, "y"), _mm(inp, "z"),
                                 None if m == "none" else _plane(m))
        else:
            ids = _sel_tubes(inp, "tube")
            if not ids:
                raise ValueError("select a tube")
            sol = solve(F.current_project(load_lib()))
            g = sol.geoms[ids[0]]
            pts = [E.place_on_tube(g, _mm(inp, "dist"), "A" if _sel(inp, "from") == "END A" else "B")]
        for p in pts:
            X.add_point(p)
        ui().messageBox(f"Placed {len(pts)} point(s) in sketch 'TubeFab points'.", "TubeFab")

    _hook(cmd, execute)


# ===========================================================================
# Anchors
# ===========================================================================

def anchors_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _tube_sel_input(inp, "tubes", "Tubes (none = all visible)", 0, 0)

    def execute(a):
        ids = _sel_tubes(inp, "tubes")
        sol = solve(F.current_project(load_lib()))
        root = F.design().rootComponent
        for i in range(root.sketches.count - 1, -1, -1):
            if root.sketches.item(i).name == "TubeFab anchors":
                root.sketches.item(i).deleteMe()
        sk = root.sketches.add(root.xYConstructionPlane)
        sk.name = "TubeFab anchors"
        n = 0
        for tid, g in sol.geoms.items():
            if ids and tid not in ids:
                continue
            for _, p in E.anchors(g):
                sk.sketchPoints.add(sk.modelToSketchSpace(F.p3(p))); n += 1
        ui().messageBox(f"{n} anchors in sketch 'TubeFab anchors'. Run again after tubes move.", "TubeFab")

    _hook(cmd, execute)


# ===========================================================================
# Edit tube points / update assembly from points (triad)
# ===========================================================================

def edit_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    k = _units_scale()
    _tube_sel_input(inp, "tube", "Tube", 1, 1)
    _dropdown(inp, "pt", "Point to drag", ["-"])
    inp.addTextBoxCommandInput("pts", "Points (x, y, z)", "", 8, False)
    g = inp.addGroupCommandInput("tg", "Move point")
    tri = g.children.addTriadCommandInput("triad", adsk.core.Matrix3D.create())
    tri.hideAllRotations(); tri.hideAllScaling()
    tri.isVisible = False
    inp.addBoolValueInput("joined", "Move joints that share this point", True, "", True)
    inp.addTextBoxCommandInput("info", "", "", 2, True)
    state = {"tube": None, "orig": []}

    def load():
        ids = _sel_tubes(inp, "tube")
        if not ids:
            return
        tube = next(t for _, t in F.tube_occurrences() if t.id == ids[0])
        state["tube"], state["orig"] = tube, list(tube.points)
        inp.itemById("pts").text = "\n".join(f"{p.x / k:.4f}, {p.y / k:.4f}, {p.z / k:.4f}" for p in tube.points)
        dd = inp.itemById("pt"); dd.listItems.clear()
        for i in range(len(tube.points)):
            dd.listItems.add(f"P{i}" + (" (END A)" if i == 0 else (" (END B)" if i == len(tube.points) - 1 else "")),
                             i == 0, "")
        place_triad(0)
        inp.itemById("info").text = ("Driving points; hosted/mirrored tubes follow on OK."
                                     + (f" Hosted: {tube.hosted}" if tube.hosted else ""))

    def place_triad(i):
        p = state["tube"].points[i]
        m = adsk.core.Matrix3D.create(); m.translation = adsk.core.Vector3D.create(p.x * F.CM, p.y * F.CM, p.z * F.CM)
        tri = inp.itemById("triad"); tri.transform = m; tri.isVisible = True

    def changed(a):
        if a.input.id == "tube":
            load()
        elif a.input.id == "pt" and state["tube"]:
            place_triad(int(_sel(inp, "pt").split()[0][1:]))
        elif a.input.id == "triad" and state["tube"]:
            i = int(_sel(inp, "pt").split()[0][1:])
            t = inp.itemById("triad").transform.translation
            lines = inp.itemById("pts").text.splitlines()
            lines[i] = f"{t.x * 10 / k:.4f}, {t.y * 10 / k:.4f}, {t.z * 10 / k:.4f}"
            inp.itemById("pts").text = "\n".join(lines)

    def execute(a):
        if not state["tube"]:
            raise ValueError("select a tube")
        lib = load_lib()
        new = []
        for line in inp.itemById("pts").text.splitlines():
            if line.strip():
                new.append(V3(*[float(x) * k for x in line.split(",")]))
        old = state["orig"]
        tube = state["tube"]
        tube.points = new
        moved = {i: (old[i], new[i]) for i in range(min(len(old), len(new))) if (old[i] - new[i]).norm() > 1e-6}
        m = X.occ_map()
        X.save_tube(m[tube.id][0], tube)
        changed_ids = {tube.id}
        if inp.itemById("joined").value and moved:
            for tid, (occ, t) in m.items():
                if tid == tube.id:
                    continue
                hit = False
                for i, p in enumerate(t.points):
                    for (o, n_) in moved.values():
                        if (p - o).norm() < 0.5:
                            t.points[i] = n_; hit = True
                if hit:
                    X.save_tube(occ, t); changed_ids.add(tid)
        sol, rebuilt = _update(lib, changed_ids)
        _report("TubeFab - update assembly", sol.issues, f"Rebuilt: {', '.join(rebuilt) or 'none'}")

    _hook(cmd, execute, changed)


# ===========================================================================
# Slide brace end along its host (point connection)
# ===========================================================================

def slide_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    unit = F.design().unitsManager.defaultLengthUnits
    _tube_sel_input(inp, "tube", "Brace tube", 1, 1)
    _dropdown(inp, "end", "End", ["END A", "END B"], "END A")
    _tube_sel_input(inp, "host", "Host tube (blank = current)", 0, 1)
    inp.addValueInput("st", "Distance along host from its END A", unit, adsk.core.ValueInput.createByReal(0))
    inp.addBoolValueInput("rel", "Distance is relative to the current position", True, "", True)
    inp.addValueInput("radius", "Host search radius", unit, adsk.core.ValueInput.createByReal(2.5))
    inp.addBoolValueInput("fix", "Keep point fixed if the host disappears", True, "", False)

    def execute(a):
        lib = load_lib()
        ids = _sel_tubes(inp, "tube")
        if not ids:
            raise ValueError("select the brace")
        end = "A" if _sel(inp, "end") == "END A" else "B"
        sol = solve(F.current_project(lib))
        m = X.occ_map()
        occ, t = m[ids[0]]
        P = sol.geoms[t.id].end_point(end)
        hids = _sel_tubes(inp, "host")
        if hids:
            host = hids[0]
        else:
            found = E.find_host(sol.geoms, P, _mm(inp, "radius"), exclude=(t.id,))
            if not found:
                raise ValueError("no host tube near that end - pick one")
            host = found[0]
        cur, _ = E.host_station(sol.geoms[host], P)
        stn = cur + _mm(inp, "st") if inp.itemById("rel").value else _mm(inp, "st")
        t.hosted = dict(t.hosted or {})
        t.hosted[end] = {"host": host, "station": stn, "fixed_if_missing": inp.itemById("fix").value}
        X.save_tube(occ, t)
        s2 = F.load_settings(); s2.host_radius_mm = _mm(inp, "radius"); F.save_settings(s2)
        sol, rebuilt = _update(lib, {t.id})
        _report("TubeFab - point connection", sol.issues,
                f"{t.id} END {end} hosted on {host} at {stn:.1f} mm. Rebuilt: {', '.join(rebuilt) or 'none'}")

    _hook(cmd, execute)


# ===========================================================================
# Linked mirror + update assembly
# ===========================================================================

def mirror_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _tube_sel_input(inp, "tubes", "Tubes to mirror")
    _dropdown(inp, "plane", "Mirror about origin plane", PLANES, PLANES[0])

    def execute(a):
        lib = load_lib()
        m = X.occ_map()
        made = []
        for tid in _sel_tubes(inp, "tubes"):
            t = m[tid][1]
            tw = E.mirror_tube(t, F.next_tube_id(), _plane(_sel(inp, "plane")))
            F.build_tube(tw, lib); made.append(tw.id)
        sol, _ = _update(lib)
        _report("TubeFab - mirror", sol.issues, f"Linked mirrors: {', '.join(made)}. Edit the source and run "
                                                "Update Assembly; twins follow.")

    _hook(cmd, execute)


def update_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    inp.addTextBoxCommandInput("i", "", "Rebuild mirrored twins and hosted braces from their sources, "
                               "then re-cut every recorded joint.", 2, True)

    def execute(a):
        sol, rebuilt = _update(load_lib())
        _report("TubeFab - update assembly", sol.issues, f"Rebuilt: {', '.join(rebuilt) or 'none'}")

    _hook(cmd, execute)


# ===========================================================================
# Extract centrelines / reconcile imported tubes
# ===========================================================================

def extract_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    s = inp.addSelectionInput("bodies", "Tube bodies", "Select imported or modelled round-tube bodies")
    s.addSelectionFilter("Bodies"); s.addSelectionFilter("Faces")
    s.setSelectionLimits(1, 0)
    inp.addBoolValueInput("sketch", "Create editable centreline sketches", True, "", True)
    inp.addBoolValueInput("tube", "Reconcile: make TubeFab tubes (matching or draft die)", True, "", True)
    inp.addBoolValueInput("hide", "Hide the original bodies", True, "", True)

    def execute(a):
        lib = load_lib()
        s = inp.itemById("bodies")
        bodies = []
        for i in range(s.selectionCount):
            e = s.selection(i).entity
            b = e if isinstance(e, adsk.fusion.BRepBody) else e.body
            if b not in bodies:
                bodies.append(b)
        report, made, drafts = [], [], []
        for b in bodies:
            info = X.extract_centreline(b, inp.itemById("sketch").value)
            report.append(f"{b.name}: OD {info['od_mm']:.2f} mm, wall {info['wall_mm']:.2f} mm, "
                          f"{len(info['points']) - 2} bends {info['bend_radii_mm']}")
            if inp.itemById("tube").value:
                clr = info["bend_radii_mm"][0] if info["bend_radii_mm"] else 0.0
                if len(set(round(r, 1) for r in info["bend_radii_mm"])) > 1:
                    report.append("  several bend radii - saved to the library only; check dies per bend")
                die = None
                if clr:
                    die, new = X.match_or_draft_die(lib, info["od_mm"], info["wall_mm"], clr)
                    if new:
                        drafts.append(die.name)
                tid = F.next_tube_id()
                t = Tube(tid, info["points"], info["od_mm"], info["wall_mm"] or 3.05,
                         die_ids=[die.id] if die else [], name=f"from {b.name}")
                F.build_tube(t, lib); made.append(tid)
                if inp.itemById("hide").value:
                    b.isLightBulbOn = False
        lib.save(lib_path())
        msg = "\n".join(report) + (f"\nTubes: {', '.join(made)}" if made else "") + \
            (f"\nDraft dies created (review + calibrate): {', '.join(drafts)}" if drafts else "")
        ui().messageBox(msg, "TubeFab - extract / reconcile")

    _hook(cmd, execute)


# ===========================================================================
# Change tube die / match bends to dies
# ===========================================================================

def die_change_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    lib = load_lib()
    _tube_sel_input(inp, "tubes", "Tubes")
    _dropdown(inp, "die", "Die", [d.name for d in lib.dies.values()])
    inp.addStringValueInput("bends", "Bends (blank = all, e.g. 1,3)", "")
    inp.addBoolValueInput("follow", "Tube OD / wall follow the die", True, "", True)

    def execute(a):
        lib2 = load_lib()
        die = next(x for x in lib2.dies.values() if x.name == _sel(inp, "die"))
        which = [int(x) for x in inp.itemById("bends").value.replace(" ", "").split(",") if x]
        m = X.occ_map()
        sol = solve(F.current_project(lib2))
        ids = []
        for tid in _sel_tubes(inp, "tubes"):
            occ, t = m[tid]
            nb = len(sol.geoms[tid].bends)
            cur = [(t.die_ids[i] if i < len(t.die_ids) else (t.die_ids[-1] if t.die_ids else die.id))
                   for i in range(max(nb, 1))]
            for i in range(len(cur)):
                if not which or (i + 1) in which:
                    cur[i] = die.id
            t.die_ids = cur
            if inp.itemById("follow").value and not which:
                t.od_mm = die.od_mm
                if die.wall_mm:
                    t.wall_mm = die.wall_mm
            X.save_tube(occ, t); ids.append(tid)
        sol, rebuilt = _update(lib2, set(ids))
        _report("TubeFab - change die", sol.issues, f"Rebuilt: {', '.join(rebuilt)}")

    _hook(cmd, execute)


# ===========================================================================
# Diagnose body
# ===========================================================================

def diagnose_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    s = inp.addSelectionInput("b", "Body", "Select a body")
    s.addSelectionFilter("Bodies"); s.setSelectionLimits(1, 1)

    def execute(a):
        b = inp.itemById("b").selection(0).entity
        lines = [f"Body: {b.name} ({b.parentComponent.name})"]
        tid = _tube_of(b)
        try:
            info = X.analyse_body(b)
            lines.append(f"Recognised round tube: OD {info['od_mm']:.3f} mm, wall {info['wall_mm']:.3f} mm, "
                         f"{len(info['points']) - 2} bend(s), bend radii {info['bend_radii_mm']}")
        except ValueError as e:
            info = None
            lines.append(f"Not recognised as a round tube: {e}")
        if tid:
            sol = solve(F.current_project(load_lib()))
            g = sol.geoms[tid]
            r = sol.results[tid]
            lines.append(f"TubeFab tube {tid}: OD {g.tube.od_mm:.3f}, wall {g.tube.wall_mm:.3f}, "
                         f"dies {sorted({x.die_id for x in g.bends})}, blank {r.blank_mm:.1f} mm")
            lines.append(f"END A {r.cut_a.kind} {r.cut_a.hosts}, END B {r.cut_b.kind} {r.cut_b.hosts}")
            if info:
                ok_od = abs(info["od_mm"] - g.tube.od_mm) < 0.05
                ok_r = all(any(abs(x - b_.radius) < 0.5 for x in info["bend_radii_mm"]) for b_ in g.bends)
                lines.append(f"Model matches definition: OD {'yes' if ok_od else 'NO'}, "
                             f"bend radii {'yes' if ok_r else 'NO (die radius differs from modelled bends)'}")
            feats = X.recognise_wall_features(r, b)
            lines.append(f"Wall features (holes/slots) recognised: {len(feats)}")
            for i in sol.issues:
                if i.tube_id == tid:
                    lines.append(str(i))
        else:
            lines.append("No TubeFab definition on this body (use Extract / Reconcile).")
        ui().messageBox("\n".join(lines), "TubeFab - diagnose")

    _hook(cmd, execute)


# ===========================================================================
# Live marks
# ===========================================================================

def marks_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    inp.addBoolValueInput("on", "Show TubeFab marks", True, "", True)
    for layer, label in (("outline", "Assembly outlines (saddles)"), ("clamp", "Clamp references"),
                         ("bend", "Bend start / end"), ("id", "Tube IDs + bend info"),
                         ("datum", "Rotation datum (T0)"), ("feature", "Wall features"),
                         ("cutpath", "Cut paths")):
        inp.addBoolValueInput(f"l_{layer}", label, True, "", layer in MARKS_ON["layers"])
    inp.addBoolValueInput("pts", "Driving points", True, "", True)

    def execute(a):
        if not inp.itemById("on").value:
            MARKS_ON["on"] = False
            X.clear_marks()
            return
        layers = [l for l in ("outline", "clamp", "bend", "id", "datum", "feature", "cutpath")
                  if inp.itemById(f"l_{l}").value]
        MARKS_ON.update(on=True, layers=layers)
        X.show_marks(solve(F.current_project(load_lib())), layers, inp.itemById("pts").value)

    _hook(cmd, execute)


# ===========================================================================
# Tube mark layout + wall features
# ===========================================================================

def layout_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    unit = F.design().unitsManager.defaultLengthUnits
    _tube_sel_input(inp, "tube", "Tube", 1, 1)
    _dropdown(inp, "feed", "Feed direction", ["auto", "A>B", "B>A"], "auto")
    _dropdown(inp, "idfrom", "Part number from", ["END A", "END B", "Centre"], "END A")
    inp.addValueInput("idoff", "Part number offset", unit, adsk.core.ValueInput.createByString("40 mm"))
    inp.addValueInput("idth", "Part number rotation (theta)", "deg", adsk.core.ValueInput.createByString("90 deg"))
    s = F.load_settings()
    inp.addValueInput("scale", "ID / bend text scale (0.25 - 4)", "", adsk.core.ValueInput.createByReal(s.etch_scale))
    _dropdown(inp, "style", "Etching", ["single-line", "stencil (cut-through)"],
              "single-line" if s.etch_style == "single" else "stencil (cut-through)")
    inp.addTextBoxCommandInput("feats", "Wall features", "", 4, True)
    inp.addStringValueInput("modes", "Feature modes (e.g. F1=cut, F2=mark, F3=skip)", "")
    state = {}

    def changed(a):
        if a.input.id == "tube":
            ids = _sel_tubes(inp, "tube")
            if not ids:
                return
            lib = load_lib()
            sol = solve(F.current_project(lib))
            occ, t = X.occ_map()[ids[0]]
            feats = X.recognise_wall_features(sol.results[t.id], occ.component.bRepBodies.item(0))
            old = {f["id"]: f.get("mode", "cut") for f in (t.features or [])}
            for f in feats:
                f["mode"] = old.get(f["id"], "cut")
            state["feats"], state["tube"], state["occ"] = feats, t, occ
            inp.itemById("feats").text = "\n".join(
                f"{f['id']}: {f['mode']} at {min(p[0] for p in f['loop']):.1f}-{max(p[0] for p in f['loop']):.1f} mm"
                for f in feats) or "none recognised"
            lay = t.marks or {}
            inp.itemById("modes").value = ", ".join(f"{f['id']}={f['mode']}" for f in feats)
            for it in inp.itemById("feed").listItems:
                it.isSelected = it.name == (t.feed or "auto")

    def execute(a):
        if "tube" not in state:
            raise ValueError("select a tube")
        t, occ = state["tube"], state["occ"]
        modes = dict(x.strip().split("=") for x in inp.itemById("modes").value.split(",") if "=" in x)
        for f in state["feats"]:
            f["mode"] = modes.get(f["id"], f["mode"]).strip()
        t.features = state["feats"]
        t.feed = "" if _sel(inp, "feed") == "auto" else _sel(inp, "feed")
        t.marks = {"id_from": {"END A": "A", "END B": "B", "Centre": "C"}[_sel(inp, "idfrom")],
                   "id_offset_mm": _mm(inp, "idoff"),
                   "id_theta_deg": math.degrees(inp.itemById("idth").value)}
        X.save_tube(occ, t)
        s = F.load_settings()
        s.etch_scale = max(0.25, min(4.0, inp.itemById("scale").value))
        s.etch_style = "single" if _sel(inp, "style").startswith("single") else "stencil"
        F.save_settings(s)
        if MARKS_ON["on"]:
            X.show_marks(solve(F.current_project(load_lib())), MARKS_ON["layers"])

    _hook(cmd, execute, changed)


# ===========================================================================
# Joints: per-joint override, tube to plate
# ===========================================================================

def joint_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _tube_sel_input(inp, "cut", "Tube to cut", 1, 1)
    _dropdown(inp, "end", "End", ["END A", "END B"], "END A")
    _dropdown(inp, "kind", "Joint", ["cope", "miter", "square", "auto (remove override)"], "cope")
    _tube_sel_input(inp, "fit", "Fit against", 0, 0)

    def execute(a):
        tid = _sel_tubes(inp, "cut")[0]
        end = "A" if _sel(inp, "end") == "END A" else "B"
        ov = [o for o in F._load_attr("overrides", []) if not (o["tube"] == tid and o["end"] == end)]
        kind = _sel(inp, "kind")
        if not kind.startswith("auto"):
            ov.append({"tube": tid, "end": end, "kind": kind, "hosts": _sel_tubes(inp, "fit")})
        F.design().attributes.add(F.GROUP, "overrides", json.dumps(ov))
        sol, _ = _update(load_lib())
        _report("TubeFab - joint", sol.issues, f"{tid} END {end}: {kind}")

    _hook(cmd, execute)


def plate_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _tube_sel_input(inp, "tube", "Tube", 1, 1)
    s = inp.addSelectionInput("face", "Plate face", "Planar face of the plate")
    s.addSelectionFilter("PlanarFaces"); s.setSelectionLimits(1, 1)
    inp.addBoolValueInput("hole", "Cut an opening in the plate (tube passes through)", True, "", False)
    inp.addValueInput("clr", "Opening clearance", "mm", adsk.core.ValueInput.createByString("0.5 mm"))

    def execute(a):
        lib = load_lib()
        tid = _sel_tubes(inp, "tube")[0]
        face = inp.itemById("face").selection(0).entity
        pl = face.geometry
        P = F.mm_of(pl.origin)
        n = V3(pl.normal.x, pl.normal.y, pl.normal.z)
        sol = solve(F.current_project(lib))
        g = sol.geoms[tid]
        end = min(("A", "B"), key=lambda e: abs((g.end_point(e) - P).dot(n)))
        plates = [p for p in F._load_attr("plates", []) if not (p["tube"] == tid and p["end"] == end)]
        if inp.itemById("hole").value:
            # tube passes through: opening in the plate following the section and angle
            tbm = adsk.fusion.TemporaryBRepManager.get()
            st = g.straights[0] if end == "A" else g.straights[-1]
            r = g.tube.od_mm / 2 + inp.itemById("clr").value * 10
            cyl = tbm.createCylinderOrCone(F.p3(st.p0 - st.d * 500), r * F.CM, F.p3(st.p1 + st.d * 500), r * F.CM)
            body = face.body
            comp = body.parentComponent
            if F.design().designType == adsk.fusion.DesignTypes.ParametricDesignType:
                bf = comp.features.baseFeatures.add(); bf.startEdit()
                tool = comp.bRepBodies.add(cyl, bf); bf.finishEdit()
                tool = bf.bodies.item(0)
            else:
                tool = comp.bRepBodies.add(cyl)
            col = adsk.core.ObjectCollection.create(); col.add(tool)
            ci = comp.features.combineFeatures.createInput(body, col)
            ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
            comp.features.combineFeatures.add(ci)
        else:
            plates.append({"tube": tid, "end": end, "point": list(P), "normal": list(n)})
        F.design().attributes.add(F.GROUP, "plates", json.dumps(plates))
        sol, _ = _update(lib)
        _report("TubeFab - tube to plate", sol.issues, f"{tid} END {end} trimmed to the plate face")

    _hook(cmd, execute)


# ===========================================================================
# Gussets
# ===========================================================================

def gusset_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _dropdown(inp, "kind", "Gusset", ["Taco (lipped, on top)", "Flat (in plane)", "Pillar (two points to a tube)"],
              "Taco (lipped, on top)")
    _tube_sel_input(inp, "tubes", "Two connected tubes / pillar tube", 1, 2)
    s = inp.addSelectionInput("pts", "Pillar points", "Two points (e.g. scan points)")
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        s.addSelectionFilter(f)
    s.setSelectionLimits(0, 2)
    _len(inp, "l1", "Leg along tube 1", 100.0)
    _len(inp, "l2", "Leg along tube 2", 100.0)
    _len(inp, "t", "Thickness", 3.0)
    _len(inp, "lip", "Lip (taco)", 12.0)
    _len(inp, "sc", "Scallop depth (flat)", 0.0)

    def execute(a):
        lib = load_lib()
        sol = solve(F.current_project(lib))
        ids = _sel_tubes(inp, "tubes")
        kind = _sel(inp, "kind").split()[0].lower()
        if kind == "pillar":
            s = inp.itemById("pts")
            if s.selectionCount != 2 or not ids:
                raise ValueError("pick the tube and two points")
            gd = GU.pillar_gusset(F.world_point(s.selection(0).entity), F.world_point(s.selection(1).entity),
                                  sol.geoms[ids[0]], _mm(inp, "t"))
        else:
            if len(ids) != 2:
                raise ValueError("select the two connected tubes")
            g1, g2 = sol.geoms[ids[0]], sol.geoms[ids[1]]
            best = min(((e1, e2, (g1.end_point(e1) - g2.end_point(e2)).norm()) for e1 in "AB" for e2 in "AB"),
                       key=lambda x: x[2])
            if best[2] > 1.0:
                # T joint: g1 end lands on g2 interior
                e1 = min("AB", key=lambda e: g2.locate(g1.end_point(e))["dist"])
                node = g1.end_point(e1)
                a1 = -g1.end_axis_out(e1)
                loc = g2.locate(node)
                a2 = loc["axis"] if loc["axis"].dot(a1) >= 0 else -loc["axis"]
            else:
                node = g1.end_point(best[0])
                a1, a2 = -g1.end_axis_out(best[0]), -g2.end_axis_out(best[1])
            r1, r2 = g1.tube.od_mm / 2, g2.tube.od_mm / 2
            if kind == "taco":
                gd = GU.taco_gusset(node, a1, a2, r1, r2, _mm(inp, "l1"), _mm(inp, "l2"), _mm(inp, "t"),
                                    lip=_mm(inp, "lip"))
            else:
                gd = GU.flat_gusset(node, a1, a2, r1, r2, _mm(inp, "l1"), _mm(inp, "l2"), _mm(inp, "t"),
                                    scallop=_mm(inp, "sc"))
        X.build_gusset(gd, f"TF gusset {kind}")
        ui().messageBox(f"{kind.title()} gusset added (preview geometry). Flat pattern DXF is written on export.",
                        "TubeFab - gusset")

    _hook(cmd, execute)


# ===========================================================================
# Scan references
# ===========================================================================

def scan_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    _dropdown(inp, "kind", "Target", ["Ball target (sphere)", "Round tube section (3+ points)",
                                      "Square / rectangular section (4 points)"], "Ball target (sphere)")
    s = inp.addSelectionInput("mesh", "Scan mesh", "Mesh body of the scan")
    s.addSelectionFilter("MeshBodies"); s.setSelectionLimits(0, 1)
    p = inp.addSelectionInput("pick", "Pick on target / section points", "Points")
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        p.addSelectionFilter(f)
    p.setSelectionLimits(1, 0)
    _len(inp, "ball", "Ball diameter", 25.4)
    inp.addBoolValueInput("accept", "Place the point (untick to inspect only)", True, "", True)

    def execute(a):
        kind = _sel(inp, "kind")
        pk = inp.itemById("pick")
        picks = [F.world_point(pk.selection(i).entity) for i in range(pk.selectionCount)]
        if kind.startswith("Ball"):
            m = inp.itemById("mesh")
            if not m.selectionCount:
                raise ValueError("select the scan mesh")
            c, r, rms, n = X.ball_target(m.selection(0).entity, picks[0], _mm(inp, "ball"))
            msg = (f"Ball centre ({c.x:.3f}, {c.y:.3f}, {c.z:.3f}) mm, fitted dia {2 * r:.3f} mm "
                   f"(nominal {_mm(inp, 'ball'):.3f}), rms {rms:.3f} mm from {n} scan points")
        elif kind.startswith("Round"):
            c, r, nrm, rms = E.fit_circle_3d(picks)
            msg = f"Section centre ({c.x:.3f}, {c.y:.3f}, {c.z:.3f}) mm, dia {2 * r:.3f} mm, rms {rms:.3f}"
        else:
            if len(picks) < 4:
                raise ValueError("pick the 4 corners")
            c = sum(picks, V3()) / len(picks)
            msg = f"Section centre ({c.x:.3f}, {c.y:.3f}, {c.z:.3f}) mm"
        if inp.itemById("accept").value:
            X.add_point(c, "TubeFab scan references")
            msg += "\nPoint placed in sketch 'TubeFab scan references'. Tube tools build round tube only."
        ui().messageBox(msg, "TubeFab - scan reference")

    _hook(cmd, execute)


# ===========================================================================
# Project import
# ===========================================================================

def import_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    inp.addBoolValueInput("new", "Open in a new design", True, "", True)

    def execute(a):
        dlg = ui().createFileDialog()
        dlg.title = "Open a TubeFab project"
        dlg.filter = "TubeFab project (*.tubefab.json;*.json)"
        if dlg.showOpen() != adsk.core.DialogResults.DialogOK:
            return
        with open(dlg.filename, encoding="utf-8") as f:
            text = f.read()
        lib = load_lib()
        proj = X.import_project(text, lib, inp.itemById("new").value)
        lib.save(lib_path())
        sol, _ = _update(lib)
        _report("TubeFab - import", sol.issues, f"Imported {len(proj.tubes)} tubes.")

    _hook(cmd, execute)


# ===========================================================================
# Palette (guided workflow)
# ===========================================================================

PALETTE_ID = "TubeFabPalette"
WORKFLOW = [
    ("Start here", [("TubeFab_AutoCage", "Auto cage from scan (one click)")]),
    ("Set up", [("TubeFab_Dies", "1. Review dies + calibrate")]),
    ("Design", [("TubeFab_Sketch3D", "3D tube sketch"), ("TubeFab_Place", "Place points"),
                ("TubeFab_Tube", "Tube from lines / points"), ("TubeFab_Extract", "Extract / reconcile imported"),
                ("TubeFab_Scan", "Scan references"), ("TubeFab_Anchors", "Tube anchors")]),
    ("Revise", [("TubeFab_Edit", "Edit points / update from points"), ("TubeFab_Slide", "Slide brace end"),
                ("TubeFab_Mirror", "Linked mirror"), ("TubeFab_Update", "Update assembly"),
                ("TubeFab_DieChange", "Change tube die")]),
    ("Joints", [("TubeFab_Cope", "Cope, check & order"), ("TubeFab_Joint", "Joint override"),
                ("TubeFab_Plate", "Tube to plate"), ("TubeFab_Gusset", "Gussets")]),
    ("Mark", [("TubeFab_Marks", "Show marks"), ("TubeFab_Layout", "Mark layout + wall features"),
              ("TubeFab_Diagnose", "Diagnose body")]),
    ("Rulebook", [("TubeFab_Roles", "Tag members (roles)"), ("TubeFab_Rules", "Rulebook check"),
                  ("TubeFab_RulesReport", "Re-run check")]),
    ("Output", [("TubeFab_Export", "Export shop files"), ("TubeFab_Import", "Import project")]),
]


def palette_html():
    rows = []
    for grp, items in WORKFLOW:
        rows.append(f"<h3>{grp}</h3>")
        for cid, label in items:
            rows.append(f'<button onclick="go(\'{cid}\')">{label}</button>')
    return ("<!doctype html><html><head><meta charset='utf-8'><style>"
            "body{font:13px Segoe UI,Arial;margin:8px;background:#f6f7f9}h3{margin:10px 0 4px;font-size:13px;color:#555}"
            "button{display:block;width:100%;margin:3px 0;padding:6px;text-align:left;border:1px solid #ccd;"
            "border-radius:4px;background:#fff;cursor:pointer}button:hover{background:#e8f0ff}"
            "#st{font-size:12px;color:#333;background:#fff;border:1px solid #dde;padding:6px;border-radius:4px}"
            "</style></head><body><div id='st'>TubeFab</div>" + "".join(rows) +
            "<script>function go(c){adsk.fusionSendData('run',c)}"
            "function st(){try{var p=adsk.fusionSendData('status','');"
            "if(p&&p.then){p.then(function(r){document.getElementById('st').innerHTML=r})}"
            "else if(p){document.getElementById('st').innerHTML=p}}catch(e){}}"
            "window.addEventListener('load',function(){setTimeout(st,300);setInterval(st,5000)});"
            "window.fusionJavaScriptHandler={handle:function(a,d){if(a==='status'){document.getElementById('st').innerHTML=d}return 'ok'}};"
            "</script></body></html>")


class _PaletteIn(adsk.core.HTMLEventHandler):
    def notify(self, args):
        try:
            if args.action == "run":
                cd = ui().commandDefinitions.itemById(args.data)
                if cd:
                    cd.execute()
                args.returnData = "ok"
            elif args.action == "status":
                args.returnData = palette_status()
        except Exception:
            pass


def palette_status():
    try:
        proj = F.current_project(load_lib())
        if not proj.tubes:
            return "TubeFab - no tubes in this design yet"
        sol = solve(proj)
        e = sum(1 for i in sol.issues if i.severity == "error")
        w = sum(1 for i in sol.issues if i.severity == "warning")
        return f"<b>{len(sol.geoms)} tubes</b> - {e} errors, {w} warnings"
    except Exception as ex:
        return f"TubeFab - {ex}"


def show_palette():
    u = ui()
    pal = u.palettes.itemById(PALETTE_ID)
    if pal is not None and (".." in (pal.htmlFileURL or "") or "%5C" in (pal.htmlFileURL or "")
                            or "\\" in (pal.htmlFileURL or "")):
        pal.deleteMe(); pal = None
    if pal is None:
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.normpath(os.path.join(here, "..", "resources", "palette.html"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(palette_html())
        url = path.replace("\\", "/")          # backslashes break the palette's file URL
        pal = u.palettes.add(PALETTE_ID, "TubeFab", url, True, True, True, 260, 640)
        pal.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateRight
        h = _PaletteIn(); pal.incomingFromHTML.add(h); HANDLERS.append(h)
    pal.isVisible = True
    try:
        proj = F.current_project(load_lib())
        sol = solve(proj) if proj.tubes else None
        if sol:
            e = sum(1 for i in sol.issues if i.severity == "error")
            w = sum(1 for i in sol.issues if i.severity == "warning")
            pal.sendInfoToHTML("status", f"{len(sol.geoms)} tubes - {e} errors, {w} warnings")
    except Exception:
        pass


def palette_created(args):
    def execute(a):
        show_palette()
    _hook(args.command, execute)
    try:
        args.command.isAutoExecute = True
    except Exception:
        pass


EXT_COMMANDS = [
    ("TubeFab_Palette", "TubeFab Palette", "Guided workflow", "tube", palette_created),
    ("TubeFab_Sketch3D", "3D Tube Sketch", "Typed / picked points, planes (W), mirror, loops", "tube", sketch3d_created),
    ("TubeFab_Place", "Place Points", "Points by offsets or along a tube", "tube", place_created),
    ("TubeFab_Anchors", "Tube Anchors", "Snap points at ends, tangents, midpoints", "tube", anchors_created),
    ("TubeFab_Edit", "Edit Points / Update", "Move driving points (triad), joints follow", "tube", edit_created),
    ("TubeFab_Slide", "Slide Brace End", "Host a brace end on a tube and slide it", "tube", slide_created),
    ("TubeFab_Mirror", "Linked Mirror", "Mirrored twins that follow the source", "tube", mirror_created),
    ("TubeFab_Update", "Update Assembly", "Rebuild linked tubes and re-cut", "cope", update_created),
    ("TubeFab_Extract", "Extract / Reconcile", "Centrelines and TubeFab tubes from bodies", "tube", extract_created),
    ("TubeFab_DieChange", "Change Tube Die", "Assign dies per bend or whole tube", "dies", die_change_created),
    ("TubeFab_Diagnose", "Diagnose Body", "What TubeFab recognises in a body", "dies", diagnose_created),
    ("TubeFab_Marks", "Show Marks", "Live viewport marks by layer", "cope", marks_created),
    ("TubeFab_Layout", "Mark Layout", "Feed, part-number position, etching, wall features", "cope", layout_created),
    ("TubeFab_Joint", "Joint Override", "Fit against / tubes to cut per joint", "cope", joint_created),
    ("TubeFab_Plate", "Tube to Plate", "Trim to a plate face or cut an opening", "cope", plate_created),
    ("TubeFab_Gusset", "Gussets", "Taco, flat and pillar gussets (preview)", "cope", gusset_created),
    ("TubeFab_Scan", "Scan References", "Ball targets and tube sections from scans", "tube", scan_created),
    ("TubeFab_Import", "Import Project", "Open a .tubefab.json project", "export", import_created),
]

from .commands_shop import SHOP_COMMANDS  # noqa: E402
EXT_COMMANDS += SHOP_COMMANDS
from .commands_rules import RULE_COMMANDS  # noqa: E402
EXT_COMMANDS += RULE_COMMANDS
from .commands_cagegen import CAGEGEN_COMMANDS  # noqa: E402
EXT_COMMANDS += CAGEGEN_COMMANDS
