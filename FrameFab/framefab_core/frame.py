"""Frame model and solve: members on lines, corner and T joints, end cuts,
cut lengths and matching pieces.  Millimetres and radians.

Order matters: members earlier in the list keep priority.  At a corner the first
two members follow the corner rule and any later member is trimmed to them.  An end
that lands along another member is trimmed to that member.
"""
import math
from dataclasses import dataclass, field, asdict

from .shared.vec import V3, v3, rotate, perp_component, angle_between, closest_param_on_segment
from .shared.nesting import nest
from .profiles import library, Profile

DENSITY = {"A500 steel tube": 7.85, "A36 steel": 7.85, "DOM steel": 7.85, "304 stainless": 8.0,
           "316 stainless": 8.0, "6061-T6 aluminum": 2.70}
RULES = ("miter", "butt1", "butt2")
ANCHORS = {"Centre": (0, 0), "Top": (0, -1), "Bottom": (0, 1), "Left": (1, 0), "Right": (-1, 0),
           "Top left": (1, -1), "Top right": (-1, -1), "Bottom left": (1, 1), "Bottom right": (-1, 1)}


@dataclass
class Member:
    id: str
    p0: tuple
    p1: tuple
    profile: str
    material: str = "A500 steel tube"
    group: str = ""
    rot_deg: float = 0.0
    anchor: str = "Centre"
    corner: str = "miter"
    token: str = ""             # the sketch line it came from (Fusion)

    def to_dict(self):
        return asdict(self)


@dataclass
class Settings:
    job_name: str = "Untitled"
    units: str = "in"
    weld_gap_mm: float = 0.0
    tol_mm: float = 0.5
    stock_length_mm: float = 6096.0
    kerf_mm: float = 2.4
    end_trim_mm: float = 6.35


@dataclass
class Frame:
    members: list = field(default_factory=list)
    settings: Settings = field(default_factory=Settings)
    corners: dict = field(default_factory=dict)      # "M01|M02" -> rule
    caps: list = field(default_factory=list)         # {"member","end","t_mm","style","inset_mm"}
    custom_profiles: list = field(default_factory=list)

    def to_dict(self):
        return {"format": "framefab", "version": 1, "members": [m.to_dict() for m in self.members],
                "settings": asdict(self.settings), "corners": self.corners, "caps": self.caps,
                "custom_profiles": [p.to_dict() if isinstance(p, Profile) else p for p in self.custom_profiles]}

    @staticmethod
    def from_dict(d):
        if d.get("format") != "framefab":
            raise ValueError("this is not a FrameFab project")
        known = lambda c, x: {k: v for k, v in x.items() if k in c.__dataclass_fields__}
        return Frame([Member(**known(Member, m)) for m in d.get("members", [])],
                     Settings(**known(Settings, d.get("settings", {}))), dict(d.get("corners", {})),
                     list(d.get("caps", [])), list(d.get("custom_profiles", [])))


def corner_key(a, b):
    return "|".join(sorted((a, b)))


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    member: str = ""

    def __str__(self):
        return f"[{self.severity.upper()}] {self.member} {self.message}"


class Geo:
    """Placed member: axis (after the anchor offset) and section frame, u x v = d."""

    def __init__(self, m, prof):
        self.m, self.prof = m, prof
        self.l0, self.l1 = v3(m.p0), v3(m.p1)
        self.length = (self.l1 - self.l0).norm()
        if self.length < 1.0:
            raise ValueError(f"{m.id}: the line is shorter than 1 mm")
        self.d = (self.l1 - self.l0).unit()
        up = V3(0, 0, 1) if abs(self.d.z) < 0.999 else V3(0, 1, 0)
        self.v = rotate(perp_component(up, self.d).unit(), self.d, math.radians(m.rot_deg))
        self.u = self.v.cross(self.d).unit()
        ax, ay = ANCHORS[m.anchor]
        off = self.u * (ax * prof.w / 2) + self.v * (ay * prof.h / 2)
        self.a0, self.a1 = self.l0 + off, self.l1 + off

    def line_end(self, e):
        return self.l0 if e == "A" else self.l1

    def axis_end(self, e):
        return self.a0 if e == "A" else self.a1

    def out(self, e):
        return -self.d if e == "A" else self.d

    def face(self, direction):
        """Outer face pointing most toward `direction`: (point on it, unit normal)."""
        if self.prof.kind == "round":
            n = perp_component(direction, self.d).unit()
            return self.a0 + n * (self.prof.w / 2), n
        n, half = max(((s * k, hv) for k, hv in ((self.u, self.prof.w / 2), (self.v, self.prof.h / 2))
                       for s in (1, -1)), key=lambda c: c[0].dot(direction))
        return self.a0 + n * half, n

    def section_points(self):
        return [self.u * x + self.v * y for x, y in self.prof.vertices()]


