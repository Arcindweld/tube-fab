"""Fusion helpers for the extended feature set: rebuilding/updating tubes,
tab-and-slot cutters, extraction of imported tubes, wall-feature
recognition, live viewport marks, gussets, scan targets, developed blanks
and project import."""
import json
import math

import adsk.core
import adsk.fusion

from . import fusion_io as F
from ..tubefab_core.vec import V3, v3, point_line_distance
from ..tubefab_core.tube import Tube, TubeGeometry
from ..tubefab_core.dies import Die
from ..tubefab_core.project import solve, Project
from ..tubefab_core import edit as E
from ..tubefab_core import marks as MK
from ..tubefab_core import gusset as GU

CM = F.CM
GROUP = F.GROUP


def vec3(v):
    return adsk.core.Vector3D.create(v[0] * CM, v[1] * CM, v[2] * CM)


def uvec(v):
    return adsk.core.Vector3D.create(v[0], v[1], v[2])


# ---------------------------------------------------------------------------
# tube storage / rebuild
# ---------------------------------------------------------------------------

def occ_map():
    return {t.id: (o, t) for o, t in F.tube_occurrences()}


def save_tube(occ, tube):
    """Store the definition (component space)."""
    inv = occ.transform2.copy(); inv.invert()
    t = Tube.from_dict(tube.to_dict())
    pts = []
    for p in t.points:
        q = F.p3(p); q.transformBy(inv); pts.append(F.mm_of(q))
    t.points = pts
    occ.component.attributes.add(GROUP, "tube", json.dumps(t.to_dict()))


def rebuild_tube(tube, lib):
    """Replace a tube's component with a freshly built one (same id), and
    clear the obsolete 3D-sketch centreline that created it."""
    m = occ_map()
    if tube.id in m:
        m[tube.id][0].deleteMe()
    root = F.design().rootComponent
    for i in range(root.sketches.count - 1, -1, -1):
        sk = root.sketches.item(i)
        if sk.name == f"TubeFab 3D tube sketch {tube.id}":
            sk.deleteMe()
    return F.build_tube(tube, lib)


def update_assembly(lib, changed_ids=None, recut=True):
    """Re-solve: mirrors follow sources, hosted ends follow hosts.  Any tube
    whose resolved points differ from what is modelled is rebuilt, then all
    copes are re-cut.  Returns (solved, rebuilt ids)."""
    proj = F.current_project(lib)
    sol = solve(proj)
    stored = {t.id: t for t in proj.tubes}
    rebuilt = []
    for t in sol.tubes:
        if t.id not in stored:
            continue               # crossing pieces are handled in outputs only
        s = stored[t.id]
        moved = any((v3(a) - v3(b)).norm() > 1e-4 for a, b in zip(s.points, t.points)) or \
            len(s.points) != len(t.points)
        if moved or (changed_ids and t.id in changed_ids):
            nt = Tube.from_dict(s.to_dict())
            nt.points = list(t.points)
            nt.od_mm, nt.wall_mm, nt.die_ids = t.od_mm, t.wall_mm, list(t.die_ids)
            rebuild_tube(nt, lib)
            rebuilt.append(t.id)
    if rebuilt:
        sol = solve(F.current_project(lib))
    capture_hosts(sol)
    if recut:
        apply_cuts_ext(sol, lib)
    return sol, rebuilt


def capture_hosts(sol):
    """Tie every brace end that lands on another tube's span to that host
    (point connection), so it follows when the host moves.  Existing
    connections are kept."""
    m = occ_map()
    for (tid, end), j in sol.joints.items():
        if tid not in m:
            continue
        hosts = [(h, how) for h, how in j.candidates if how == "interior" and h in m]
        if not hosts:
            continue
        occ, t = m[tid]
        if t.hosted and end in t.hosted:
            continue
        # prefer the earliest-installed host
        h = min(hosts, key=lambda x: sol.rank.get(x[0], 0))[0]
        stn, d = E.host_station(sol.geoms[h], sol.geoms[tid].end_point(end))
        t.hosted = dict(t.hosted or {})
        t.hosted[end] = {"host": h, "station": stn}
        save_tube(occ, t)


# ---------------------------------------------------------------------------
# cuts incl. tab-and-slot
# ---------------------------------------------------------------------------

