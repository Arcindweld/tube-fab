"""Frame check report (PDF): result, loads, method, and every member in inches and mm."""
import math

from .analysis import MATERIALS
from .shared.pdfwriter import PDF
from .shared.report import Writer
from .shared.units import inch

N_PER_LBF = 4.4482216
NMM_PER_LBFT = 1355.8179
MPA_PER_KSI = 6.894757


def force(n, u):
    return f"{n / N_PER_LBF:,.0f} lbf / {n / 1000:,.2f} kN" if u == "in" else f"{n / 1000:,.2f} kN / {n / N_PER_LBF:,.0f} lbf"


def moment(nmm, u):
    return f"{nmm / NMM_PER_LBFT:,.0f} lb ft / {nmm / 1e6:,.2f} kN m" if u == "in" else \
        f"{nmm / 1e6:,.2f} kN m / {nmm / NMM_PER_LBFT:,.0f} lb ft"


def stress(mpa, u):
    return f"{mpa / MPA_PER_KSI:,.1f} ksi / {mpa:,.0f} MPa" if u == "in" else f"{mpa:,.0f} MPa / {mpa / MPA_PER_KSI:,.1f} ksi"


def length(mm, u):
    return f"{inch(mm):.3f} in / {mm:.2f} mm" if u == "in" else f"{mm:.2f} mm / {inch(mm):.3f} in"


def verdict(c):
    if c.errors:
        return "NOT CHECKED: " + "; ".join(c.errors)
    worst = max(c.members.values(), key=lambda r: r.util)
    if c.alpha_cr < 3:
        return f"FAILS: buckling. The loads are {c.alpha_cr:.2f} x what the frame can take before it buckles (needs 3 or more)."
    if worst.util > 1:
        return f"FAILS: {worst.id} is stressed to {worst.util * 100:.0f} % of the allowed stress."
    return f"PASSES. The most stressed member, {worst.id}, is at {worst.util * 100:.0f} % of the allowed stress."


def summary(c, u):
    L = [verdict(c)]
    if c.errors:
        return "\n".join(L)
    d, at = c.max_disp
    a = c.alpha_cr
    L.append(f"Largest movement {length(d, u)}.")
    L.append("Buckling factor: no compression" if a == math.inf else
             f"Buckling factor alpha_cr {a:.1f}" + ("" if a >= 10 else
                                                   f" (forces multiplied by {c.amplify:.2f} for sway)" if a >= 3 else ""))
    tl = c.total_load()
    L.append(f"Total load {force(math.hypot(*tl), u)}, safety factor {c.loads.safety_factor:g} on yield.")
    return "\n".join(L)


def build(c, path, job, u="in"):
    pdf = PDF("FrameFab frame check")
    w = Writer(pdf, f"FrameFab frame check - {job}", u)
    w.new_page("Frame check")
    ok = c.passed
    for k, line in enumerate(summary(c, u).splitlines()):
        w.para(line, 10 if k == 0 else 9, True, (0, .45, 0) if ok and k == 0 else (.75, .1, 0) if k == 0 else (0, 0, 0))
    if c.errors:
        pdf.save(path)
        return
    L = c.loads
    w.h2("Loads and supports")
    if L.self_weight:
        w.para("Self-weight of every member.")
    if L.payload_kg:
        w.para(f"Payload {L.payload_kg * 2.20462:,.0f} lb ({L.payload_kg:,.0f} kg) spread by length over "
               f"{', '.join(L.payload_members)}.")
    for p in L.point_loads:
        f = p["force_N"]
        w.para(f"Point load {force(math.hypot(*f), u)} at ({', '.join(f'{inch(x):.2f}' for x in p['at'])}) in.")
    if L.side_push_pct:
        w.para(f"Side push: {L.side_push_pct:g} % of the vertical load, along ({', '.join(f'{x:g}' for x in L.side_dir)}).")
    w.para(f"{len(c.support_nodes)} supports, " + (f"{L.support_type}, at the lowest points." if L.supports == "auto"
                                                   else "at the picked points."))
    w.h2("Members")
    unit = "in / mm" if u == "in" else "mm / in"
    rows = []
    for i in c.sol.order:
        r = c.members[i]
        rows.append((i, c.sol.geo[i].prof.name, force(r.N, u) + (" C" if r.N_signed < 0 else " T" if r.N else ""),
                     moment(r.M, u), stress(r.stress, u), f"{r.util * 100:.0f} %",
                     length(r.sag_mm, u) + ("" if r.span_ratio == math.inf else f"  L/{r.span_ratio:,.0f}")))
    w.table([("Member", .6, "left"), ("Section", 1.6, "left"), ("Axial (C / T)", 1.7, "right"),
             ("Bending", 1.6, "right"), ("Stress", 1.4, "right"), ("Used", .6, "right"), (f"Sag {unit}", 2.0, "right")],
            rows, cell_color=lambda col, v: (.75, .1, 0) if col == 5 and float(v.rstrip(" %")) > 100 else None)
    w.para("Used = stress x safety factor / yield. Sag is the member's own bending, off the line between its ends.")
    w.h2("Materials (yield used)")
    for m in sorted({c.sol.geo[i].m.material for i in c.sol.order}):
        fy = L.yield_mpa.get(m, MATERIALS.get(m, MATERIALS["A500 steel tube"])["Fy"])
        note = MATERIALS.get(m, {}).get("note", "")
        w.para(f"{m}: {stress(fy, u)}" + ("" if m in L.yield_mpa else f", assumed ({note}). Check the mill certificate."))
    w.h2("How it was worked out")
    for s in ("Measured from the model: member lines, sections and how they join.",
              "Assumed: every joint fully welded (rigid). Members are beams on their sketch lines, 4 elements each.",
              "Stress: axial plus bending about both principal axes at the outer fibre, plus torsion, combined by von "
              "Mises.",
              "Buckling: elastic critical load factor alpha_cr. As in EN 1993-1-1 clause 5.2.1: 10 or more needs no "
              "more; 3 to 10 multiplies the forces by 1 / (1 - 1/alpha_cr); under 3 fails.",
              "Not covered: weld strength, local buckling of thin walls, lateral-torsional buckling, flexible "
              "connections, fatigue and impact loads. This is a check for shop and fixture frames, not a stamped "
              "structural calculation."):
        w.para(s)
    pdf.save(path)
