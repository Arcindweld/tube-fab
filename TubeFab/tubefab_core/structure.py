"""Structural check: plastic-hinge pushover of the cage as a 3D frame.

The cage is modelled as rigid-jointed Euler-Bernoulli beams along the tube
centrelines (bends split into short elements), fixed at the mounting feet,
and loaded with the FIA safety-cage homologation static load cases
(Homologation Regulations for Safety Cages, Art. 2.2):

  main_vertical  7.5 x m daN down on the top of the main hoop      <= 50 mm
  front_driver   3.5 x m daN at the driver-side front hoop / front
                 transverse junction, pad tilted 5 deg forward-down
                 and 25 deg outward-down                          <= 100 mm
  main_side      3.5 x m daN horizontal on the driver-side main
                 hoop upright, 550 mm above its foot              <= 50 mm

m = test mass in kg (the declared car mass).  Pass = deflection along the
load axis within the limit, stress below the assumed design yield (so the
cage stays elastic, which is stricter than the test's "no breakage"), and
compression members below their Euler buckling load.

What it is: an engineering screening model, good for comparing layouts and
sizing tubes.  What it is not: a homologation calculation (that must come
from an FIA / ASN approved company, Art. 2.2.4) or a crash simulation.  Welds
are assumed full strength, joints rigid, the floor rigid; no large
deflection, plasticity or local tube-wall crushing.
"""
import math
from dataclasses import dataclass, field

from .vec import V3, v3, any_perpendicular
from .edit import point_at_cl
from .rules.engine import material_class
from .rules.roles import Frame
from .rules.packs import MILD_SEAMLESS, MILD_DOM, MILD_ERW, ALLOY_4130, ALLOY_T45, DOCOL

E_STEEL = 205000.0     # MPa
G_STEEL = 80000.0
# assumed design yield after welding (heat-affected zone), MPa - conservative typical
# values, not certified minimums; edit for your tube certs
DESIGN_YIELD = {MILD_DOM: 355.0, MILD_SEAMLESS: 355.0, MILD_ERW: 300.0, ALLOY_4130: 435.0,
                ALLOY_T45: 435.0, DOCOL: 350.0, "structural": 355.0, "unknown": 300.0,
                "non_steel": 150.0}

CASES = {
    "main_vertical": {"title": "Main hoop vertical (FIA HR-SC 2.2.1)", "factor_daN": 7.5, "limit_mm": 50.0},
    "front_driver": {"title": "Front hoop, driver side (FIA HR-SC 2.2.2)", "factor_daN": 3.5,
                     "limit_mm": 100.0},
    "main_side": {"title": "Main hoop side (FIA HR-SC 2.2.3)", "factor_daN": 3.5, "limit_mm": 50.0},
}


@dataclass
class Member:
    tube: str
    util_stress: float = 0.0       # axial force / squash load (plastic)
    util_buckle: float = 0.0       # compression / Euler load
    case: str = ""
    hinges: int = 0                # plastic hinges formed in this tube (all cases)
    first: tuple = None            # (case, load fraction) of its first hinge

    @property
    def util(self):
        return max(self.util_stress, self.util_buckle)


@dataclass
class CaseResult:
    key: str
    title: str
    load_N: float
    deflection_mm: float
    limit_mm: float
    max_util: float
    worst_tube: str
    ok: bool
    note: str = ""
    hinge_tubes: list = field(default_factory=list)    # tubes in hinge order