def _tab_regions(cut, geom, host_geom, width, clearance):
    """(tab_keep_region, slot_cutter) temp bodies in world cm for one tab."""
    tbm = adsk.fusion.TemporaryBRepManager.get()
    P, a, u, v = geom.end_frame(cut.end)
    tab = cut.tabs[0] if cut.tabs else None
    theta = tab["theta"] if tab else (cut.notcher or {}).get("throat_theta", 0.0)
    rd = u * math.cos(theta) + v * math.sin(theta)
    td = a.cross(rd).unit()
    ro = geom.tube.od_mm / 2.0
    ri = ro - geom.tube.wall_mm
    Rh = host_geom.tube.od_mm / 2.0
    Rhi = Rh - host_geom.tube.wall_mm
    loc = host_geom.locate(P)
    s_ = host_geom.straights[loc["index"]] if loc["kind"] == "straight" else None
    h0 = (s_.p0 - s_.d * Rh * 4) if s_ else loc["point"] - loc["axis"] * Rh * 4
    h1 = (s_.p1 + s_.d * Rh * 4) if s_ else loc["point"] + loc["axis"] * Rh * 4
    def wall():
        o = tbm.createCylinderOrCone(F.p3(h0), Rh * CM, F.p3(h1), Rh * CM)
        i = tbm.createCylinderOrCone(F.p3(h0), Rhi * CM, F.p3(h1), Rhi * CM)
        tbm.booleanOperation(o, i, adsk.fusion.BooleanTypes.DifferenceBooleanType)
        return o
    def box(w_extra):
        c = P + rd * ((ro + ri) / 2.0) - a * Rh
        obb = adsk.core.OrientedBoundingBox3D.create(F.p3(c), uvec(a), uvec(td),
                                                     2 * Rh * CM, (width + 2 * w_extra) * CM,
                                                     (ro - ri + 2 * w_extra) * CM)
        return tbm.createBox(obb)
    keep = box(0.0); tbm.booleanOperation(keep, wall(), adsk.fusion.BooleanTypes.IntersectionBooleanType)
    slot = box(clearance); tbm.booleanOperation(slot, wall(), adsk.fusion.BooleanTypes.IntersectionBooleanType)
    return keep, slot


def apply_cuts_ext(sol, lib):
    """Like fusion_io.apply_cuts, plus modelled tabs (kept on the branch) and
    slots (cut in the host)."""
    st = sol.project.settings
    m = occ_map()
    occ_by_id = {k: v[0] for k, v in m.items()}
    tbm = adsk.fusion.TemporaryBRepManager.get()
    extra = {tid: [] for tid in occ_by_id}          # slot cutters per host
    cutters = {tid: [] for tid in occ_by_id}
    for tid, res in sol.results.items():
        if tid not in occ_by_id:
            continue
        for cut in (res.cut_a, res.cut_b):
            if cut.kind == "square":
                continue
            bodies = F._cutter_for(cut, sol.results, res.geom)
            if st.tabs and cut.kind == "cope" and len(cut.hosts) == 1 and cut.tabs:
                host = sol.results[cut.hosts[0]].geom
                keep, slot = _tab_regions(cut, res.geom, host, st.tab_width_mm, st.tab_clearance_mm)
                for b in bodies:
                    tbm.booleanOperation(b, tbm.copy(keep), adsk.fusion.BooleanTypes.DifferenceBooleanType)
                if cut.hosts[0] in extra:
                    extra[cut.hosts[0]].append(slot)
            cutters[tid] += bodies
    des = F.design()
    parametric = des.designType == adsk.fusion.DesignTypes.ParametricDesignType
    done = []
    for tid, occ in occ_by_id.items():
        comp = occ.component
        F._clear_cuts(comp)
        bodies = cutters.get(tid, []) + extra.get(tid, [])
        if not bodies:
            continue
        inv = occ.transform2.copy(); inv.invert()
        for b in bodies:
            tbm.transform(b, inv)
        target = comp.bRepBodies.item(0)
        names = {"base": [], "combine": []}
        tools = adsk.core.ObjectCollection.create()
        if parametric:
            bf = comp.features.baseFeatures.add()
            bf.name = f"TubeFab cutters {tid}"
            bf.startEdit()
            for b in bodies:
                comp.bRepBodies.add(b, bf)
            bf.finishEdit()
            names["base"].append(bf.name)
            for i in range(bf.bodies.count):
                tools.add(bf.bodies.item(i))
        else:
            for b in bodies:
                tools.add(comp.bRepBodies.add(b))
        ci = comp.features.combineFeatures.createInput(target, tools)
        ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
        ci.isKeepToolBodies = False
        cf = comp.features.combineFeatures.add(ci)
        cf.name = f"TubeFab cut {tid}"
        names["combine"].append(cf.name)
        comp.attributes.add(GROUP, "cuts", json.dumps(names))
        done.append(tid)
    return done


