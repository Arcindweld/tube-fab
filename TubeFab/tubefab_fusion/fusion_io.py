"""Bridge between Autodesk Fusion and the TubeFab core.

Fusion's API works in centimetres; the core works in millimetres.
Each tube lives in its own component.  Its definition (apex points in
component space, OD, wall, dies, material) is stored as a JSON attribute
on the component (group "TubeFab", name "tube"), so the model can be read
back, re-solved and re-cut at any time.
"""
import json
import math

import adsk.core
import adsk.fusion

from ..tubefab_core.tube import Tube, TubeGeometry
from ..tubefab_core.vec import V3, rotate
from ..tubefab_core.project import Project, Settings
from ..tubefab_core.dies import DieLibrary

GROUP = "TubeFab"
CM = 0.1      # mm -> cm


def app():
    return adsk.core.Application.get()


def design():
    d = adsk.fusion.Design.cast(app().activeProduct)
    if not d:
        raise RuntimeError("Open a Fusion design (Design workspace) first.")
    return d


def p3(v_mm):
    return adsk.core.Point3D.create(v_mm[0] * CM, v_mm[1] * CM, v_mm[2] * CM)


def mm_of(p):
    return V3(p.x / CM, p.y / CM, p.z / CM)


# ---------------------------------------------------------------------------
# reading selections
# ---------------------------------------------------------------------------

def world_point(entity):
    """World position (mm) of a selected point-like entity."""
    if isinstance(entity, adsk.fusion.SketchPoint):
        return mm_of(entity.worldGeometry)
    if isinstance(entity, adsk.fusion.ConstructionPoint):
        return mm_of(entity.geometry)
    if isinstance(entity, adsk.fusion.BRepVertex):
        return mm_of(entity.geometry)
    raise ValueError(f"cannot use {entity.objectType} as a point")


def line_segment(entity):
    if isinstance(entity, adsk.fusion.SketchLine):
        return (tuple(mm_of(entity.startSketchPoint.worldGeometry)),
                tuple(mm_of(entity.endSketchPoint.worldGeometry)))
    if isinstance(entity, adsk.fusion.BRepEdge) and isinstance(entity.geometry, adsk.core.Line3D):
        g = entity.geometry
        return tuple(mm_of(g.startPoint)), tuple(mm_of(g.endPoint))
    raise ValueError(f"cannot use {entity.objectType} as a centreline segment")


# ---------------------------------------------------------------------------
# tube components
# ---------------------------------------------------------------------------

def tube_occurrences():
    """[(occurrence, Tube)] for every TubeFab tube in the design (world coords)."""
    out = []
    root = design().rootComponent
    for occ in root.allOccurrences:
        comp = occ.component
        a = comp.attributes.itemByName(GROUP, "tube")
        if not a:
            continue
        t = Tube.from_dict(json.loads(a.value))
        m = occ.transform2
        pts = []
        for p in t.points:
            q = p3(p)
            q.transformBy(m)
            pts.append(mm_of(q))
        t.points = pts
        out.append((occ, t))
    return out


def next_tube_id(prefix="T"):
    used = {t.id for _, t in tube_occurrences()}
    i = 1
    while f"{prefix}{i:02d}" in used:
        i += 1
    return f"{prefix}{i:02d}"


def ensure_multi_component():
    """TubeFab makes one component per tube.  Fusion's Part Design documents allow only one
    component, so switch such a document to Hybrid (parts + assemblies)."""
    des = design()
    try:
        if des.designIntent == adsk.fusion.DesignIntentTypes.PartDesignIntentType:
            des.designIntent = adsk.fusion.DesignIntentTypes.HybridDesignIntentType
    except AttributeError:
        return                               # older Fusion: no design intent
    except Exception as e:
        raise RuntimeError("This is a Part Design, which holds only one component. TubeFab makes one "
                           "component per tube: create the cage in a Hybrid or Assembly design "
                           f"(Fusion refused to switch it: {e})")


