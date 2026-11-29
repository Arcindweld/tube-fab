"""Compliance pages for the shop packet and a stand-alone compliance PDF."""
import datetime

from ..pdfwriter import PDF
from .packs import NOT_INCLUDED

STATUS_COLOR = {"PASS": (0.1, 0.5, 0.15), "FAIL": (0.8, 0.1, 0.1), "WARN": (0.75, 0.45, 0.0),
                "CHECK": (0.15, 0.3, 0.7), "INFO": (0.35, 0.35, 0.35), "NA": (0.55, 0.55, 0.55)}
VERDICT_COLOR = {"MEETS": (0.1, 0.5, 0.15), "INCOMPLETE": (0.75, 0.45, 0.0),
                 "NOT COMPLIANT": (0.8, 0.1, 0.1)}


def add_compliance_pages(w, rep):
    """Append the rulebook check to a packet Writer."""
    p = rep.pack
    w.new_page(f"Rulebook check: {p['body']} {p['short']}")
    w.para(f"{p['title']}.  Edition: {p['edition']}.", bold=True)
    w.para(f"Source: {p['source']}   (pack confidence: {p['confidence']})", size=7)
    r = rep.rules
    bits = []
    if r.get("weight_lb"):
        bits.append(f"weight {r['weight_lb']:,.0f} lb ({r['weight_lb'] / 2.2046226218:,.0f} kg), "
                    f"basis: {p.get('weight_basis', '')}")
    bits.append(f"route {r.get('route', 'custom')}")
    if r.get("homologation_year"):
        bits.append(f"year {r['homologation_year']}")
    bits.append("open car" if r.get("open_car") else "closed car")
    w.para("Vehicle: " + "; ".join(bits) + ".", size=7.5)
    w.para(f"VERDICT: {rep.verdict}    compliance {rep.compliance_pct:.0f} %    "
           f"TubeFab safety score {rep.score}/100", size=12, bold=True,
           color=VERDICT_COLOR.get(rep.verdict, (0, 0, 0)))
    w.para("  ".join(f"{k} {v}" for k, v in rep.counts.items()), size=8)
    w.para("Compliance % = PASS / (PASS + FAIL + WARN + CHECK).  The safety score weights the mandatory "
           "checks (70) and adds points for reinforcement beyond the minimum (30); it is TubeFab's own "
           "measure, not a sanctioning-body rating.", size=6.5, color=(0.35, 0.35, 0.35))
    for n in rep.notes:
        w.para("Note: " + n, size=7, color=(0.45, 0.2, 0.0))
    grp = None
    rows = []

    def flush():
        if rows:
            w.table([("Status", 0.7, "left"), ("Check", 3.6, "left"), ("Measured", 2.6, "left"),
                     ("Required", 3.2, "left"), ("Ref", 1.3, "left")], rows, size=6.3,
                    cell_color=lambda ci, v: STATUS_COLOR.get(v) if ci == 0 else None)
            rows.clear()

    for c in rep.checks:
        if c.group != grp:
            flush()
            grp = c.group
            w.h2(grp)
        title = c.title + (f" [{', '.join(c.tubes[:6])}]" if c.tubes and len(c.title) < 50 else "")
        rows.append([c.status, title, c.measured, c.required + (f" - {c.note}" if c.note else ""), c.ref])
    flush()
    w.h2("Member roles")
    w.table([("Tube", 0.8, "left"), ("Role", 3.0, "left"), ("Size", 2.6, "left"), ("Material", 1.6, "left"),
             ("Set by", 0.8, "left")],
            [[m["id"], m["label"], m["size"], m["material"], "auto" if m["auto"] else "user"]
             for m in rep.members], size=6.5)
    if rep.ghosts:
        w.h2("Suggested members (ghost bars, shown dashed in Fusion)")
        w.table([("Member", 2.0, "left"), ("From (in / mm)", 4.0, "left"), ("To (in / mm)", 4.0, "left")],
                [[g["label"], _pt(g["p0"]), _pt(g["p1"])] for g in rep.ghosts], size=6.3)
    w.para("Not built in (no verified rulebook text available): " +
           "; ".join(f"{k} - {v}" for k, v in NOT_INCLUDED.items()), size=6.5, color=(0.35, 0.35, 0.35))
    w.para("This report measures the CAD model against the rulebook numbers. Items marked CHECK need "
           "data or a shop / inspection verification. The scrutineer or technical inspector has the "
           "final word - always build to the current edition of your sanctioning body's rules.",
           size=6.5, color=(0.35, 0.35, 0.35))


def _pt(p):
    return ", ".join(f"{c / 25.4:.2f}/{c:.0f}" for c in p)


def build_compliance_pdf(rep, path, job="TubeFab"):
    from ..packet import Writer
    title = f"TubeFab rulebook check - {job} - {datetime.date.today().isoformat()}"
    pdf = PDF(title)
    w = Writer(pdf, title, "in")
    add_compliance_pages(w, rep)
    pdf.save(path)
    return path
