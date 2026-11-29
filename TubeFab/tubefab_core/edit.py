"""Editing helpers: mirrored twins, closed hoops, points along a tube
(including around bends), hosted brace ends, crossing-member splits,
tip relief, and centreline extraction from imported straight segments.
"""
import math

from .vec import V3, v3, rotate
from .tube import Tube, TubeGeometry, close_loop  # noqa: F401 (re-export)

PLANES = {"YZ": V3(1, 0, 0), "XZ": V3(0, 1, 0), "XY": V3(0, 0, 1)}


# ---------------------------------------------------------------------------
# mirror / loops
# ---------------------------------------------------------------------------

def mirror_point(p, plane="XZ", origin=(0, 0, 0)):
    n = PLANES[plane] if isinstance(plane, str) else v3(plane).unit()
    p = v3(p); o = v3(origin)
    return p - n * (2 * (p - o).dot(n))


def mirror_tube(t, new_id, plane="XZ", origin=(0, 0, 0)):
    """Linked mirror twin: same size/dies, mirrored points, records its source."""
    return Tube(new_id, [mirror_point(p, plane, origin) for p in t.points], t.od_mm, t.wall_mm,
                list(t.die_ids), t.material, (t.name + " (mirror)").strip(),
                mirror_of=f"{t.id}|{plane}|{','.join(str(c) for c in origin)}")


def refresh_mirror(src, twin):
    """Rebuild a twin's points from its source (Update assembly)."""
    _, plane, o = twin.mirror_of.split("|")
    origin = tuple(float(c) for c in o.split(","))
    twin.points = [mirror_point(p, plane, origin) for p in src.points]
    twin.od_mm, twin.wall_mm, twin.die_ids = src.od_mm, src.wall_mm, list(src.die_ids)
    return twin


# ---------------------------------------------------------------------------
# positions along a tube
# ---------------------------------------------------------------------------

def point_at_cl(geom, s):
    """Centreline point and tangent at centreline distance s from END A
    (works through bends).  Clamped to the tube."""
    s = max(0.0, min(s, geom.cl_length))
    for j, st in enumerate(geom.straights):
        if s <= st.cl_start + st.length + 1e-9:
            t = s - st.cl_start
            return st.p0 + st.d * t, st.d
        if j < len(geom.bends):
            b = geom.bends[j]
            if s <= b.cl_start + b.arc_cl + 1e-9:
                phi = (s - b.cl_start) / b.radius
                p = b.center + rotate(b.t_start - b.center, b.normal, phi)
                return p, rotate(b.d_in, b.normal, phi)
    st = geom.straights[-1]
    return st.p1, st.d


def place_offset(ref, dx=0.0, dy=0.0, dz=0.0, mirror=None):
    """Measured point placement: offsets from a reference (+ optional mirror)."""
    p = v3(ref) + V3(dx, dy, dz)
    return [p] + ([mirror_point(p, mirror)] if mirror else [])


def place_on_tube(geom, dist, from_end="A"):
    """Point on a tube's centreline, `dist` from END A or END B (through bends)."""
    s = dist if from_end == "A" else geom.cl_length - dist
    return point_at_cl(geom, s)[0]


def anchors(geom):
    """Snap points: ends, bend tangents, bend midpoints, apexes."""
    out = [("END A", geom.apex[0]), ("END B", geom.apex[-1])]
    for b in geom.bends:
        mid = b.center + rotate(b.t_start - b.center, b.normal, b.angle / 2)
        out += [(f"B{b.index} start", b.t_start), (f"B{b.index} mid", mid),
                (f"B{b.index} end", b.t_end), (f"B{b.index} apex", b.apex)]
    return out


# ---------------------------------------------------------------------------
# hosted brace ends (point connections)
# ---------------------------------------------------------------------------

def host_station(host_geom, p):
    """Centreline distance of the closest point on the host to p."""
    loc = host_geom.locate(v3(p))
    return loc["cl"], loc["dist"]


def resolve_hosted(tube, end, host_geom, station):
    """Move a brace end to `station` along its host's centreline."""
    p, _ = point_at_cl(host_geom, station)
    pts = list(tube.points)
    if end == "A":
        pts[0] = p
    else:
        pts[-1] = p
    tube.points = pts
    return p


def find_host(geoms, p, radius, exclude=()):
    """Nearest tube centreline within `radius` of p: (tube_id, station) or None."""
    best = None
    for tid, g in geoms.items():
        if tid in exclude:
            continue
        loc = g.locate(v3(p))
        if loc["dist"] <= radius and (best is None or loc["dist"] < best[2]):
            best = (tid, loc["cl"], loc["dist"])
    return (best[0], best[1]) if best else None