# ---------------------------------------------------------------------------
# extraction / reconcile
# ---------------------------------------------------------------------------

def analyse_body(body):
    """Recognise a round-tube body: OD, wall, straight axis segments, bend
    radii.  Returns dict or raises ValueError."""
    cyl = []
    tor = []
    for f in body.faces:
        g = f.geometry
        if isinstance(g, adsk.core.Cylinder):
            cyl.append((f, g))
        elif isinstance(g, adsk.core.Torus):
            tor.append((f, g))
    if not cyl:
        raise ValueError(f"{body.name}: no cylindrical faces - not a round tube")
    radii = sorted({round(g.radius * 10, 3) for _, g in cyl}, reverse=True)
    ro = radii[0]
    ri = next((r for r in radii[1:] if r > ro * 0.5), None)
    segs = []
    for f, g in cyl:
        if abs(g.radius * 10 - ro) > 0.01:
            continue
        o = F.mm_of(g.origin)
        ax = V3(g.axis.x, g.axis.y, g.axis.z).unit()
        ts = []
        for vtx in f.vertices:
            ts.append((F.mm_of(vtx.geometry) - o).dot(ax))
        for e in f.edges:
            ev = e.evaluator
            ok, p0, p1 = ev.getParameterExtents()
            for k in range(5):
                okp, pt = ev.getPointAtParameter(p0 + (p1 - p0) * k / 4)
                if okp:
                    ts.append((F.mm_of(pt) - o).dot(ax))
        if len(ts) < 2:
            continue
        segs.append((o + ax * min(ts), o + ax * max(ts)))
    # merge collinear split faces (Fusion often splits a cylinder in two halves)
    merged = []
    for a, b in segs:
        d = (b - a).unit() if (b - a).norm() > 1e-6 else None
        hit = False
        for i, (c, e) in enumerate(merged):
            dd = (e - c).unit()
            if d and abs(abs(d.dot(dd)) - 1) < 1e-6 and point_line_distance(a, c, dd) < 0.05:
                ts = [(p - c).dot(dd) for p in (a, b, c, e)]
                merged[i] = (c + dd * min(ts), c + dd * max(ts))
                hit = True
                break
        if not hit:
            merged.append((a, b))
    pts, radii_b = E.apex_from_segments(merged, join_tol=None)
    bends = sorted({round(t.majorRadius * 10, 2) for _, t in tor if abs(t.minorRadius * 10 - ro) < 0.01})
    return {"od_mm": 2 * ro, "wall_mm": (ro - ri) if ri else 0.0, "points": pts,
            "bend_radii_mm": bends or [round(r, 2) for r in radii_b if r > 0]}


def match_or_draft_die(lib, od, wall, clr, material="DOM 1020", tol=0.5):
    for d in lib.dies.values():
        if abs(d.od_mm - od) <= 0.05 and abs(d.clr_mm - clr) <= tol:
            return d, False
    did = f"draft-{od:.2f}x{clr:.1f}"
    d = Die(id=did, name=f"DRAFT {od:.2f} mm OD x {clr:.1f} mm CLR (from import)", od_mm=od,
            clr_nominal_mm=clr, wall_mm=wall, material=material, clamp_len_mm=2 * od,
            notes="Created from imported geometry - review and calibrate.")
    lib.add(d)
    return d, True


def extract_centreline(body, make_sketch=True):
    info = analyse_body(body)
    if make_sketch:
        root = F.design().rootComponent
        sk = root.sketches.add(root.xYConstructionPlane)
        sk.name = f"TubeFab centreline - {body.name}"
        lines = sk.sketchCurves.sketchLines
        prev = None
        for a, b in zip(info["points"], info["points"][1:]):
            ln = lines.addByTwoPoints(prev if prev else sk.modelToSketchSpace(F.p3(a)),
                                      sk.modelToSketchSpace(F.p3(b)))
            prev = ln.endSketchPoint
        info["sketch"] = sk
    return info


