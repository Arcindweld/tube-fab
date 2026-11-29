"""End cuts: copes (single and multi-tube), miters, plate trims, hole-saw
notcher settings, saddle (landing) outlines and tab-and-slot.

Method
------
Each end is sampled around the circumference (theta, same datum as the
tube).  For every theta the surface line q(theta) + s*a (a = outward axis) is
intersected exactly with each host cylinder (quadratic in s); the first
contact from the tube body side is kept.  This is exact for any angle and
offset and for clusters of several hosts.

Radial ("normalised") cut: the torch / saw / grinder cuts normal to the
surface, so the wall is cut at one axial position s through its thickness.
To guarantee no interference the profile is the MINIMUM of the OD-line and
ID-line contacts; the resulting gap at the OD (weld prep) is reported.
"""
import math
from dataclasses import dataclass, field

from .vec import v3, perp_component

N_SAMPLES = 720           # 0.5 deg resolution


@dataclass
class EndCut:
    tube_id: str
    end: str                         # "A" | "B"
    kind: str = "square"             # square | cope | miter | plate
    hosts: list = field(default_factory=list)
    thetas: list = field(default_factory=list)
    s_fit: list = field(default_factory=list)      # mm along outward axis (<= 0 is inside)
    s_od: list = field(default_factory=list)
    gap_gain_mm: float = 0.0
    fitup_gap_mm: float = 0.0
    notcher: dict = None
    tabs: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    landing: dict = field(default_factory=dict)    # host_id -> outline [(stock, theta)]
    landing_ref: dict = field(default_factory=dict)  # host_id -> dict(station, theta)

    @property
    def s_long(self):
        return max(self.s_fit) if self.s_fit else 0.0

    @property
    def s_short(self):
        return min(self.s_fit) if self.s_fit else 0.0

    @property
    def depth_mm(self):
        """Tip-to-throat depth of the cut."""
        return self.s_long - self.s_short


def _thetas(n=N_SAMPLES):
    return [2 * math.pi * i / n for i in range(n)]


def _cyl_contact(q, a, c, w, R):
    """Smallest s with |dist(q + s a, axis c+tw)| = R, or None if it misses."""
    p = q - c
    pp = p - w * p.dot(w)
    ap = a - w * a.dot(w)
    A = ap.dot(ap)
    B = 2 * pp.dot(ap)
    C = pp.dot(pp) - R * R
    if A < 1e-12:
        return None
    disc = B * B - 4 * A * C
    if disc < 0:
        return None
    r = math.sqrt(disc)
    return (-B - r) / (2 * A)


def _host_cylinder(host_geom, near_point):
    """Return (axis point, unit axis, straight index or None, loc) of the host
    section nearest to the joint."""
    loc = host_geom.locate(near_point)
    if loc["kind"] == "straight":
        s = host_geom.straights[loc["index"]]
        return s.p0, s.d, loc["index"], loc
    # landing in a bend: use the local tangent cylinder (approximation, flagged)
    return loc["point"], loc["axis"], None, loc


def cope_end(geom, end, hosts, fitup_gap_mm=0.0, profile="fit", n=N_SAMPLES):
    """Cope END `end` of `geom` against host geometries `hosts`."""
    P, a, u, vv = geom.end_frame(end)
    ro = geom.tube.od_mm / 2.0
    ri = ro - geom.tube.wall_mm
    cut = EndCut(tube_id=geom.tube.id, end=end, kind="cope",
                 hosts=[h.tube.id for h in hosts], fitup_gap_mm=fitup_gap_mm)
    cyl = []
    for h in hosts:
        c, w, si, loc = _host_cylinder(h, P)
        if si is None:
            cut.issues.append(("warning", "BEND_ZONE_COPE",
                               f"END {end} lands on a bend of {h.tube.id}; cut uses the "
                               "local tangent cylinder - check fit"))
        if h.tube.od_mm < geom.tube.od_mm - 0.01:
            cut.issues.append(("warning", "BRANCH_LARGER",
                               f"END {end}: tube OD {geom.tube.od_mm:.2f} mm is larger than "
                               f"host {h.tube.id} OD {h.tube.od_mm:.2f} mm"))
        cyl.append((h, c, w, h.tube.od_mm / 2.0, si))
    misses = 0
    for t in _thetas(n):
        rd = u * math.cos(t) + vv * math.sin(t)
        best_od = best_id = None
        for (h, c, w, R, si) in cyl:
            so = _cyl_contact(P + rd * ro, a, c, w, R)
            sI = _cyl_contact(P + rd * ri, a, c, w, R)
            if so is not None and (best_od is None or so < best_od):
                best_od = so
            if sI is not None and (best_id is None or sI < best_id):
                best_id = sI
        if best_od is None and best_id is None:
            misses += 1
            best_od = best_id = 0.0
        elif best_od is None:
            best_od = best_id
        elif best_id is None:
            best_id = best_od
        fit = min(best_od, best_id) if profile == "fit" else best_od
        cut.thetas.append(t)
        cut.s_od.append(best_od)
        cut.s_fit.append(fit - fitup_gap_mm)
    if misses:
        cut.issues.append(("warning", "MISSES_HOST",
                           f"END {end}: {misses * 360.0 / n:.0f} deg of the wall does not "
                           "touch any host (offset joint) - left at the end point"))
    cut.gap_gain_mm = max(so - sf for so, sf in zip(cut.s_od, cut.s_fit)) - fitup_gap_mm
    if len(hosts) == 1:
        cut.notcher = notcher_settings(geom, end, hosts[0], cyl[0][2], cyl[0][1])
    # landing outlines on each host (from the OD contact line)
    for (h, c, w, R, si) in cyl:
        outline = []
        for t, so in zip(cut.thetas[::4], cut.s_od[::4]):
            rd = u * math.cos(t) + vv * math.sin(t)
            X = P + rd * ro + a * so
            if abs(perp_component(X - c, w).norm() - R) > 0.5:
                continue    # this part of the profile lands on another host
            loc = h.locate(X)
            outline.append((loc["stock"], h.theta_at(loc, X)))
        cut.landing[h.tube.id] = outline
        loc = h.locate(P)
        toward = -a
        cut.landing_ref[h.tube.id] = {"station": loc["stock"],
                                      "theta": h.theta_at(loc, loc["point"] + perp_component(toward, loc["axis"]))}
    return cut