# ---------------------------------------------------------------------------
# crossing members
# ---------------------------------------------------------------------------

def _seg_closest(p1, q1, p2, q2):
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1.dot(d1), d2.dot(d2), d2.dot(r)
    c, b = d1.dot(r), d1.dot(d2)
    den = a * e - b * b
    s = 0.0 if den < 1e-12 else max(0.0, min(1.0, (b * f - c * e) / den))
    t = (b * s + f) / e if e > 1e-12 else 0.0
    if t < 0:
        t, s = 0.0, max(0.0, min(1.0, -c / a))
    elif t > 1:
        t, s = 1.0, max(0.0, min(1.0, (b - c) / a))
    c1, c2 = p1 + d1 * s, p2 + d2 * t
    return s, t, (c1 - c2).norm(), c1, c2


def split_crossings(tubes, lib, order, tol=0.75, end_margin=1.0):
    """Split later tubes where they cross an earlier tube mid-span.
    Returns (new_tube_list, list of (old_id, [piece ids]))."""
    rank = {tid: i for i, tid in enumerate(order)}
    out, splits = [], []
    geoms = {t.id: TubeGeometry(t, lib) for t in tubes}
    for t in tubes:
        g = geoms[t.id]
        cuts = []
        for h in tubes:
            if h.id == t.id or rank.get(h.id, 0) > rank.get(t.id, 0):
                continue
            hg = geoms[h.id]
            for si, st in enumerate(g.straights):
                for hs in hg.straights:
                    s, u, d, c1, c2 = _seg_closest(st.p0, st.p1, hs.p0, hs.p1)
                    if d > tol:
                        continue
                    L = st.length
                    if s * L < end_margin + g.tube.od_mm or (1 - s) * L < end_margin + g.tube.od_mm:
                        continue      # near an end: a normal cope joint, not a crossing
                    cuts.append((si, s, c2))
        if not cuts:
            out.append(t)
            continue
        # rebuild apex lists split at each crossing point (on the host centreline)
        pieces, cur = [], [g.apex[0]]
        cuts.sort(key=lambda c: (c[0], c[1]))
        ci = 0
        for j in range(len(g.apex) - 1):
            while ci < len(cuts) and cuts[ci][0] == j:
                X = cuts[ci][2]
                cur.append(X)
                pieces.append(cur)
                cur = [X]
                ci += 1
            cur.append(g.apex[j + 1])
        pieces.append(cur)
        ids = []
        for k, pts in enumerate(pieces):
            nid = f"{t.id}{chr(ord('a') + k)}"
            ids.append(nid)
            out.append(Tube(nid, pts, t.od_mm, t.wall_mm, list(t.die_ids), t.material,
                            f"{t.name} piece {k + 1}".strip()))
        splits.append((t.id, ids))
    return out, splits


# ---------------------------------------------------------------------------
# tip relief
# ---------------------------------------------------------------------------

def tip_relief(cut, relief_mm):
    """Trim narrow cope tails: cap the profile `relief_mm` below the long point."""
    if relief_mm <= 0 or not cut.s_fit:
        return cut
    cap = cut.s_long - relief_mm
    cut.s_fit = [min(s, cap) for s in cut.s_fit]
    return cut


# ---------------------------------------------------------------------------
# centreline extraction from imported tubes
# ---------------------------------------------------------------------------

def _line_closest(p1, d1, p2, d2):
    """Closest points of two infinite lines; returns midpoint and gap."""
    r = p1 - p2
    a, b, c = d1.dot(d1), d1.dot(d2), d2.dot(d2)
    d, e = d1.dot(r), d2.dot(r)
    den = a * c - b * b
    if abs(den) < 1e-12:
        return None, float("inf")
    s = (b * e - c * d) / den
    t = (a * e - b * d) / den
    q1, q2 = p1 + d1 * s, p2 + d2 * t
    return (q1 + q2) * 0.5, (q1 - q2).norm()


