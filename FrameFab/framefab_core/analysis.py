"""Frame check: linear 3D frame analysis of the welded frame, a stress check of every
member, deflections, and the elastic critical load factor (buckling).

Method (stated in the report):
* Members are Euler-Bernoulli beams on their sketch lines, 4 elements each, with fully
  welded (rigid) joints.  An end that lands along another member joins it at that point.
* Supports are fixed (all 6 directions) or pinned (3 translations).
* Stress: N/A plus bending about both principal axes at the extreme fibre, plus torsion,
  combined by von Mises.  It passes when that stress times the safety factor is at most
  the material's yield.
* Buckling: the elastic critical load factor alpha_cr from the geometric stiffness.  As in
  EN 1993-1-1 clause 5.2.1: 10 or more needs no more; between 3 and 10 the forces are
  multiplied by 1 / (1 - 1/alpha_cr); under 3 the frame fails the check.
Not covered: weld strength, local buckling of thin walls, lateral-torsional buckling,
connection flexibility, fatigue and dynamic loads.
"""
import math
from dataclasses import dataclass, field

from .sections import props
from .shared.vec import V3, v3, rotate, closest_param_on_segment

G_ACC = 9.80665

# E, G in MPa; yield in MPa.  Typical specified minimums: check the mill certificate.
MATERIALS = {
    "A500 steel tube": dict(E=200000, G=77000, Fy=317, note="ASTM A500 grade C round / grade B shaped, 46 ksi"),
    "A36 steel": dict(E=200000, G=77000, Fy=250, note="ASTM A36, 36 ksi"),
    "DOM steel": dict(E=200000, G=77000, Fy=414, note="DOM 1020, assumed 60 ksi"),
    "304 stainless": dict(E=193000, G=74000, Fy=205, note="annealed, 30 ksi"),
    "316 stainless": dict(E=193000, G=74000, Fy=205, note="annealed, 30 ksi"),
    "6061-T6 aluminum": dict(E=69000, G=26000, Fy=105, note="welded 6061-T6 (heat-affected zone), 15 ksi"),
}


@dataclass
class Loads:
    payload_kg: float = 0.0
    payload_members: list = field(default_factory=list)     # spread over these members by length
    point_loads: list = field(default_factory=list)          # [{"at": (x,y,z) mm, "force_N": (fx,fy,fz)}]
    side_push_pct: float = 0.0                                # % of the vertical load, sideways
    side_dir: tuple = (1.0, 0.0, 0.0)
    self_weight: bool = True
    supports: str = "auto"                                    # "auto" = every node at the lowest level
    support_type: str = "fixed"                               # fixed | pinned
    custom_supports: list = field(default_factory=list)       # [{"at": (x,y,z), "type": "fixed"|"pinned"|[dofs]}]
    safety_factor: float = 1.5
    yield_mpa: dict = field(default_factory=dict)             # material -> yield override
    elements_per_member: int = 4


@dataclass
class MemberResult:
    id: str
    N: float = 0.0            # largest axial force magnitude, N (+ tension)
    N_signed: float = 0.0
    M: float = 0.0            # largest bending moment, N mm
    T: float = 0.0            # largest torsion, N mm
    stress: float = 0.0       # von Mises, MPa (after any P-delta factor)
    util: float = 0.0         # stress * SF / Fy
    fy: float = 0.0
    sag_mm: float = 0.0       # largest deflection between the member's ends, off the line joining them
    span_ratio: float = math.inf


