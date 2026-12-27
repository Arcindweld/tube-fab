"""Build a solved frame in Fusion and read it back.

One component per member inside a "Frame" component.  Each member component has its
own axes (X = width, Y = height, Z = along the member), so its timeline is what a
drafter would draw: section sketch, extrude, corner fillets, and for an angled end a
dimensioned cut line, a plane through it and a split.  Section sizes and lengths are
user parameters.  Coped ends are cut with the host's outside shape.
Fusion works in cm; the core works in mm.
"""
import json
import math
import re

import adsk.core
import adsk.fusion

from ..framefab_core.frame import Frame, solve
from ..framefab_core.shared.vec import V3

GROUP = "FrameFab"
CM = 0.1


def app():
    return adsk.core.Application.get()


def design():
    d = adsk.fusion.Design.cast(app().activeProduct)
    if not d:
        raise RuntimeError("Open a Fusion design first.")
    return d


def _p(x, y, z=0.0):
    return adsk.core.Point3D.create(x * CM, y * CM, z * CM)


def _vec(v):
    return adsk.core.Vector3D.create(v[0], v[1], v[2])


def _s(text):
    return adsk.core.ValueInput.createByString(text)


def _mm(p):
    return V3(p.x / CM, p.y / CM, p.z / CM)


def ensure_ready():
    des = design()
    if des.designType != adsk.fusion.DesignTypes.ParametricDesignType:
        raise RuntimeError("FrameFab needs design history. Right-click the top of the browser and choose "
                           "Capture Design History.")
    try:
        part = des.designIntent == adsk.fusion.DesignIntentTypes.PartDesignIntentType
    except AttributeError:
        return des                              # older Fusion: no design intent
    if part:
        try:
            des.designIntent = adsk.fusion.DesignIntentTypes.HybridDesignIntentType
        except Exception as e:
            raise RuntimeError("This is a Part Design, which holds only one component. Start a Hybrid or "
                               f"Assembly design for the frame. (Fusion refused to switch it: {e})")
    return des


# -- stored frame -----------------------------------------------------------

def load_frame():
    a = design().attributes.itemByName(GROUP, "frame")
    return Frame.from_dict(json.loads(a.value)) if a else Frame()


def save_frame(fr):
    design().attributes.add(GROUP, "frame", json.dumps(fr.to_dict()))


def line_ends(entity):
    if isinstance(entity, adsk.fusion.SketchLine):
        return tuple(_mm(entity.startSketchPoint.worldGeometry)), tuple(_mm(entity.endSketchPoint.worldGeometry))
    if isinstance(entity, adsk.fusion.BRepEdge) and isinstance(entity.geometry, adsk.core.Line3D):
        g = entity.geometry
        return tuple(_mm(g.startPoint)), tuple(_mm(g.endPoint))
    raise ValueError("Pick straight sketch lines or straight edges.")


def refresh_lines(fr):
    """Re-read every member's line.  Returns the members whose line is gone."""
    des, lost = design(), []
    for m in fr.members:
        if not m.token:
            continue
        try:
            found = [e for e in des.findEntityByToken(m.token) if e and e.isValid]
            m.p0, m.p1 = line_ends(found[0])
        except Exception:
            lost.append(m.id)
    return lost


def next_id(fr):
    n = max([int(x[1]) for x in (re.fullmatch(r"M(\d+)", m.id) for m in fr.members) if x] + [0])
    return f"M{n + 1:02d}"


# -- building ---------------------------------------------------------------

def _param(name, expr, unit, comment):
    ps = design().userParameters
    p = ps.itemByName(name)
    if p:
        p.expression = expr
    else:
        p = ps.add(name, _s(expr), unit, comment)
        if not p:
            raise RuntimeError(f"Fusion refused the user parameter {name}")
    return name


def _len_expr(mm):
    v = mm / 25.4
    r = round(v * 10000) / 10000
    return (f"{r:g} in", "in") if abs(r - v) < 1e-9 else (f"{mm:.6f} mm", "mm")