@dataclass
class End:
    end: str
    kind: str = "square"           # square | miter | butt | trim | cope
    point: V3 = None               # cut plane (all kinds but cope)
    normal: V3 = None              # points away from the member
    hosts: list = field(default_factory=list)    # [(id, "along" | "A" | "B")]
    s: list = field(default_factory=list)        # reach of each outline point past the axis end, mm
    back: float = None             # how far an end host is taken past its own end (None = its size)

    def angle_deg(self, d):
        """Saw angle off square; None for a cope."""
        return None if self.normal is None else math.degrees(angle_between(self.normal, d))


def _prism_entry(q, a, h, ext):
    """First point of the ray q + s a (coming from the member side) on a host's outer
    solid: (s, face id, plane) or None.  ext: (end, back) for a host that ends here."""
    lo, hi, hit = -math.inf, math.inf, None
    o = h.a0
    slabs = []
    if h.prof.kind == "round":
        w = perp_component(q - o, h.d); k = perp_component(a, h.d)
        A, B, C = k.dot(k), w.dot(k), w.dot(w) - (h.prof.w / 2) ** 2
        if A < 1e-12:
            if C > 0:
                return None
        else:
            D = B * B - A * C
            if D < 0:
                return None
            lo, hi, hit = (-B - math.sqrt(D)) / A, (-B + math.sqrt(D)) / A, "cyl"
    else:
        slabs = [(h.u, h.prof.w / 2, "u"), (h.v, h.prof.h / 2, "v")]
    for n, half, tag in slabs:
        c, k = (q - o).dot(n), a.dot(n)
        if abs(k) < 1e-9:
            if abs(c) > half + 1e-6:
                return None
            continue
        s1, s2 = (-half - c) / k, (half - c) / k
        sgn = -1 if s1 < s2 else 1
        s1, s2 = min(s1, s2), max(s1, s2)
        if s1 > lo:
            lo, hit = s1, (tag, sgn)
        hi = min(hi, s2)
    if ext:
        e, back = ext
        out = h.out(e)
        c, k = (q - h.axis_end(e)).dot(out), a.dot(out)     # keep c + s k <= back
        if abs(k) < 1e-9:
            if c > back + 1e-6:
                return None
        elif k > 0:
            hi = min(hi, (back - c) / k)
        elif (back - c) / k > lo:
            lo, hit = (back - c) / k, "end"
    if lo > hi - 1e-9 or hit is None:
        return None
    if isinstance(hit, tuple):
        n = (h.u if hit[0] == "u" else h.v) * hit[1]
        half = h.prof.w / 2 if hit[0] == "u" else h.prof.h / 2
        return lo, (o + n * half, n)
    return lo, None


def _same_plane(p, q):
    return p[1].dot(q[1]) > 1 - 1e-9 and abs((p[0] - q[0]).dot(p[1])) < 0.02


