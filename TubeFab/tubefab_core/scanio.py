"""Scan input/output without Fusion: read point clouds and meshes, write tube meshes.

Readers return a list of (x, y, z) tuples.  Supported:
  * STL  binary and ASCII (mesh vertices)
  * OBJ  ("v x y z" lines)
  * PLY  ASCII, binary_little_endian, binary_big_endian (vertex x, y, z of any numeric type)
  * XYZ / PTS / TXT / CSV / ASC point clouds (first three numbers on each line;
    comma, semicolon, tab or space separated; header / count lines are skipped)

Units: scans carry no units, so `guess_units()` picks the unit that makes the bounding box a
plausible car cabin (mm, cm, m or in).  The caller can always override it.
"""
import math
import os
import struct

MM_PER = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}
EXTS = (".stl", ".obj", ".ply", ".xyz", ".pts", ".txt", ".csv", ".asc")


class ScanError(ValueError):
    pass


# ---------------------------------------------------------------------------
# readers
# ---------------------------------------------------------------------------

def read_points(path, max_points=3_000_000):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".stl":
        pts = _read_stl(path)
    elif ext == ".obj":
        pts = _read_obj(path)
    elif ext == ".ply":
        pts = _read_ply(path)
    elif ext in (".xyz", ".pts", ".txt", ".csv", ".asc"):
        pts = _read_xyz(path)
    else:
        raise ScanError(f"unsupported scan type '{ext}' - use one of {', '.join(EXTS)}")
    if not pts:
        raise ScanError("no points found in the file")
    if len(pts) > max_points:                 # keep it bounded; the generator thins to 10 mm anyway
        step = len(pts) / max_points
        pts = [pts[int(i * step)] for i in range(max_points)]
    return pts


def _read_stl(path):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(84)
        if len(head) == 84:
            n = struct.unpack("<I", head[80:84])[0]
            if 84 + 50 * n == size:             # binary (the size test also catches "solid" headers)
                data = f.read()
                pts = []
                for i in range(n):
                    o = i * 50 + 12
                    v = struct.unpack_from("<9f", data, o)
                    pts.append((v[0], v[1], v[2]))
                    pts.append((v[3], v[4], v[5]))
                    pts.append((v[6], v[7], v[8]))
                return _dedupe_exact(pts)
    pts = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s.startswith("vertex"):
                a = s.split()
                pts.append((float(a[1]), float(a[2]), float(a[3])))
    if not pts:
        raise ScanError("STL has no triangles (or is damaged)")
    return _dedupe_exact(pts)


def _dedupe_exact(pts):
    """Shared triangle corners repeat in STL; drop exact repeats (order kept)."""
    seen = set()
    out = []
    for p in pts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _read_obj(path):
    pts = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                a = line.split()
                pts.append((float(a[1]), float(a[2]), float(a[3])))
    return pts


_PLY_T = {"char": "b", "int8": "b", "uchar": "B", "uint8": "B", "short": "h", "int16": "h",
          "ushort": "H", "uint16": "H", "int": "i", "int32": "i", "uint": "I", "uint32": "I",
          "float": "f", "float32": "f", "double": "d", "float64": "d"}


def _read_ply(path):
    with open(path, "rb") as f:
        if f.readline().strip() != b"ply":
            raise ScanError("not a PLY file")
        fmt = None
        elements = []                       # [name, count, [(type, name) | ("list", ct, it, name)]]
        while True:
            line = f.readline()
            if not line:
                raise ScanError("PLY header has no end_header")
            a = line.decode("ascii", "replace").split()
            if not a or a[0] in ("comment", "obj_info"):
                continue
            if a[0] == "format":
                fmt = a[1]
            elif a[0] == "element":
                elements.append([a[1], int(a[2]), []])
            elif a[0] == "property":
                if a[1] == "list":
                    elements[-1][2].append(("list", a[2], a[3], a[4]))
                else:
                    elements[-1][2].append((a[1], a[2]))
            elif a[0] == "end_header":
                break
        pts = []
        if fmt == "ascii":
            for name, count, props in elements:
                for _ in range(count):
                    vals = f.readline().split()
                    if name == "vertex":
                        names = [p[-1] for p in props]
                        ix, iy, iz = names.index("x"), names.index("y"), names.index("z")
                        pts.append((float(vals[ix]), float(vals[iy]), float(vals[iz])))
                if name == "vertex":
                    return pts
            return pts
        end = "<" if fmt == "binary_little_endian" else ">"
        if fmt not in ("binary_little_endian", "binary_big_endian"):
            raise ScanError(f"unsupported PLY format '{fmt}'")
        for name, count, props in elements:
            if name == "vertex":
                if any(p[0] == "list" for p in props):
                    raise ScanError("PLY vertex element with list properties is not supported")
                st = struct.Struct(end + "".join(_PLY_T[p[0]] for p in props))
                names = [p[1] for p in props]
                ix, iy, iz = names.index("x"), names.index("y"), names.index("z")
                data = f.read(st.size * count)
                for i in range(count):
                    v = st.unpack_from(data, i * st.size)
                    pts.append((float(v[ix]), float(v[iy]), float(v[iz])))
                return pts
            # skip a non-vertex element that comes first
            for _ in range(count):
                for p in props:
                    if p[0] == "list":
                        ct = struct.Struct(end + _PLY_T[p[1]])
                        n = ct.unpack(f.read(ct.size))[0]
                        f.read(struct.calcsize(end + _PLY_T[p[2]]) * n)
                    else:
                        f.read(struct.calcsize(end + _PLY_T[p[0]]))
        return pts


