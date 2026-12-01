"""Auto cage: generate a base roll cage that fits a scanned cabin.

Input: the scan as a point cloud (mm, model coordinates), the vehicle frame,
a rule pack (or purpose) and a structure level.  Output: TubeFab tubes with
roles, sizes, dies and an assembly order, plus a fit / rules / structure
summary.

Method (everything is measured from the scan; nothing is assumed about the
car model):
  1. Voxel-thin the cloud and index it for nearest-point queries.
  2. At the main hoop station (the B-pillar point you pick, or behind the
     helmet) read the cabin cross-section: floor, roof (headliner) profile and
     the innermost side-wall profile with height.
  3. Fit the main hoop as tight as the gap allows: legs follow the wall
     (a knee bend where the wall tumbles in), the top bar sits under the
     lowest roof point across its width, the plane is vertical.
  4. Front structure: find the windscreen header by marching forward until the
     roof drops, read that cross-section for the front top bar, find the
     A-pillar base by marching forward at dash height, then fit the A-pillar
     down tubes; every free apex is pushed off the scan until the gap holds.
  5. Braces are placed where they carry load: backstays and the diagonal meet
     the main hoop at its top corners (the FIA main-hoop test loads the
     corners), door bars as an X between the hoop legs, harness bar at
     shoulder height, then pack-required members (roof X, backstay diagonal,
     dash bar, windscreen pillars, anti-intrusion bars).
  6. Tube sizes: the lightest stock size with a die that meets the pack for
     each member (weight tables, primary/secondary), bend radius >= the
     pack minimum.
  7. Structural sizing: the FIA load-case pushover (structure.py) is run and
     members that form plastic hinges are stepped up a size until the cases
     pass or the largest stock is reached.
"""
import copy
import math
from dataclasses import dataclass, field

from .vec import V3, v3, rotate, any_perpendicular
from .tube import Tube, TubeGeometry
from .project import Project, Settings
from .presets import INCH_SIZES, METRIC_SIZES
from .units import mm, inch
from .rules.packs import get_pack
from .rules.roles import Frame
from .rules.engine import required_sizes, member_class, material_class, mat_group, evaluate

PURPOSES = {
    "fd-pro-2026": "Drift - Formula DRIFT PRO",
    "fd-prospec-2026": "Drift - Formula DRIFT PROSPEC",
    "scca-tt-2026-cage": "Time attack / track - SCCA Time Trials cage",
    "scca-tt-2026-bar": "Track day - SCCA Time Trials roll bar",
    "nasa-ccr-2024": "Road racing - NASA",
    "fia-253-8-2020": "Rally / circuit - FIA 253-8",
    "fia-283-8-2020": "Rally raid - FIA 283-8",
    "ara-rtr": "Stage rally USA - ARA",
    "aorc-2026": "Desert off-road - AORC / BITD",
    "nhra-2026-rollbar": "Drag - NHRA roll bar",
    "nhra-2026-cage": "Drag - NHRA full-bodied cage",
    "ma-schedule-j-2026": "Australia - Motorsport Australia",
    "msuk-ncr-2026": "UK - Motorsport UK",
}
LEVELS = ("rollbar", "cage", "full")


@dataclass
class CageOptions:
    pack: str = "fia-253-8-2020"
    level: str = "cage"                 # rollbar | cage | full
    weight_lb: float = None
    gap_mm: float = 12.7                # air gap from tube surface to the scan
    up: tuple = (0, 0, 1)
    forward: tuple = (0, 1, 0)
    driver_side: str = "left"
    main_point: tuple = None            # a point on / near the B-pillar (sets the main hoop station)
    helmets: list = field(default_factory=list)   # [(x,y,z)] seated helmet centres
    helmet_radius_mm: float = 150.0
    shoulder_point: tuple = None
    seats: int = 1
    material: str = None                # None = per pack
    backstay_deg: float = 40.0          # from vertical
    structural: bool = True             # run the pushover and upsize
    stock: str = "in"                   # stock tube series: "in" (inch) | "mm" (metric)
    station_offset_mm: float = 0.0      # nudge the main hoop fore (+) / aft (-) from the picked station
    progress: object = None             # callable(message) for UI progress
    min_sizes: dict = field(default_factory=dict)   # role -> (od_mm, wall_mm) floor (set by the refit)
    test_mass_kg: float = None
    id_prefix: str = ""
    year: int = 2026


@dataclass
class CageResult:
    tubes: list
    order: list
    rules: dict
    log: list
    clearance: dict                      # tube id -> min air gap to the scan (mm)
    report: object = None                # rules.engine.Report
    structure: object = None             # structure.StructReport
    refit: dict = None                   # hoop sizes the structure needs but the fit could not take

    def project(self, lib):
        return Project(tubes=self.tubes, lib=lib, settings=Settings(job_name="Auto cage"),
                       assembly_order=list(self.order), rules=dict(self.rules))

    def summary(self):
        L = ["AUTO CAGE"] + ["  " + s for s in self.log]
        L.append("  Air gap to the scan (min, mm / in):")
        for t, g in sorted(self.clearance.items()):
            L.append(f"    {t:6} {g:6.1f} / {g / 25.4:.2f}" + ("   (passes through trim/panel - check)"
                                                               if g < 0 else ""))
        if self.report is not None:
            r = self.report
            L.append(f"  Rulebook: {r.pack['short']} -> {r.verdict}, {r.compliance_pct:.0f} %, score {r.score}")
            fails = [c for c in r.checks if c.status == "FAIL"]
            for c in fails[:12]:
                L.append(f"    FAIL {c.title}: {c.measured} (need {c.required})")
        if self.structure is not None:
            L.append("  " + self.structure.text().replace("\n", "\n  "))
        return "\n".join(L)


# ---------------------------------------------------------------------------
# point cloud
# ---------------------------------------------------------------------------