# ---------------------------------------------------------------------------
# wall features (holes / slots modelled in the tube wall)
# ---------------------------------------------------------------------------

def recognise_wall_features(res, body):
    """Inner loops on the OD faces = holes/slots through the wall.
    Returns [{id, loop:[(station, theta)]}] (stations from END A blank end)."""
    g = res.geom
    ro = g.tube.od_mm / 2.0
    feats = []
    k = 0
    for f in body.faces:
        geo = f.geometry
        r = getattr(geo, "radius", None) if isinstance(geo, adsk.core.Cylinder) else \
            (getattr(geo, "minorRadius", None) if isinstance(geo, adsk.core.Torus) else None)
        if r is None or abs(r * 10 - ro) > 0.02:
            continue
        for lp in f.loops:
            if lp.isOuter:
                continue
            pts = []
            for e in lp.edges:
                ev = e.evaluator
                ok, p0, p1 = ev.getParameterExtents()
                n = 16
                for j in range(n + 1):
                    okp, pt = ev.getPointAtParameter(p0 + (p1 - p0) * j / n)
                    if okp:
                        P = F.mm_of(pt)
                        loc = g.locate(P)
                        pts.append((loc["stock"] - res.z_a, g.theta_at(loc, P)))
            if pts:
                # unwrap theta so loops that straddle T0 stay continuous
                un = [pts[0]]
                for st_, th in pts[1:]:
                    prev = un[-1][1]
                    while th - prev > math.pi:
                        th -= 2 * math.pi
                    while th - prev < -math.pi:
                        th += 2 * math.pi
                    un.append((st_, th))
                k += 1
                feats.append({"id": f"F{k}", "loop": un})
    # drop TubeFab's own slots
    def inside_slot(st, th):
        for L in res.landings:
            for sl in L.get("slots", []):
                sts = [p[0] for p in sl]
                if min(sts) - 1 <= st <= max(sts) + 1:
                    return True
        return False
    return [f for f in feats if not inside_slot(sum(p[0] for p in f["loop"]) / len(f["loop"]), 0)]


# ---------------------------------------------------------------------------
# live viewport marks
# ---------------------------------------------------------------------------

_GRAPHICS = []
COLORS = {"outline": (40, 160, 70), "clamp": (150, 70, 200), "bend": (230, 140, 20),
          "spec": (230, 140, 20), "id": (30, 30, 30), "datum": (30, 100, 230),
          "feature": (210, 30, 30), "cutpath": (30, 100, 230), "points": (0, 190, 200)}


def clear_marks():
    for g in _GRAPHICS:
        try:
            g.deleteMe()
        except Exception:
            pass
    _GRAPHICS.clear()
    try:
        app = adsk.core.Application.get()
        app.activeViewport.refresh()
    except Exception:
        pass


def show_marks(sol, layers, show_points=True):
    clear_marks()
    root = F.design().rootComponent
    grp = root.customGraphicsGroups.add()
    _GRAPHICS.append(grp)
    for tid, res in sol.results.items():
        m3 = MK.marks_3d(res, [l for l in layers if l in MK.LAYERS])
        for layer, polys in m3.items():
            col = COLORS.get(layer, (0, 0, 0))
            for pl in polys:
                coords = []
                for p in pl:
                    coords += [p[0] * CM, p[1] * CM, p[2] * CM]
                cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(coords), [], True)
                cg.color = adsk.fusion.CustomGraphicsSolidColorEffect.create(
                    adsk.core.Color.create(col[0], col[1], col[2], 255))
                cg.weight = 2
        if show_points:
            for i, p in enumerate(res.geom.tube.points):
                pc = adsk.fusion.CustomGraphicsCoordinates.create([p[0] * CM, p[1] * CM, p[2] * CM])
                ps = grp.addPointSet(
                    pc, [0], adsk.fusion.CustomGraphicsPointTypes.PointCloudCustomGraphicsPointType, "")
                ps.color = adsk.fusion.CustomGraphicsSolidColorEffect.create(
                    adsk.core.Color.create(0, 190, 200, 255))
    adsk.core.Application.get().activeViewport.refresh()
    return grp


