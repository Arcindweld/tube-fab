"""Round-tube centreline geometry built from apex points and die radii.

A tube is defined the way a bender operator thinks of it: a chain of apex
(intersection) points P0..Pn.  Every interior point becomes a bend whose
radius comes from the die assigned to that bend.

Stations
--------
``cl`` station  : distance along the *geometric* centreline (arc = R*theta)
``stock`` station: distance along the straight blank (arc = k*R*theta, the
                  calibrated stock consumed by the die).  All blank marks,
                  cut lengths and feeds use stock stations.

Theta datum
-----------
theta = 0 is the OUTSIDE of bend 1 (the side away from the bend centre),
carried along the tube without twist (parallel transport).  Positive theta
is right-handed about the END A -> END B direction.  For a straight tube the
datum is the side facing world +Z (or +X if the tube is vertical).
"""
import math
from dataclasses import dataclass, field

from .vec import V3, v3, angle_between, rotate, any_perpendicular, perp_component

COLLINEAR_RAD = math.radians(0.05)


@dataclass
class Issue:
    severity: str        # "error" | "warning" | "info"
    code: str
    message: str
    tube_id: str = ""

    def __str__(self):
        return f"[{self.severity.upper()}] {self.tube_id} {self.code}: {self.message}"


@dataclass
class Tube:
    id: str
    points: list                      # apex points, mm
    od_mm: float
    wall_mm: float
    die_ids: list = field(default_factory=list)   # one per bend (or one for all)
    material: str = "DOM 1020"
    name: str = ""
    mirror_of: str = ""
    closed: bool = False               # hoop: first/last points meet at a butt seam
    feed: str = ""                     # per-tube feed override ("A>B" / "B>A")
    features: list = field(default_factory=list)  # wall features [{id, mode, loop:[[station_mm, theta_rad]]}]
    marks: dict = field(default_factory=dict)     # mark layout: id_from ("A"|"B"|"C"), id_offset_mm, id_theta_deg, id_scale
    hosted: dict = field(default_factory=dict)    # {"A": {"host": id, "station": mm}, "B": ...}
    role: str = ""                     # cage member role (rules.roles.ROLES); "" = auto

    def die_for_bend(self, i, lib):
        if not self.die_ids:
            if lib.default_id:
                return lib.get(lib.default_id)
            cands = lib.for_od(self.od_mm)
            if not cands:
                raise KeyError(f"no die for {self.od_mm:.2f} mm OD in the library")
            return cands[0]
        return lib.get(self.die_ids[i] if i < len(self.die_ids) else self.die_ids[-1])

    def to_dict(self):
        return {"id": self.id, "points": [list(map(float, p)) for p in self.points],
                "od_mm": self.od_mm, "wall_mm": self.wall_mm, "die_ids": list(self.die_ids),
                "material": self.material, "name": self.name, "mirror_of": self.mirror_of,
                "closed": self.closed, "feed": self.feed, "features": self.features,
                "marks": self.marks, "hosted": self.hosted, "role": self.role}

    @staticmethod
    def from_dict(d):
        return Tube(id=d["id"], points=[V3(*p) for p in d["points"]], od_mm=d["od_mm"],
                    wall_mm=d["wall_mm"], die_ids=list(d.get("die_ids", [])),
                    material=d.get("material", "DOM 1020"), name=d.get("name", ""),
                    mirror_of=d.get("mirror_of", ""), closed=d.get("closed", False),
                    feed=d.get("feed", ""), features=d.get("features", []),
                    marks=d.get("marks", {}), hosted=d.get("hosted", {}),
                    role=d.get("role", ""))


@dataclass
class Bend:
    index: int            # 1-based
    apex: V3
    angle: float          # rad, released (finished) bend angle
    radius: float         # mm, CLR used for geometry
    tangent: float        # mm, R*tan(theta/2)
    arc_cl: float         # mm, R*theta
    arc_stock: float      # mm, k*R*theta
    d_in: V3              # direction entering the bend (A->B)
    d_out: V3
    normal: V3            # bend plane normal, d_in x d_out
    inside_in: V3         # unit toward bend centre, seen from the incoming straight
    inside_out: V3        # unit toward bend centre, seen from the outgoing straight
    center: V3
    t_start: V3           # tangent point, END A side
    t_end: V3             # tangent point, END B side
    stock_start: float = 0.0
    stock_end: float = 0.0
    cl_start: float = 0.0
    die_id: str = ""


@dataclass
class Straight:
    index: int            # 0..n_bends
    p0: V3
    p1: V3
    d: V3
    length: float
    stock_start: float = 0.0
    cl_start: float = 0.0
    u0: V3 = None         # theta datum on this straight
    v0: V3 = None


