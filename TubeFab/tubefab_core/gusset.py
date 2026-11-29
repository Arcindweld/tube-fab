"""Plate gussets for round-tube joints (preview, like the reference tool).

* Flat gusset   - in the plane of two connected tubes, in the inside corner,
                  edges on the tube surfaces, straight or scalloped free edge.
* Taco gusset   - lies on top of both tubes (tangent), covers the corner and
                  has a folded stiffening lip along its free edge; follows
                  the joint angle.  Flat pattern includes the bend line and
                  bend allowance (K-factor).
* Pillar gusset - flat panel from two picked points (e.g. on a scan) to a
                  straight tube landing.

Geometry is returned as 3D polygons (mm) + thickness for modelling, and as a
2D flat pattern for DXF / laser / plasma.
"""
import math

from .vec import V3, v3


def _corner(g1, end1, g2, end2):
    """Node and unit directions away from the node along each tube."""
    n1 = g1.end_point(end1)
    a1 = -g1.end_axis_out(end1)
    a2 = -g2.end_axis_out(end2)
    return n1, a1, a2


def flat_gusset(node, a1, a2, r1, r2, leg1, leg2, thickness, scallop=0.0):
    """In-plane gusset.  a1/a2: unit directions away from the node.
    Returns dict(poly3d, normal, flat2d, thickness)."""
    a1, a2 = v3(a1).unit(), v3(a2).unit()
    nrm = a1.cross(a2)
    if nrm.norm() < 1e-9:
        raise ValueError("tubes are parallel - no gusset plane")
    nrm = nrm.unit()
    phi = math.acos(max(-1, min(1, a1.dot(a2))))
    # inward offsets: from tube 1 axis toward tube 2 (in-plane), and vice versa
    in1 = (a2 - a1 * a2.dot(a1)).unit()
    in2 = (a1 - a2 * a1.dot(a2)).unit()
    # corner where the two offset edge lines meet
    # node + a1*s + in1*r1 == node + a2*t + in2*r2  -> solve in-plane 2x2
    e1, e2 = a1, nrm.cross(a1)
    def to2(v): return (v.dot(e1), v.dot(e2))
    A = to2(a1); Bv = to2(a2); C1 = to2(in1 * r1); C2 = to2(in2 * r2)
    det = A[0] * (-Bv[1]) - A[1] * (-Bv[0])
    rhs = (C2[0] - C1[0], C2[1] - C1[1])
    s = (rhs[0] * (-Bv[1]) - rhs[1] * (-Bv[0])) / det
    t = (A[0] * rhs[1] - A[1] * rhs[0]) / det
    corner = node + a1 * s + in1 * r1
    p1 = node + a1 * (s + leg1) + in1 * r1
    p2 = node + a2 * (t + leg2) + in2 * r2
    poly = [corner, p1]
    if scallop > 0:
        # concave free edge: circular arc bulging toward the corner
        mid = (p1 + p2) * 0.5
        toward = (corner - mid).unit()
        for k in range(1, 12):
            f = k / 12.0
            q = p1 * (1 - f) + p2 * f + toward * (scallop * math.sin(math.pi * f))
            poly.append(q)
    poly.append(p2)
    flat = [to2(p - corner) for p in poly]
    return {"kind": "flat", "poly3d": poly, "normal": nrm, "thickness": thickness,
            "flat2d": flat, "bend_lines": [], "angle_deg": math.degrees(phi)}