# ---------------------------------------------------------------------------
# gussets
# ---------------------------------------------------------------------------

def build_plate(poly3d, normal, thickness, name):
    """Solid plate from a planar polygon (mm), extruded symmetric."""
    occ = F.design().rootComponent.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    comp = occ.component
    comp.name = name
    # three-point construction plane from sketch points (works in parametric designs)
    ref = comp.sketches.add(comp.xYConstructionPlane)
    ref.name = f"{name} plane points"
    a, b, c = poly3d[0], poly3d[1], poly3d[2]
    if abs((v3(b) - v3(a)).cross(v3(c) - v3(a)).unit().dot(v3(normal))) < 0.99:
        c = poly3d[-1]
    sp = [ref.sketchPoints.add(ref.modelToSketchSpace(F.p3(p))) for p in (a, b, c)]
    pin = comp.constructionPlanes.createInput()
    pin.setByThreePoints(sp[0], sp[1], sp[2])
    cp = comp.constructionPlanes.add(pin)
    ref.isVisible = False
    sk = comp.sketches.add(cp)
    lines = sk.sketchCurves.sketchLines
    pts = [sk.modelToSketchSpace(F.p3(p)) for p in poly3d]
    for i in range(len(pts)):
        lines.addByTwoPoints(pts[i], pts[(i + 1) % len(pts)])
    prof = max((sk.profiles.item(i) for i in range(sk.profiles.count)),
               key=lambda p: p.areaProperties().area)
    ext = comp.features.extrudeFeatures
    ei = ext.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    ei.setSymmetricExtent(adsk.core.ValueInput.createByReal(thickness * CM / 2.0), False)
    ext.add(ei)
    return occ


def build_gusset(gd, name):
    occ = build_plate(gd["poly3d"], gd["normal"], gd["thickness"], name)
    if gd.get("lip3d"):
        lip = gd["lip3d"]
        n = (v3(lip[1]) - v3(lip[0])).cross(v3(lip[3]) - v3(lip[0])).unit()
        build_plate(lip, n, gd["thickness"], name + " lip")
    a = F.design().attributes.itemByName(GROUP, "gussets")
    lst = json.loads(a.value) if a else []
    lst.append({k: ([list(p) for p in v] if k in ("poly3d", "lip3d") else
                    (list(v) if k == "normal" else v)) for k, v in gd.items()})
    F.design().attributes.add(GROUP, "gussets", json.dumps(lst))
    return occ


def stored_gussets():
    a = F.design().attributes.itemByName(GROUP, "gussets")
    out = []
    for g in (json.loads(a.value) if a else []):
        g["poly3d"] = [V3(*p) for p in g["poly3d"]]
        if "lip3d" in g:
            g["lip3d"] = [V3(*p) for p in g["lip3d"]]
        g["normal"] = V3(*g["normal"])
        g["flat2d"] = [tuple(p) for p in g["flat2d"]]
        g["bend_lines"] = [[tuple(p) for p in bl] for bl in g.get("bend_lines", [])]
        out.append(g)
    return out


# ---------------------------------------------------------------------------
# scan targets
# ---------------------------------------------------------------------------

def mesh_points_near(mesh_body, centre_mm, radius_mm):
    m = mesh_body.displayMesh if hasattr(mesh_body, "displayMesh") else mesh_body.mesh
    c = m.nodeCoordinatesAsDouble
    out = []
    r2 = radius_mm * radius_mm
    for i in range(0, len(c), 3):
        p = V3(c[i] / CM, c[i + 1] / CM, c[i + 2] / CM)
        if (p - centre_mm).dot(p - centre_mm) <= r2:
            out.append(p)
    return out


def ball_target(mesh_body, pick_mm, ball_diameter_mm):
    pts = mesh_points_near(mesh_body, v3(pick_mm), ball_diameter_mm * 0.9)
    if len(pts) < 8:
        raise ValueError("too few scan points near the pick - pick on the ball")
    c, r, rms = E.fit_sphere(pts)
    # refine with points near the fitted sphere only
    pts2 = [p for p in pts if abs((p - c).norm() - r) < max(0.5, 3 * rms)]
    if len(pts2) >= 8:
        c, r, rms = E.fit_sphere(pts2)
    return c, r, rms, len(pts2)


