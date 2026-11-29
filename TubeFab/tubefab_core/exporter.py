"""Write the full fabrication output set for a solved project."""
import os
import re

from . import wraps as W
from .drawing import layout_full_scale, drawings_to_dxf
from .packet import build_packet
from .gcode import PostConfig, stick_program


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


def export_all(sol, out_dir, post=None, write_gcode=True):
    """Returns dict of written file paths."""
    os.makedirs(out_dir, exist_ok=True)
    st = sol.project.settings
    job = _safe(st.job_name)
    files = {}
    p = os.path.join(out_dir, f"{job}_shop_packet.pdf")
    _, sticks, unplaced = build_packet(sol, p)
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
    if write_gcode:
        post = post or PostConfig()
        gdir = os.path.join(out_dir, "gcode")
        os.makedirs(gdir, exist_ok=True)
        for i, s in enumerate(sticks, 1):
            p = os.path.join(gdir, f"{job}_stick{i:02d}.nc")
            with open(p, "w", newline="\n") as f:
                f.write(stick_program(sol, s, post, i))
            files[f"gcode_{i}"] = p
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