def build_tube(tube, lib):
    """Create a component with the centreline sketch and a hollow pipe body."""
    geom = TubeGeometry(tube, lib)          # raises on bad input; issues are returned
    ensure_multi_component()
    des = design()
    root = des.rootComponent
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    comp = occ.component
    comp.name = f"TF {tube.id}" + (f" {tube.name}" if tube.name else "")
    sk = comp.sketches.add(comp.xYConstructionPlane)
    sk.name = f"{tube.id} centreline"
    sk.isComputeDeferred = True
    lines = sk.sketchCurves.sketchLines
    arcs = sk.sketchCurves.sketchArcs
    prev = None
    first = None

    def to_sk(v):
        return sk.modelToSketchSpace(p3(v))

    for j, s in enumerate(geom.straights):
        if s.length > 1e-4:
            a = prev if prev is not None else to_sk(s.p0)
            ln = lines.addByTwoPoints(a, to_sk(s.p1))
            prev = ln.endSketchPoint
            first = first or ln
        if j < len(geom.bends):
            b = geom.bends[j]
            mid = b.center + rotate(b.t_start - b.center, b.normal, b.angle / 2.0)
            a = prev if prev is not None else to_sk(b.t_start)
            try:
                arc = arcs.addByThreePoints(a, to_sk(mid), to_sk(b.t_end))
                # arcs are stored CCW: pick whichever end is the far end
                e = arc.endSketchPoint
                if (mm_of(e.worldGeometry) - b.t_end).norm() > 0.01:
                    e = arc.startSketchPoint
                prev = e
                first = first or arc
            except Exception:
                # fallback: fitted spline through points on the arc
                pc = adsk.core.ObjectCollection.create()
                for k in range(9):
                    pc.add(to_sk(b.center + rotate(b.t_start - b.center, b.normal, b.angle * k / 8)))
                spl = sk.sketchCurves.sketchFittedSplines.add(pc)
                prev = spl.endSketchPoint
                first = first or spl
    sk.isComputeDeferred = False
    path = comp.features.createPath(first, True)
    pipes = comp.features.pipeFeatures
    pin = pipes.createInput(path, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    pin.sectionType = adsk.fusion.PipeSectionTypes.CircularPipeSectionType
    pin.sectionSize = adsk.core.ValueInput.createByReal(tube.od_mm * CM)
    pin.sectionThickness = adsk.core.ValueInput.createByReal(tube.wall_mm * CM)
    pipe = pipes.add(pin)
    pipe.name = f"{tube.id} tube"
    try:
        pipe.bodies.item(0).name = tube.id
    except Exception:
        pass
    comp.attributes.add(GROUP, "tube", json.dumps(tube.to_dict()))
    return occ, geom


# ---------------------------------------------------------------------------
# settings + project
# ---------------------------------------------------------------------------

def load_settings():
    a = design().attributes.itemByName(GROUP, "settings")
    return Settings.from_dict(json.loads(a.value)) if a else Settings()


def save_settings(s):
    design().attributes.add(GROUP, "settings", json.dumps(s.to_dict()))


def load_order():
    a = design().attributes.itemByName(GROUP, "order")
    return json.loads(a.value) if a else []


def save_order(order):
    design().attributes.add(GROUP, "order", json.dumps(order))


def _load_attr(name, default):
    a = design().attributes.itemByName(GROUP, name)
    return json.loads(a.value) if a else default


def current_project(lib):
    tubes = [t for _, t in tube_occurrences()]
    return Project(tubes=tubes, lib=lib, settings=load_settings(), assembly_order=load_order(),
                   plates=_load_attr("plates", []), joint_overrides=_load_attr("overrides", []),
                   rules=_load_attr("rules", {}))


# ---------------------------------------------------------------------------
# end cuts in the model
# ---------------------------------------------------------------------------

def _clear_cuts(comp):
    a = comp.attributes.itemByName(GROUP, "cuts")
    if not a:
        return
    names = json.loads(a.value)
    feats = comp.features
    for nm in names.get("combine", []):
        f = feats.combineFeatures.itemByName(nm)
        if f:
            f.deleteMe()
    for nm in names.get("base", []):
        f = feats.baseFeatures.itemByName(nm)
        if f:
            f.deleteMe()
    a.deleteMe()


def _cutter_for(cut, res_by_id, geom):
    """Temporary B-Rep cutter (world coords, cm) for one end cut."""
    tbm = adsk.fusion.TemporaryBRepManager.get()
    bodies = []
    P, a, u, v = geom.end_frame(cut.end)
    big = geom.tube.od_mm * 4 + 200.0
    if cut.kind == "cope":
        for hid in cut.hosts:
            h = res_by_id[hid].geom
            loc = h.locate(P)
            if loc["kind"] == "straight":
                s = h.straights[loc["index"]]
                p0 = s.p0 - s.d * h.tube.od_mm
                p1 = s.p1 + s.d * h.tube.od_mm
            else:
                p0 = loc["point"] - loc["axis"] * h.tube.od_mm * 2
                p1 = loc["point"] + loc["axis"] * h.tube.od_mm * 2
            bodies.append(tbm.createCylinderOrCone(p3(p0), h.tube.od_mm / 2 * CM,
                                                   p3(p1), h.tube.od_mm / 2 * CM))
    elif cut.kind in ("miter", "plate"):
        # half-space beyond the cut plane, built as a big box
        if cut.kind == "miter":
            other = res_by_id[cut.hosts[0]].geom
            oend = "A" if (other.end_point("A") - P).norm() < (other.end_point("B") - P).norm() else "B"
            n = (a - other.end_axis_out(oend)).unit()
            origin = P - n * (cut.fitup_gap_mm / 2.0)
        else:
            return bodies    # plate trims come from the plate geometry itself
        # box centred big/2 beyond the plane along n
        c = origin + n * (big / 2.0)
        ref = V3(0, 0, 1) if abs(n.z) < 0.9 else V3(1, 0, 0)
        l = (ref - n * ref.dot(n)).unit()
        w = n.cross(l)
        obb = adsk.core.OrientedBoundingBox3D.create(
            p3(c), adsk.core.Vector3D.create(l.x, l.y, l.z), adsk.core.Vector3D.create(w.x, w.y, w.z),
            big * CM, big * CM, big * CM)
        # OrientedBoundingBox3D: length along l, width along w, height along l x w (= n)
        bodies.append(tbm.createBox(obb))
    return bodies


def apply_cuts(sol, occ_by_id):
    """Cut every tube body to its solved end cuts (re-runnable)."""
    des = design()
    parametric = des.designType == adsk.fusion.DesignTypes.ParametricDesignType
    report = []
    for tid, res in sol.results.items():
        occ = occ_by_id[tid]
        comp = occ.component
        _clear_cuts(comp)
        cutters = []
        for cut in (res.cut_a, res.cut_b):
            if cut.kind == "square":
                continue
            cutters += _cutter_for(cut, sol.results, res.geom)
        if not cutters:
            continue
        inv = occ.transform2.copy()
        inv.invert()
        tbm = adsk.fusion.TemporaryBRepManager.get()
        for b in cutters:
            tbm.transform(b, inv)        # world -> component space
        body = comp.bRepBodies.item(0)
        names = {"base": [], "combine": []}
        tools = adsk.core.ObjectCollection.create()
        if parametric:
            bf = comp.features.baseFeatures.add()
            bf.name = f"TubeFab cutters {tid}"
            bf.startEdit()
            for b in cutters:
                tools.add(comp.bRepBodies.add(b, bf))
            bf.finishEdit()
            names["base"].append(bf.name)
            # bodies added inside the base feature: fetch them back from the feature
            tools = adsk.core.ObjectCollection.create()
            for i in range(bf.bodies.count):
                tools.add(bf.bodies.item(i))
        else:
            for b in cutters:
                tools.add(comp.bRepBodies.add(b))
        ci = comp.features.combineFeatures.createInput(body, tools)
        ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
        ci.isKeepToolBodies = False
        cf = comp.features.combineFeatures.add(ci)
        cf.name = f"TubeFab cut {tid}"
        names["combine"].append(cf.name)
        comp.attributes.add(GROUP, "cuts", json.dumps(names))
        report.append(tid)
    return report


def export_cad(sol, occ_by_id, folder, formats=("step", "igs")):
    """CAD files of each tube as modelled.  Fusion Personal licences block
    STEP/IGES export through the API; in that case each tube falls back to
    STL (allowed on every licence) and the restriction is reported."""
    import os
    em = design().exportManager
    files, notes = [], []
    blocked = set()
    makers = {"step": em.createSTEPExportOptions, "igs": em.createIGESExportOptions}
    for tid in sol.order:
        if tid not in occ_by_id:
            continue
        comp = occ_by_id[tid].component
        wrote = False
        for ext in formats:
            if ext in blocked:
                continue
            p = os.path.join(folder, f"{tid}.{ext}")
            try:
                em.execute(makers[ext](p, comp))
                files.append(p); wrote = True
            except RuntimeError as e:
                if "restricted" in str(e).lower():
                    blocked.add(ext)
                    notes.append(f"{ext.upper()} export is not allowed on this Fusion licence")
                else:
                    raise
        if not wrote:
            p = os.path.join(folder, f"{tid}.stl")
            o = em.createSTLExportOptions(comp.bRepBodies.item(0), p)
            o.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
            em.execute(o)
            files.append(p)
    if blocked and any(f.endswith(".stl") for f in files):
        notes.append("STL written instead where no CAD format was allowed")
    return files, sorted(set(notes))