class Solved:
    def __init__(self, frame):
        self.frame = frame
        self.lib = library(frame.custom_profiles)
        self.issues, self.ends = [], {}
        ids = [m.id for m in frame.members]
        if len(set(ids)) != len(ids):
            raise ValueError("two members share an ID")
        for m in frame.members:
            if m.profile not in self.lib:
                raise ValueError(f"{m.id}: section '{m.profile}' is not in the library")
        self.geo = {m.id: Geo(m, self.lib[m.profile]) for m in frame.members}
        self.order = ids
        self.rank = {i: k for k, i in enumerate(ids)}
        for i in ids:
            for e in "AB":
                self.ends[i, e] = self._end(i, e)
        self._checks()
        self.pieces = self._pieces()

    # -- joints ---------------------------------------------------------
    def _issue(self, sev, code, msg, mid=""):
        self.issues.append(Issue(sev, code, msg, mid))

    def _touching(self, i, e):
        """(members this end lands along, [(id, end)] of ends at the same point)."""
        P, tol = self.geo[i].line_end(e), self.frame.settings.tol_mm
        along, ends = [], []
        for j, g in self.geo.items():
            if j == i:
                continue
            at = [x for x in "AB" if (g.line_end(x) - P).norm() <= tol]
            if at:
                ends.append((j, at[0]))
            elif closest_param_on_segment(P, g.l0, g.l1)[1] <= tol:
                along.append(j)
        return along, ends

    def _plane_end(self, i, e, kind, point, normal, hosts):
        g = self.geo[i]
        a = g.out(e)
        gap = self.frame.settings.weld_gap_mm
        if kind == "miter":
            point = point - normal * (gap / 2)
        elif kind == "trim":
            point = point - normal * gap
        k = a.dot(normal)
        if k < math.sin(math.radians(10)):
            self._issue("error", "SHALLOW", f"END {e}: the cut is within 10 deg of the member's own length; "
                        "left square", i)
            return self._plane_end(i, e, "square", g.axis_end(e), a, [])
        P = g.axis_end(e)
        s = [(point - (P + r)).dot(normal) / k for r in g.section_points()]
        return End(e, kind, point, normal, hosts, s)

    def _end(self, i, e):
        g = self.geo[i]
        a, P = g.out(e), g.axis_end(e)
        along, ends = self._touching(i, e)
        if along:
            along = [j for j in along if angle_between(self.geo[j].d, g.d) % math.pi > math.radians(5)
                     and angle_between(self.geo[j].d, g.d) < math.radians(175)]
        if along:
            early = [(j, x) for j, x in ends if self.rank[j] < self.rank[i]
                     and self.geo[j].out(x).dot(a) > math.cos(math.radians(90.5))
                     and self.geo[j].out(x).dot(a) < 0.9999]
            return self._trim(i, e, [(j, "along") for j in along] + early, 0.0)
        node = sorted([(i, e)] + ends, key=lambda x: self.rank[x[0]])
        if len(node) < 2:
            return self._plane_end(i, e, "square", P, a, [])
        first, second = node[0], node[1]
        if (i, e) in (first, second):
            return self._corner(i, e, first, second)
        return self._trim(i, e, node[:node.index((i, e))], None)

    def _corner(self, i, e, first, second):
        other = second if (i, e) == first else first
        g, h = self.geo[i], self.geo[other[0]]
        a, b = g.out(e), h.out(other[1])
        P = g.axis_end(e)
        ang = angle_between(a, -b)                     # 0 = in line
        if ang < math.radians(1):
            return self._plane_end(i, e, "square", P, a, [other])
        if ang > math.radians(175):
            self._issue("error", "OVERLAP", f"END {e} doubles back on {other[0]}", i)
            return self._plane_end(i, e, "square", P, a, [other])
        rule = self.frame.corners.get(corner_key(i, other[0]), self.geo[first[0]].m.corner)
        if rule not in RULES:
            raise ValueError(f"unknown corner rule '{rule}'")
        if rule == "miter":
            n = (a - b).unit()
            # middle of the two axes where they pass closest
            Q = h.axis_end(other[1])
            w, c = P - Q, a.dot(b)
            den = 1 - c * c
            sp = (c * w.dot(b) - w.dot(a)) / den
            sq = (w.dot(b) - c * w.dot(a)) / den
            X, Y = P + a * sp, Q + b * sq
            if (X - Y).norm() > 0.5 and (i, e) == first:
                self._issue("warning", "MITER_OFFSET", f"END {e}: the centrelines miss {other[0]} by "
                            f"{(X - Y).norm():.1f} mm, so the miter faces won't line up", i)
            if (g.prof.w, g.prof.h, g.prof.t) != (h.prof.w, h.prof.h, h.prof.t) and (i, e) == first:
                self._issue("warning", "MITER_SIZE", f"END {e}: miter to {other[0]} joins two different sections", i)
            return self._plane_end(i, e, "miter", (X + Y) * 0.5, n, [other])
        through = first if rule == "butt1" else second
        if (i, e) == through:
            pt, n = h.face(a)                          # run out flush with the other member's far face
            return self._plane_end(i, e, "butt", pt, n, [other])
        return self._trim(i, e, [other], None)

    def _trim(self, i, e, hosts, back):
        g = self.geo[i]
        a, P = g.out(e), g.axis_end(e)
        gap = self.frame.settings.weld_gap_mm
        corners = g.section_points()
        # points along the edges too: a narrow host can pass between the corners
        between = [] if g.prof.kind == "round" else \
            [p + (q - p) * (k / 6) for p, q in zip(corners, corners[1:] + corners[:1]) for k in range(1, 6)]
        hits = []
        for r in corners + between:
            best = None
            for j, how in hosts:
                h = self.geo[j]
                ext = None if how == "along" else (how, max(h.prof.w, h.prof.h) if back is None else back)
                x = _prism_entry(P + r, a, h, ext)
                if x and (best is None or x[0] < best[0]):
                    best = x
            hits.append(best)
        planes = [h[1] for h in hits if h]
        if not planes:
            self._issue("warning", "NO_CONTACT", f"END {e}: never reaches {', '.join(j for j, _ in hosts)}; left square", i)
            return self._plane_end(i, e, "square", P, a, [])
        missed = sum(h is None for h in hits)
        for j, _ in hosts:
            if self.geo[j].prof.kind in ("angle", "channel", "ibeam"):
                self._issue("info", "OPEN_HOST", f"END {e}: {j} is an open section; the cut stops at its outer box. "
                            "Notch by hand if it should reach the web", i)
        if all(p is not None and _same_plane(p, planes[0]) for p in planes):
            if missed:
                self._issue("warning", "OVERHANG", f"END {e}: wider than the face it lands on", i)
            pt, n = planes[0]
            return self._plane_end(i, e, "trim", pt, -n, hosts)
        if missed:
            self._issue("warning", "COPE_MISS", f"END {e}: part of the section misses {', '.join(j for j, _ in hosts)}", i)
        known = [h[0] for h in hits if h]
        return End(e, "cope", None, None, hosts, [(h[0] if h else max(known)) - gap for h in hits[:len(corners)]],
                   back)

    # -- checks ---------------------------------------------------------
    def _checks(self):
        ids = self.order
        for x, i in enumerate(ids):
            g = self.geo[i]
            if max(self.lengths(i)) <= 1:
                self._issue("error", "NOTHING_LEFT", "the end cuts leave no material", i)
            elif min(self.lengths(i)) <= 0:
                self._issue("error", "CUTS_CROSS", "the two end cuts run into each other", i)
            if self.saw_length(i) > self.frame.settings.stock_length_mm - self.frame.settings.end_trim_mm:
                self._issue("error", "STOCK", f"{self.saw_length(i):.0f} mm is longer than the stock", i)
            for j in ids[x + 1:]:
                h = self.geo[j]
                n = g.d.cross(h.d)
                if n.norm() < 1e-3:
                    continue
                w, c = g.l0 - h.l0, g.d.dot(h.d)
                den = 1 - c * c
                s = (c * w.dot(h.d) - w.dot(g.d)) / den
                t = (w.dot(h.d) - c * w.dot(g.d)) / den
                m = max(g.prof.w, g.prof.h, h.prof.w, h.prof.h)
                if m < s < g.length - m and m < t < h.length - m and \
                        ((g.l0 + g.d * s) - (h.l0 + h.d * t)).norm() < 1.0:
                    self._issue("warning", "CROSSING", f"crosses {j}; break the line there to get a joint", i)

    # -- lengths --------------------------------------------------------
    def lengths(self, i):
        """Length along each outline point."""
        return [self.geo[i].length + x + y for x, y in zip(self.ends[i, "A"].s, self.ends[i, "B"].s)]

    def saw_length(self, i):
        """Shortest straight blank: long point to long point."""
        return self.geo[i].length + max(self.ends[i, "A"].s) + max(self.ends[i, "B"].s)

    def volume(self, i):
        """mm3; exact for flat cuts, outline average for copes."""
        g = self.geo[i]
        cx, cy = g.prof.centroid()
        r = g.u * cx + g.v * cy
        L = g.length
        for e in "AB":
            c = self.ends[i, e]
            if c.normal is None:
                L += sum(c.s) / len(c.s)
            else:
                L += (c.point - (g.axis_end(e) + r)).dot(c.normal) / g.out(e).dot(c.normal)
        return g.prof.area * L

    def mass_kg(self, i):
        g = self.geo[i]
        return self.volume(i) / g.prof.area * 1e-3 * g.prof.kg_per_m(DENSITY.get(g.m.material, 7.85))

    # -- matching pieces ------------------------------------------------
    def _cloud(self, i):
        g = self.geo[i]
        pts = []
        hl = g.length / 2
        for e, sg in (("A", -1), ("B", 1)):
            for (x, y), s in zip(g.prof.vertices(), self.ends[i, e].s):
                pts.append((x, y, sg * (hl + s)))
        zs = [p[2] for p in pts]
        mid = (min(zs) + max(zs)) / 2
        return [(x, y, z - mid) for x, y, z in pts]

    def _match(self, i, j, tol=0.1):
        gi, gj = self.geo[i], self.geo[j]
        if (gi.m.profile, gi.m.material) != (gj.m.profile, gj.m.material) or \
                abs(self.saw_length(i) - self.saw_length(j)) > tol or \
                [c for c in self.caps_on(i)] != [c for c in self.caps_on(j)]:
            return False
        near = lambda a, b: all(any(abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol and abs(p[2] - q[2]) < tol
                                    for q in b) for p in a)
        A, B = self.clouds[i], self.clouds[j]
        if gi.prof.kind != "round":
            return any(near([f(p) for p in A], B) for f in gi.prof.symmetry())
        for flip in (False, True):
            C = [(p[0], -p[1], -p[2]) for p in A] if flip else A
            # try each 5 deg clocking of the outline points
            for k in range(72):
                c, s = math.cos(k * math.pi / 36), math.sin(k * math.pi / 36)
                if near([(c * p[0] - s * p[1], s * p[0] + c * p[1], p[2]) for p in C], B):
                    return True
        return False

    def caps_on(self, i):
        return sorted((round(c["t_mm"], 3), c.get("style", "over"), round(c.get("inset_mm", 0), 3))
                      for c in self.frame.caps if c["member"] == i)

    def _pieces(self):
        self.clouds = {i: self._cloud(i) for i in self.order}
        groups = []
        for i in self.order:
            for g in groups:
                if self._match(g[0], i):
                    g.append(i); break
            else:
                groups.append([i])
        groups.sort(key=lambda g: (self.lib[self.geo[g[0]].m.profile].family, self.geo[g[0]].m.profile,
                                   -self.saw_length(g[0])))
        return [Piece(n, g, self) for n, g in enumerate(groups, 1)]

    def item_of(self, i):
        return next(p.item for p in self.pieces if i in p.members)

    # -- stock ----------------------------------------------------------
    def stock_plan(self):
        s = self.frame.settings
        parts = [(f"{p.item}", (p.profile.id, p.material), p.saw_mm) for p in self.pieces for _ in p.members]
        return nest(parts, s.stock_length_mm, s.kerf_mm, s.end_trim_mm)

    # -- caps -----------------------------------------------------------
    def cap(self, c):
        """Plate for one end cap: (width, height, corner radius, thickness) in mm."""
        p = self.geo[c["member"]].prof
        if p.kind not in ("rect", "round"):
            raise ValueError(f"{c['member']}: end caps fit tube only")
        if self.ends[c["member"], c["end"]].kind != "square" or self.ends[c["member"], c["end"]].hosts:
            raise ValueError(f"{c['member']} END {c['end']}: end caps go on open, square ends")
        i = c.get("inset_mm", 0.0)
        if c.get("style", "over") == "inside":
            w, h, r = p.w - 2 * p.t - 2 * i, p.h - 2 * p.t - 2 * i, max(0.0, p.r_in - i)
        else:
            w, h, r = p.w - 2 * i, p.h - 2 * i, max(0.0, p.r_out - i)
        if min(w, h) <= 0 or c["t_mm"] <= 0:
            raise ValueError(f"{c['member']}: the cap has no size")
        return w, h, (w / 2 if p.kind == "round" else r), c["t_mm"]