class Section:
    """User parameters of one profile and the expression for each outline coordinate."""

    def __init__(self, prof):
        base = "FF_" + re.sub(r"[^A-Za-z0-9]+", "_", prof.id).strip("_")
        self.prof, self.n = prof, {}
        for k, v, what in (("W", prof.w, "width"), ("H", prof.h, "height"), ("T", prof.t, "wall / web"),
                           ("TF", prof.tf, "flange"), ("R", prof.r_out, "outside corner radius")):
            if v > 0 and not (prof.kind == "round" and k == "H"):
                expr, unit = _len_expr(v)
                self.n[k] = _param(f"{base}_{k}", expr, unit, f"FrameFab {prof.name}: {what}")

    def expr(self, axis, value):
        p, n = self.prof, self.n
        size, half = ("W", p.w / 2) if axis == "x" else ("H", p.h / 2)
        opts = [(half, f"{n[size]} / 2")]
        if p.t:
            opts += [(half - p.t, f"{n[size]} / 2 - {n['T']}"), (p.t / 2, f"{n['T']} / 2")]
        if p.tf:
            opts.append((half - p.tf, f"{n[size]} / 2 - {n['TF']}"))
        for v, e in opts:
            if abs(v - abs(value)) < 1e-6:
                return e
        raise ValueError(f"{p.name}: no expression for {value}")


def _loop(sk, pts, expr):
    """Closed outline of horizontal and vertical lines, fully constrained: every edge is H
    or V and has one dimension from the origin."""
    lines, cons, dims = sk.sketchCurves.sketchLines, sk.geometricConstraints, sk.sketchDimensions
    n = len(pts)
    ls = [lines.addByTwoPoints(_p(*pts[0]), _p(*pts[1]))]
    for i in range(2, n):
        ls.append(lines.addByTwoPoints(ls[-1].endSketchPoint, _p(*pts[i])))
    ls.append(lines.addByTwoPoints(ls[-1].endSketchPoint, ls[0].startSketchPoint))
    for i, ln in enumerate(ls):
        a, b = pts[i], pts[(i + 1) % n]
        if abs(a[1] - b[1]) < 1e-9:
            cons.addHorizontal(ln)
        else:
            cons.addVertical(ln)
    DO = adsk.fusion.DimensionOrientations
    for i, ln in enumerate(ls):
        a, b = pts[i], pts[(i + 1) % n]
        if abs(a[1] - b[1]) < 1e-9:
            d = dims.addDistanceDimension(sk.originPoint, ln.startSketchPoint, DO.VerticalDimensionOrientation,
                                          _p(a[0] * 1.3, a[1] / 2))
            d.parameter.expression = expr("y", a[1])
        else:
            d = dims.addDistanceDimension(sk.originPoint, ln.startSketchPoint, DO.HorizontalDimensionOrientation,
                                          _p(a[0] / 2, a[1] * 1.3))
            d.parameter.expression = expr("x", a[0])


def _circle(sk, r, expr):
    c = sk.sketchCurves.sketchCircles.addByCenterRadius(sk.originPoint, r * CM)
    d = sk.sketchDimensions.addDiameterDimension(c, _p(r, r))
    d.parameter.expression = expr


def _section_sketch(comp, sec, name):
    p = sec.prof
    sk = comp.sketches.add(comp.xYConstructionPlane)
    sk.name = name
    if p.kind == "round":
        _circle(sk, p.w / 2, sec.n["W"])
        if p.t:
            _circle(sk, p.w / 2 - p.t, f"{sec.n['W']} - 2 * {sec.n['T']}")
    else:
        _loop(sk, p.vertices(), sec.expr)
        if p.kind == "rect" and p.t:
            a, b = p.w / 2 - p.t, p.h / 2 - p.t
            _loop(sk, [(-a, -b), (a, -b), (a, b), (-a, b)], sec.expr)
    prof = sk.profiles.item(0)
    if p.kind in ("rect", "round") and p.t:        # the ring, not the hole
        prof = next(q for q in (sk.profiles.item(i) for i in range(sk.profiles.count)) if q.profileLoops.count == 2)
    return sk, prof


def _long_edges(body, x, y):
    out = []
    for e in body.edges:
        g = e.geometry
        if isinstance(g, adsk.core.Line3D):
            a, b = _mm(g.startPoint), _mm(g.endPoint)
            if abs(a.x - b.x) + abs(a.y - b.y) < 1e-4 and abs(abs(a.x) - x) < 1e-3 and abs(abs(a.y) - y) < 1e-3:
                out.append(e)
    return out


def _fillet(comp, edges, expr, name):
    if len(edges) != 4:
        raise RuntimeError(f"{name}: expected 4 long edges, found {len(edges)}")
    col = adsk.core.ObjectCollection.create()
    for e in edges:
        col.add(e)
    fi = comp.features.filletFeatures.createInput()
    fi.addConstantRadiusEdgeSet(col, _s(expr), False)
    comp.features.filletFeatures.add(fi).name = name


