"""Section profiles.  Dimensions in mm; width runs along local u, height along v.

Outlines are centred on the bounding box.  Tube corners use an outside radius of
2 x wall (a common HSS convention; real corners vary by mill).  Rolled shapes are drawn
with square corners and the average flange thickness; their weight comes from the
nominal lb/ft in the designation.
"""
import math
from dataclasses import dataclass, asdict

IN = 25.4
KG_M_PER_LB_FT = 1.4881639

KINDS = ("rect", "round", "angle", "channel", "ibeam", "flat")


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    family: str
    kind: str
    w: float                 # width (OD for round)
    h: float                 # height
    t: float = 0.0           # wall / web; 0 = solid
    tf: float = 0.0          # flange thickness (channel, ibeam)
    r: float = None          # outside corner radius of rect tube; None = 2 t
    lb_ft: float = None      # nominal steel weight for rolled shapes

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown section kind '{self.kind}'")
        if not (self.w > 0 and self.h > 0 and self.t >= 0 and self.tf >= 0):
            raise ValueError(f"{self.name}: sizes must be more than 0")
        if self.kind in ("rect", "round") and self.t and 2 * self.t >= min(self.w, self.h):
            raise ValueError(f"{self.name}: the wall is too thick for the section")
        if self.kind == "rect" and self.r_out > min(self.w, self.h) / 2:
            raise ValueError(f"{self.name}: the corner radius is too big for the section")

    @property
    def r_out(self):
        return (2 * self.t if self.r is None else self.r) if self.kind == "rect" else 0.0

    @property
    def r_in(self):
        return max(0.0, self.r_out - self.t) if self.t else 0.0

    @property
    def area(self):
        w, h, t = self.w, self.h, self.t
        corner = 4 - math.pi
        if self.kind == "round":
            return math.pi / 4 * (w * w - ((w - 2 * t) ** 2 if t else 0))
        if self.kind == "rect":
            a = w * h - corner * self.r_out ** 2
            return a - ((w - 2 * t) * (h - 2 * t) - corner * self.r_in ** 2) if t else a
        if self.kind == "angle":
            return t * (w + h - t)
        if self.kind in ("channel", "ibeam"):
            return 2 * w * self.tf + (h - 2 * self.tf) * t
        return w * h

    def centroid(self):
        """Area centroid relative to the box centre."""
        w, h, t, A = self.w, self.h, self.t, self.area
        if self.kind == "angle":        # legs along the bottom and the left
            x = (w * t * w / 2 + (h - t) * t * t / 2) / A
            y = (w * t * t / 2 + (h - t) * t * (h + t) / 2) / A
            return x - w / 2, y - h / 2
        if self.kind == "channel":      # web on the left
            x = (2 * w * self.tf * w / 2 + (h - 2 * self.tf) * t * t / 2) / A
            return x - w / 2, 0.0
        return 0.0, 0.0

    def kg_per_m(self, density):
        if self.lb_ft:
            return self.lb_ft * KG_M_PER_LB_FT * density / 7.85
        return self.area * density * 1e-3

    def vertices(self):
        """Outer outline as sharp corners (72 points for round)."""
        a, b, t, f = self.w / 2, self.h / 2, self.t, self.tf
        if self.kind == "round":
            return [(a * math.cos(i * math.pi / 36), a * math.sin(i * math.pi / 36)) for i in range(72)]
        if self.kind == "angle":
            return [(-a, -b), (a, -b), (a, -b + t), (-a + t, -b + t), (-a + t, b), (-a, b)]
        if self.kind == "channel":
            return [(-a, -b), (a, -b), (a, -b + f), (-a + t, -b + f), (-a + t, b - f), (a, b - f), (a, b), (-a, b)]
        if self.kind == "ibeam":
            s = t / 2
            return [(-a, -b), (a, -b), (a, -b + f), (s, -b + f), (s, b - f), (a, b - f), (a, b), (-a, b),
                    (-a, b - f), (-s, b - f), (-s, -b + f), (-a, -b + f)]
        return [(-a, -b), (a, -b), (a, b), (-a, b)]

    def symmetry(self):
        """Proper rotations that leave the section unchanged: functions of (x, y, z)."""
        I = lambda p: p
        rx = lambda p: (p[0], -p[1], -p[2])
        ry = lambda p: (-p[0], p[1], -p[2])
        rz = lambda p: (-p[0], -p[1], p[2])
        if self.kind == "angle":
            return [I] + ([lambda p: (p[1], p[0], -p[2])] if abs(self.w - self.h) < 1e-6 else [])
        if self.kind == "channel":
            return [I, rx]
        g = [I, rx, ry, rz]
        if self.kind != "ibeam" and abs(self.w - self.h) < 1e-6:
            q = lambda p: (-p[1], p[0], p[2])
            g += [lambda p, k=k: k(q(p)) for k in list(g)]
        return g

    def to_dict(self):
        return asdict(self)


def _frac(v):
    n = round(v * 16)
    whole, k = divmod(n, 16)
    if abs(v * 16 - n) > 1e-6:
        return f"{v:g}"
    if not k:
        return str(whole)
    g = math.gcd(k, 16)
    return (f"{whole}-" if whole else "") + f"{k // g}/{16 // g}"


def rect_tube(w, h, t, unit="in", r=None):
    k = IN if unit == "in" else 1.0
    fam = "Square tube" if w == h else "Rectangular tube"
    if unit == "in":
        name = f'{_frac(w)} x {_frac(h)} x {t:.3f} in'
    else:
        name = f"{w:g} x {h:g} x {t:g} mm"
    return Profile(f"rt-{w:g}x{h:g}x{t:g}{unit}", name, f"{fam} ({'inch' if unit == 'in' else 'metric'})",
                   "rect", w * k, h * k, t * k, r=None if r is None else r * k)