def add_point(p_mm, sketch_name="TubeFab points"):
    root = F.design().rootComponent
    sk = None
    for i in range(root.sketches.count):
        if root.sketches.item(i).name == sketch_name:
            sk = root.sketches.item(i)
    if sk is None:
        sk = root.sketches.add(root.xYConstructionPlane)
        sk.name = sketch_name
    return sk.sketchPoints.add(sk.modelToSketchSpace(F.p3(p_mm)))


# ---------------------------------------------------------------------------
# developed blank (straight body with the same end cuts)
# ---------------------------------------------------------------------------

def developed_body(res, sol):
    """Temporary straight blank along +X (0 = END A long point) with end
    cuts reproduced by moving each end's cutters rigidly from the bent
    tube's end straight to the blank."""
    tbm = adsk.fusion.TemporaryBRepManager.get()
    g = res.geom
    ro, ri = g.tube.od_mm / 2.0, g.tube.od_mm / 2.0 - g.tube.wall_mm
    L = res.blank_mm
    pad = g.tube.od_mm * 2
    o = tbm.createCylinderOrCone(F.p3((-pad, 0, 0)), ro * CM, F.p3((L + pad, 0, 0)), ro * CM)
    i = tbm.createCylinderOrCone(F.p3((-pad - 1, 0, 0)), ri * CM, F.p3((L + pad + 1, 0, 0)), ri * CM)
    tbm.booleanOperation(o, i, adsk.fusion.BooleanTypes.DifferenceBooleanType)
    for cut in (res.cut_a, res.cut_b):
        if cut.kind == "square":
            # square end: trim with a box
            x = 0.0 if cut.end == "A" else L
            c = x - pad / 2 if cut.end == "A" else x + pad / 2
            obb = adsk.core.OrientedBoundingBox3D.create(F.p3((c, 0, 0)), uvec((1, 0, 0)),
                                                         uvec((0, 1, 0)), pad * CM, pad * 4 * CM, pad * 4 * CM)
            tbm.booleanOperation(o, tbm.createBox(obb), adsk.fusion.BooleanTypes.DifferenceBooleanType)
            continue
        st = g.straights[0] if cut.end == "A" else g.straights[-1]
        node = g.end_point(cut.end)
        # map: node -> x0 on the blank axis; tube direction A->B -> +X; datum u0 -> +Z
        x0 = -res.z_a if cut.end == "A" else g.stock_length - res.z_a
        m = adsk.core.Matrix3D.create()
        u, d = st.u0, st.d
        w = u.cross(d)            # right-handed (d, w, u) -> (X, Y, Z)
        m.setToAlignCoordinateSystems(F.p3(node), uvec(d), uvec(w), uvec(u),
                                      F.p3((x0, 0, 0)), uvec((1, 0, 0)), uvec((0, 1, 0)),
                                      uvec((0, 0, 1)))
        for b in F._cutter_for(cut, sol.results, g):
            tbm.transform(b, m)
            tbm.booleanOperation(o, b, adsk.fusion.BooleanTypes.DifferenceBooleanType)
    # keep only the blank itself: drop the offcuts beyond each end's long point
    eps = 0.001
    obb = adsk.core.OrientedBoundingBox3D.create(F.p3((L / 2.0, 0, 0)), uvec((1, 0, 0)),
                                                 uvec((0, 1, 0)), (L + 2 * eps) * CM,
                                                 pad * 4 * CM, pad * 4 * CM)
    tbm.booleanOperation(o, tbm.createBox(obb), adsk.fusion.BooleanTypes.IntersectionBooleanType)
    return o


# ---------------------------------------------------------------------------
# project import
# ---------------------------------------------------------------------------

def import_project(text, lib, new_document=True):
    proj = Project.from_json(text)
    for d in proj.lib.dies.values():
        if d.id not in lib.dies:
            lib.add(d)
    app = adsk.core.Application.get()
    if new_document:
        app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
    for t in proj.tubes:
        F.build_tube(t, lib)
    F.save_settings(proj.settings)
    F.save_order(proj.assembly_order)
    d = F.design()
    d.attributes.add(GROUP, "plates", json.dumps(proj.plates))
    d.attributes.add(GROUP, "overrides", json.dumps(proj.joint_overrides))
    return proj