class Check:
    def __init__(self, sol, loads):
        self.sol, self.loads = sol, loads
        self.notes, self.errors = [], []
        self._mesh()
        self._assemble()
        self._solve()

    # -- mesh -------------------------------------------------------------
    def _node(self, p):
        tol = self.sol.frame.settings.tol_mm
        for k, q in enumerate(self.nodes):
            if (q - p).norm() <= tol:
                return k
        self.nodes.append(p)
        return len(self.nodes) - 1

    def _mesh(self):
        sol, n = self.sol, max(1, int(self.loads.elements_per_member))
        self.nodes, self.elems = [], []          # elems: (member, i, j, frame R (3 rows), props)
        cuts = {i: {0.0, 1.0} for i in sol.order}
        for i in sol.order:
            for e in "AB":
                P = sol.geo[i].line_end(e)
                for j in sol.order:
                    if j == i:
                        continue
                    g = sol.geo[j]
                    t, d = closest_param_on_segment(P, g.l0, g.l1)
                    if d <= sol.frame.settings.tol_mm and 1e-6 < t < 1 - 1e-6:
                        cuts[j].add(t)
        for pt in self.loads.point_loads:
            P = v3(pt["at"])
            best = min(sol.order, key=lambda j: closest_param_on_segment(P, sol.geo[j].l0, sol.geo[j].l1)[1])
            t, d = closest_param_on_segment(P, sol.geo[best].l0, sol.geo[best].l1)
            if d > max(sol.geo[best].prof.w, sol.geo[best].prof.h):
                self.errors.append(f"a point load at {tuple(round(x, 1) for x in P)} mm is not on any member")
            cuts[best].add(t)
        self.member_elems = {}
        for i in sol.order:
            g = sol.geo[i]
            sp = props(g.prof)
            ts = sorted(cuts[i])
            fine = []
            for a, b in zip(ts, ts[1:]):
                fine += [a + (b - a) * k / n for k in range(n)]
            fine.append(1.0)
            y = rotate(g.u, g.d, sp.theta).unit()
            z = g.d.cross(y).unit()
            ids = [self._node(g.l0 + (g.l1 - g.l0) * t) for t in fine]
            self.member_elems[i] = []
            for a, b in zip(ids, ids[1:]):
                if a == b:
                    continue
                self.member_elems[i].append(len(self.elems))
                self.elems.append((i, a, b, (g.d, y, z), sp))

    # -- matrices ---------------------------------------------------------
    def _mat(self, i):
        name = self.sol.geo[i].m.material
        m = dict(MATERIALS.get(name, MATERIALS["A500 steel tube"]))
        if name in self.loads.yield_mpa:
            m["Fy"] = self.loads.yield_mpa[name]
        return m

    @staticmethod
    def _k_local(E, G, sp, L, N=0.0, geometric=False):
        k = [[0.0] * 12 for _ in range(12)]

        def put(idx, mat, f):
            for r, a in enumerate(idx):
                for c, b in enumerate(idx):
                    k[a][b] += mat[r][c] * f
        if geometric:
            f = N / (30 * L)
            put((1, 5, 7, 11), [[36, 3 * L, -36, 3 * L], [3 * L, 4 * L * L, -3 * L, -L * L],
                                [-36, -3 * L, 36, -3 * L], [3 * L, -L * L, -3 * L, 4 * L * L]], f)
            put((2, 4, 8, 10), [[36, -3 * L, -36, -3 * L], [-3 * L, 4 * L * L, 3 * L, -L * L],
                                [-36, 3 * L, 36, 3 * L], [-3 * L, -L * L, 3 * L, 4 * L * L]], f)
            return k
        put((0, 6), [[1, -1], [-1, 1]], E * sp.A / L)
        put((3, 9), [[1, -1], [-1, 1]], G * sp.J / L)
        put((1, 5, 7, 11), [[12, 6 * L, -12, 6 * L], [6 * L, 4 * L * L, -6 * L, 2 * L * L],
                            [-12, -6 * L, 12, -6 * L], [6 * L, 2 * L * L, -6 * L, 4 * L * L]], E * sp.Iz / L ** 3)
        put((2, 4, 8, 10), [[12, -6 * L, -12, -6 * L], [-6 * L, 4 * L * L, 6 * L, 2 * L * L],
                            [-12, 6 * L, 12, 6 * L], [-6 * L, 2 * L * L, 6 * L, 4 * L * L]], E * sp.Iy / L ** 3)
        return k

    @staticmethod
    def _rot(R):
        T = [[0.0] * 12 for _ in range(12)]
        for b in range(4):
            for r in range(3):
                for c in range(3):
                    T[3 * b + r][3 * b + c] = R[r][c]
        return T

    def _assemble(self):
        sol, L = self.sol, self.loads
        nn = len(self.nodes)
        self.F = [0.0] * (6 * nn)
        self.qe = {}                          # element -> local uniform load (qx, qy, qz) N/mm
        q_member = {i: V3(0, 0, 0) for i in sol.order}
        down = V3(0, 0, -1)
        if L.self_weight:
            for i in sol.order:
                g = sol.geo[i]
                q_member[i] = q_member[i] + down * (g.prof.kg_per_m(self._density(i)) * G_ACC / 1000)
        if L.payload_kg:
            ms = [i for i in L.payload_members if i in sol.geo]
            if not ms:
                self.errors.append("the payload has no members to sit on")
            else:
                tot = sum(sol.geo[i].length for i in ms)
                for i in ms:
                    q_member[i] = q_member[i] + down * (L.payload_kg * G_ACC / tot)
        for e, (i, a, b, R, sp) in enumerate(self.elems):
            q = q_member[i]
            if q.norm() == 0:
                continue
            Le = (self.nodes[b] - self.nodes[a]).norm()
            ql = (q.dot(R[0]), q.dot(R[1]), q.dot(R[2]))
            self.qe[e] = ql
            fl = self._fixed_end(ql, Le)
            fg = self._to_global(R, fl)
            for k in range(6):
                self.F[6 * a + k] += fg[k]
                self.F[6 * b + k] += fg[6 + k]
        for pt in L.point_loads:
            P = v3(pt["at"])
            k = min(range(nn), key=lambda n: (self.nodes[n] - P).norm())
            for d in range(3):
                self.F[6 * k + d] += pt["force_N"][d]
        if L.side_push_pct:
            s = v3(L.side_dir).unit()
            for k in range(nn):
                fz = -self.F[6 * k + 2]
                for d in range(3):
                    self.F[6 * k + d] += s[d] * fz * L.side_push_pct / 100
        # supports
        self.fixed = set()
        if L.supports == "auto":
            zmin = min(p.z for p in self.nodes)
            base = [k for k, p in enumerate(self.nodes) if p.z <= zmin + sol.frame.settings.tol_mm]
            dofs = range(6) if L.support_type == "fixed" else range(3)
            for k in base:
                self.fixed |= {6 * k + d for d in dofs}
            self.support_nodes = base
        else:
            self.support_nodes = []
            for c in L.custom_supports:
                P = v3(c["at"])
                k = min(range(nn), key=lambda n: (self.nodes[n] - P).norm())
                if (self.nodes[k] - P).norm() > 25:
                    self.errors.append(f"support at {tuple(round(x, 1) for x in P)} mm is not at a member end or joint")
                t = c.get("type", "fixed")
                dofs = range(6) if t == "fixed" else range(3) if t == "pinned" else t
                self.fixed |= {6 * k + d for d in dofs}
                self.support_nodes.append(k)
        if not self.fixed:
            self.errors.append("there are no supports")

    def _density(self, i):
        from .frame import DENSITY
        return DENSITY.get(self.sol.geo[i].m.material, 7.85)

    @staticmethod
    def _fixed_end(ql, L):
        qx, qy, qz = ql
        f = [0.0] * 12
        f[0] = f[6] = qx * L / 2
        f[1] = f[7] = qy * L / 2
        f[5], f[11] = qy * L * L / 12, -qy * L * L / 12
        f[2] = f[8] = qz * L / 2
        f[4], f[10] = -qz * L * L / 12, qz * L * L / 12
        return f

    @staticmethod
    def _to_global(R, fl):
        out = [0.0] * 12
        for b in range(4):
            for c in range(3):
                out[3 * b + c] = sum(R[r][c] * fl[3 * b + r] for r in range(3))
        return out

    def _global_k(self, geometric=False, axial=None):
        K = {}
        for e, (i, a, b, R, sp) in enumerate(self.elems):
            m = self._mat(i)
            Le = (self.nodes[b] - self.nodes[a]).norm()
            kl = self._k_local(m["E"], m["G"], sp, Le, axial[e] if geometric else 0.0, geometric)
            T = self._rot(R)
            # Kg = T^T k T
            kt = [[sum(kl[r][x] * T[x][c] for x in range(12) if T[x][c]) for c in range(12)] for r in range(12)]
            kg = [[sum(T[x][r] * kt[x][c] for x in range(12) if T[x][r]) for c in range(12)] for r in range(12)]
            dof = [6 * a + d for d in range(6)] + [6 * b + d for d in range(6)]
            for r in range(12):
                for c in range(12):
                    if kg[r][c]:
                        K[dof[r], dof[c]] = K.get((dof[r], dof[c]), 0.0) + kg[r][c]
        return K

    # -- solve ------------------------------------------------------------
    def _solve(self):
        if self.errors:
            return
        nn = len(self.nodes)
        free = [d for d in range(6 * nn) if d not in self.fixed]
        order = self._rcm(free)
        self.pos = {d: k for k, d in enumerate(order)}
        K = self._global_k()
        self.K = K
        self.chol = _Band(len(order), K, self.pos)
        if not self.chol.factor():
            self.errors.append("the frame can move or spin freely: add supports, or check that the members "
                               "actually meet")
            return
        rhs = [self.F[d] for d in order]
        x = self.chol.solve(rhs)
        self.U = [0.0] * (6 * nn)
        for d, v in zip(order, x):
            self.U[d] = v
        self.R = {}
        for d in self.fixed:
            self.R[d] = sum(K.get((d, c), 0.0) * self.U[c] for c in range(6 * nn)) - self.F[d]
        self.elem_forces = [self._elem_force(e) for e in range(len(self.elems))]
        self.alpha_cr = self._buckling(order)
        a = self.alpha_cr
        self.amplify = 1.0 if a >= 10 else (1 / (1 - 1 / a) if a > 3 else math.nan)
        self.members = self._results()

    def _rcm(self, free):
        """Reverse Cuthill-McKee on the nodes, then the free directions of each node."""
        nn = len(self.nodes)
        adj = {k: set() for k in range(nn)}
        for _, a, b, _, _ in self.elems:
            adj[a].add(b); adj[b].add(a)
        seen, out = set(), []
        for s in sorted(range(nn), key=lambda k: len(adj[k])):
            if s in seen:
                continue
            q = [s]; seen.add(s)
            while q:
                k = q.pop(0); out.append(k)
                for m in sorted(adj[k] - seen, key=lambda x: len(adj[x])):
                    seen.add(m); q.append(m)
        out.reverse()
        fs = set(free)
        return [6 * k + d for k in out for d in range(6) if 6 * k + d in fs]

    def _elem_force(self, e):
        i, a, b, R, sp = self.elems[e]
        m = self._mat(i)
        Le = (self.nodes[b] - self.nodes[a]).norm()
        ug = self.U[6 * a:6 * a + 6] + self.U[6 * b:6 * b + 6]
        ul = [sum(R[r][c] * ug[3 * blk + c] for c in range(3)) for blk in range(4) for r in range(3)]
        kl = self._k_local(m["E"], m["G"], sp, Le)
        f = [sum(kl[r][c] * ul[c] for c in range(12)) for r in range(12)]
        if e in self.qe:
            fe = self._fixed_end(self.qe[e], Le)
            f = [x - y for x, y in zip(f, fe)]
        return f, Le

    def _buckling(self, order):
        """Smallest positive alpha with (K + alpha Kg) x = 0, by shifted power iteration."""
        axial = [-f[0] for f, _ in self.elem_forces]        # + tension (end 1 force is -N)
        if max(-n for n in axial) <= 1e-9:
            return math.inf
        Kg = self._global_k(True, axial)
        n = len(order)
        Gm = {}
        for (r, c), v in Kg.items():
            if r in self.pos and c in self.pos:
                Gm.setdefault(self.pos[r], []).append((self.pos[c], -v))     # G = -Kg: compression is +

        def gmul(x):
            y = [0.0] * n
            for r, row in Gm.items():
                y[r] = sum(v * x[c] for c, v in row)
            return y

        def kmul(x):
            return self.chol.mul(x)

        def power(shift):
            x = [math.sin(1.3 * k + 0.7) + 1.1 for k in range(n)]
            mu = 0.0
            for it in range(400):
                y = self.chol.solve(gmul(x))
                if shift:
                    y = [a - shift * b for a, b in zip(y, x)]
                nrm = math.sqrt(sum(v * v for v in y)) or 1.0
                x = [v / nrm for v in y]
                gx, kx = gmul(x), kmul(x)
                new = sum(a * b for a, b in zip(x, gx)) / sum(a * b for a, b in zip(x, kx))
                if it > 5 and abs(new - mu) <= 1e-7 * abs(new):
                    return new
                mu = new
            return mu
        mu = power(0.0)
        if mu < 0:
            mu = power(mu)
        return 1 / mu if mu > 1e-12 else math.inf

    def _results(self):
        out = {}
        sol = self.sol
        amp = self.amplify if self.amplify == self.amplify else 1.0
        sf = self.loads.safety_factor
        for i in sol.order:
            g = sol.geo[i]
            m = self._mat(i)
            r = MemberResult(i, fy=m["Fy"])
            for e in self.member_elems[i]:
                f, Le = self.elem_forces[e]
                q = self.qe.get(e, (0, 0, 0))
                sp = self.elems[e][4]
                # end 1 forces act on the element; internal force at x: N(x) = -f0 - qx x
                for x in (0.0, Le / 2, Le):
                    N = -f[0] - q[0] * x
                    T = -f[3]
                    Vy, Vz = f[1], f[2]
                    Mz = -f[5] + Vy * x + q[1] * x * x / 2
                    My = -f[4] - Vz * x - q[2] * x * x / 2
                    N, T, Mz, My = N * amp, T * amp, Mz * amp, My * amp
                    if sp.round:
                        sig = abs(N) / sp.A + math.hypot(My, Mz) / sp.Sy
                    else:
                        sig = abs(N) / sp.A + abs(My) / sp.Sy + abs(Mz) / sp.Sz
                    tau = abs(T) * sp.torsion_c
                    vm = math.sqrt(sig * sig + 3 * tau * tau)
                    if abs(N) > abs(r.N):
                        r.N, r.N_signed = abs(N), N
                    r.M = max(r.M, math.hypot(My, Mz))
                    r.T = max(r.T, abs(T))
                    r.stress = max(r.stress, vm)
            r.util = r.stress * sf / r.fy
            # sag: displacement of the member's nodes off the line joining its end nodes
            ids = [self.elems[e][1] for e in self.member_elems[i]] + [self.elems[self.member_elems[i][-1]][2]]
            ua, ub = self._disp(ids[0]), self._disp(ids[-1])
            for k, nid in enumerate(ids):
                t = k / (len(ids) - 1)
                d = self._disp(nid) - (ua + (ub - ua) * t)
                r.sag_mm = max(r.sag_mm, (d - g.d * d.dot(g.d)).norm())
            r.span_ratio = g.length / r.sag_mm if r.sag_mm > 1e-9 else math.inf
            out[i] = r
        return out

    def _disp(self, k):
        return V3(*self.U[6 * k:6 * k + 3])

    # -- summary ----------------------------------------------------------
    @property
    def max_disp(self):
        k = max(range(len(self.nodes)), key=lambda n: self._disp(n).norm())
        return self._disp(k).norm(), self.nodes[k]

    @property
    def passed(self):
        return not self.errors and self.alpha_cr >= 3 and all(r.util <= 1 for r in self.members.values())

    def total_load(self):
        return [sum(self.F[6 * k + d] for k in range(len(self.nodes))) for d in range(3)]

    def total_reaction(self):
        out = [0.0, 0.0, 0.0]
        for d, v in self.R.items():
            if d % 6 < 3:
                out[d % 6] += v
        return out