def apex_from_segments(segments, join_tol=None):
    """Order straight centreline segments of one bent tube and return its
    apex points.  segments: [(p0, p1)] (axis extents of each straight face).
    Consecutive straights are matched by nearest free endpoints; each apex is
    the intersection of the two leg axes.  Returns (points, bend_radii_guess)."""
    segs = [(v3(a), v3(b)) for a, b in segments]
    if not segs:
        raise ValueError("no straight sections found")
    if len(segs) == 1:
        return [segs[0][0], segs[0][1]], []
    # graph by nearest endpoints
    n = len(segs)
    ends = [(i, k) for i in range(n) for k in (0, 1)]
    pairs = []
    for x in range(len(ends)):
        for y in range(x + 1, len(ends)):
            i, ki = ends[x]; j, kj = ends[y]
            if i == j:
                continue
            pairs.append(((segs[i][ki] - segs[j][kj]).norm(), ends[x], ends[y]))
    pairs.sort(key=lambda p: p[0])
    link = {}
    for dist, a, b in pairs:
        if a in link or b in link:
            continue
        if join_tol is not None and dist > join_tol:
            continue
        link[a] = b; link[b] = a
        if len(link) == 2 * (n - 1):
            break
    start = next(((i, k) for (i, k) in ends if (i, k) not in link), (0, 0))
    order = []
    i, k = start
    seen = set()
    while i not in seen:
        seen.add(i)
        a, b = segs[i]
        order.append((a, b) if k == 0 else (b, a))
        other = (i, 1 - k)
        if other not in link:
            break
        i, k = link[other]
    pts = [order[0][0]]
    radii = []
    for (a0, b0), (a1, b1) in zip(order, order[1:]):
        d0, d1 = (b0 - a0).unit(), (b1 - a1).unit()
        X, gap = _line_closest(a0, d0, a1, d1)
        if X is None:
            X = (b0 + a1) * 0.5
        pts.append(X)
        th = math.acos(max(-1.0, min(1.0, d0.dot(d1))))
        T = (X - b0).norm()
        radii.append(T / math.tan(th / 2) if th > 1e-6 else 0.0)
    pts.append(order[-1][1])
    return pts, radii


# ---------------------------------------------------------------------------
# scan references
# ---------------------------------------------------------------------------

def _solve(A, b):
    """Gaussian elimination for small dense systems."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-15:
            raise ValueError("singular fit (points degenerate)")
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


def fit_sphere(points):
    """Least-squares sphere through scan points: (centre V3, radius, rms)."""
    pts = [v3(p) for p in points]
    if len(pts) < 4:
        raise ValueError("need at least 4 points")
    # x^2+y^2+z^2 = 2ax+2by+2cz+d
    ATA = [[0.0] * 4 for _ in range(4)]
    ATb = [0.0] * 4
    for p in pts:
        row = [2 * p.x, 2 * p.y, 2 * p.z, 1.0]
        rhs = p.dot(p)
        for i in range(4):
            ATb[i] += row[i] * rhs
            for j in range(4):
                ATA[i][j] += row[i] * row[j]
    a, b, c, d = _solve(ATA, ATb)
    ctr = V3(a, b, c)
    R = math.sqrt(max(d + ctr.dot(ctr), 0.0))
    rms = math.sqrt(sum(((p - ctr).norm() - R) ** 2 for p in pts) / len(pts))
    return ctr, R, rms


def fit_circle_3d(points):
    """Best-fit plane + circle for a tube-section slice: (centre, radius, normal, rms)."""
    pts = [v3(p) for p in points]
    if len(pts) < 3:
        raise ValueError("need at least 3 points")
    cen = sum(pts, V3()) / len(pts)
    # plane normal by power iteration on the covariance's smallest eigenvector
    C = [[0.0] * 3 for _ in range(3)]
    for p in pts:
        q = p - cen
        for i in range(3):
            for j in range(3):
                C[i][j] += q[i] * q[j]
    tr = C[0][0] + C[1][1] + C[2][2] + 1e-9
    Minv = [[(tr if i == j else 0.0) - C[i][j] for j in range(3)] for i in range(3)]
    n = V3(0.3, 0.5, 0.8)
    for _ in range(200):
        n = V3(*(sum(Minv[i][j] * n[j] for j in range(3)) for i in range(3))).unit()
    u = V3(1, 0, 0) if abs(n.x) < 0.9 else V3(0, 1, 0)
    u = (u - n * u.dot(n)).unit(); w = n.cross(u)
    p2 = [((p - cen).dot(u), (p - cen).dot(w)) for p in pts]
    ATA = [[0.0] * 3 for _ in range(3)]; ATb = [0.0] * 3
    for x, y in p2:
        row = [2 * x, 2 * y, 1.0]; rhs = x * x + y * y
        for i in range(3):
            ATb[i] += row[i] * rhs
            for j in range(3):
                ATA[i][j] += row[i] * row[j]
    a, b, d = _solve(ATA, ATb)
    R = math.sqrt(max(d + a * a + b * b, 0.0))
    ctr = cen + u * a + w * b
    rms = math.sqrt(sum(((p - ctr).norm() - R) ** 2 for p in pts) / len(pts))
    return ctr, R, n, rms
