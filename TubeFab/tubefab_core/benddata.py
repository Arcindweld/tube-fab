"""Bend data in and out: tubes from XYZ apex points or LRA / YBC rows, and the
matching CSV exports.

Conventions (same as bending.py, so an export reads back as the same tube)
------------------------------------------------------------------------
* L (Y) straight before the bend, tangent to tangent.  Incremental, not cumulative.
* R (B) rotation before the bend, degrees.  Positive = right-handed about the
  END A -> END B direction.  Bend 1 is the datum.  ``flip_rotation`` reads
  tables from machines that use the opposite sign.
* A (C) finished bend angle, degrees (not the springback-corrected dial angle).
* The last row is the straight after the last bend: L only (R and A blank or 0).
* LRA tubes start at the origin, run along +X and make bend 1 toward +Y.
* XYZ points are the apex (intersection) points, used exactly where they are.
"""
import csv
import io
import math
import re
from dataclasses import dataclass, field

from .bending import _rotation_list, _wrap180
from .units import MM_PER_IN, inch
from .vec import V3, rotate

U_BEND_DEG = 170.0        # above this a bend is entered as two half bends

_NAMES = {"x": "x", "y": "y", "z": "z", "l": "l", "r": "r", "a": "a", "b": "b", "c": "c",
          "length": "l", "feed": "l", "straight": "l", "dbb": "l", "rotation": "r", "rotate": "r",
          "rot": "r", "pob": "r", "angle": "a", "bend angle": "a", "dob": "a", "bend": "n", "bend no": "n", "clr": "clr", "radius": "clr",
          "tube": "tube", "id": "tube", "name": "tube", "part": "tube",
          "no": "n", "#": "n", "point": "n", "row": "n", "step": "n", "n": "n"}


@dataclass
class ImportedTube:
    name: str
    points: list                      # apex points, mm
    clrs: list = field(default_factory=list)   # CLR per bend from the table (mm) or None
    warnings: list = field(default_factory=list)


def _number(s):
    """'12.5', '12 1/2', '12-1/2"', '1/2', '45 deg' -> float; blank -> None."""
    s = s.strip().strip("'\"").strip()
    s = re.sub(r"(\"|\u2033|in\.?|mm|deg|\u00b0)\s*$", "", s, flags=re.I).strip()
    if s in ("", "-", "\u2013"):
        return None
    m = re.fullmatch(r"([+-]?)(?:(\d+)[ -]+)?(\d+)/(\d+)", s)
    if m:
        if int(m[4]) == 0:
            raise ValueError(f"bad fraction '{s}'")
        v = (int(m[2]) if m[2] else 0) + int(m[3]) / int(m[4])
        return -v if m[1] == "-" else v
    v = float(s)
    if not math.isfinite(v):
        raise ValueError(f"'{s}' is not a finite number")
    return v


def _split(line):
    if ";" in line:                                  # semicolon CSV: a comma is the decimal sign
        return [c.strip().replace(",", ".") for c in line.split(";")]
    if "\t" in line:
        return [c.strip() for c in line.split("\t")]
    if "," in line:
        # skip csv quoting only when the quote is an inch mark, not a wrapper
        return [c.strip() for c in (next(csv.reader(io.StringIO(line)))
                                    if re.search(r'(^|,)\s*"[^"]*"\s*(,|$)', line) else line.split(","))]
    return line.split()


def _header(cells):
    """[(field, unit or None, exact)] when the row is a header, else None.  exact: the
    column is named by the field's own letter (L, R, A, X...), not a synonym."""
    out, hits = [], 0
    for c in cells:
        t = c.strip().lower().strip('"')
        unit = "mm" if re.search(r"(^|[^a-z])mm($|[^a-z])", t) else \
            "in" if re.search(r"(^|[^a-z])(in|inch|inches)($|[^a-z])", t) else None
        base = re.sub(r"[\(\[].*?[\)\]]", "", t)
        base = re.sub(r"[_ ]+(mm|in|inch|inches|deg|degrees)$", "", base.strip()).strip(" ._:")
        f = _NAMES.get(base)
        hits += f is not None
        out.append((f, unit, base == f))
    try:
        numeric = [_number(c) is not None for c in cells]
        if any(numeric):
            return None
    except ValueError:
        pass
    return out if hits >= 2 else None


def _kind_of(fields):
    f = set(fields)
    if {"x", "y", "z"} <= f:
        return "xyz"
    if {"l", "r", "a"} <= f:
        return "lra"
    if {"y", "b", "c"} <= f:
        return "ybc"
    return None