@dataclass
class StructReport:
    mass_kg: float
    cases: list
    members: dict
    unsupported: list
    nodes: int
    elements: int
    ok: bool
    notes: list = field(default_factory=list)

    def text(self):
        L = [f"Structural check (plastic-hinge pushover, FIA homologation load cases), test mass {self.mass_kg:.0f} kg "
             f"({self.mass_kg * 2.2046:.0f} lb); {self.nodes} nodes, {self.elements} elements",
             "RESULT: " + ("PASS" if self.ok else "FAIL")]
        for c in self.cases:
            L.append(f"  {c.title}: load {c.load_N / 1000:.1f} kN ({c.load_N / 4.44822:,.0f} lbf), deflection "
                     f"{c.deflection_mm:.1f} mm ({c.deflection_mm / 25.4:.2f} in) <= {c.limit_mm:.0f} mm, "
                     f"max axial/buckling {c.max_util:.2f} ({c.worst_tube}) -> {'PASS' if c.ok else 'FAIL'}"
                     + (f"  [{c.note}]" if c.note else ""))
        L.append("  Members (axial = force / squash load, buckling = compression / Euler load, "
                 "hinges = plastic hinges formed):")
        for tid, m in sorted(self.members.items(), key=lambda kv: (-kv[1].hinges, -kv[1].util)):
            first = f", first hinge {m.first[0]} at {m.first[1] * 100:.0f} %" if m.first else ""
            L.append(f"    {tid:8} axial {m.util_stress:4.2f}  buckling {m.util_buckle:4.2f}  hinges {m.hinges}{first}")
        if self.unsupported:
            L.append("  Not connected to a mounting foot (not analysed): " + ", ".join(self.unsupported))
        L += ["  note: " + n for n in self.notes]
        return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------