class Piece:
    """One cut-list row: identical members."""

    def __init__(self, item, members, sol):
        self.item, self.members, self.sol = item, members, sol
        i = members[0]
        self.rep = i
        g = sol.geo[i]
        self.profile, self.material = g.prof, g.m.material
        self.saw_mm = sol.saw_length(i)
        self.short_mm = min(sol.lengths(i))
        self.mass_kg = sol.mass_kg(i)
        self.a, self.b = sol.ends[i, "A"], sol.ends[i, "B"]
        self.g = g

    def end_text(self, e):
        c = self.a if e == "A" else self.b
        if c.normal is None:
            return "cope"
        ang = c.angle_deg(self.g.out(e))
        if ang < 0.05:
            return "square"
        n = perp_component(c.normal, self.g.d).unit()
        nu, nv = abs(n.dot(self.g.u)), abs(n.dot(self.g.v))
        if self.profile.kind == "round":
            return f"{ang:.1f} deg"
        if min(nu, nv) > 0.01:
            tu = math.degrees(math.atan(abs(c.normal.dot(self.g.u) / c.normal.dot(self.g.d))))
            tv = math.degrees(math.atan(abs(c.normal.dot(self.g.v) / c.normal.dot(self.g.d))))
            return f"{tu:.1f} W / {tv:.1f} H deg"
        return f"{ang:.1f} deg {'W' if nu > nv else 'H'}"

    def layout(self):
        """How two flat angled ends relate: '', 'opposed', 'parallel' or 'twisted'."""
        if self.a.normal is None or self.b.normal is None:
            return ""
        na, nb = perp_component(self.a.normal, self.g.d), perp_component(self.b.normal, self.g.d)
        if na.norm() < 1e-3 or nb.norm() < 1e-3:
            return ""
        c = na.unit().dot(nb.unit())
        return "opposed" if c > 0.999 else "parallel" if c < -0.999 else "twisted"


def solve(frame):
    if not frame.members:
        raise ValueError("the frame has no members")
    return Solved(frame)
