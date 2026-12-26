"""Write the full fabrication output set for a solved project."""
import os
import re

from . import wraps as W
from .drawing import layout_full_scale, drawings_to_dxf
from .packet import build_packet
from .gcode import PostConfig, stick_program
from .html_guide import build_guide


def _safe(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_") or "job"


def template_drawings(sol):
    u = sol.project.settings.units
    ends, lands = [], []
    for tid in sol.order:
        r = sol.results[tid]
        for c in (r.cut_a, r.cut_b):
            if c.kind != "square":
                ends.append(W.end_band(r, c, u))
        for L_ in r.landings:
            d = W.landing_band(r, L_, u)
            if d:
                lands.append(d)
    return ends, lands


def export_all(sol, out_dir, post=None, write_gcode=True, gussets=None):
    """Returns dict of written file paths."""
    os.makedirs(out_dir, exist_ok=True)
    st = sol.project.settings
    job = _safe(st.job_name)
    files = {}
    rep = None
    if (sol.project.rules or {}).get("pack"):
        from .rules import evaluate, report_text
        from .rules.report import build_compliance_pdf
        import json as _json
        rep = evaluate(sol.project, sol.project.rules, gussets)
        p = os.path.join(out_dir, f"{job}_rulebook_check.pdf")
        build_compliance_pdf(rep, p, st.job_name); files["rulebook_pdf"] = p
        p = os.path.join(out_dir, f"{job}_rulebook_check.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(report_text(rep))
        files["rulebook_txt"] = p
        p = os.path.join(out_dir, f"{job}_rulebook_check.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write(_json.dumps(rep.to_dict(), indent=1))
        files["rulebook_json"] = p
    p = os.path.join(out_dir, f"{job}_shop_packet.pdf")
    _, sticks, unplaced = build_packet(sol, p, rulebook=rep)
    files["packet"] = p
    ends, lands = template_drawings(sol)
    drawings = ends + lands
    if drawings:
        pdf = layout_full_scale(drawings, f"TubeFab 1:1 wrap templates - {st.job_name}",
                                "PRINT AT 100 % (Actual size, no fit-to-page). Check both bars "
                                "before cutting. Blue = cut/scribe line, theta-0 edges on the "
                                "scribe line.")
        p = os.path.join(out_dir, f"{job}_wrap_templates_1to1.pdf")
        pdf.save(p); files["wraps_pdf"] = p
        for units in ("in", "mm"):
            p = os.path.join(out_dir, f"{job}_wrap_templates_{units}.dxf")
            drawings_to_dxf(drawings, units).save(p); files[f"wraps_dxf_{units}"] = p
    flats = [W.flat_blank(sol.results[t], st.units) for t in sol.order]
    for units in ("in", "mm"):
        p = os.path.join(out_dir, f"{job}_developed_blanks_{units}.dxf")
        drawings_to_dxf(flats, units).save(p); files[f"blanks_dxf_{units}"] = p
    from . import benddata, weldest
    for key, text in (("bends_lra", benddata.lra_csv(sol)), ("points_xyz", benddata.xyz_csv(sol))):
        p = os.path.join(out_dir, f"{job}_{key}.csv")
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        files[key] = p
    est = weldest.estimate(sol)
    p = os.path.join(out_dir, f"{job}_weld_estimate.csv")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(weldest.to_csv(est))
    files["weld_csv"] = p
    p = os.path.join(out_dir, f"{job}_weld_estimate.pdf")
    weldest.build_pdf(est, p, st.job_name, st.units); files["weld_pdf"] = p
    p = os.path.join(out_dir, f"{job}_shop_guide.html")
    build_guide(sol, sticks, p); files["guide"] = p
    if write_gcode:
        post = post or PostConfig()
        gdir = os.path.join(out_dir, "gcode")
        os.makedirs(gdir, exist_ok=True)
        times = []
        for i, s in enumerate(sticks, 1):
            p = os.path.join(gdir, f"{job}_stick{i:02d}.nc")
            text, stats = stick_program(sol, s, post, i)
            with open(p, "w", newline="\n") as f:
                f.write(text)
            files[f"gcode_{i}"] = p
            times.append((i, stats))
        p = os.path.join(gdir, "cycle_times.txt")
        with open(p, "w") as f:
            for i, stt in times:
                f.write(f"stick {i:02d}: {stt['minutes']:.1f} min, {stt['starts']} starts, "
                        f"{stt['path_m']:.2f} m path\n")
        files["cycle_times"] = p
    if gussets:
        from .gusset import gusset_dxf
        for units in ("in", "mm"):
            p = os.path.join(out_dir, f"{job}_gussets_{units}.dxf")
            gusset_dxf(gussets, units).save(p); files[f"gussets_{units}"] = p
    p = os.path.join(out_dir, f"{job}.tubefab.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write(sol.project.to_json())
    files["project"] = p
    p = os.path.join(out_dir, f"{job}_design_check.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(str(i) for i in sol.issues) or "No issues found.")
        f.write("\n")
    files["check"] = p
    return files