def _cut_line(sk, z_far, z_cut, mid_xy, tilt, size, name):
    """Cut line on a lengthwise plane: a centreline on the member axis from the far end to
    the cut, and the cut line centred on its end at the saw angle.  tilt = slope of the cut
    (mm along the member per mm across)."""
    q = lambda c, z: sk.modelToSketchSpace(_p(*mid_xy(c), z))
    lines, cons, dims = sk.sketchCurves.sketchLines, sk.geometricConstraints, sk.sketchDimensions
    # start the centreline at the far end so no dimension is ever zero
    axis = lines.addByTwoPoints(q(0, z_far), q(0, z_cut))
    axis.isConstruction = True
    a, b = axis.startSketchPoint.geometry, axis.endSketchPoint.geometry
    flat = abs(a.x - b.x) > abs(a.y - b.y)
    (cons.addHorizontal if flat else cons.addVertical)(axis)
    cons.addCoincident(sk.originPoint, axis)
    DO = adsk.fusion.DimensionOrientations
    along = DO.HorizontalDimensionOrientation if flat else DO.VerticalDimensionOrientation
    far = axis.startSketchPoint if abs(z_far) > abs(z_cut) else axis.endSketchPoint
    dims.addDistanceDimension(sk.originPoint, far, along, q(size, (z_far + z_cut) / 2))
    dims.addDistanceDimension(axis.startSketchPoint, axis.endSketchPoint, along, q(-size, (z_far + z_cut) / 2))
    h = size * 0.75
    cut = lines.addByTwoPoints(q(-h, z_cut - tilt * h), q(h, z_cut + tilt * h))
    cons.addMidPoint(axis.endSketchPoint, cut)
    toward = 1 if z_far > z_cut else -1
    d = dims.addAngularDimension(axis, cut, q(size * 0.4, z_cut + toward * size * 0.5 + tilt * size * 0.2))
    d.parameter.expression = f"{math.degrees(d.parameter.value):.6f} deg"
    dims.addDistanceDimension(cut.startSketchPoint, cut.endSketchPoint, DO.AlignedDimensionOrientation,
                              q(size, z_cut + tilt * size))
    sk.name = name
    sk.isVisible = False          # it drives the cut plane; hidden like a used sketch
    return cut


def _trim_waste(comp, body, plane, z, n, name):
    """Split the body at the plane and remove the piece on the +n side."""
    before = comp.bRepBodies.count
    sp = comp.features.splitBodyFeatures
    f = sp.add(sp.createInput(body, plane, True))
    f.name = name
    if comp.bRepBodies.count <= before:
        raise RuntimeError(f"{name}: the cut plane missed the member")
    keep, waste = [], []
    for i in range(comp.bRepBodies.count):
        b = comp.bRepBodies.item(i)
        c = _mm(b.physicalProperties.centerOfMass)
        (waste if (c - V3(0, 0, z)).dot(n) > 0 else keep).append(b)
    if len(keep) != 1:
        raise RuntimeError(f"{name}: the cut left {len(keep)} pieces")
    for b in waste:
        comp.features.removeFeatures.add(b).name = name + " waste"
    return keep[0]


def _host_solid(sol, host, how, back=None):
    """Host's outside shape in world space, cm.  Same extents the core used."""
    tbm = adsk.fusion.TemporaryBRepManager.get()
    g = sol.geo[host]
    p, gap = g.prof, sol.frame.settings.weld_gap_mm
    reach = max(p.w, p.h) * 3 + 200
    a, b = g.a0 - g.d * reach, g.a1 + g.d * reach
    past = max(p.w, p.h) if back is None else back
    if how == "A":
        a = g.a0 - g.d * past
    elif how == "B":
        b = g.a1 + g.d * past
    w = lambda v: _p(v[0], v[1], v[2])
    if p.kind == "round":
        return tbm.createCylinderOrCone(w(a), (p.w / 2 + gap) * CM, w(b), (p.w / 2 + gap) * CM)
    # box: length along u, width along v, height along u x v = d
    return tbm.createBox(adsk.core.OrientedBoundingBox3D.create(
        w((a + b) * 0.5), _vec(g.u), _vec(g.v), (p.w + 2 * gap) * CM, (p.h + 2 * gap) * CM, (b - a).norm() * CM))