def notcher_settings(geom, end, host, w, c):
    """Hole-saw notcher set-up for a single-host cope."""
    P, a, u, vv = geom.end_frame(end)
    cosang = abs(a.dot(w))
    included = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))  # angle between axes
    # offset: distance between the two axes along their common perpendicular
    n = a.cross(w)
    if n.norm() < 1e-9:
        offset = perp_component(P - c, w).norm()
    else:
        n = n.unit()
        offset = (P - c).dot(n)
    # throat (valley) is where the host axis projects onto the tube section
    wp = perp_component(w, a)
    s_idx = geom.straights[0] if end == "A" else geom.straights[-1]
    throat = math.atan2(wp.dot(s_idx.v0), wp.dot(s_idx.u0)) % math.pi if wp.norm() > 1e-9 else 0.0
    # two throats (valleys) at throat and throat+180; long points 90 deg from them
    feasible = abs(offset) + geom.tube.od_mm / 2 <= host.tube.od_mm / 2 + 1e-6
    return {"host": host.tube.id, "hole_saw_mm": host.tube.od_mm,
            "included_deg": included, "notcher_from_square_deg": 90.0 - included,
            "offset_mm": offset, "throat_theta": throat,
            "long_point_theta": (throat + math.pi / 2) % (2 * math.pi),
            "feasible": feasible}


def miter_end(geom, end, other_geom, other_end, fitup_gap_mm=0.0, n=N_SAMPLES):
    """Matching miter at a two-tube corner (both tubes end at the node)."""
    P, a1, u, vv = geom.end_frame(end)
    _, a2, _, _ = other_geom.end_frame(other_end)
    nrm = a1 - a2
    cut = EndCut(tube_id=geom.tube.id, end=end, kind="miter", hosts=[other_geom.tube.id],
                 fitup_gap_mm=fitup_gap_mm)
    if nrm.norm() < 1e-9:
        cut.kind = "square"
        cut.issues.append(("warning", "MITER_STRAIGHT", "tubes are collinear - square cut"))
        return square_end(geom, end)
    nrm = nrm.unit()
    an = a1.dot(nrm)
    ro = geom.tube.od_mm / 2.0
    ri = ro - geom.tube.wall_mm
    for t in _thetas(n):
        rd = u * math.cos(t) + vv * math.sin(t)
        so = -((rd * ro).dot(nrm)) / an
        sI = -((rd * ri).dot(nrm)) / an
        cut.thetas.append(t)
        cut.s_od.append(so)
        cut.s_fit.append(min(so, sI) - fitup_gap_mm / 2.0 / an)
    cut.gap_gain_mm = max(so - sf for so, sf in zip(cut.s_od, cut.s_fit))
    return cut


