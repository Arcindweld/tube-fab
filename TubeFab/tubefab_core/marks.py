"""Mark layers for a solved tube, in two forms:

* developed (station mm from the END A blank end, theta rad) for G-code,
  DXF and templates
* 3D (model space) for live viewport marks in Fusion

Layers: outline (landing saddles), clamp, bend (start/end ticks), spec
(bend text), id (tube ID text), datum (T0 rotation datum), feature
(wall features), cutpath (end-cut profiles).
"""
import math

from .vec import V3, rotate, perp_component
from . import strokefont as SF

TWO_PI = 2 * math.pi
LAYERS = ("outline", "clamp", "bend", "spec", "id", "datum", "feature", "cutpath")


def surface_point(res, station, theta, r=None):
    """3D point on the tube OD at a blank station (from END A sawn end) and theta."""
    g = res.geom
    r = g.tube.od_mm / 2.0 if r is None else r
    s = station + res.z_a                   # stock station
    # stock -> centreline position (straights 1:1, arcs scaled by k)
    for j, st in enumerate(g.straights):
        if s <= st.stock_start + st.length + 1e-9 or j == len(g.straights) - 1:
            t = s - st.stock_start
            c = st.p0 + st.d * t
            u, v = st.u0, st.v0
            return c + (u * math.cos(theta) + v * math.sin(theta)) * r
        b = g.bends[j]
        if s <= b.stock_end + 1e-9:
            frac = (s - b.stock_start) / b.arc_stock if b.arc_stock else 0.0
            phi = frac * b.angle
            c = b.center + rotate(b.t_start - b.center, b.normal, phi)
            ax = rotate(b.d_in, b.normal, phi)
            u = perp_component(rotate(st.u0, b.normal, phi), ax).unit()
            v = ax.cross(u)
            return c + (u * math.cos(theta) + v * math.sin(theta)) * r


def developed_marks(res, settings=None):
    """{layer: [polyline [(station, theta)]]} for one tube."""
    g = res.geom
    r = g.tube.od_mm / 2.0
    out = {k: [] for k in LAYERS}
    tick = math.radians(12)
    # bend start/end ticks (inside of bend) and spec text position
    for m in res.marks:
        out["bend"].append([(m["station"], m["theta"] - tick), (m["station"], m["theta"] + tick)])
    for row in res.rows:
        die_theta = None
        for m in res.marks:
            if m["bend"] == row.bend:
                die_theta = m["theta"]
        if die_theta is None:
            continue
        # clamp face reference (distance from leading end -> blank station)
        st = row.clamp_face_from_lead_mm if res.feed == "A>B" else res.blank_mm - row.clamp_face_from_lead_mm
        out["clamp"].append([(st, die_theta - tick / 2), (st, die_theta + tick / 2)])
    # rotation datum (T0) short line at each end region
    for st in (min(25.0, res.blank_mm * 0.1), res.blank_mm - min(25.0, res.blank_mm * 0.1)):
        out["datum"].append([(st - 10, 0.0), (st + 10, 0.0)])
    # landing outlines
    for L in res.landings:
        if L["outline"]:
            out["outline"].append(list(L["outline"]) + [L["outline"][0]])
    # wall features
    for f in g.tube.features or []:
        if f.get("mode", "cut") != "skip":
            out["feature"].append([tuple(p) for p in f["loop"]])
    # end-cut paths
    for cut in (res.cut_a, res.cut_b):
        if cut.end == "A":
            pts = [(-s - res.z_a, t) for t, s in zip(cut.thetas, cut.s_fit)]
        else:
            pts = [(g.stock_length + s - res.z_a, t) for t, s in zip(cut.thetas, cut.s_fit)]
        out["cutpath"].append(pts + [pts[0]])
    return out


def id_text_strokes(res, settings=None, scale=1.0, style="single"):
    """Tube ID (+ bend info) as developed strokes [(station, theta)]."""
    g = res.geom
    lay = g.tube.marks or {}
    r = g.tube.od_mm / 2.0
    h = max(3.0, min(12.0, g.tube.od_mm * 0.25)) * scale
    text = g.tube.id
    if res.rows:
        text += " " + " ".join(f"B{x.bend}" for x in res.rows)
    w = SF.text_width(text, h)
    frm = lay.get("id_from", "A")
    off = lay.get("id_offset_mm", 40.0)
    st0 = off if frm == "A" else (res.blank_mm - off - w if frm == "B" else res.blank_mm / 2 - w / 2)
    th0 = math.radians(lay.get("id_theta_deg", 90.0))
    strokes = SF.text_strokes(text, h, 0.0, 0.0)
    if style == "stencil":
        strokes = SF.stencil(strokes, max(0.8, h * 0.12))
    # text runs along the tube (station), height around the circumference
    return [[(st0 + x, th0 + y / r) for x, y in s] for s in strokes]


def marks_3d(res, layers=LAYERS, settings=None):
    """{layer: [polyline of V3]} in model space, lifted slightly off the OD."""
    r = res.geom.tube.od_mm / 2.0 + 0.15
    dev = developed_marks(res, settings)
    if "id" in layers or "spec" in layers:
        dev["id"] = id_text_strokes(res)
    out = {}
    for layer in layers:
        polys = []
        for pl in dev.get(layer, []):
            pts = []
            for (st, th) in pl:
                pts.append(surface_point(res, st, th, r))
            if len(pts) > 1:
                polys.append(pts)
        out[layer] = polys
    return out