def _cope(comp, body, sol, i, e, matrix):
    end = sol.ends[i, e]
    tbm = adsk.fusion.TemporaryBRepManager.get()
    inv = matrix.copy()
    inv.invert()
    bf = comp.features.baseFeatures.add()
    bf.name = f"{i} end {e} host shape"
    bf.startEdit()
    for host, how in end.hosts:
        b = _host_solid(sol, host, how, end.back)
        tbm.transform(b, inv)
        comp.bRepBodies.add(b, bf)
    bf.finishEdit()
    tools = adsk.core.ObjectCollection.create()
    for k in range(bf.bodies.count):
        tools.add(bf.bodies.item(k))
    ci = comp.features.combineFeatures.createInput(body, tools)
    ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
    ci.isKeepToolBodies = False
    comp.features.combineFeatures.add(ci).name = f"{i} end {e} cope"
    bodies = [comp.bRepBodies.item(k) for k in range(comp.bRepBodies.count)]
    main = max(bodies, key=lambda b: b.volume)
    for b in bodies:
        if b != main:
            comp.features.removeFeatures.add(b).name = f"{i} end {e} cope waste"
    return main


def _new_component(parent, matrix, name):
    occ = parent.occurrences.addNewComponent(matrix)
    occ.component.name = name
    try:
        occ.isGroundToParent = True
    except Exception:
        pass
    return occ


def _matrix(origin, x, y, z):
    m = adsk.core.Matrix3D.create()
    m.setWithCoordinateSystem(_p(*origin), _vec(x), _vec(y), _vec(z))
    return m


def build_member(parent, sol, i, sec):
    g = sol.geo[i]
    p = g.prof
    matrix = _matrix(g.a0, g.u, g.v, g.d)
    occ = _new_component(parent, matrix, f"{i} item {sol.item_of(i)} {p.name}".replace("/", "-"))
    comp = occ.component
    _, prof = _section_sketch(comp, sec, f"{i} section")
    A = sol.ends[i, "A"]
    z0 = -max(A.s)
    ext = comp.features.extrudeFeatures
    ei = ext.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    if abs(z0) > 1e-6:
        ei.startExtent = adsk.fusion.OffsetStartDefinition.create(_s(_len_expr(z0)[0]))
    expr, unit = _len_expr(sol.saw_length(i))
    L = _param(f"{i}_L", expr, unit, f"FrameFab {i}: saw length, long point to long point")
    ei.setOneSideExtent(adsk.fusion.DistanceExtentDefinition.create(_s(L)),
                        adsk.fusion.ExtentDirections.PositiveExtentDirection)
    f = ext.add(ei)
    f.name = f"{i} stock"
    body = f.bodies.item(0)
    if p.kind == "rect" and p.r_out:
        _fillet(comp, _long_edges(body, p.w / 2, p.h / 2), sec.n["R"], f"{i} outside corners")
        if p.t and p.r_in > 0:
            _fillet(comp, _long_edges(body, p.w / 2 - p.t, p.h / 2 - p.t), f"{sec.n['R']} - {sec.n['T']}",
                    f"{i} inside corners")
    for e in "AB":
        end = sol.ends[i, e]
        if end.normal is None:
            body = _cope(comp, body, sol, i, e, matrix)
            continue
        if max(end.s) - min(end.s) < 1e-6:
            continue
        n = V3(end.normal.dot(g.u), end.normal.dot(g.v), end.normal.dot(g.d))
        # where the cut crosses the member axis
        z = (end.point - g.a0).dot(end.normal) / n.z
        other = g.length / 2
        size = max(p.w, p.h) * 1.5
        name = f"{i} end {e}"
        planes = comp.constructionPlanes
        pi = planes.createInput()
        if min(abs(n.x), abs(n.y)) < 1e-9:
            across_x = abs(n.x) > abs(n.y)
            base = comp.xZConstructionPlane if across_x else comp.yZConstructionPlane
            sk = comp.sketches.add(base)
            tilt = -(n.x if across_x else n.y) / n.z
            line = _cut_line(sk, other, z, (lambda c: (c, 0)) if across_x else (lambda c: (0, c)), tilt, size,
                             name + " cut")
            pi.setByAngle(line, _s("90 deg"), base)
        else:                                          # compound angle: plane through three fixed points
            sk = comp.sketches.add(comp.xYConstructionPlane)
            sk.name = name + " compound cut"
            sk.isVisible = False
            pts = []
            for x, y in ((0, 0), (size, 0), (0, size)):
                q = sk.sketchPoints.add(sk.modelToSketchSpace(_p(x, y, z - (n.x * x + n.y * y) / n.z)))
                q.isFixed = True
                pts.append(q)
            pi.setByThreePoints(*pts)
        plane = planes.add(pi)
        plane.name = name + " plane"
        plane.isLightBulbOn = False
        body = _trim_waste(comp, body, plane, z, n, name)
    body.name = i
    comp.attributes.add(GROUP, "member", i)
    return occ