class _Nodes:
    def __init__(self, tol=6.0):
        self.pts, self.tol, self.grid = [], tol, {}

    def _key(self, p):
        return (int(math.floor(p[0] / self.tol)), int(math.floor(p[1] / self.tol)),
                int(math.floor(p[2] / self.tol)))

    def get(self, p):
        k = self._key(p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for i in self.grid.get((k[0] + dx, k[1] + dy, k[2] + dz), []):
                        if (self.pts[i] - p).norm() <= self.tol:
                            return i
        self.pts.append(v3(p))
        self.grid.setdefault(k, []).append(len(self.pts) - 1)
        return len(self.pts) - 1


def _section(od, wall):
    ri = od / 2 - wall
    ro = od / 2
    A = math.pi * (ro ** 2 - ri ** 2)
    I = math.pi / 4 * (ro ** 4 - ri ** 4)
    return A, I, 2 * I, I / ro


def _build(sol, fr, extra_stations=None, max_el=250.0):
    geoms = sol.geoms
    stations = {t: {0.0, g.cl_length} for t, g in geoms.items()}
    for t, g in geoms.items():
        for b in g.bends:
            for k in range(3):
                stations[t].add(b.cl_start + b.arc_cl * k / 2)
        for s in g.straights:
            n = max(1, int(math.ceil(s.length / max_el)))
            for k in range(n + 1):
                stations[t].add(s.cl_start + s.length * k / n)
    # landings: a branch end on a host interior adds a host station
    for (t, e), j in sol.joints.items():
        for h, how in j.candidates:
            if how == "interior":
                loc = geoms[h].locate(geoms[t].end_point(e))
                stations[h].add(loc["cl"])
    # crossings: closest approach between non-joined tubes
    forced = []
    ids = list(geoms)
    samples = {t: [(s, point_at_cl(g, s)[0]) for s in _frange(0, g.cl_length, 20.0)] for t, g in geoms.items()}
    box = {}
    for t in ids:
        xs = [p for _, p in samples[t]]
        box[t] = (min(p[0] for p in xs), max(p[0] for p in xs), min(p[1] for p in xs), max(p[1] for p in xs),
                  min(p[2] for p in xs), max(p[2] for p in xs))
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            lim = (geoms[a].tube.od_mm + geoms[b].tube.od_mm) / 2
            A_, B_ = box[a], box[b]
            if any(A_[2 * k] > B_[2 * k + 1] + lim or B_[2 * k] > A_[2 * k + 1] + lim for k in range(3)):
                continue
            best = None
            for sa, pa in samples[a]:
                for sb, pb in samples[b]:
                    d = (pa - pb).norm()
                    if d < lim and (best is None or d < best[0]):
                        best = (d, sa, sb)
            if best and min(best[1], geoms[a].cl_length - best[1]) > lim and \
                    min(best[2], geoms[b].cl_length - best[2]) > lim:
                sa, sb = _refine(geoms[a], geoms[b], best[1], best[2])
                stations[a].add(sa); stations[b].add(sb)
                forced.append((a, sa, b, sb))
    for t, s in (extra_stations or []):
        if t in stations:
            stations[t].add(s)
    nodes = _Nodes()
    alias = {}
    elems = []
    tube_nodes = {}
    for t, g in geoms.items():
        st = sorted(stations[t])
        merged = [st[0]]
        for s in st[1:]:
            if s - merged[-1] > 3.0:
                merged.append(s)
        ns = [nodes.get(point_at_cl(g, s)[0]) for s in merged]
        tube_nodes[t] = list(zip(merged, ns))
        A, I, J, Z = _section(g.tube.od_mm, g.tube.wall_mm)
        for k in range(len(ns) - 1):
            if ns[k] != ns[k + 1]:
                elems.append({"tube": t, "n": (ns[k], ns[k + 1]), "A": A, "I": I, "J": J, "Z": Z,
                              "od": g.tube.od_mm})
    for a, sa, b, sb in forced:
        na = nodes.get(point_at_cl(geoms[a], sa)[0])
        nb = nodes.get(point_at_cl(geoms[b], sb)[0])
        if na != nb:
            alias[nb] = na
    # feet: free low tube ends (as the rulebook engine counts them)
    allp = [p for t in ids for _, p in samples[t]]
    hmin = min(fr.h(p) for p in allp)
    H = max(fr.h(p) for p in allp) - hmin
    feet = set()
    for t, g in geoms.items():
        if g.tube.closed:
            continue
        for e in "AB":
            j = sol.joints.get((t, e))
            P = g.end_point(e)
            if (not j or not j.candidates) and fr.h(P) - hmin < 0.2 * H:
                feet.add(nodes.get(P))
    def res(n):
        while n in alias:
            n = alias[n]
        return n
    for el in elems:
        el["n"] = (res(el["n"][0]), res(el["n"][1]))
    elems = [e for e in elems if e["n"][0] != e["n"][1]]
    feet = {res(f) for f in feet}
    tube_nodes = {t: [(s, res(n)) for s, n in v] for t, v in tube_nodes.items()}
    return nodes.pts, elems, feet, tube_nodes, hmin


def _frange(a, b, step):
    n = max(1, int((b - a) / step))
    return [a + (b - a) * i / n for i in range(n + 1)]


def _refine(ga, gb, sa, sb):
    for _ in range(30):
        pa, ta = point_at_cl(ga, sa)
        pb, tb = point_at_cl(gb, sb)
        d = pb - pa
        sa = max(0.0, min(ga.cl_length, sa + d.dot(ta) * 0.5))
        sb = max(0.0, min(gb.cl_length, sb - d.dot(tb) * 0.5))
    return sa, sb


# ---------------------------------------------------------------------------
# element stiffness and banded solve
# ---------------------------------------------------------------------------

def _local_axes(p0, p1):
    x = (p1 - p0).unit()
    y = any_perpendicular(x)
    z = x.cross(y).unit()
    return x, y, z


def _k_local(E, G, A, I, J, L):
    k = [[0.0] * 12 for _ in range(12)]
    a, t = E * A / L, G * J / L
    b1, b2, b3, b4 = 12 * E * I / L ** 3, 6 * E * I / L ** 2, 4 * E * I / L, 2 * E * I / L
    for i, j, v in ((0, 0, a), (0, 6, -a), (6, 6, a), (3, 3, t), (3, 9, -t), (9, 9, t),
                    # bending about z (v along y)
                    (1, 1, b1), (1, 5, b2), (1, 7, -b1), (1, 11, b2), (5, 5, b3), (5, 7, -b2),
                    (5, 11, b4), (7, 7, b1), (7, 11, -b2), (11, 11, b3),
                    # bending about y (w along z)
                    (2, 2, b1), (2, 4, -b2), (2, 8, -b1), (2, 10, -b2), (4, 4, b3), (4, 8, b2),
                    (4, 10, b4), (8, 8, b1), (8, 10, b2), (10, 10, b3)):
        k[i][j] = v
        k[j][i] = v
    return k


def _condense(k, released_ends):
    """Static condensation of the bending rotations at released (hinged) element ends."""
    if not released_ends:
        return k
    h = []
    for end in released_ends:
        h += [4, 5] if end == 0 else [10, 11]
    k = [row[:] for row in k]
    for r in h:                         # condense one DOF at a time
        kr = k[r][r]
        if abs(kr) < 1e-12:
            continue
        col = [k[i][r] for i in range(12)]
        row = k[r][:]
        for i in range(12):
            if col[i] == 0.0:
                continue
            f = col[i] / kr
            for j in range(12):
                k[i][j] -= f * row[j]
        for i in range(12):
            k[i][r] = 0.0
            k[r][i] = 0.0
    return k


def _next_contact(pts, dof, Utot, pad, cand, nrm, h0, d):
    """Nearest candidate node in front of the travelling pad (mechanism motion)."""
    delta = abs(V3(*Utot[6 * dof[pad[0]]: 6 * dof[pad[0]] + 3]).dot(d))
    best = None
    for v in cand:
        if v in pad:
            continue
        hv = pts[v].dot(nrm) + V3(*Utot[6 * dof[v]: 6 * dof[v] + 3]).dot(nrm)
        gap = (h0 - delta) - hv
        if gap >= -1e-6 and (best is None or gap < best[1]):
            best = (v, max(gap, 0.0))
    return best


def _T(x, y, z):
    R = [list(x), list(y), list(z)]
    T = [[0.0] * 12 for _ in range(12)]
    for b in range(4):
        for i in range(3):
            for j in range(3):
                T[3 * b + i][3 * b + j] = R[i][j]
    return T


def _mat(a, b):
    n, m, p = len(a), len(b), len(b[0])
    return [[sum(a[i][k] * b[k][j] for k in range(m) if a[i][k]) for j in range(p)] for i in range(n)]


def _transpose(a):
    return [list(r) for r in zip(*a)]


def _rcm(n, adj):
    seen, order = [False] * n, []
    for start in sorted(range(n), key=lambda i: len(adj[i])):
        if seen[start]:
            continue
        q = [start]
        seen[start] = True
        while q:
            v = q.pop(0)
            order.append(v)
            for w in sorted(adj[v], key=lambda i: len(adj[i])):
                if not seen[w]:
                    seen[w] = True
                    q.append(w)
    order.reverse()
    return order


class _Band:
    """Symmetric matrix in skyline (variable band) storage with a Cholesky solve.
    Row i stores columns first[i]..i; dot products use slices (C speed)."""

    def __init__(self, n, bw, first=None):
        self.n = n
        self.first = first if first is not None else [max(0, i - bw) for i in range(n)]
        self.a = [[0.0] * (i - self.first[i] + 1) for i in range(n)]

    def add(self, i, j, v):
        if j > i:
            i, j = j, i
        self.a[i][j - self.first[i]] += v

    def factor(self):
        from operator import mul
        a, first = self.a, self.first
        for i in range(self.n):
            fi, ri = first[i], a[i]
            for j in range(fi, i):
                fj, rj = first[j], a[j]
                k0 = fi if fi > fj else fj
                ri[j - fi] = (ri[j - fi] - sum(map(mul, ri[k0 - fi:j - fi], rj[k0 - fj:j - fj]))) / rj[j - fj]
            d = ri[i - fi] - sum(map(mul, ri[:i - fi], ri[:i - fi]))
            if d <= 1e-9:
                raise ValueError("cage is a mechanism (unstable) - check joints and mounting feet")
            ri[i - fi] = math.sqrt(d)

    def solve(self, b):
        from operator import mul
        a, first, n = self.a, self.first, self.n
        y = [0.0] * n
        for i in range(n):
            fi = first[i]
            y[i] = (b[i] - sum(map(mul, a[i][:i - fi], y[fi:i]))) / a[i][i - fi]
        x = y[:]
        for i in range(n - 1, -1, -1):
            fi = first[i]
            x[i] /= a[i][i - fi]
            xi = x[i]
            row = a[i]
            for k in range(fi, i):
                x[k] -= row[k - fi] * xi
        return x


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------

def analyze(project, rules=None, mass_kg=None, cases=None):
    import copy
    from .project import solve
    rules = rules if rules is not None else (project.rules or {})
    fr = Frame(rules.get("up", (0, 0, 1)), rules.get("forward", (0, 1, 0)), rules.get("driver_side", "left"))
    if mass_kg is None:
        mass_kg = rules.get("test_mass_kg") or ((rules.get("weight_lb") or 2600) / 2.2046 + 80.0)
    p2 = copy.deepcopy(project)
    p2.settings.split_crossings = False
    sol = solve(p2)
    from .rules.roles import assign
    user = {t.id: t.role for t in sol.tubes}
    roles, _ = assign(sol.geoms, sol.joints, fr, user)
    by_role = {}
    for t, r in roles.items():
        by_role.setdefault(r, []).append(t)
    notes = []
    main = (by_role.get("main_hoop") or [None])[0]
    if not main:
        raise ValueError("no main hoop (tag one with Tag Members)")
    gm = sol.geoms[main]
    # station on the driver-side main leg 550 mm above its foot
    feet_m = sorted((gm.end_point(e) for e in "AB"), key=lambda p: fr.r(p))
    foot_d = feet_m[0] if fr.driver_side == "left" else feet_m[-1]
    s_side = None
    best = 1e18
    for s in _frange(0, gm.cl_length, 5.0):
        p, _ = point_at_cl(gm, s)
        if fr.side(p, (fr.r(feet_m[0]) + fr.r(feet_m[-1])) / 2) != "driver":
            continue
        d = abs(fr.h(p) - (fr.h(foot_d) + 550.0))
        if d < best:
            best, s_side = d, s
    extra = [(main, s_side)] if s_side is not None else []
    pts, elems, feet, tube_nodes, hmin = _build(sol, fr, extra)
    n = len(pts)
    # connectivity to the feet
    adj = [set() for _ in range(n)]
    for el in elems:
        a, b = el["n"]
        adj[a].add(b); adj[b].add(a)
    reach = set()
    stack = list(feet)
    while stack:
        v = stack.pop()
        if v in reach:
            continue
        reach.add(v)
        stack.extend(adj[v] - reach)
    unsupported = sorted({el["tube"] for el in elems if el["n"][0] not in reach})
    elems = [el for el in elems if el["n"][0] in reach]
    active = sorted(reach)
    if not feet:
        raise ValueError("no mounting feet found (free tube ends at the floor)")
    order = [v for v in _rcm(n, adj) if v in reach]
    pos = {v: i for i, v in enumerate(order)}
    free = [v for v in order if v not in feet]
    dof = {v: i for i, v in enumerate(free)}
    nd = 6 * len(free)
    first = [6 * (i // 6) for i in range(6 * len(free))]      # each node couples its own 6 DOF
    for el in elems:
        a, b = el["n"]
        if a in dof and b in dof:
            lo = 6 * min(dof[a], dof[b])
            for v in (a, b):
                for k in range(6):
                    i = 6 * dof[v] + k
                    if lo < first[i]:
                        first[i] = lo
    bw = 0
    mats = {t: material_class(sol.geoms[t].tube.material) for t in sol.geoms}
    for el in elems:
        a, b = el["n"]
        x, y, z = _local_axes(pts[a], pts[b])
        el["L"] = (pts[b] - pts[a]).norm()
        el["T"] = _T(x, y, z)
        el["k0"] = _k_local(E_STEEL, G_STEEL, el["A"], el["I"], el["J"], el["L"])
        fy = DESIGN_YIELD.get(mats[el["tube"]], 300.0)
        od, wl = sol.geoms[el["tube"]].tube.od_mm, sol.geoms[el["tube"]].tube.wall_mm
        el["Mp"] = fy * (od ** 3 - (od - 2 * wl) ** 3) / 6.0       # plastic moment, N mm
        el["Np"] = fy * el["A"]

    KPEN = 1.0e7      # N/mm: rigid load pad (penalty springs along the load axis)

    def assemble(released, pad=None, dirn=None):
        K = _Band(nd, bw, first)
        for v in (pad or []):
            for i in range(3):
                for j in range(3):
                    if j <= i:
                        K.add(6 * dof[v] + i, 6 * dof[v] + j, KPEN * dirn[i] * dirn[j])
        for ei, el in enumerate(elems):
            rel = frozenset(released.get(ei, ()))
            if el.get("_rel") != rel or "kg" not in el:       # cache: only hinged elements change
                el["kl"] = _condense(el["k0"], rel)
                el["kg"] = _mat(_transpose(el["T"]), _mat(el["kl"], el["T"]))
                el["_rel"] = rel
            kg = el["kg"]
            a, b = el["n"]
            idx = []
            for v in (a, b):
                idx += [6 * dof[v] + k for k in range(6)] if v in dof else [None] * 6
            for i in range(12):
                if idx[i] is None:
                    continue
                for j in range(12):
                    if idx[j] is None or idx[j] > idx[i] or kg[i][j] == 0.0:
                        continue
                    K.add(idx[i], idx[j], kg[i][j])
        for v in dof:                      # tiny rotational spring: keeps fully-hinged nodes solvable
            for k in (3, 4, 5):
                K.add(6 * dof[v] + k, 6 * dof[v] + k, 1.0)
        K.factor()
        return K

    def end_forces(el, U):
        a, b = el["n"]
        ue = []
        for v in (a, b):
            ue += U[6 * dof[v]: 6 * dof[v] + 6] if v in dof else [0.0] * 6
        ul = [sum(el["T"][i][j] * ue[j] for j in range(12)) for i in range(12)]
        return [sum(el["kl"][i][j] * ul[j] for j in range(12)) for i in range(12)]

    members = {t: Member(t) for t in sol.geoms if t not in unsupported}
    results = []
    want = cases or list(CASES)
    fronts = by_role.get("front_hoop", []) + by_role.get("lateral_hoop", []) + by_role.get("a_pillar", []) \
        + by_role.get("halo", []) + by_role.get("lateral_half", [])
    shared = {}
    for t, lst in tube_nodes.items():
        for s_, v in lst:
            shared.setdefault(v, set()).add(t)
    for key in want:
        c = CASES[key]
        P = c["factor_daN"] * 10.0 * mass_kg          # daN -> N
        loads = {}
        if key == "main_vertical":
            topn = [nn for s_, nn in tube_nodes[main]]
            htop = max(fr.h(pts[v]) for v in topn)
            pad = [v for v in set(topn) if fr.h(pts[v]) > htop - 30.0 and v in dof]
            d = -fr.up
            for v in pad:
                loads[v] = d * (1.0 / len(pad))
            ref = pad
        elif key == "front_driver":
            if not fronts:
                results.append(CaseResult(key, c["title"], P, 0.0, c["limit_mm"], 0.0, "", True,
                                          "no front hoop - not applicable"))
                continue
            cand = [v for t in fronts for s_, v in tube_nodes[t] if v in dof]
            hmax = max(fr.h(pts[v]) for v in cand)
            r_mid = sum(fr.r(pts[v]) for v in cand) / len(cand)
            top = [v for v in cand if fr.h(pts[v]) > hmax - 120.0]
            sgn = -1 if fr.driver_side == "left" else 1
            v0 = max(top, key=lambda v: sgn * (fr.r(pts[v]) - r_mid) + 0.3 * fr.f(pts[v]))
            inward = fr.right * (-sgn)
            d = (-fr.up - fr.fwd * math.tan(math.radians(5)) + inward * math.tan(math.radians(25))).unit()
            loads[v0] = d
            ref = [v0]
        else:
            if s_side is None:
                continue
            v0 = None
            ps, _ = point_at_cl(gm, s_side)
            for s_, v in tube_nodes[main]:
                if (pts[v] - ps).norm() < 1.0:
                    v0 = v
            if v0 is None or v0 not in dof:
                continue
            sgn = -1 if fr.driver_side == "left" else 1
            d = fr.right * (-sgn)
            loads[v0] = d
            ref = [v0]
        # rigid pad: unit pad displacement along d through penalty springs; the result is
        # scaled so the pad reaction equals the test load P
        pad = list(loads)

        # flat pad (main hoop test): nodes under the pad join the contact as the pad comes down
        # the pad is flat and rigid: nodes it comes down on join the contact (FIA pad sizes)
        nrm = -d
        h0 = max(pts[v].dot(nrm) for v in pad)
        cen = pts[pad[0]]
        if key == "main_vertical":
            fm = sum(fr.f(pts[v]) for v in pad) / len(pad)
            rr = [fr.r(pts[v]) for s_, v in tube_nodes[main]]
            r_lo, r_hi = min(rr) - 50.0, max(rr) + 50.0
            inside = lambda q: abs(fr.f(q) - fm) <= 125.0 and r_lo <= fr.r(q) <= r_hi
        else:
            inside = lambda q: ((q - cen) - nrm * (q - cen).dot(nrm)).norm() <= 225.0
        contact_cand = [v for v in dof if v not in pad and inside(pts[v]) and pts[v].dot(nrm) > h0 - 150.0]
        pad_disp = [0.0]

        def solve_unit(K):
            Fpad = [0.0] * nd
            for v in pad:
                for k in range(3):
                    Fpad[6 * dof[v] + k] += KPEN * d[k]
            U1 = K.solve(Fpad)
            R1 = sum(KPEN * (1.0 - V3(*U1[6 * dof[v]: 6 * dof[v] + 3]).dot(d)) for v in pad)
            if R1 <= 1e-9:
                raise ValueError("no stiffness under the pad")
            pad_disp[0] = P / R1           # pad travel per unit load factor
            return [u * P / R1 for u in U1]
        # ---- event-to-event plastic hinge pushover, load factor lam 0 -> 1
        released = {}
        lam, Utot = 0.0, [0.0] * nd
        Macc = [[0.0, 0.0] for _ in elems]           # resultant end moments
        Nacc = [0.0] * len(elems)
        hinges = []
        collapse = False
        lam1 = None
        for _step in range(60):
            try:
                K = assemble(released, pad, d)
                U = solve_unit(K)
                mech = max(abs(V3(*U[6 * dof[v]: 6 * dof[v] + 3]).dot(d)) for v in pad) > 50 * c["limit_mm"]
            except ValueError:
                mech = True
            if mech:
                # mechanism: the pad keeps travelling at this load until it lands on the next node
                nxt = _next_contact(pts, dof, Utot, pad, contact_cand, nrm, h0, d)
                if nxt is None or len(pad) > 60:
                    collapse = True
                    break
                v_c, gap = nxt
                for v in pad:
                    for k in range(3):
                        Utot[6 * dof[v] + k] += gap * d[k]
                pad.append(v_c)
                continue
            # next hinge: smallest increment that brings an unreleased end to its reduced Mp
            best, bi = 1.0 - lam, None
            for ei, el in enumerate(elems):
                f = end_forces(el, U)
                rel = released.get(ei, ())
                for end, (i4, i5) in enumerate(((4, 5), (10, 11))):
                    if end in rel:
                        continue
                    m_inc = math.hypot(f[i4], f[i5])
                    if m_inc < 1e-9:
                        continue
                    n_ratio = min(0.99, abs(Nacc[ei] + (-f[0]) * best) / el["Np"])
                    cap = el["Mp"] * math.cos(math.pi * n_ratio / 2)
                    need = (cap - Macc[ei][end]) / m_inc
                    if need < best:
                        best, bi = max(0.0, need), (ei, end)
            # contact event: a node under the flat pad meets it
            new_contact = None
            if contact_cand:
                delta = sum(abs(V3(*Utot[6 * dof[v]: 6 * dof[v] + 3]).dot(d)) for v in pad[:1])
                for v in contact_cand:
                    if v in pad:
                        continue
                    hv = pts[v].dot(nrm) + V3(*Utot[6 * dof[v]: 6 * dof[v] + 3]).dot(nrm)
                    sgap = hv - (h0 - delta)
                    rate = V3(*U[6 * dof[v]: 6 * dof[v] + 3]).dot(nrm) + pad_disp[0]
                    if rate > 1e-12:
                        need = max(0.0, -sgap / rate)
                        if need < best:
                            best, bi, new_contact = need, None, v
            # apply the increment
            for ei, el in enumerate(elems):
                f = end_forces(el, U)
                Macc[ei][0] += best * math.hypot(f[4], f[5])
                Macc[ei][1] += best * math.hypot(f[10], f[11])
                Nacc[ei] += best * (-f[0])
            Utot = [x + best * u for x, u in zip(Utot, U)]
            lam += best
            if lam >= 1.0 - 1e-9:
                break
            if new_contact is not None:
                pad.append(new_contact)
                continue
            if bi is None:
                break
            if lam1 is None:
                lam1 = lam
            released.setdefault(bi[0], set()).add(bi[1])
            hinges.append((elems[bi[0]]["tube"], round(lam, 3)))
        dl = max(abs(V3(*Utot[6 * dof[v]: 6 * dof[v] + 3]).dot(d)) for v in ref)
        # axial yield and Euler buckling at the reached load
        worst, wt = 0.0, ""
        comp = {}
        for ei, el in enumerate(elems):
            ua = abs(Nacc[ei]) / el["Np"]
            m = members[el["tube"]]
            if ua > m.util_stress:
                m.util_stress, m.case = ua, key + " (axial)"
            if ua > worst:
                worst, wt = ua, el["tube"]
            if Nacc[ei] < 0:
                comp[el["tube"]] = max(comp.get(el["tube"], 0.0), -Nacc[ei])
        for t, Nc in comp.items():
            g = sol.geoms[t]
            brace = {s_ for s_, v in tube_nodes[t] if len(shared.get(v, ())) > 1 or v in feet}
            brace |= {0.0, g.cl_length}
            for b_ in g.bends:                      # a bend ends a straight column
                brace |= {b_.cl_start, b_.cl_start + b_.arc_cl}
            brace = sorted(brace)
            Lmax = max(b - a for a, b in zip(brace, brace[1:]))
            A, I, J, Z = _section(g.tube.od_mm, g.tube.wall_mm)
            ub = Nc / (math.pi ** 2 * E_STEEL * I / Lmax ** 2)
            m = members[t]
            if ub > m.util_buckle:
                m.util_buckle = ub
                if ub > m.util_stress:
                    m.case = key + " (buckling)"
            if ub > worst:
                worst, wt = ub, t
        for t, lam_h in hinges:
            m = members[t]
            m.hinges = getattr(m, "hinges", 0) + 1
            if not getattr(m, "first", None):
                m.first = (key, lam_h)
        reached = lam if not collapse else lam
        ok = (not collapse) and lam >= 1.0 - 1e-6 and dl <= c["limit_mm"] and worst <= 1.0
        note = (f"first plastic hinge at {lam1 * 100:.0f} % load, {len(hinges)} hinges"
                if lam1 is not None else "elastic to full load")
        if collapse:
            note = f"MECHANISM at {reached * 100:.0f} % of the test load ({len(hinges)} hinges)"
        results.append(CaseResult(key, c["title"], P, dl, c["limit_mm"], worst, wt or "-", ok, note,
                                  [t for t, _ in hinges]))
    ok = all(r.ok for r in results)
    notes += ["Plastic-hinge pushover of a 3D beam model: rigid full-strength welded joints, feet fixed, "
              "elastic-perfectly-plastic hinges (M-N interaction) at the assumed welded design yield "
              "(structure.DESIGN_YIELD), small deflections, no tube-wall crushing at the load pad. A screening "
              "and sizing tool - not a homologation calculation (FIA HR-SC Art. 2.2.4 requires an approved "
              "company) and not a crash simulation.",
              "Test mass = declared car mass incl. crew; default = vehicle weight + 80 kg driver if not set."]
    return StructReport(mass_kg, results, members, unsupported, len(active), len(elems), ok, notes)