def _blocks(text):
    """Split the text into [(name, header, [(line_no, cells)])]."""
    blocks, cur, header, name = [], [], None, ""

    def close():
        nonlocal cur
        if cur:
            blocks.append((name, header, cur))
        cur = []
    for no, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        if not line.strip(",;\t "):
            close(); name = ""
            continue
        if line.startswith("#") or line.startswith("//"):
            m = re.match(r"(?:#|//)\s*tube\s*[:=]\s*(.+)", line, re.I)
            if m:
                close(); name = m[1].strip(" ,;")
            continue
        cells = _split(line)
        h = _header(cells)
        if h:
            close(); header = h
            continue
        cur.append((no, cells))
    close()
    return blocks


def parse(text, kind="auto", units=None, default_clr_mm=None, flip_rotation=False):
    """Text (CSV, tab, semicolon or space separated) -> [ImportedTube].

    kind: "auto" (needs a header row), "xyz", "lra" or "ybc".
    units: "in" or "mm"; needed unless the header names the unit.
    """
    kind = kind.lower()
    if kind not in ("auto", "xyz", "lra", "ybc"):
        raise ValueError(f"unknown bend data type '{kind}'")
    groups = []                       # (name, kind, rows)
    for name, header, rows in _blocks(text):
        found = _kind_of([f for f, _, _ in header]) if header else None
        k = found if kind == "auto" else kind
        if k is None:
            raise ValueError("Can't tell if these are XYZ points or LRA / YBC rows. Pick the type, "
                             "or add a header row such as X,Y,Z or L,R,A.")
        if header and found and found != k and {found, k} != {"lra", "ybc"}:
            raise ValueError(f"The header is {found.upper()} but {k.upper()} was picked.")
        want = {"xyz": "xyz", "lra": "lra", "ybc": "ybc"}[found if header and found else k]
        if header:
            # a column named by its letter (L, R, A, X...) beats a synonym (Length, Angle...);
            # with an inch and a mm column of the same field, read the mm one
            cols, exact = {}, {}
            for i, (f, u, ex) in enumerate(header):
                if not f:
                    continue
                better = f not in cols or (ex and not exact[f]) or \
                    (ex == exact[f] and u == "mm" and cols[f][1] != "mm")
                if better:
                    cols[f], exact[f] = (i, u), ex
        parsed = {}
        order = []
        for r_i, (no, cells) in enumerate(rows):
            if header:
                get = lambda f: cells[cols[f][0]] if f in cols and cols[f][0] < len(cells) else ""
                unit = lambda f: cols[f][1] if f in cols else None
                trio = [get(f) for f in want]
                tu = [unit(f) for f in want]
                clr, cu = get("clr"), unit("clr")
                tube = get("tube") or name
            else:
                c = list(cells)
                if len(c) >= 4 and _is_index(rows):
                    c = c[1:]
                if len(c) > 4 or (len(c) < 3 and (k == "xyz" or not c)):
                    raise ValueError(f"line {no}: expected 3 columns ({', '.join(want.upper())}), "
                                     f"found {len(c)}")
                c += [""] * (4 - len(c))
                trio, tu, clr, cu, tube = c[:3], [None] * 3, c[3], None, name
            try:
                v = [_number(x) for x in trio]
                rad = _number(clr)
            except ValueError as e:
                raise ValueError(f"line {no}: {e}") from None
            for i in range(3 if k == "xyz" else 1):
                if v[i] is None:
                    raise ValueError(f"line {no}: {want[i].upper()} is blank")
                v[i] *= _scale(tu[i] or units, no)
            if rad is not None:
                rad *= _scale(cu or units, no)
            if tube not in parsed:
                parsed[tube] = []; order.append(tube)
            parsed[tube].append((no, v, rad))
        groups += [(t, k, parsed[t]) for t in order]
    if not groups:
        raise ValueError("No bend data found.")
    out = []
    for name, k, rows in groups:
        if k == "xyz":
            t = ImportedTube(name, [V3(*v) for _, v, _ in rows],
                             [r for _, _, r in rows][1:-1])
            if len(t.points) < 2:
                raise ValueError(f"line {rows[0][0]}: a tube needs at least two points")
        else:
            t = lra_to_points(rows, default_clr_mm, flip_rotation)
            t.name = name
        out.append(t)
    return out


def _is_index(rows):
    try:
        first = [float(c[0]) for _, c in rows]
    except ValueError:
        return False
    return len(first) > 1 and first[0] in (0.0, 1.0) and \
        all(abs(b - a - 1) < 1e-9 for a, b in zip(first, first[1:]))


def _scale(u, no):
    if u not in ("in", "mm"):
        raise ValueError(f"line {no}: the units are not given; pick inches or millimetres")
    return MM_PER_IN if u == "in" else 1.0