def build_cap(parent, sol, c, k):
    w, h, r, t = sol.cap(c)
    i, e = c["member"], c["end"]
    g = sol.geo[i]
    z = g.out(e)
    base = g.axis_end(e) + z * max(sol.ends[i, e].s)
    if c.get("style", "over") == "inside":
        base = base - z * t
    y = z.cross(g.u)
    comp = _new_component(parent, _matrix(base, g.u, y, z), f"Cap {i} {e}").component
    sk = comp.sketches.add(comp.xYConstructionPlane)
    sk.name = f"Cap {i} {e} outline"
    lit = lambda axis, v: _len_expr(abs(v))[0]
    if g.prof.kind == "round":
        _circle(sk, w / 2, _len_expr(w)[0])
    else:
        _loop(sk, [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)], lit)
    ext = comp.features.extrudeFeatures
    f = ext.addSimple(sk.profiles.item(0), _s(_len_expr(t)[0]), adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    f.name = f"Cap {i} {e}"
    body = f.bodies.item(0)
    if g.prof.kind != "round" and r > 0:
        _fillet(comp, _long_edges(body, w / 2, h / 2), _len_expr(r)[0], "Cap corners")
    body.name = f"Cap {i} {e}"


def frame_occurrences():
    root = design().rootComponent
    return [o for o in root.occurrences if o.component.attributes.itemByName(GROUP, "container")]


def _drop_old_params(sol):
    """Remove length parameters of members that no longer exist."""
    ps = design().userParameters
    for p in [ps.item(k) for k in range(ps.count)]:
        m = re.fullmatch(r"(M\d+)_L", p.name)
        if m and m[1] not in sol.geo and p.comment.startswith("FrameFab "):
            p.deleteMe()


def build(fr):
    """Rebuild the frame.  Checked before anything is touched; if Fusion fails part-way the
    command handler aborts, which rolls the whole command back."""
    des = ensure_ready()
    sol = solve(fr)
    for c in fr.caps:
        sol.cap(c)
    bad = [i for i in sol.issues if i.severity == "error"]
    if bad:
        raise ValueError("Nothing was changed. Fix these first:\n" + "\n".join(str(i) for i in bad[:15]))
    for o in frame_occurrences():
        o.deleteMe()
    top = _new_component(des.rootComponent, adsk.core.Matrix3D.create(), "Frame")
    top.component.attributes.add(GROUP, "container", "1")
    secs = {}
    for i in sol.order:
        p = sol.geo[i].prof
        if p.id not in secs:
            secs[p.id] = Section(p)
        build_member(top.component, sol, i, secs[p.id])
    for k, c in enumerate(fr.caps):
        build_cap(top.component, sol, c, k)
    _drop_old_params(sol)
    save_frame(fr)
    return sol


def member_of(entity):
    """Member ID of a picked body or occurrence."""
    comp = entity.parentComponent if isinstance(entity, adsk.fusion.BRepBody) else entity.component
    a = comp.attributes.itemByName(GROUP, "member")
    if not a:
        raise ValueError("Pick bodies made by FrameFab.")
    return a.value


def model_report(sol):
    """Compare the model with the solve: [(member, volume error %, loose sketches)]."""
    rows = []
    for occ in frame_occurrences()[0].component.occurrences:
        comp = occ.component
        a = comp.attributes.itemByName(GROUP, "member")
        if not a:
            continue
        i = a.value
        vol = sum(comp.bRepBodies.item(k).volume for k in range(comp.bRepBodies.count)) * 1000
        loose = [s.name for s in comp.sketches if not s.isFullyConstrained]
        cope = any(sol.ends[i, e].normal is None for e in "AB")
        rows.append((i, (vol / sol.volume(i) - 1) * 100, loose, cope, comp.bRepBodies.count))
    return rows


def export_step(sol, folder, safe):
    """One STEP per cut-list item (identical members share a file)."""
    import os
    em = design().exportManager
    comps = {o.component.attributes.itemByName(GROUP, "member").value: o.component
             for o in frame_occurrences()[0].component.occurrences
             if o.component.attributes.itemByName(GROUP, "member")}
    out = []
    for p in sol.pieces:
        f = os.path.join(folder, f"item{p.item:02d}_qty{len(p.members)}_{safe(p.profile.name)}.step")
        em.execute(em.createSTEPExportOptions(f, comps[p.rep]))
        out.append(f)
    return out