def _read_xyz(path):
    pts = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.replace(",", " ").replace(";", " ").replace("\t", " ").split()
            if len(s) < 3:
                continue
            try:
                pts.append((float(s[0]), float(s[1]), float(s[2])))
            except ValueError:
                continue                    # header line
    return pts


# ---------------------------------------------------------------------------
# units and orientation
# ---------------------------------------------------------------------------

def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def guess_units(pts):
    """The unit that makes the longest side of the scan closest to a cabin / car length
    (target ~2.5 m, plausible 0.8-7 m).  Returns (unit, longest side in mm)."""
    lo, hi = bbox(pts[:: max(1, len(pts) // 50000)])
    ext = max(hi[i] - lo[i] for i in range(3))
    best, err = "mm", 1e9
    for u in ("mm", "cm", "m", "in"):
        L = ext * MM_PER[u]
        if 800.0 <= L <= 7000.0:
            e = abs(math.log(L / 2500.0))
            if e < err:
                best, err = u, e
    return best, ext * MM_PER[best]


def to_mm(pts, unit):
    s = MM_PER[unit]
    if s == 1.0:
        return pts
    return [(p[0] * s, p[1] * s, p[2] * s) for p in pts]


AXES = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0),
        "+Z": (0, 0, 1), "-Z": (0, 0, -1)}


def auto_forward(pts, up):
    """Longest horizontal extent of the scan = the car's length (positive axis)."""
    best, name = -1.0, "+Y"
    sample = pts[:: max(1, len(pts) // 20000)]
    for k, a in AXES.items():
        if k.startswith("-") or abs(sum(x * y for x, y in zip(a, up))) > 0.5:
            continue
        vals = [p[0] * a[0] + p[1] * a[1] + p[2] * a[2] for p in sample]
        ext = max(vals) - min(vals) if vals else 0.0
        if ext > best:
            best, name = ext, k
    return name


def thin(pts, n):
    """At most n points, evenly picked (for display)."""
    if len(pts) <= n:
        return list(pts)
    step = len(pts) / n
    return [pts[int(i * step)] for i in range(n)]


# ---------------------------------------------------------------------------
# tube meshes (display and STL export)
# ---------------------------------------------------------------------------

def tube_mesh(cl, radius, sides=16):
    """Closed-ish tube surface around a centreline polyline.  Rotation-minimising frames, so
    the surface does not twist through bends.  Returns flat triangle list [(p0, p1, p2), ...]."""
    cl = [tuple(p) for p in cl]
    if len(cl) < 2:
        return []
    def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
    def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
    def mul(a, s): return (a[0] * s, a[1] * s, a[2] * s)
    def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    def crs(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    def unit(a):
        n = math.sqrt(dot(a, a)) or 1.0
        return (a[0] / n, a[1] / n, a[2] / n)
    pts = [cl[0]]
    for p in cl[1:]:
        if dot(sub(p, pts[-1]), sub(p, pts[-1])) > 1e-6:
            pts.append(p)
    if len(pts) < 2:
        return []
    tans = []
    for i in range(len(pts)):
        a = pts[max(0, i - 1)]
        b = pts[min(len(pts) - 1, i + 1)]
        tans.append(unit(sub(b, a)))
    t0 = tans[0]
    ref = (0, 0, 1) if abs(t0[2]) < 0.9 else (1, 0, 0)
    n = unit(crs(t0, ref))
    rings = []
    for i, p in enumerate(pts):
        if i:
            t = tans[i]
            n = unit(sub(n, mul(t, dot(n, t))))          # project the previous normal (RMF approx.)
        b = crs(tans[i], n)
        rings.append([add(p, add(mul(n, radius * math.cos(2 * math.pi * k / sides)),
                                 mul(b, radius * math.sin(2 * math.pi * k / sides))))
                      for k in range(sides)])
    tris = []
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        for k in range(sides):
            k2 = (k + 1) % sides
            tris.append((r0[k], r1[k], r1[k2]))
            tris.append((r0[k], r1[k2], r0[k2]))
    for ring, p, flip in ((rings[0], pts[0], True), (rings[-1], pts[-1], False)):   # end caps
        for k in range(sides):
            k2 = (k + 1) % sides
            tris.append((p, ring[k2], ring[k]) if flip else (p, ring[k], ring[k2]))
    return tris


def write_stl(path, tris, name="TubeFab"):
    """Binary STL, millimetres."""
    with open(path, "wb") as f:
        f.write(name.encode("ascii", "replace")[:80].ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            nx, ny, nz = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            f.write(struct.pack("<12fH", nx / ln, ny / ln, nz / ln, *a, *b, *c, 0))