class _Band:
    """Banded Cholesky for a symmetric positive definite matrix."""

    def __init__(self, n, K, pos):
        self.n = n
        self.bw = 0
        rows = [dict() for _ in range(n)]
        for (r, c), v in K.items():
            if r in pos and c in pos:
                a, b = pos[r], pos[c]
                if b <= a:
                    rows[a][b] = rows[a].get(b, 0.0) + v
                    self.bw = max(self.bw, a - b)
        self.rows = rows
        self.full = {}
        for (r, c), v in K.items():
            if r in pos and c in pos:
                self.full.setdefault(pos[r], []).append((pos[c], v))

    def factor(self):
        n, bw = self.n, self.bw
        L = [[0.0] * (bw + 1) for _ in range(n)]          # L[i][k] = L(i, i - bw + k)
        for i in range(n):
            for j0, v in self.rows[i].items():
                L[i][j0 - i + bw] = v
        scale = max((abs(L[i][bw]) for i in range(n)), default=1.0) or 1.0
        for i in range(n):
            lo = max(0, i - bw)
            Li = L[i]
            for j in range(lo, i + 1):
                Lj = L[j]
                s = Li[j - i + bw]
                kmin = max(lo, j - bw)
                for k in range(kmin, j):
                    s -= Li[k - i + bw] * Lj[k - j + bw]
                if j == i:
                    if s <= 1e-10 * scale:
                        return False
                    Li[bw] = math.sqrt(s)
                else:
                    Li[j - i + bw] = s / Lj[bw]
        self.L = L
        return True

    def solve(self, b):
        n, bw, L = self.n, self.bw, self.L
        y = list(b)
        for i in range(n):
            s = y[i]
            for k in range(max(0, i - bw), i):
                s -= L[i][k - i + bw] * y[k]
            y[i] = s / L[i][bw]
        for i in range(n - 1, -1, -1):
            s = y[i]
            for k in range(i + 1, min(n, i + bw + 1)):
                s -= L[k][i - k + bw] * y[k]
            y[i] = s / L[i][bw]
        return y

    def mul(self, x):
        y = [0.0] * self.n
        for r, row in self.full.items():
            y[r] = sum(v * x[c] for c, v in row)
        return y


def run(sol, loads):
    return Check(sol, loads)