def plane_end(geom, end, plane_point, plane_normal, fitup_gap_mm=0.0, n=N_SAMPLES):
    """Trim an end to a plate face (plane)."""
    P, a, u, vv = geom.end_frame(end)
    nrm = v3(plane_normal).unit()
    if nrm.dot(a) < 0:
        nrm = -nrm
    an = a.dot(nrm)
    cut = EndCut(tube_id=geom.tube.id, end=end, kind="plate", fitup_gap_mm=fitup_gap_mm)
    if an < 1e-6:
        cut.issues.append(("error", "PLATE_PARALLEL", "tube is parallel to the plate"))
        return cut
    ro = geom.tube.od_mm / 2.0
    ri = ro - geom.tube.wall_mm
    for t in _thetas(n):
        rd = u * math.cos(t) + vv * math.sin(t)
        so = (v3(plane_point) - (P + rd * ro)).dot(nrm) / an
        sI = (v3(plane_point) - (P + rd * ri)).dot(nrm) / an
        cut.thetas.append(t)
        cut.s_od.append(so)
        cut.s_fit.append(min(so, sI) - fitup_gap_mm / an)
    return cut


def square_end(geom, end, n=72):
    cut = EndCut(tube_id=geom.tube.id, end=end, kind="square")
    cut.thetas = _thetas(n)
    cut.s_fit = [0.0] * n
    cut.s_od = [0.0] * n
    return cut


def _hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts
    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cr(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def add_tab(cut, geom, host, theta=None, width_mm=6.35, clearance_mm=0.15):
    """Add one tab to a single-host cope; returns the tab with its slot outline.

    The tab is centred on the throat (where the wall lands squarely on the
    host) unless `theta` is given.  Auto reach: the tab end follows the host
    bore, so it passes exactly through the host wall.  The slot in the host is
    the tab's footprint through the whole host wall plus clearance."""
    if cut.kind != "cope":
        raise ValueError("tabs only apply to copes")
    if theta is None:
        theta = cut.notcher["throat_theta"] if cut.notcher else \
            cut.thetas[min(range(len(cut.s_fit)), key=lambda i: cut.s_fit[i])]
    P, a, u, vv = geom.end_frame(cut.end)
    ro = geom.tube.od_mm / 2.0
    ri = ro - geom.tube.wall_mm
    half = width_mm / 2.0 / ro
    c, w, si, loc = _host_cylinder(host, P)
    Rh = host.tube.od_mm / 2.0
    Rhi = Rh - host.tube.wall_mm
    reach = 0.0
    for i, t in enumerate(cut.thetas):
        dt = (t - theta + math.pi) % (2 * math.pi) - math.pi
        if abs(dt) <= half:
            rd = u * math.cos(t) + vv * math.sin(t)
            s_bore = _cyl_contact(P + rd * ro, a, c, w, Rhi)
            if s_bore is None:
                raise ValueError("tab does not land on the host wall - move it")
            reach = max(reach, s_bore - cut.s_fit[i])
            cut.s_fit[i] = s_bore
    # slot: footprint of the tab section (OD..ID of the tube, widened by the
    # clearance) on the host OD and on the host bore, mapped to the host blank
    pts = []
    ref = None
    k = 24
    halfc = (width_mm / 2.0 + clearance_mm) / ro
    for j in range(k + 1):
        t = theta - halfc + 2 * halfc * j / k
        rd = u * math.cos(t) + vv * math.sin(t)
        for r in (ro + clearance_mm, ri - clearance_mm):
            for Rc in (Rh, Rhi):
                s = _cyl_contact(P + rd * r, a, c, w, Rc)
                if s is None:
                    continue
                X = P + rd * r + a * s
                lh = host.locate(X)
                th = host.theta_at(lh, X)
                if ref is None:
                    ref = th
                th = ref + (th - ref + math.pi) % (2 * math.pi) - math.pi   # unwrap
                pts.append((round(lh["stock"], 4), round(th * Rh, 4)))
    hull = _hull(pts)
    slot = [(st, arc / Rh) for st, arc in hull]
    tab = {"theta": theta, "width_mm": width_mm, "reach_mm": reach,
           "clearance_mm": clearance_mm, "host": host.tube.id, "slot_outline": slot}
    cut.tabs.append(tab)
    return tab


def station_profile(cut, geom, z_ref=0.0):
    """Profile as stock stations along the blank (from z_ref) vs theta."""
    if cut.end == "A":
        return [(t, -s - z_ref) for t, s in zip(cut.thetas, cut.s_fit)]
    return [(t, geom.stock_length + s - z_ref) for t, s in zip(cut.thetas, cut.s_fit)]


def blank_extents(cut_a, cut_b, geom):
    """(z_a, z_b): stock stations of the physical blank ends (long points)."""
    z_a = min(-s for s in cut_a.s_fit) if cut_a.s_fit else 0.0
    z_b = max(geom.stock_length + s for s in cut_b.s_fit) if cut_b.s_fit else geom.stock_length
    return z_a, z_b