def close_loop(points):
    """Closed hoop from a cyclic list of apex points.  The seam is put at the
    middle of the longest leg so both ends are straight and butt square."""
    pts = [v3(p) for p in points]
    if (pts[0] - pts[-1]).norm() < 1e-6:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        raise ValueError("a closed hoop needs at least 3 points")
    k = max(range(n), key=lambda i: (pts[(i + 1) % n] - pts[i]).norm())
    seam = (pts[k] + pts[(k + 1) % n]) * 0.5
    ordered = [pts[(k + 1 + i) % n] for i in range(n)]
    return [seam] + ordered + [seam]



class TubeGeometry:
    """Solved geometry of one tube (no end cuts)."""

    def __init__(self, tube, lib):
        self.tube = tube
        self.issues = []
        pts = [v3(p) for p in tube.points]
        if tube.closed:
            pts = close_loop(pts)
        pts = self._dedupe(pts)
        if len(pts) < 2:
            raise ValueError(f"tube {tube.id}: needs at least two distinct points")
        self.apex = pts
        self.dirs = [(pts[i + 1] - pts[i]).unit() for i in range(len(pts) - 1)]
        self.seg_len = [(pts[i + 1] - pts[i]).norm() for i in range(len(pts) - 1)]
        self.bends = []
        self.straights = []
        self._solve(lib)

    # ------------------------------------------------------------------
    def _issue(self, sev, code, msg):
        self.issues.append(Issue(sev, code, msg, self.tube.id))

    @staticmethod
    def _dedupe(pts):
        out = [pts[0]]
        for p in pts[1:]:
            if (p - out[-1]).norm() > 1e-6:
                out.append(p)
        # drop collinear interior points (no bend there)
        i = 1
        while i < len(out) - 1:
            a = (out[i] - out[i - 1]).unit(); b = (out[i + 1] - out[i]).unit()
            if angle_between(a, b) < COLLINEAR_RAD:
                out.pop(i)
            else:
                i += 1
        return out

    def _solve(self, lib):
        t = self.tube
        n = len(self.apex)
        tangents = [0.0] * n
        for i in range(1, n - 1):
            d_in, d_out = self.dirs[i - 1], self.dirs[i]
            th = angle_between(d_in, d_out)
            die = t.die_for_bend(i - 1, lib)
            R = die.clr_mm
            if abs(die.od_mm - t.od_mm) > 0.05:
                self._issue("error", "DIE_OD", f"bend {i}: die '{die.name}' is for "
                            f"{die.od_mm:.2f} mm OD, tube is {t.od_mm:.2f} mm")
            if math.degrees(th) > die.max_angle_deg + 1e-6:
                self._issue("error", "ANGLE_MAX", f"bend {i}: {math.degrees(th):.1f} deg "
                            f"exceeds die max {die.max_angle_deg:.0f} deg")
            if math.degrees(th) > 179.0:
                self._issue("error", "ANGLE_180", f"bend {i}: {math.degrees(th):.1f} deg - "
                            "a U-bend needs two apex points")
                th = min(th, math.radians(179.0))
            T = R * math.tan(th / 2.0)
            tangents[i] = T
            nrm = d_in.cross(d_out).unit()
            inside_in = perp_component(d_out, d_in).unit()
            inside_out = (-perp_component(d_in, d_out)).unit()
            ap = self.apex[i]
            ts, te = ap - d_in * T, ap + d_out * T
            center = ts + inside_in * R
            k = die.consumption_k if die.kind == "bender" else 1.0
            self.bends.append(Bend(index=i, apex=ap, angle=th, radius=R, tangent=T,
                                   arc_cl=R * th, arc_stock=k * R * th, d_in=d_in,
                                   d_out=d_out, normal=nrm, inside_in=inside_in,
                                   inside_out=inside_out, center=center, t_start=ts,
                                   t_end=te, die_id=die.id))
        # straights
        for j in range(n - 1):
            p0 = self.apex[j] + self.dirs[j] * tangents[j]
            p1 = self.apex[j + 1] - self.dirs[j] * tangents[j + 1]
            L = self.seg_len[j] - tangents[j] - tangents[j + 1]
            if L < -1e-6:
                self._issue("error", "BEND_FIT", f"straight {j}: bends overlap by "
                            f"{-L:.2f} mm - points too close for the die radius")
            self.straights.append(Straight(index=j, p0=p0, p1=p1, d=self.dirs[j],
                                           length=max(L, 0.0)))
        # stations
        stock = cl = 0.0
        for j, s in enumerate(self.straights):
            s.stock_start, s.cl_start = stock, cl
            stock += s.length; cl += s.length
            if j < len(self.bends):
                b = self.bends[j]
                b.stock_start, b.cl_start = stock, cl
                stock += b.arc_stock; cl += b.arc_cl
                b.stock_end = stock
        self.stock_length = stock
        self.cl_length = cl
        # theta datum transport
        d0 = self.dirs[0]
        if self.bends:
            u = -self.bends[0].inside_in
        else:
            u = any_perpendicular(d0, prefer=(0.0, 0.0, 1.0))
        for j, s in enumerate(self.straights):
            s.u0 = u
            s.v0 = s.d.cross(u).unit()
            if j < len(self.bends):
                b = self.bends[j]
                u = rotate(u, b.normal, b.angle)
                u = perp_component(u, self.dirs[j + 1]).unit()   # kill round-off

    # ------------------------------------------------------------------
    @property
    def is_straight(self):
        return not self.bends

    def end_point(self, end):
        return self.apex[0] if end == "A" else self.apex[-1]

    def end_axis_out(self, end):
        """Unit axis pointing OUT of the tube at END A or END B."""
        return -self.dirs[0] if end == "A" else self.dirs[-1]

    def end_frame(self, end):
        """(point, outward axis, u, v) with theta measured about A->B direction."""
        s = self.straights[0] if end == "A" else self.straights[-1]
        return self.end_point(end), self.end_axis_out(end), s.u0, s.v0

    def theta_of(self, straight_index, direction):
        """Theta (rad, 0..2pi) of a radial direction on the given straight."""
        s = self.straights[straight_index]
        w = perp_component(direction, s.d)
        if w.norm() < 1e-9:
            return 0.0
        a = math.atan2(w.dot(s.v0), w.dot(s.u0))
        return a % (2 * math.pi)

    def locate(self, p):
        """Project p onto the centreline.  Returns dict with straight/bend index,
        stock station, cl station, radial distance and whether it is in a bend."""
        best = None
        for s in self.straights:
            ab = s.p1 - s.p0
            L = ab.norm()
            if L < 1e-9:
                tpar, q = 0.0, s.p0
            else:
                tpar = max(0.0, min(L, (p - s.p0).dot(s.d)))
                q = s.p0 + s.d * tpar
            dist = (p - q).norm()
            cand = {"kind": "straight", "index": s.index, "stock": s.stock_start + tpar,
                    "cl": s.cl_start + tpar, "dist": dist, "point": q, "axis": s.d}
            if best is None or dist < best["dist"] - 1e-9:
                best = cand
        for b in self.bends:
            rel = p - b.center
            inplane = rel - b.normal * rel.dot(b.normal)
            if inplane.norm() < 1e-9:
                continue
            start_vec = (b.t_start - b.center).unit()
            phi = math.atan2(b.normal.dot(start_vec.cross(inplane)), start_vec.dot(inplane))
            if phi < -1e-9 or phi > b.angle + 1e-9:
                continue
            q = b.center + inplane.unit() * b.radius
            dist = (p - q).norm()
            frac = phi / b.angle if b.angle > 0 else 0.0
            if dist < best["dist"] - 1e-9:
                axis = rotate(b.d_in, b.normal, phi)
                best = {"kind": "bend", "index": b.index - 1,
                        "stock": b.stock_start + frac * b.arc_stock,
                        "cl": b.cl_start + frac * b.arc_cl, "dist": dist, "point": q,
                        "axis": axis}
        return best

    def theta_at(self, loc, point):
        """Theta of `point` around the centreline at a located position."""
        if loc["kind"] == "straight":
            return self.theta_of(loc["index"], point - loc["point"])
        # inside a bend: transport datum from the incoming straight
        b = self.bends[loc["index"]]
        s = self.straights[loc["index"]]
        frac = (loc["cl"] - b.cl_start) / b.arc_cl if b.arc_cl else 0.0
        u = rotate(s.u0, b.normal, frac * b.angle)
        ax = loc["axis"]
        u = perp_component(u, ax).unit()
        v = ax.cross(u)
        w = perp_component(point - loc["point"], ax)
        return math.atan2(w.dot(v), w.dot(u)) % (2 * math.pi)

    def mass_kg(self, density_g_cc):
        ro, ri = self.tube.od_mm / 2, self.tube.od_mm / 2 - self.tube.wall_mm
        area_mm2 = math.pi * (ro * ro - ri * ri)
        return area_mm2 * self.stock_length * density_g_cc * 1e-6

    def apex_table(self):
        """Centreline apex points in a bender-friendly frame: origin END A,
        +X along the first leg, first bend in the XY plane (+Y toward its inside)."""
        o = self.apex[0]
        x = self.dirs[0]
        y = self.bends[0].inside_in if self.bends else self.straights[0].u0
        z = x.cross(y)
        return [((p - o).dot(x), (p - o).dot(y), (p - o).dot(z)) for p in self.apex]