def round_tube(od, t, unit="in", name=None, family=None):
    k = IN if unit == "in" else 1.0
    name = name or (f"{_frac(od)} OD x {t:.3f} in" if unit == "in" else f"{od:g} OD x {t:g} mm")
    return Profile(f"ro-{od:g}x{t:g}{unit}", name, family or f"Round tube ({'inch' if unit == 'in' else 'metric'})",
                   "round", od * k, od * k, t * k)


def default_profiles():
    """Common stock sizes.  Not every size is stocked everywhere: check your supplier."""
    out = []
    walls = [(0.065, 0.5, 2), (0.083, 0.75, 3), (0.095, 1, 3), (0.120, 1, 6), (0.1875, 1.5, 8), (0.250, 2, 8)]
    for s in (0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 3.5, 4, 5, 6, 8):
        out += [rect_tube(s, s, t) for t, lo, hi in walls if lo <= s <= hi]
    for w, h in ((1, 2), (1, 3), (1.5, 2), (1.5, 2.5), (1.5, 3), (2, 3), (2, 4), (2, 5), (2, 6), (3, 4), (3, 5),
                 (3, 6), (4, 6), (4, 8)):
        out += [rect_tube(w, h, t) for t, lo, hi in walls if lo <= w <= hi and h <= hi and t != 0.095]
    for s, ts in ((20, (1.5, 2)), (25, (1.5, 2, 2.5)), (30, (2, 3)), (40, (2, 3, 4)), (50, (2, 3, 4, 5)),
                  (60, (3, 4, 5)), (80, (3, 4, 5, 6)), (100, (3, 4, 5, 6))):
        out += [rect_tube(s, s, t, "mm") for t in ts]
    for w, h, ts in ((20, 40, (2, )), (30, 50, (2, 3)), (40, 60, (3, 4)), (40, 80, (3, 4)), (50, 100, (3, 4, 5))):
        out += [rect_tube(w, h, t, "mm") for t in ts]
    for od, ts in ((0.75, (.065,)), (1, (.065, .083, .120)), (1.25, (.065, .083, .120)), (1.5, (.065, .083, .095, .120)),
                   (1.625, (.083, .120)), (1.75, (.083, .095, .120)), (2, (.083, .095, .120, .1875)), (3, (.120, .1875))):
        out += [round_tube(od, t) for t in ts]
    # ASME B36.10 pipe: nominal, OD, sch 40 wall, sch 80 wall
    for nps, od, s40, s80 in (("1/2", .840, .109, .147), ("3/4", 1.050, .113, .154), ("1", 1.315, .133, .179),
                              ("1-1/4", 1.660, .140, .191), ("1-1/2", 1.900, .145, .200), ("2", 2.375, .154, .218),
                              ("2-1/2", 2.875, .203, .276), ("3", 3.500, .216, .300), ("4", 4.500, .237, .337)):
        for sch, t in ((40, s40), (80, s80)):
            out.append(round_tube(od, t, name=f"{nps} in sch {sch} pipe ({od:.3f} x {t:.3f})", family="Pipe"))
    for w, h, ts in ((1, 1, (.125, .1875, .25)), (1.5, 1.5, (.125, .1875, .25)), (2, 2, (.125, .1875, .25, .375)),
                     (2.5, 2.5, (.1875, .25, .375)), (3, 3, (.1875, .25, .375, .5)), (4, 4, (.25, .375, .5)),
                     (2, 3, (.1875, .25)), (3, 4, (.25, .375))):
        out += [Profile(f"L{h:g}x{w:g}x{t:g}", f"L {_frac(h)} x {_frac(w)} x {_frac(t)} in", "Angle", "angle",
                        w * IN, h * IN, t * IN) for t in ts]
    # nominal lb/ft, depth, flange width, average flange thickness, web (AISC)
    for lb, d, bf, tf, tw in ((4.1, 3, 1.41, .273, .170), (5.4, 4, 1.58, .296, .184), (6.7, 5, 1.75, .320, .190),
                              (8.2, 6, 1.92, .343, .200), (11.5, 8, 2.26, .390, .220)):
        out.append(Profile(f"C{d:g}x{lb:g}", f"C{d:g} x {lb:g} lb/ft", "Channel", "channel", bf * IN, d * IN,
                           tw * IN, tf * IN, lb_ft=lb))
    for n, lb, d, bf, tf, tw in ((4, 13, 4.16, 4.06, .345, .280), (6, 9, 5.90, 3.94, .215, .170),
                                 (6, 15, 5.99, 5.99, .260, .230), (6, 20, 6.20, 6.02, .365, .260),
                                 (8, 10, 7.89, 3.94, .205, .170), (8, 18, 8.14, 5.25, .330, .230),
                                 (8, 31, 8.00, 8.00, .435, .285)):
        out.append(Profile(f"W{n}x{lb}", f"W{n} x {lb} lb/ft", "Wide flange", "ibeam", bf * IN, d * IN, tw * IN,
                           tf * IN, lb_ft=lb))
    for w, ts in ((1, (.125, .1875, .25)), (1.5, (.125, .1875, .25)), (2, (.125, .1875, .25, .375, .5)),
                  (3, (.1875, .25, .375, .5)), (4, (.25, .375, .5)), (6, (.25, .375, .5))):
        out += [Profile(f"FB{t:g}x{w:g}", f"{_frac(t)} x {_frac(w)} in", "Flat bar", "flat", w * IN, t * IN) for t in ts]
    return {p.id: p for p in out}


def library(custom=()):
    lib = default_profiles()
    for d in custom:
        p = d if isinstance(d, Profile) else Profile(**d)
        lib[p.id] = p
    return lib
