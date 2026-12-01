"""Auto cage without Fusion: scan file -> cage -> shop files.  Shared by the command line and
the standalone app, so both produce exactly what the Fusion add-in does."""
import json
import os

from .cagegen import CageOptions, generate, PURPOSES, LEVELS
from .dies import DieLibrary
from .project import solve
from .rules.packs import get_pack
from .rules.roles import sample_cl
from .tube import TubeGeometry
from . import scanio

LB_PER_KG = 2.2046226218


def lib_path():
    """Same die library file as the Fusion add-in, so dies are shared."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TubeFab", "dies.json")


def load_lib(path=None):
    p = path or lib_path()
    if os.path.exists(p):
        return DieLibrary.load(p)
    lib = DieLibrary()
    try:
        lib.save(p)
    except OSError:
        pass
    return lib


def load_scan(path, unit="auto"):
    """Returns (points in mm, info dict)."""
    raw = scanio.read_points(path)
    guessed, longest = scanio.guess_units(raw)
    u = guessed if unit in (None, "", "auto") else unit
    pts = scanio.to_mm(raw, u)
    lo, hi = scanio.bbox(pts)
    return pts, {"file": os.path.basename(path), "points": len(pts), "unit": u, "unit_guess": guessed,
                 "bbox_mm": [list(lo), list(hi)],
                 "size_mm": [hi[i] - lo[i] for i in range(3)]}


def resolve_axes(d, pts=None):
    """(up, forward) unit vectors in scan coordinates from a dict:
    up = "+Z".."-X" | [x, y, z] | "auto" (auto orient: level to the floor, front guessed);
    forward = "+Y".. | [x, y, z] | "auto" (longest horizontal extent, or auto orient's guess)."""
    u = d.get("up") or "+Z"
    f = d.get("forward") or "auto"
    if u == "auto":
        if not pts:
            raise ValueError("auto orient needs the scan")
        up, fwd, _ = scanio.auto_orient(pts)
        if f != "auto":
            fwd = scanio.AXES[f] if isinstance(f, str) else tuple(float(c) for c in f)
        return scanio.orthonormal(up, fwd)
    up = scanio.AXES[u] if isinstance(u, str) else tuple(float(c) for c in u)
    if f == "auto":
        if pts:
            nearest = max(scanio.AXES, key=lambda k: sum(a * b for a, b in zip(scanio.AXES[k], up)))
            fwd = scanio.AXES[scanio.auto_forward(pts, scanio.AXES[nearest])]
        else:
            fwd = (0.0, 1.0, 0.0)
    else:
        fwd = scanio.AXES[f] if isinstance(f, str) else tuple(float(c) for c in f)
    up = scanio._unit(up)
    if abs(sum(a * b for a, b in zip(up, scanio._unit(fwd)))) > 0.5:
        raise ValueError("forward must be roughly horizontal (not along the up direction)")
    return scanio.orthonormal(up, fwd)


def options(d, pts=None):
    """CageOptions from a plain dict (JSON from the app or CLI flags).
    Keys: pack, level, weight, weight_unit (lb|kg), gap_mm, up (+Z.. | [x,y,z] | auto),
    forward (+Y.. | [x,y,z] | auto),
    driver_side, main_point [x,y,z] | station_mm (along forward from the scan's rear),
    helmet [x,y,z], shoulder [x,y,z], seats, material, structural, stock (in|mm),
    test_mass_kg."""
    up, fwd = resolve_axes(d, pts)
    w = d.get("weight")
    wl = None
    if w not in (None, "", 0):
        wl = float(w) * (LB_PER_KG if (d.get("weight_unit") or "lb") == "kg" else 1.0)
    mp = d.get("main_point")
    if mp is None and d.get("station_mm") not in (None, "") and pts:
        mp = station_point(pts, up, fwd, float(d["station_mm"]))
    mat = d.get("material")
    return CageOptions(
        pack=d.get("pack") or "fia-253-8-2020",
        level=d.get("level") or "cage",
        weight_lb=wl,
        gap_mm=float(d.get("gap_mm", 12.7)),
        up=up, forward=fwd,
        driver_side=d.get("driver_side") or "left",
        main_point=tuple(mp) if mp else None,
        helmets=[tuple(d["helmet"])] if d.get("helmet") else [],
        shoulder_point=tuple(d["shoulder"]) if d.get("shoulder") else None,
        seats=int(d.get("seats") or 1),
        material=None if not mat or str(mat).lower().startswith("auto") else mat,
        structural=bool(d.get("structural", True)),
        stock="mm" if str(d.get("stock", "in")).startswith("m") else "in",
        test_mass_kg=float(d["test_mass_kg"]) if d.get("test_mass_kg") else None)


def frame_info(pts, up, fwd):
    """Rear-most station along forward, centre, top - where the station arrow starts."""
    side = (up[1] * fwd[2] - up[2] * fwd[1], up[2] * fwd[0] - up[0] * fwd[2], up[0] * fwd[1] - up[1] * fwd[0])
    sample = pts[:: max(1, len(pts) // 20000)]
    pr = lambda p, d: p[0] * d[0] + p[1] * d[1] + p[2] * d[2]
    fv = [pr(p, fwd) for p in sample]
    sv = [pr(p, side) for p in sample]
    hv = [pr(p, up) for p in sample]
    return {"f0": min(fv), "f1": max(fv), "s_mid": (min(sv) + max(sv)) / 2, "h1": max(hv),
            "h0": min(hv), "side": side, "width": max(sv) - min(sv)}


def station_point(pts, up, fwd, station_mm):
    fi = frame_info(pts, up, fwd)
    f = fi["f0"] + station_mm
    s, h = fi["s_mid"], fi["h1"]
    return tuple(fwd[i] * f + fi["side"][i] * s + up[i] * h for i in range(3))


def run(pts, opts, lib=None):
    return generate(pts, lib or load_lib(), opts)


def tube_lines(res, lib, step=15.0):
    """Centrelines for display: [{id, role, od, pts, gap}]."""
    out = []
    for t in res.tubes:
        g = TubeGeometry(t, lib)
        out.append({"id": t.id, "role": getattr(t, "role", ""), "od": t.od_mm,
                    "wall": t.wall_mm, "gap": res.clearance.get(t.id),
                    "pts": [[round(c, 1) for c in p] for p in sample_cl(g, step)]})
    return out


def export(res, lib, out_dir, job_name=None, gcode=True, scan_info=None):
    """Everything the Fusion export writes, plus the auto-cage report and a tube STL."""
    proj = res.project(lib)
    if job_name:
        proj.settings.job_name = job_name
    sol = solve(proj)
    from .exporter import export_all, _safe
    files = export_all(sol, out_dir, write_gcode=gcode)
    job = _safe(proj.settings.job_name)
    p = os.path.join(out_dir, f"{job}_autocage_report.txt")
    with open(p, "w", encoding="utf-8") as f:
        if scan_info:
            f.write(f"Scan: {scan_info.get('file')}  ({scan_info.get('points'):,} points, units "
                    f"{scan_info.get('unit')})\n")
        f.write(res.summary() + "\n")
    files["autocage_report"] = p
    tris = []
    for line in tube_lines(res, lib, 8.0):
        tris += scanio.tube_mesh(line["pts"], line["od"] / 2.0, 20)
    p = os.path.join(out_dir, f"{job}_tubes.stl")
    scanio.write_stl(p, tris, "TubeFab auto cage (mm)")
    files["tubes_stl"] = p
    return files


def purposes():
    return [{"id": k, "label": v, "confidence": get_pack(k).get("confidence", "")}
            for k, v in PURPOSES.items()]


def levels():
    return list(LEVELS)


def to_jsonable(res, lib):
    r = res.report
    s = res.structure
    return {
        "summary": res.summary(),
        "tubes": tube_lines(res, lib),
        "verdict": r.verdict if r else None,
        "compliance_pct": round(r.compliance_pct, 1) if r else None,
        "score": r.score if r else None,
        "counts": ({k: sum(1 for c in r.checks if c.status == k)
                    for k in ("PASS", "FAIL", "WARN", "CHECK", "INFO", "NA")} if r else {}),
        "fails": [{"title": c.title, "measured": c.measured, "required": c.required}
                  for c in (r.checks if r else []) if c.status == "FAIL"],
        "ghosts": [{"label": g["label"], "pts": [list(g["p0"]), list(g["p1"])]}
                   for g in (getattr(r, "ghosts", None) or [])],
        "structure_ok": (s.ok if s else None),
        "cases": [{"title": c.title, "ok": c.ok, "deflection_mm": round(c.deflection_mm, 1),
                   "limit_mm": c.limit_mm, "load_N": round(c.load_N)} for c in (s.cases if s else [])],
    }


if __name__ == "__main__":       # quick manual check: python -m tubefab_core.autocage_job scan.stl
    import sys
    pts, info = load_scan(sys.argv[1])
    print(json.dumps(info, indent=1))