class Cloud:
    """Thinned cloud in vehicle coordinates (f, r, h) with a hash grid."""

    def __init__(self, points, fr, voxel=10.0, cell=30.0):
        self.fr = fr
        seen = {}
        for p in points:
            q = (p[0], p[1], p[2])
            k = (int(q[0] // voxel), int(q[1] // voxel), int(q[2] // voxel))
            if k not in seen:
                seen[k] = q
        self.p = [(fr.f(q), fr.r(q), fr.h(q)) for q in seen.values()]
        self.cell = cell
        self.grid = {}
        for i, (f, r, h) in enumerate(self.p):
            self.grid.setdefault((int(f // cell), int(r // cell), int(h // cell)), []).append(i)
        fs = [q[0] for q in self.p]; rs = [q[1] for q in self.p]; hs = [q[2] for q in self.p]
        self.box = (min(fs), max(fs), min(rs), max(rs), min(hs), max(hs))

    def near(self, f, r, h, rad):
        c = self.cell
        k = int(math.ceil(rad / c))
        cf, cr, ch = int(f // c), int(r // c), int(h // c)
        out = []
        r2 = rad * rad
        for a in range(cf - k, cf + k + 1):
            for b in range(cr - k, cr + k + 1):
                for d in range(ch - k, ch + k + 1):
                    for i in self.grid.get((a, b, d), ()):
                        q = self.p[i]
                        if (q[0] - f) ** 2 + (q[1] - r) ** 2 + (q[2] - h) ** 2 <= r2:
                            out.append(q)
        return out

    def dist(self, f, r, h, rad):
        """Distance to the nearest scan point, capped at rad."""
        best = rad
        c = self.cell
        k = int(math.ceil(rad / c))
        cf, cr, ch = int(f // c), int(r // c), int(h // c)
        for a in range(cf - k, cf + k + 1):
            for b in range(cr - k, cr + k + 1):
                for d in range(ch - k, ch + k + 1):
                    for i in self.grid.get((a, b, d), ()):
                        q = self.p[i]
                        dd = math.sqrt((q[0] - f) ** 2 + (q[1] - r) ** 2 + (q[2] - h) ** 2)
                        if dd < best:
                            best = dd
        return best

    def box_pts(self, f0, f1, r0, r1, h0, h1):
        c = self.cell
        out = []
        for a in range(int(f0 // c), int(f1 // c) + 1):
            for b in range(int(r0 // c), int(r1 // c) + 1):
                for d in range(int(h0 // c), int(h1 // c) + 1):
                    for i in self.grid.get((a, b, d), ()):
                        q = self.p[i]
                        if f0 <= q[0] <= f1 and r0 <= q[1] <= r1 and h0 <= q[2] <= h1:
                            out.append(q)
        return out


# ---------------------------------------------------------------------------
# cabin section reading
# ---------------------------------------------------------------------------

class Cabin:
    def __init__(self, cloud, f0, r0=None):
        self.c = cloud
        fmin, fmax, rmin, rmax, hmin, hmax = cloud.box
        band = 40.0
        sl = cloud.box_pts(f0 - band, f0 + band, rmin, rmax, hmin, hmax)
        if len(sl) < 30:
            raise ValueError("too few scan points at the main hoop station - is the station inside the car?")
        self.r0 = r0 if r0 is not None else (min(q[1] for q in sl) + max(q[1] for q in sl)) / 2
        # floor: lowest of three columns (centre is often the transmission tunnel); roof: centre
        half_w = (max(q[1] for q in sl) - min(q[1] for q in sl)) / 2
        cols = [self.column(f0, self.r0 + k * 0.45 * half_w, 100.0) for k in (-1, 0, 1)]
        cols = [cc for cc in cols if cc[1] is not None]
        if not cols:
            raise ValueError("could not find the floor and roof at the main hoop station")
        lo = min(cc[0] for cc in cols)
        hi = self.column(f0, self.r0, 120.0)[1] or max(cc[1] for cc in cols)
        self.floor, self.roof = lo, hi
        self.H = hi - lo
        self.width = 2 * half_w
        # sanity: an upright car cabin at the B-pillar.  Anything else means the scan is
        # mis-oriented (floor not down / front not forward), in the wrong units, or partial.
        problems = []
        if not 800.0 <= self.H <= 1700.0:
            problems.append(f"inside height {self.H:.0f} mm ({self.H / 25.4:.1f} in), expected 800-1700 mm")
        if not 900.0 <= self.width <= 2400.0:
            problems.append(f"inside width {self.width:.0f} mm ({self.width / 25.4:.1f} in), expected 900-2400 mm")
        if problems:
            raise ValueError(
                "The scan does not look like an upright car cabin at the main hoop position: "
                + "; ".join(problems) + ". Check the orientation (floor flat on the grid, arrow to the front), "
                "the scan units, that the main hoop position is at the B-pillar, and that the scan covers both "
                "sides of the car.")

    def column(self, f, r, half, hmin=None, hmax=None):
        """(floor, roof) = the largest empty interval of h in a vertical column."""
        b = self.c.box
        pts = self.c.box_pts(f - half, f + half, r - half, r + half, hmin if hmin is not None else b[4],
                             hmax if hmax is not None else b[5])
        hs = sorted(q[2] for q in pts)
        if len(hs) < 2:
            return (hs[0] if hs else None), None
        best = (0.0, None, None)
        for a, b_ in zip(hs, hs[1:]):
            if b_ - a > best[0]:
                best = (b_ - a, a, b_)
        return best[1], best[2]

    def wall(self, f, band, h, side, hband=15.0):
        """Innermost side-wall point (outward distance u from r0) at height h, or None."""
        b = self.c.box
        if side < 0:
            pts = self.c.box_pts(f - band, f + band, b[2], self.r0, h - hband, h + hband)
        else:
            pts = self.c.box_pts(f - band, f + band, self.r0, b[3], h - hband, h + hband)
        us = [side * (q[1] - self.r0) for q in pts]
        if not us:
            return None
        umax = max(us)
        wall = [u for u in us if u > 0.6 * umax]     # ignore seats / console nearer the middle
        return min(wall) if wall else None

    def roof_at(self, f, band, r, rband=20.0):
        pts = self.c.box_pts(f - band, f + band, r - rband, r + rband, self.floor + 0.5 * self.H,
                             self.c.box[5])
        return min((q[2] for q in pts), default=None)

    def floor_at(self, f, r, rad=45.0, rad_r=20.0):
        """Top of the floor (or sill) under a point: the highest point of the lowest surface layer
        in a narrow column (narrow across the car so a nearby side wall is not read as floor)."""
        pts = self.c.box_pts(f - rad, f + rad, r - rad_r, r + rad_r, self.c.box[4], self.floor + 0.35 * self.H)
        hs = sorted(q[2] for q in pts)
        if not hs:
            return self.floor
        top = hs[0]
        for h in hs[1:]:
            if h - top > 25.0:          # a gap: the next thing up is not the floor
                break
            top = h
        return top


# ---------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------

def _xyz(fr, f, r, h):
    return fr.fwd * f + fr.right * r + fr.up * h


def _frh(fr, p):
    return fr.f(p), fr.r(p), fr.h(p)


def _corner_T(R, a_deg):
    return R * math.tan(math.radians(a_deg) / 2)


def _fit_side(cab, f, band, side, c, h_knee, h_top_guess):
    """Leg + upper-leg (tumblehome) fit on one side.  Returns (u_low, u_top)."""
    lows = [cab.wall(f, band, h, side) for h in _rng(cab.floor + 40, h_knee, 25)]
    lows = [u for u in lows if u is not None]
    if not lows:
        raise ValueError("no side wall found at the main hoop station")
    u_low = min(lows) - c
    tops = [cab.wall(f, band, h, side) for h in _rng(h_top_guess - 120, h_top_guess, 20)]
    tops = [u for u in tops if u is not None]
    u_top = (min(tops) - c) if tops else u_low
    u_top = min(u_top, u_low)
    for h in _rng(h_knee, h_top_guess, 20):
        w = cab.wall(f, band, h, side)
        if w is None:
            continue
        t = (h - h_knee) / max(h_top_guess - h_knee, 1.0)
        if t > 0.05:
            u_top = min(u_top, u_low + (w - c - u_low) / t)
    return u_low, u_top


def _rng(a, b, step):
    n = max(1, int(abs(b - a) / step))
    return [a + (b - a) * i / n for i in range(n + 1)]


def _hoop(cab, fr, f0, c, band, clr_R, h_knee_frac=0.45, max_bends=None):
    """Planar hoop at station f0. Returns apex list (xyz) and info."""
    h_knee = cab.floor + h_knee_frac * cab.H
    h_top = cab.roof - c
    for _ in range(4):
        uL = _fit_side(cab, f0, band, -1, c, h_knee, h_top)
        uR = _fit_side(cab, f0, band, 1, c, h_knee, h_top)
        rs = _rng(cab.r0 - uL[1], cab.r0 + uR[1], 25)
        roofs = [cab.roof_at(f0, band, r) for r in rs]
        roofs = [x for x in roofs if x is not None]
        h_new = (min(roofs) - c) if roofs else h_top
        if abs(h_new - h_top) < 2:
            h_top = h_new
            break
        h_top = h_new
    pts = []
    knees = []
    for side, (u_low, u_top) in ((-1, uL), (1, uR)):
        foot_r = cab.r0 + side * u_low
        fh = cab.floor_at(f0, foot_r)
        knee = abs(u_low - u_top) > 15.0 and (max_bends is None or max_bends >= 4)
        u_t = u_top if knee else min(u_low, u_top)
        leg = [_xyz(fr, f0, foot_r if knee else cab.r0 + side * u_t, fh)]
        if knee:
            leg.append(_xyz(fr, f0, foot_r, h_knee))
        # apex of the top corner: the bend fillet sits inside it, so the apex can be at the wall line
        leg.append(_xyz(fr, f0, cab.r0 + side * u_t, h_top))
        knees.append(knee)
        if side < 0:
            pts += leg
        else:
            pts += list(reversed(leg))
    return pts, {"h_top": h_top, "h_knee": h_knee, "uL": uL, "uR": uR, "knees": knees}


def _relax(points, fixed, cloud, fr, c, iters=40, keep_plane=None, step=15.0, skip_end_mm=0.0):
    """Push free apex points away from the scan until every centreline sample is >= c from it."""
    pts = [v3(p) for p in points]
    for _ in range(iters):
        moved = False
        push = [V3(0, 0, 0) for _ in pts]
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            L = (b - a).norm()
            n = max(2, int(L / step))
            for k in range(n + 1):
                t = k / n
                if (i == 0 and t * L < skip_end_mm) or (i == len(pts) - 2 and (1 - t) * L < skip_end_mm):
                    continue
                p = a + (b - a) * t
                f, r, h = _frh(fr, p)
                near = cloud.near(f, r, h, c)
                if not near:
                    continue
                q = min(near, key=lambda q: (q[0] - f) ** 2 + (q[1] - r) ** 2 + (q[2] - h) ** 2)
                dvec = p - _xyz(fr, *q)
                dd = dvec.norm()
                if dd < 1e-6:
                    continue
                mv = dvec * ((c - dd + 0.5) / dd)
                if keep_plane is not None:
                    mv = mv - keep_plane * mv.dot(keep_plane)
                for j, w in ((i, 1 - t), (i + 1, t)):
                    if j not in fixed and w > 0.05:
                        cand = mv * w
                        if cand.norm() > push[j].norm():
                            push[j] = cand
        for j, m in enumerate(push):
            if m.norm() > 0.05:
                pts[j] = pts[j] + m
                moved = True
        if not moved:
            break
    return pts


def _min_gap(cloud, fr, g, skip_end_mm=0.0, cap=200.0):
    """Min air gap (mm) from the tube surface to the scan, along the real centreline."""
    from .rules.roles import sample_cl
    pts = sample_cl(g, 15.0)
    r = g.tube.od_mm / 2
    best = cap
    total = 0.0
    prev = None
    for p in pts:
        if prev is not None:
            total += (p - prev).norm()
        prev = p
        if total < skip_end_mm or g.cl_length - total < skip_end_mm:
            continue
        f, rr, h = _frh(fr, p)
        best = min(best, cloud.dist(f, rr, h, cap + r) - r)
    return best


def _pt_on(g, fr, pred, score):
    """Best point on a tube's straights by a predicate/score over sampled stations."""
    from .edit import point_at_cl
    best = None
    for st in g.straights:
        if st.length < 1:
            continue
        for k in range(41):
            s = st.cl_start + st.length * (0.02 + 0.96 * k / 40)
            p, _ = point_at_cl(g, s)
            if pred(p):
                sc = score(p)
                if best is None or sc < best[0]:
                    best = (sc, p)
    return best[1] if best else None


def _arc_pt(b, frac):
    return b.center + rotate(b.t_start - b.center, b.normal, b.angle * frac)


# ---------------------------------------------------------------------------
# sizing
# ---------------------------------------------------------------------------

def _stock(pack, stock="in"):
    sizes = [(mm(od), mm(w)) for od, w in INCH_SIZES] if stock == "in" else \
        [(od, w) for od, w in METRIC_SIZES]
    return sorted(sizes, key=lambda s: (s[0] ** 2 - (s[0] - 2 * s[1]) ** 2, s[0]))


def _die_for(lib, od, k):
    ok = [d for d in lib.for_od(od) if d.clr_mm >= k * od - 1e-6]
    return min(ok, key=lambda d: d.clr_mm) if ok else None


def choose_size(pack, role, weight_lb, mat, lib, needs_die, has_lateral=False, at_least=None, same_od=None,
                stock="in"):
    k = (pack.get("bend") or {}).get("min_clr_d") or 3.0
    alts = required_sizes(pack, role, weight_lb, mat_group(material_class(mat)), has_lateral)
    if alts is None:
        alts = [(mm(1.5), mm(0.095))] if pack["units"] == "in" else [(38.0, 2.5)]
        if role in ("door_bar_vertical", "anti_intrusion", "dash_bar", "roof_bar", "seat_brace"):
            alts = [(mm(1.25), mm(0.095))] if pack["units"] == "in" else [(30.0, 2.0)]
    for od, w in _stock(pack, stock):
        if not any(od >= a - 0.02 and w >= b - 0.02 for a, b in alts):
            continue
        if same_od is not None and abs(od - same_od) > 0.05:
            continue
        if at_least and (od ** 2 - (od - 2 * w) ** 2) <= (at_least[0] ** 2 - (at_least[0] - 2 * at_least[1]) ** 2) + 1e-6:
            continue
        die = _die_for(lib, od, k) if needs_die else None
        if needs_die and die is None:
            continue
        if not needs_die and not lib.for_od(od) and lib.dies:
            continue          # keep straights on sizes the shop bends (same stock)
        return od, w, (die.id if die else "")
    raise ValueError(f"no stock size with a die meets {pack['short']} for {role} - add a die")


def _pack_material(pack, mat):
    if mat:
        return mat
    if MILD_ONLY_SEAMLESS(pack):
        return "E355"
    return "DOM 1020"


def MILD_ONLY_SEAMLESS(pack):
    from .rules.packs import MILD_DOM
    return MILD_DOM not in pack["materials"]["allowed"]


def _required_roles(pack, year, weight_lb, seats):
    need = {}
    for req in pack.get("required", []):
        if req.get("from_year") and year < req["from_year"]:
            continue
        if req.get("min_weight_lb") and (weight_lb or 0) < req["min_weight_lb"]:
            continue
        if req.get("severity") == "WARN":
            continue
        opt = req["options"][0]
        if len(req["options"]) > 1:
            continue          # structure alternatives: the generator's layout covers them
        for r, n in opt.items():
            n2 = max(n, req.get("multi_occupant", n) if seats > 1 else n)
            need[r] = max(need.get(r, 0), n2)
    return need


# ---------------------------------------------------------------------------
# generator
# ---------------------------------------------------------------------------

def generate(points, lib, opts):
    """Generate, size and check.  If a hoop needs a bigger tube than its fit allows, the cage is
    refitted once around the bigger hoop (so the gap to the car still holds)."""
    res = _generate(points, lib, opts)
    if getattr(res, "refit", None) and not opts.min_sizes:
        o2 = copy.copy(opts)
        o2.min_sizes = dict(res.refit)
        res2 = _generate(points, lib, o2)
        res2.log.insert(0, "refitted around larger hoops: " + ", ".join(
            f"{r} {inch(od):.3f} x {inch(w):.3f} in" for r, (od, w) in res.refit.items()))
        if res2.structure is None or res.structure is None or res2.structure.ok or \
                sum(c.ok for c in res2.structure.cases) >= sum(c.ok for c in res.structure.cases):
            return res2
    return res


def _generate(points, lib, opts):
    pack = get_pack(opts.pack)
    fr = Frame(opts.up, opts.forward, opts.driver_side)
    log = []
    say = opts.progress or (lambda m: None)
    say("Reading the scan")
    cloud = Cloud(points, fr)
    log.append(f"scan: {len(points):,} points, {len(cloud.p):,} after 10 mm thinning")
    mat = _pack_material(pack, opts.material)
    W = opts.weight_lb
    if W is None and any(r["lo"] is not None or r["hi"] is not None for r in pack["sizes"]):
        raise ValueError(f"{pack['short']} sizes tubes by vehicle weight - enter the weight")
    k_clr = (pack.get("bend") or {}).get("min_clr_d") or 3.0
    # ---- main hoop station
    fmin, fmax = cloud.box[0], cloud.box[1]
    if opts.main_point is not None:
        f0 = fr.f(v3(opts.main_point))
        src = "picked point"
    elif opts.helmets:
        f0 = min(fr.f(v3(h)) for h in opts.helmets) - opts.helmet_radius_mm - 60.0
        src = "behind the helmet"
    else:
        f0 = fmin + 0.42 * (fmax - fmin)
        src = "estimated (pick the B-pillar for a better fit)"
    for g in pack.get("geometry", []):
        if g["type"] == "hoop_behind_helmet" and g.get("max_mm") and opts.helmets:
            fb = min(fr.f(v3(h)) for h in opts.helmets) - opts.helmet_radius_mm - g["max_mm"] + 30.0
            if f0 < fb:
                f0 = fb
                src += f"; moved forward to within {inch(g['max_mm']):.0f} in of the helmet ({g['ref']})"
    f0 += opts.station_offset_mm
    size = {}

    def sz(role, needs_die=True, at_least=None):
        key = (role, needs_die)
        if key not in size:
            size[key] = choose_size(pack, role, W, mat, lib, needs_die, stock=opts.stock)
            floor = opts.min_sizes.get(role)
            if floor and (size[key][0] < floor[0] - 0.05 or size[key][1] < floor[1] - 0.02):
                k = (pack.get("bend") or {}).get("min_clr_d") or 3.0
                die = _die_for(lib, floor[0], k) if needs_die else None
                size[key] = (floor[0], floor[1], die.id if die else "")
        return size[key]

    od_m, w_m, die_m = sz("main_hoop")
    R_m = lib.get(die_m).clr_mm
    c_m = od_m / 2 + opts.gap_mm
    say("Fitting the main hoop")
    cab = Cabin(cloud, f0)
    log.append(f"main hoop station {src}; cabin floor-to-roof {cab.H:.0f} mm ({cab.H / 25.4:.1f} in)")
    max_b = None
    for g in pack.get("geometry", []):
        if g["type"] == "bend_limits":
            for l in g["limits"]:
                if l["role"] == "main_hoop":
                    max_b = l["max_bends"]
    band = c_m + 10
    if opts.shoulder_point is not None:
        h_hb = fr.h(v3(opts.shoulder_point)) - 40.0
    elif opts.helmets:
        h_hb = fr.h(v3(opts.helmets[0])) - 290.0
    else:
        h_hb = cab.floor + 0.55 * cab.H
    kf = 0.45          # tested: a mid-height knee with the door bars landing near it was stiffest
    mh_pts, info = _hoop(cab, fr, f0, c_m, band, R_m, h_knee_frac=kf, max_bends=max_b)
    plane_n = fr.fwd
    mh_pts = _relax(mh_pts, {0, len(mh_pts) - 1}, cloud, fr, c_m, keep_plane=plane_n, skip_end_mm=od_m * 1.5)
    P = opts.id_prefix
    tubes = {}

    def add(tid, pts, role, name, needs_die=None, sizes=None):
        nd = needs_die if needs_die is not None else len(pts) > 2
        od, w, die = sizes or sz(role, nd)
        t = Tube(P + tid, [v3(p) for p in pts], od, w, die_ids=[die] if die else [], material=mat,
                 name=name, role=role)
        tubes[P + tid] = t
        return t

    mh = add("MH", mh_pts, "main_hoop", "Main hoop", True, (od_m, w_m, die_m))
    gm = TubeGeometry(mh, lib)
    corners = sorted(gm.bends, key=lambda b: -fr.h(b.apex))[:2]
    corners.sort(key=lambda b: fr.r(b.apex))            # left, right
    drv = 0 if fr.driver_side == "left" else 1
    feet_m = sorted([gm.end_point("A"), gm.end_point("B")], key=fr.r)
    log.append(f"main hoop: {len(gm.bends)} bends on a {inch(R_m):.2f} in ({R_m:.0f} mm) CLR die, "
               f"top {inch(info['h_top'] - cab.floor):.1f} in above the floor")
    fix_bs_at_arc = any(g["type"] in ("diagonal_fia", "backstay_from_bend") for g in pack.get("geometry", []))
    # ---- backstays at the top corners
    bs_top = []
    for b in corners:
        a = _arc_pt(b, 0.5) if fix_bs_at_arc else None
        if a is None:
            # top bar, just inboard of the corner's tangent point
            a = b.t_end if fr.h(b.t_end) >= fr.h(b.t_start) else b.t_start
            inward = fr.right * (1 if fr.r(a) < cab.r0 else -1)
            a = a + inward * 12.0
        bs_top.append(a)
    rear_dir = (-fr.fwd) * math.sin(math.radians(opts.backstay_deg)) - fr.up * math.cos(math.radians(opts.backstay_deg))
    bs = []
    for i, a in enumerate(bs_top):
        fa, ra, ha = _frh(fr, a)
        e = a
        for _ in range(4):
            fe, re_, he = _frh(fr, e)
            floor_e = cab.floor_at(fe, re_, 60.0)
            L = (ha - floor_e) / math.cos(math.radians(opts.backstay_deg))
            e = a + rear_dir * L
        side = "L" if i == 0 else "R"
        bs.append(add("BS" + side, [a, e], "backstay", f"Backstay {side}", False))
    # ---- diagonal(s): driver-side corner to the opposite foot
    def leg_at(side_idx, h):
        target = feet_m[side_idx]
        return _pt_on(gm, fr, lambda p: abs(fr.r(p) - fr.r(target)) < 0.35 * abs(fr.r(feet_m[1]) - fr.r(feet_m[0])),
                      lambda p: abs(fr.h(p) - h))

    def corner_pt(idx):
        return _arc_pt(corners[idx], 0.12 if fix_bs_at_arc else 0.0) if fix_bs_at_arc else \
            (corners[idx].t_start if fr.h(corners[idx].t_start) < fr.h(corners[idx].t_end) else corners[idx].t_end)

    n_diag = 2 if (opts.seats > 1 and pack["id"] == "ma-schedule-j-2026") or opts.level == "full" else 1
    floor_m = fr.h(feet_m[0])
    d1 = add("DG1", [corner_pt(drv), leg_at(1 - drv, floor_m + 60.0)], "main_diagonal", "Main hoop diagonal", False)
    if n_diag == 2:
        add("DG2", [corner_pt(1 - drv), leg_at(drv, floor_m + 60.0)], "main_diagonal", "Main hoop diagonal 2", False)
    # ---- harness bar
    add("HB", [leg_at(0, h_hb), leg_at(1, h_hb)], "harness_bar", "Harness bar", False)
    if pack["id"].startswith("fd-"):
        tubes[P + "HB"].od_mm, tubes[P + "HB"].wall_mm = od_m, w_m
        tubes[P + "DG1"].od_mm, tubes[P + "DG1"].wall_mm = od_m, w_m
    need = _required_roles(pack, opts.year, W, opts.seats)
    if any(c["id"] == "knee" for c in pack.get("checklist", [])):
        need["dash_bar"] = 1            # recommended knee bar: it braces the A-pillar legs
    fh = None
    if opts.level in ("cage", "full") and pack["scope"] == "cage":
        say("Fitting the front structure")
        fh = _front(cab, cloud, fr, f0, info, add, sz, lib, opts, log, P,
                    "lateral_half" if pack["id"].startswith("fd-") else "front_hoop")
    halo = pack["id"].startswith("fd-")       # FD: front structure as continuous side tubes
    front_legs = []                           # geometries carrying the front legs (door bars, dash)
    if fh is not None and len(fh["pts"]) < 6:
        raise ValueError("could not fit the front structure to this scan - check the orientation "
                         "(arrow to the front) and that the scan includes the dash and A-pillars")
    if fh is not None:
        fp = fh["pts"]
        topL, topR = fp[2], fp[3]

        def main_top_at(r):
            """Point on the main hoop top (straight or corner arc) nearest r, within 60 mm of the top."""
            from .edit import point_at_cl
            best = None
            for k in range(400):
                p, _ = point_at_cl(gm, gm.cl_length * k / 399)
                if fr.h(p) < info["h_top"] - 60:
                    continue
                sc = abs(fr.r(p) - r)
                if best is None or sc < best[0]:
                    best = (sc, p)
            return best[1] if best else None
        if halo:
            # side tubes (lateral halves): main hoop top -> along the roof -> round the A-pillar corner
            # -> down to the floor, each one continuous; a windscreen bar joins the front corners
            rails = []
            corner_pts = []
            for i, side in ((0, "L"), (1, "R")):
                top_i = topL if i == 0 else topR
                knee, foot = (fp[1], fp[0]) if i == 0 else (fp[4], fp[5])
                pm = main_top_at(fr.r(top_i))
                pm = _xyz(fr, fr.f(pm), fr.r(top_i), fr.h(pm))
                t = add("LH" + side, [pm, top_i, knee, foot], "lateral_half", f"Side tube {side} (roof + A-pillar)",
                        True, fh["size"])
                gl = TubeGeometry(t, lib)
                front_legs.append(gl)
                cb = sorted(gl.bends, key=lambda b: -fr.h(b.apex))[0]
                corner_pts.append(_arc_pt(cb, 0.5))
                rails.append((pm, corner_pts[-1]))
            add("WSB", corner_pts, "roof_bar", "Windscreen bar", False)
        else:
            add("FH", fp, "front_hoop", "Front hoop (A-pillars)", True, fh["size"])
            gf = TubeGeometry(tubes[P + "FH"], lib)
            front_legs = [gf, gf]
            fcorn = sorted(sorted(gf.bends, key=lambda b: -fr.h(b.apex))[:2], key=lambda b: fr.r(b.apex))
            # roof rails land at the front corner bends (outboard, clear of the helmet) and the
            # main hoop top at the same width
            rails = []
            for i, side in ((0, "L"), (1, "R")):
                pf = _arc_pt(fcorn[i], 0.5)
                pm = main_top_at(fr.r(pf))
                if pm is not None:
                    rails.append((pm, pf))
                    add("RL" + side, [pm, pf], "longitudinal", f"Roof rail {side}", False)
        # door bars: X between the main hoop leg and the front leg, each side
        sill, top = cab.floor, cab.floor + 0.92 * cab.H
        half = sill + 0.5 * (top - sill)
        upper_min_half = any(g["type"] == "door_height" and g["mode"] == "upper_min_half"
                             for g in pack.get("geometry", []))
        h_hi = half + 25.0 if upper_min_half else half - 25.0
        h_lo = cab.floor + 0.12 * cab.H
        ffeet = [fp[0], fp[5]]

        def fleg(i, h):
            g = front_legs[i]
            tgt = ffeet[i]
            return _pt_on(g, fr, lambda p: abs(fr.r(p) - fr.r(tgt)) < 120 and fr.f(p) > fr.f(tgt) - 300
                          and fr.h(p) <= fh["h_knee"] + 1, lambda p: abs(fr.h(p) - h))
        # X door bars by default; two level bars where the pack limits the angle to horizontal
        parallel = any(g["type"] == "door_angle" for g in pack.get("geometry", []))
        for i, side in ((0, "L"), (1, "R")):
            if parallel:
                a1, b1 = leg_at(i, h_lo), fleg(i, h_lo)
                a2, b2 = leg_at(i, h_hi), fleg(i, min(h_hi, fh["h_knee"] - 40))
            else:
                a1, b1 = leg_at(i, h_lo), fleg(i, min(h_hi, fh["h_knee"] - 40))
                a2, b2 = leg_at(i, h_hi), fleg(i, h_lo)
            if None not in (a1, b1, a2, b2):
                add("D1" + side, [a1, b1], "door_bar", f"Door bar {side} 1", False)
                add("D2" + side, [a2, b2], "door_bar", f"Door bar {side} 2", False)
        if True:          # dash bar: it braces the front legs against the front-hoop load
            hd = fh["h_knee"] - 60.0
            a, b = fleg(0, hd), fleg(1, hd)
            if a is not None and b is not None:
                add("DSH", [a, b], "dash_bar", "Dash bar", False)
        if (need.get("roof_bar") or opts.level == "full") and len(rails) == 2:
            add("RX", [rails[0][0], rails[1][1]], "roof_bar", "Roof diagonal", False)
        if need.get("windscreen_pillar") and len(rails) == 2:
            for i, side in ((0, "L"), (1, "R")):
                lo = fleg(i, cab.floor + 80.0)
                if lo is not None:
                    add("WP" + side, [rails[i][1], lo], "windscreen_pillar", f"Windscreen pillar {side}", False)
        if need.get("anti_intrusion"):
            for i, side in ((0, "L"), (1, "R")):
                for k, hh in ((1, cab.floor + 250.0), (2, cab.floor + fh["c"])):
                    st = fleg(i, hh)
                    if st is None:
                        continue
                    fs, rs, hs = _frh(fr, st)
                    for df in range(60, 1200, 15):
                        if cloud.dist(fs + df, rs, hs, fh["c"]) < fh["c"] - 5:
                            add(f"AI{k}{side}", [st, _xyz(fr, fs + df - 10.0, rs, hs)], "anti_intrusion",
                                f"Anti-intrusion {side} {k}", False)
                            break
    # backstay diagonal
    if (need.get("backstay_diagonal") or opts.level == "full") and len(bs) == 2:
        gl, gr = TubeGeometry(bs[0], lib), TubeGeometry(bs[1], lib)
        from .edit import point_at_cl
        a, _ = point_at_cl(gl, gl.cl_length * 0.12)
        b, _ = point_at_cl(gr, gr.cl_length * 0.88)
        add("BSD", [a, b], "backstay_diagonal", "Backstay diagonal", False)
    order = [P + x for x in ("MH", "FH", "LHL", "LHR", "WSB", "RLL", "RLR", "BSL", "BSR", "DG1", "DG2", "HB", "D1L", "D2L", "D1R",
                             "D2R", "DSH", "RX", "WPL", "WPR", "BSD", "AI1L", "AI2L", "AI1R", "AI2R")
             if P + x in tubes]
    rules = {"pack": pack["id"], "weight_lb": W, "homologation_year": opts.year, "route": "custom",
             "up": list(fr.up), "forward": list(fr.fwd), "driver_side": fr.driver_side,
             "occupants": opts.seats,
             "helmets": [{"center": list(v3(h)), "radius_mm": opts.helmet_radius_mm} for h in opts.helmets],
             "door": {"sill_h_mm": cab.floor, "top_h_mm": cab.floor + 0.92 * cab.H}}
    if opts.shoulder_point is not None:
        rules["shoulder_point"] = list(v3(opts.shoulder_point))
    if opts.test_mass_kg:
        rules["test_mass_kg"] = opts.test_mass_kg
    res = CageResult(list(tubes.values()), order, rules, log, {})
    _finish(res, cloud, fr, lib, pack, opts)
    return res


def _front(cab, cloud, fr, f0, info, add, sz, lib, opts, log, P, role="front_hoop"):
    od, w, die = sz(role)
    R = lib.get(die).clr_mm
    c = od / 2 + opts.gap_mm
    roof_ref = cab.roof
    f_hdr = None
    f = f0
    while f < cloud.box[1]:
        rf = cab.roof_at(f, 25.0, cab.r0, 60.0)
        if rf is None or rf < roof_ref - 90.0:
            break
        f_hdr = f
        f += 20.0
    if f_hdr is None or f_hdr - f0 < 300:
        log.append("front structure skipped: no roof found ahead of the main hoop (open car?)")
        return None
    f_top = f_hdr - c - 10.0
    band = c + 10
    h_top = min(x for x in (cab.roof_at(f_top, band, r) for r in _rng(cab.r0 - 300, cab.r0 + 300, 30)) if x) - c
    tops = {}
    for side in (-1, 1):
        us = [cab.wall(f_top, band, h, side) for h in _rng(h_top - 120, h_top, 20)]
        us = [u for u in us if u is not None]
        tops[side] = (min(us) - c) if us else min(info["uL"][1], info["uR"][1])
    # A-pillar: at each height, how far forward is free (windscreen pillar above the dash, dash face /
    # kick panel below it).  The down tube follows the pillar to just above the dash, then drops
    # vertically in front of the door opening to the floor.
    kne = {}
    for side in (-1, 1):
        u_side = (info["uL"][0] if side < 0 else info["uR"][0])
        r_s = cab.r0 + side * min(u_side, tops[side] + 60.0)

        def f_free(h):
            ff = f_top
            while ff < f_top + 1500:
                if cloud.dist(ff + 10.0, r_s, h, c + 5) < c:
                    return ff
                ff += 10.0
            return ff
        hs = _rng(cab.floor + 60, h_top - 40, 25)
        ffs = [f_free(h) for h in hs]
        # the leg stands just behind the most rearward obstruction below 80 % height (dash face,
        # kick panel), and rises to where the windscreen pillar takes over
        lowi = [i for i, h in enumerate(hs) if h <= cab.floor + 0.8 * cab.H] or list(range(len(hs)))
        i0 = min(lowi, key=lambda i: ffs[i])
        f_leg = ffs[i0]
        h_k = hs[i0]
        for h, f in zip(hs[i0:], ffs[i0:]):
            if f < f_leg - 1.0 or f > f_leg + 200.0:
                break
            h_k = h
        lows = [cab.wall(f_leg, band, h, side) for h in _rng(cab.floor + 40, max(cab.floor + 60, h_k - 120), 25)]
        lows = [u for u in lows if u is not None]
        u_k = (min(lows) - c) if lows else u_side
        kne[side] = (f_leg, u_k, h_k)
    fk = min(kne[-1][0], kne[1][0])
    h_k0 = min(kne[-1][2], kne[1][2])
    die_o = lib.get(die)
    tries = [h_k0 - 100.0 * i for i in range(0, 8) if h_k0 - 100.0 * i > cab.floor + 0.3 * cab.H] + [None]
    pts, h_knee = None, None
    for hk in tries:
        cand = []
        for side in (-1, 1):
            hi = (hk if hk is not None else cab.floor + 0.5 * cab.H) - 120.0
            # narrow band: the dash face the leg was just placed against must not read as side wall
            lows = [cab.wall(fk, max(10.0, c - 8.0), h, side)
                    for h in _rng(cab.floor + 40, max(cab.floor + 60, hi), 25)]
            lows = [u for u in lows if u is not None]
            u_k = (min(lows) - c) if lows else kne[side][1]
            foot = _xyz(fr, fk, cab.r0 + side * u_k, cab.floor_at(fk, cab.r0 + side * u_k))
            top = _xyz(fr, f_top, cab.r0 + side * tops[side], h_top)
            leg = [foot] + ([_xyz(fr, fk, cab.r0 + side * u_k, hk)] if hk is not None else []) + [top]
            cand += leg if side < 0 else list(reversed(leg))
        cand = _relax(cand, {0, len(cand) - 1}, cloud, fr, c, skip_end_mm=od * 1.5)
        t = Tube("tmp", cand, od, w, die_ids=[die])
        if not [i for i in TubeGeometry(t, lib).issues if i.code == "BEND_FIT"]:
            pts, h_knee = cand, (hk if hk is not None else cab.floor + 0.3 * cab.H)
            break
    if pts is None:
        log.append("front structure skipped: the A-pillar line does not fit the die radius")
        return None
    log.append(f"front structure: windscreen header {inch(f_hdr - f0):.1f} in ahead of the main hoop, "
               f"A-pillar base {inch(fk - f0):.1f} in ahead")
    return {"h_top": h_top, "h_knee": h_knee, "f_top": f_top, "f_knee": fk, "pts": pts,
            "size": (od, w, die), "c": c}


def _finish(res, cloud, fr, lib, pack, opts):
    from .project import solve
    proj = res.project(lib)
    same = [g for g in pack.get("geometry", []) if g["type"] == "same_od"]

    def enforce_same_od():
        if not same:
            return
        mh = next((t for t in res.tubes if t.role == "main_hoop"), None)
        for t in res.tubes:
            if mh is not None and t.role in same[0]["roles"] and t.od_mm < mh.od_mm - 0.05:
                od, w, die = choose_size(pack, t.role, opts.weight_lb, t.material, lib, len(t.points) > 2,
                                         same_od=mh.od_mm, stock=opts.stock)
                t.od_mm, t.wall_mm = od, w
    # structural sizing
    if opts.structural:
        from .structure import analyze
        say = opts.progress or (lambda m: None)
        refit = {}
        for it in range(10):
            say(f"Structural check, pass {it + 1}")
            proj = res.project(lib)
            try:
                st = analyze(proj, proj.rules, opts.test_mass_kg)
            except ValueError as e:
                res.log.append(f"structural check skipped: {e}")
                st = None
                break
            res.structure = st
            if st.ok:
                break
            # members that yield in the failing load cases, earliest / most hinges first
            score = {}
            for cr in st.cases:
                if cr.ok:
                    continue
                for k, t in enumerate(cr.hinge_tubes):
                    score[t] = score.get(t, 0.0) + 1.0 + 1.0 / (1 + k)
            for m in st.members.values():
                if m.util > 1.0:
                    score[m.tube] = score.get(m.tube, 0.0) + 5.0
            weak = [st.members[t] for t in sorted(score, key=lambda t: -score[t]) if t in st.members][:6]
            if not weak:
                break
            changed = []
            for m in weak:
                t = next(x for x in res.tubes if x.id == m.tube)
                hoop = t.role in ("main_hoop", "front_hoop", "lateral_hoop", "halo", "lateral_half")
                try:   # hoops keep their OD while a thicker wall exists (the fit depends on OD)
                    od, w, die = choose_size(pack, t.role, opts.weight_lb, t.material, lib, len(t.points) > 2,
                                             at_least=(t.od_mm, t.wall_mm), same_od=t.od_mm if hoop else None,
                                             stock=opts.stock)
                except ValueError:
                    if not hoop:
                        continue
                    try:
                        od, w, die = choose_size(pack, t.role, opts.weight_lb, t.material, lib, True,
                                                 at_least=(t.od_mm, t.wall_mm), stock=opts.stock)
                    except ValueError:
                        continue
                    # a bigger hoop OD eats into its fitted gap: only if the gap still holds
                    gap_now = _min_gap(cloud, fr, TubeGeometry(t, lib), skip_end_mm=t.od_mm * 1.5)
                    if gap_now - (od - t.od_mm) / 2 < opts.gap_mm - 3.0:
                        refit[t.role] = (od, w)       # needs a bigger hoop: refit the cage around it
                        continue
                t.od_mm, t.wall_mm = od, w
                t.die_ids = [die] if die else t.die_ids
                changed.append(f"{t.id} -> {inch(od):.3f} x {inch(w):.3f} in")
            if not changed:
                break
            enforce_same_od()
            res.log.append(f"structural pass {it + 1}: upsized " + ", ".join(changed))
    enforce_same_od()
    if opts.structural and res.structure is not None and not res.structure.ok and refit:
        res.refit = refit
    # fit report (after sizing: a bigger OD eats into the gap)
    for t in res.tubes:
        g = TubeGeometry(t, lib)
        for i in [i for i in g.issues if i.severity == "error"]:
            res.log.append(f"{t.id}: {i.code} {i.message}")
        res.clearance[t.id] = _min_gap(cloud, fr, g, skip_end_mm=t.od_mm * 1.5)
    tight = [t for t, g in res.clearance.items() if g < opts.gap_mm - 2.0]
    if tight:
        res.log.append("tubes closer to the scan than the gap: " + ", ".join(tight) +
                       " (backstays / bars that pass through trim or panels are expected)")
    proj = res.project(lib)
    res.report = evaluate(proj, proj.rules)