def lra_to_points(rows, default_clr_mm=None, flip_rotation=False):
    """rows: [(line_no, [L mm, R deg, A deg], CLR mm or None)] -> ImportedTube."""
    bends, tail, warn = [], None, []
    for i, (no, (L, R, A), clr) in enumerate(rows):
        R, A = R or 0.0, A or 0.0
        if L < -1e-9:
            raise ValueError(f"line {no}: the straight is negative")
        if abs(A) < 1e-9:
            if i != len(rows) - 1:
                raise ValueError(f"line {no}: the bend angle is 0, but only the last row may be a "
                                 "plain straight")
            tail = L
            continue
        if A < 0:                      # a negative bend is the same bend turned 180
            A, R = -A, R + 180.0
        if A > 180.0:
            raise ValueError(f"line {no}: bend angle {A:g} is over 180 deg")
        c = clr or default_clr_mm
        if not c or c <= 0:
            raise ValueError(f"line {no}: no bend radius; pick a die or add a CLR column")
        R = -R if flip_rotation else R
        if A > U_BEND_DEG:
            warn.append(f"line {no}: {A:g} deg bend entered as two {A / 2:g} deg bends")
            bends += [(L, R, A / 2, c), (0.0, 0.0, A / 2, c)]
        else:
            bends.append((L, R, A, c))
    if tail is None:
        raise ValueError(f"line {rows[-1][0]}: the last row has a bend; add a final row with the "
                         "straight after it")
    p, d, inside = V3(0, 0, 0), V3(1, 0, 0), V3(0, 1, 0)
    pts, prev_t = [p], 0.0
    for i, (L, R, A, c) in enumerate(bends):
        th = math.radians(A)
        T = c * math.tan(th / 2)
        p = p + d * (prev_t + L + T)
        pts.append(p)
        if i:
            inside = rotate(inside, d, math.radians(R))
        n = d.cross(inside).unit()
        d, inside = rotate(d, n, th).unit(), rotate(inside, n, th).unit()
        prev_t = T
    pts.append(p + d * (prev_t + tail))
    return ImportedTube("", pts, [b[3] for b in bends], warn)


def pick_die(lib, od_mm, clr_mm, tol=0.05):
    """The library die for this OD with the closest radius."""
    c = lib.for_od(od_mm, tol)
    if not c:
        raise ValueError(f"No die for {inch(od_mm):.3f} in ({od_mm:.1f} mm) OD. Add it in the Die Library.")
    return min(c, key=lambda d: abs(d.clr_mm - (clr_mm or d.clr_mm)))


def radius_warnings(imp, die, tol_mm=0.5):
    bad = sorted({round(c, 2) for c in imp.clrs if c and abs(c - die.clr_mm) > tol_mm})
    return [f"{imp.name or 'tube'}: the table gives a {inch(c):.3f} in ({c:.1f} mm) CLR, the die is "
            f"{inch(die.clr_mm):.3f} in ({die.clr_mm:.1f} mm). The corner points are kept, so the "
            "straights change." for c in bad]


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------

def lra_rows(geom):
    """[(L mm, R deg, A deg, CLR mm)] END A -> END B, finished shape on the
    centreline ends, plus the final straight (L, 0, 0, None)."""
    b = geom.bends
    rots = _rotation_list([x.inside_in for x in b], [x.inside_out for x in b],
                          [None] + [geom.straights[i].d for i in range(1, len(b))]) if b else []
    rows = [(geom.straights[i].length, _wrap180(rots[i]), math.degrees(x.angle), x.radius)
            for i, x in enumerate(b)]
    return rows + [(geom.straights[-1].length, 0.0, 0.0, None)]


def lra_csv(sol):
    out = ["# TubeFab bend data, END A to END B. L = straight tangent to tangent on the centreline ends "
           "(not the saw length); R + = right-handed about A to B; A = finished angle, no springback.",
           "Tube,L_in,L_mm,R_deg,A_deg,CLR_in,CLR_mm"]
    for tid in sol.order:
        for L, R, A, c in lra_rows(sol.geoms[tid]):
            out.append(f"{_q(tid)},{inch(L):.4f},{L:.4f},{R:.4f},{A:.4f}," +
                       (f"{inch(c):.4f},{c:.4f}" if c else ","))
    return "\n".join(out) + "\n"


def xyz_csv(sol):
    out = ["# TubeFab centreline apex points in model coordinates, END A to END B.",
           "Tube,X_in,Y_in,Z_in,X_mm,Y_mm,Z_mm"]
    for tid in sol.order:
        for p in sol.geoms[tid].apex:
            out.append(f"{_q(tid)}," + ",".join(f"{inch(v):.4f}" for v in p) + "," +
                       ",".join(f"{v:.4f}" for v in p))
    return "\n".join(out) + "\n"


def _q(s):
    s = str(s)
    if s[:1] in "=+-@":                # keep spreadsheets from running a name as a formula
        s = "'" + s
    return '"' + s.replace('"', '""') + '"' if re.search(r'[",\n]', s) else s