def taco_gusset(node, a1, a2, r1, r2, leg1, leg2, thickness, lip=12.0, k_factor=0.44,
                inner_radius=None):
    """Plate tangent to the top of both tubes, covering the corner, with a
    90 deg stiffening lip folded down along the free edge."""
    base = flat_gusset(node, a1, a2, 0.0, 0.0, leg1, leg2, thickness)
    nrm = base["normal"]
    lift = nrm * (max(r1, r2) + thickness / 2.0)
    corner, p1, p2 = [p + lift for p in base["poly3d"][:1] + base["poly3d"][-2:-1] + base["poly3d"][-1:]]
    # the plate covers the tubes: extend outward beyond each axis by the radius
    a1, a2 = v3(a1).unit(), v3(a2).unit()
    out1 = -(a2 - a1 * a2.dot(a1)).unit() * r1
    out2 = -(a1 - a2 * a1.dot(a2)).unit() * r2
    c1 = corner + out1 + out2 * 0  # corner region
    top = [corner + out1 + out2, p1 + out1, p2 + out2]
    # lip along the free edge p1->p2, folded down (toward the tubes)
    edge = (top[2] - top[1])
    lip_vec = -nrm * lip
    lip_poly = [top[1], top[2], top[2] + lip_vec, top[1] + lip_vec]
    ir = inner_radius if inner_radius is not None else thickness
    ba = math.pi / 2 * (ir + k_factor * thickness)        # bend allowance, 90 deg
    # flat pattern: top triangle + lip strip beyond the bend line
    e1 = (top[1] - top[0]).unit()
    e2 = nrm.cross(e1)
    def to2(p): return ((p - top[0]).dot(e1), (p - top[0]).dot(e2))
    T = [to2(p) for p in top]
    ed = (T[2][0] - T[1][0], T[2][1] - T[1][1])
    L = math.hypot(*ed)
    # outward normal of the free edge in 2D (away from the corner)
    nx, ny = ed[1] / L, -ed[0] / L
    if (nx * (T[1][0] - T[0][0]) + ny * (T[1][1] - T[0][1])) < 0:
        nx, ny = -nx, -ny
    flat_lip_depth = lip - (ir + thickness)               # straight part of the lip
    d1 = ba
    d2 = ba + max(flat_lip_depth, 0.0)
    flat = [T[0], T[1], (T[1][0] + nx * d2, T[1][1] + ny * d2),
            (T[2][0] + nx * d2, T[2][1] + ny * d2), T[2]]
    bend_line = [(T[1][0] + nx * d1 / 2, T[1][1] + ny * d1 / 2),
                 (T[2][0] + nx * d1 / 2, T[2][1] + ny * d1 / 2)]
    return {"kind": "taco", "poly3d": top, "lip3d": lip_poly, "normal": nrm,
            "thickness": thickness, "flat2d": flat, "bend_lines": [bend_line],
            "bend_allowance": ba, "angle_deg": base["angle_deg"]}


def pillar_gusset(p_a, p_b, tube_geom, thickness):
    """Flat panel from two picked points to a straight landing on a tube."""
    p_a, p_b = v3(p_a), v3(p_b)
    la, lb = tube_geom.locate(p_a), tube_geom.locate(p_b)
    if la["kind"] != "straight" or lb["kind"] != "straight" or la["index"] != lb["index"]:
        raise ValueError("pillar gussets need a single straight landing on the tube")
    r = tube_geom.tube.od_mm / 2.0
    qa = la["point"] + (p_a - la["point"]).unit() * r
    qb = lb["point"] + (p_b - lb["point"]).unit() * r
    poly = [p_a, p_b, qb, qa]
    e1 = (p_b - p_a).unit()
    nrm = e1.cross(qa - p_a)
    if nrm.norm() < 1e-9:
        raise ValueError("points are in line with the tube - no plate plane")
    nrm = nrm.unit()
    e2 = nrm.cross(e1)
    flat = [((p - p_a).dot(e1), (p - p_a).dot(e2)) for p in poly]
    planarity = max(abs((p - p_a).dot(nrm)) for p in poly)
    return {"kind": "pillar", "poly3d": poly, "normal": nrm, "thickness": thickness,
            "flat2d": flat, "bend_lines": [], "planarity_mm": planarity}


def gusset_dxf(gussets, units="mm"):
    from .dxfwriter import DXF
    k = 1.0 if units == "mm" else 1 / 25.4
    dxf = DXF(units)
    x_off = 0.0
    for i, g in enumerate(gussets):
        pts = g["flat2d"]
        minx = min(p[0] for p in pts); miny = min(p[1] for p in pts)
        sh = [((x - minx + x_off) * k, (y - miny) * k) for x, y in pts]
        dxf.polyline(sh, True, "CUT")
        for bl in g["bend_lines"]:
            dxf.line(((bl[0][0] - minx + x_off) * k, (bl[0][1] - miny) * k),
                     ((bl[1][0] - minx + x_off) * k, (bl[1][1] - miny) * k), "BEND")
        dxf.text((sh[0][0], sh[0][1] - 8 * k), f"G{i + 1} {g['kind']} t={g['thickness']:.2f}mm", 4 * k)
        x_off += max(p[0] for p in pts) - minx + 20.0
    dxf.layer("BEND", 3)
    return dxf
