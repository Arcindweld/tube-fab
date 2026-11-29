"""Shop packet PDF: job overview + cut list, one fabrication card per tube,
bender (LRA / YBC) tables, centreline XYZ and the stock layout.
All lengths are given in inches AND millimetres.
"""
import datetime
import math

from .pdfwriter import PDF, LETTER, PT_PER_MM, text_width
from .drawing import _draw_items
from .units import inch, fmt_len, fmt_mass
from . import wraps as W
from .nesting import nest, spec_key

M = 40.0  # page margin, pt


def L2(v_mm, primary="in"):
    """Table cell, both units: '12.500 / 317.5'."""
    if primary == "in":
        return f"{inch(v_mm):.3f} / {v_mm:.1f}"
    return f"{v_mm:.1f} / {inch(v_mm):.3f}"


class Writer:
    def __init__(self, pdf, title, primary):
        self.pdf, self.title, self.primary = pdf, title, primary
        self.p = None
        self.y = 0
        self.pageno = 0

    def new_page(self, heading=None):
        self.p = self.pdf.page(LETTER)
        self.pageno += 1
        W_, H_ = LETTER
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, H_ - M + 10, self.title, 8)
        self.p.text(W_ - M, H_ - M + 10, f"page {self.pageno}", 8, align="right")
        self.p.stroke_rgb(0, 0, 0); self.p.width(0.5)
        self.p.line(M, H_ - M + 6, W_ - M, H_ - M + 6)
        self.y = H_ - M - 8
        if heading:
            self.h1(heading)

    def need(self, h):
        if self.y - h < M:
            self.new_page()

    def h1(self, s):
        self.need(24)
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, self.y - 14, s, 14, bold=True)
        self.y -= 24

    def h2(self, s):
        self.need(18)
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, self.y - 10, s, 10.5, bold=True)
        self.y -= 16

    def para(self, s, size=8, bold=False, color=(0, 0, 0)):
        maxw = LETTER[0] - 2 * M
        words, line = s.split(" "), ""
        lines = []
        for w in words:
            t = (line + " " + w).strip()
            if text_width(t, size, bold) > maxw and line:
                lines.append(line); line = w
            else:
                line = t
        if line:
            lines.append(line)
        for ln in lines:
            self.need(size + 3)
            self.p.fill_rgb(*color)
            self.p.text(M, self.y - size, ln, size, bold)
            self.y -= size + 2.5
        self.y -= 2

    def table(self, cols, rows, size=7.0, widths=None, cell_color=None):
        """cols: list of (header, rel_width, align).  cell_color(col, value) -> rgb or None."""
        tw = LETTER[0] - 2 * M
        tot = sum(c[1] for c in cols)
        ws = [tw * c[1] / tot for c in cols]
        rh = size + 5

        def header():
            self.need(rh * 2)
            self.p.fill_rgb(0.88, 0.9, 0.94)
            self.p.rect(M, self.y - rh, tw, rh, fill=True, stroke=False)
            self.p.fill_rgb(0, 0, 0)
            x = M
            for (h, _, al), w in zip(cols, ws):
                self._cell(x, w, h, size, al, True)
                x += w
            self.y -= rh

        header()
        for i, r in enumerate(rows):
            if self.y - rh < M:
                self.new_page(); header()
            if i % 2:
                self.p.fill_rgb(0.96, 0.96, 0.96)
                self.p.rect(M, self.y - rh, tw, rh, fill=True, stroke=False)
            self.p.fill_rgb(0, 0, 0)
            x = M
            for ci, ((h, _, al), w, v) in enumerate(zip(cols, ws, r)):
                col = cell_color(ci, v) if cell_color else None
                self.p.fill_rgb(*(col or (0, 0, 0)))
                self._cell(x, w, str(v), size, al, bool(col))
                x += w
            self.p.fill_rgb(0, 0, 0)
            self.y -= rh
        self.p.stroke_rgb(0.6, 0.6, 0.6); self.p.width(0.4)
        self.p.line(M, self.y, M + tw, self.y)
        self.y -= 6

    def _cell(self, x, w, s, size, al, bold):
        while s and text_width(s, size, bold) > w - 4:
            s = s[:-1]
        yy = self.y - size - 1.5
        if al == "right":
            self.p.text(x + w - 2, yy, s, size, bold, "right")
        elif al == "center":
            self.p.text(x + w / 2, yy, s, size, bold, "center")
        else:
            self.p.text(x + 2, yy, s, size, bold)

    def drawing_fit(self, d, max_h_pt=70.0):
        """Schematic: geometry scaled independently in x and y to fit the page;
        text keeps a readable size and spacing outside the geometry."""
        polys = [it for it in d.items if it[0] == "poly"]
        texts = [it for it in d.items if it[0] == "text"]
        xs = [p[0] for it in polys for p in it[1]]; ys = [p[1] for it in polys for p in it[1]]
        x0, x1, py0, py1 = min(xs), max(xs), min(ys), max(ys)
        avail = LETTER[0] - 2 * M
        kx = avail / ((x1 - x0) or 1)
        ky = min(max_h_pt / ((py1 - py0) or 1), PT_PER_MM)
        band = (py1 - py0) * ky
        TXT = 2.0   # pt per mm outside the geometry

        def ty(y):
            if y > py1:
                return band + (y - py1) * TXT
            if y < py0:
                return -(py0 - y) * TXT
            return (y - py0) * ky
        top = max([band] + [ty(it[2]) + 8 for it in texts])
        bot = min([0.0] + [ty(it[2]) for it in texts])
        self.need(top - bot + 16)
        sd = W.Drawing(d.title)
        for _, pts, col, w, dash, closed, layer in polys:
            sd.poly([((x - x0) * kx / PT_PER_MM, (y - py0) * ky / PT_PER_MM) for x, y in pts],
                    col, w, dash, closed, layer)
        for _, x, y, s, size, col, align, bold, layer in texts:
            sd.text((x - x0) * kx / PT_PER_MM, ty(y) / PT_PER_MM, s, 6.5, col, align, bold, layer)
        base = self.y - top
        _draw_items(self.p, sd, M, base)
        self.y = base + bot - 4
        self.p.fill_rgb(0.3, 0.3, 0.3)
        self.p.text(M, self.y - 7, "Schematic, NOT to scale: blank length runs left (END A) to right "
                    "(END B), outside view, theta marked at the left. Amber = bend zones, green = "
                    "landings, red = slots. Use the 1:1 PDF / DXF for templates.", 6.2)
        self.y -= 12


def _end_desc(cut, units):
    if cut.kind == "square":
        return "Square"
    if cut.kind == "cope":
        return f"Cope > {'+'.join(cut.hosts)}"
    if cut.kind == "miter":
        return f"Miter > {'+'.join(cut.hosts)}"
    return "Plate"


def build_packet(sol, path=None, rulebook=None):
    """rulebook: a rules.engine.Report to append as compliance pages (optional)."""
    proj = sol.project
    st = proj.settings
    u = st.units
    title = f"TubeFab shop packet - {st.job_name}"
    pdf = PDF(title)
    w = Writer(pdf, title, u)
    res = [sol.results[t] for t in sol.order]
    # ---------------- overview -----------------------------------------
    w.new_page(f"Shop packet: {st.job_name}")
    n_b = sum(len(r.geom.bends) for r in res)
    n_cut = sum(1 for r in res for c in (r.cut_a, r.cut_b) if c.kind != "square")
    tot_len = sum(r.blank_mm for r in res)
    tot_kg = sum(r.geom.mass_kg(sol.density(r.tube.id)) * r.blank_mm / max(r.geom.stock_length, 1e-9)
                 for r in res)
    w.para(f"Generated {datetime.date.today().isoformat()}.  Lengths: inches / millimetres "
           f"(primary {u}).  Angles in degrees.")
    w.para(f"{len(res)} tubes ({sum(1 for r in res if r.geom.bends)} bent, "
           f"{sum(1 for r in res if not r.geom.bends)} straight), {n_b} bends, {n_cut} shaped ends, "
           f"total blank length {fmt_len(tot_len, u)}, weight {fmt_mass(tot_kg, u)}.", bold=True)
    w.para("Wrap templates are in the separate 1:1 PDF: print at 100 % / Actual size (no 'fit to "
           "page') and check the 4 in and 100 mm bars before cutting.", color=(0.75, 0.1, 0.1))
    w.h2("Cut list")
    rows = []
    for i, r in enumerate(res, 1):
        kg = r.geom.mass_kg(sol.density(r.tube.id)) * r.blank_mm / max(r.geom.stock_length, 1e-9)
        rows.append([i, r.tube.id, r.tube.name, L2(r.blank_mm, u),
                     f"{inch(r.tube.od_mm):.3f} x {inch(r.tube.wall_mm):.3f}", r.tube.material,
                     _end_desc(r.cut_a, u), _end_desc(r.cut_b, u), len(r.geom.bends),
                     r.feed, f"{kg * 2.2046:.2f} / {kg:.2f}", r.step])
    w.table([("#", 2, "center"), ("Tube", 4, "left"), ("Name", 8, "left"),
             ("Blank in / mm", 8, "right"), ("OD x wall in", 6, "center"), ("Material", 6, "left"),
             ("END A", 7, "left"), ("END B", 7, "left"), ("Bends", 3, "center"),
             ("Feed", 3, "center"), ("lb / kg", 5, "right"), ("Step", 3, "center")], rows)
    # stock
    parts = [(r.tube.id, spec_key(r.tube), r.blank_mm) for r in res]
    sticks, unplaced = nest(parts, st.stock_length_mm, st.kerf_mm, st.end_trim_mm,
                            st.part_spacing_mm)
    w.h2("Stock")
    summ = {}
    for s in sticks:
        e = summ.setdefault(s.spec, [0, 0.0, 0])
        e[0] += 1; e[1] += sum(p[2] for p in s.parts); e[2] += len(s.parts)
    w.table([("OD x wall", 6, "left"), ("Material", 6, "left"), ("Sticks", 3, "center"),
             ("Stick length in / mm", 7, "right"), ("Parts", 3, "center"),
             ("Parts length in / mm", 7, "right")],
            [[f"{inch(k[0]):.3f} x {inch(k[1]):.3f}", k[2], v[0], L2(st.stock_length_mm, u),
              v[2], L2(v[1], u)] for k, v in summ.items()])
    if unplaced:
        w.para("Parts longer than the stock length: " +
               ", ".join(f"{t} ({fmt_len(L, u)})" for t, L in unplaced), bold=True,
               color=(0.8, 0.1, 0.1))
    w.h2("Design check")
    if not sol.issues:
        w.para("No issues found.")
    for i in sol.issues:
        col = (0.8, 0.1, 0.1) if i.severity == "error" else ((0.75, 0.45, 0) if i.severity ==
                                                               "warning" else (0.2, 0.2, 0.2))
        w.para(f"{i.severity.upper()}  {i.tube_id}  {i.code}: {i.message}", 7.5, color=col)
    w.para("Manufacturing check only - not a structural, sanctioning-body or regulatory "
           "certification.", 7, color=(0.35, 0.35, 0.35))
    w.h2("How to read this packet")
    for s in [
        "END A / END B: the first / last apex point of the tube as modelled.",
        "THETA (T): position around the tube in degrees. T0 = OUTSIDE of bend 1 (straight tubes: the "
        "side facing +Z). Scribe a straight T0 line the full length of every blank before bending.",
        "Stations are measured along the STRAIGHT blank from its END A sawn end (long point).",
        "FEED: bend 1 = sawn leading end to the bend-start mark; later bends = straight between the "
        "previous bend's end and this bend's start. FEED A>B means END A goes into the die first.",
        "ROTATE: turn the tube about its axis before the bend. + = clockwise, - = counter-clockwise, "
        "as seen standing at the trailing end looking toward the die. Bend 1 is 0.",
        "SET TO: bender dial angle including springback from the die calibration. ANGLE: finished angle.",
        "CLAMP FACE: where the far face of the clamp block sits, measured from the leading end.",
        "Copes are radial cuts with no interference at the bore; the OD gap shown is weld prep.",
    ]:
        w.para("- " + s, 7.5)
    # ---------------- tube cards ---------------------------------------
    for r in res:
        g, t = r.geom, r.tube
        w.new_page(f"{t.id}  {t.name}".strip())
        kg = g.mass_kg(sol.density(t.id)) * r.blank_mm / max(g.stock_length, 1e-9)
        w.para(f"BLANK (saw) LENGTH {fmt_len(r.blank_mm, u)}   |   {fmt_len(t.od_mm, u)} OD x "
               f"{fmt_len(t.wall_mm, u)} wall   |   {t.material}   |   {fmt_mass(kg, u)}   |   "
               f"assembly step {r.step}", 9, bold=True)
        if g.bends:
            dies = sorted({b.die_id for b in g.bends})
            for did in dies:
                dd = proj.lib.get(did)
                cal = "calibrated" if dd.clr_released_mm or dd.springback_points else "NOT calibrated"
                w.para(f"Die: {dd.name}  CLR {fmt_len(dd.clr_mm, u)}, clamp {fmt_len(dd.clamp_len_mm, u)}"
                       f"  ({cal}{'' if dd.verified else ', values not verified'})", 8)
        if r.grip_extra_a_mm or r.grip_extra_b_mm:
            e = "A" if r.grip_extra_a_mm else "B"
            w.para(f"Includes {fmt_len(r.grip_extra_a_mm + r.grip_extra_b_mm, u)} grip stock at "
                   f"END {e}: bend first, then cut END {e} to its template "
                   f"({fmt_len(r.grip_extra_a_mm + r.grip_extra_b_mm, u)} from the sawn end to the "
                   "long point).", 8, color=(0.75, 0.45, 0))
        w.h2("Ends")
        erows = []
        for c in (r.cut_a, r.cut_b):
            n = c.notcher
            notch = (f"{inch(n['hole_saw_mm']):.3f}\" saw, {n['included_deg']:.1f}° "
                     f"({n['notcher_from_square_deg']:.1f}° off sq), off "
                     f"{L2(n['offset_mm'], u)}, throats T{math.degrees(n['throat_theta']):.0f}/{math.degrees(n['throat_theta']) + 180:.0f}"
                     + ("" if n["feasible"] else " NOT FEASIBLE")) if n else "-"
            tmpl = f"{t.id}-{c.end}" if c.kind != "square" else "none"
            erows.append([f"END {c.end}", _end_desc(c, u),
                          L2(c.depth_mm, u) if c.kind != "square" else "-",
                          L2(c.gap_gain_mm, u) if c.kind == "cope" else "-",
                          notch, tmpl, f"{len(c.tabs)}" if c.tabs else "-"])
        w.table([("End", 3, "left"), ("Cut", 8, "left"), ("Depth in / mm", 6, "right"),
                 ("OD gap in / mm", 6, "right"), ("Hole-saw notcher", 18, "left"),
                 ("Template", 4, "center"), ("Tabs", 2, "center")], erows)
        w.para("Prep: saw square to blank length, deburr the bore, scribe the T0 line full length.", 7.5)
        if r.rows:
            w.h2(f"Bend table - feed {r.feed} ({'END A' if r.feed == 'A>B' else 'END B'} leads)")
            br = []
            for b in r.rows:
                rot = "0 (datum)" if b.seq == 1 else (f"{abs(b.rotate_deg):.1f} "
                                                      f"{'CW' if b.rotate_deg >= 0 else 'CCW'}")
                br.append([b.seq, f"B{b.bend}", L2(b.feed_mm, u), L2(b.start_from_lead_mm, u), rot,
                           f"{b.angle_deg:.1f}", f"{b.set_deg:.1f}", L2(b.clr_mm, u),
                           L2(b.arc_mm, u), L2(b.straight_after_mm, u),
                           L2(b.clamp_face_from_lead_mm, u) if b.grip_ok else
                           "SHORT " + L2(b.grip_short_mm, u)])
            w.table([("Seq", 2, "center"), ("Bend", 2.5, "center"), ("Feed", 6, "right"),
                     ("Start from lead", 6, "right"), ("Rotate", 5, "center"),
                     ("Angle", 3, "right"), ("Set to", 3, "right"), ("CLR", 6, "right"),
                     ("Arc", 6, "right"), ("Straight after", 6, "right"),
                     ("Clamp face", 6.5, "right")], br, size=6.6)
            w.para("All length columns: in / mm.", 6.5, color=(0.35, 0.35, 0.35))
        marks = sorted(r.marks, key=lambda m: m["station"])
        lrows = [[L2(m["station"], u), m["label"], f"T{math.degrees(m['theta']):.0f}", "bend tick (inside)"]
                 for m in marks]
        for L_ in sorted(r.landings, key=lambda x: x["station"]):
            lrows.append([L2(L_["station"], u), f"{L_['branch']} END {L_['end']}",
                          f"T{math.degrees(L_['theta']) % 360:.0f}",
                          f"landing, step {L_['step']}" + (", slot" if L_.get("slots") else "")])
        lrows.sort(key=lambda x: float(x[0].split(" / ")[0]))
        if lrows:
            w.h2("Marks (stations from END A sawn end)")
            w.table([("Station in / mm", 6, "right"), ("Mark", 7, "left"), ("Theta", 3, "center"),
                     ("Note", 10, "left")], lrows)
        w.h2("Developed blank")
        w.drawing_fit(W.flat_blank(r, u))
        w.h2("Steps")
        steps = [f"Saw to {fmt_len(r.blank_mm, u)}; deburr; scribe T0 full length."]
        if r.rows:
            steps.append("Mark bend starts (and ends) from the table at the theta shown.")
            steps.append(f"Bend in sequence feeding {r.feed}: feed, rotate, bend to SET TO; check the "
                         "finished angle.")
        for c in (r.cut_a, r.cut_b):
            if c.kind != "square":
                steps.append(f"END {c.end}: wrap template {t.id}-{c.end} on T0, trace, cut"
                             + (" (or use the notcher settings above)" if c.notcher else "") + ".")
        if r.landings:
            steps.append("Mark landing outlines for the tubes that fit to this one (landing templates).")
        for i, s in enumerate(steps, 1):
            w.para(f"{i}. {s}", 8)
    # ---------------- bender tables ------------------------------------
    w.new_page("Bender tables (LRA / YBC)")
    rows = []
    for r in res:
        for b in r.rows:
            rows.append([r.tube.id, r.feed, f"B{b.bend}", L2(b.feed_mm, u),
                         "0" if b.seq == 1 else f"{b.rotate_deg:+.1f}", f"{b.angle_deg:.1f}",
                         f"{b.set_deg:.2f}", L2(b.clr_mm, u), L2(b.arc_mm, u),
                         L2(b.straight_after_mm, u), b.die_name])
    if rows:
        w.table([("Tube", 3, "left"), ("Feed", 2.5, "center"), ("Bend", 2.2, "center"),
                 ("L feed", 6, "right"), ("R rot", 3, "right"), ("A angle", 3, "right"),
                 ("Set to", 3, "right"), ("CLR", 6, "right"), ("Arc", 6, "right"),
                 ("Tail", 6, "right"), ("Die", 8, "left")], rows, size=6.6)
    else:
        w.para("No bent tubes.")
    w.para("Feed lengths: in / mm. Rotation +: clockwise seen from the trailing end. Bend 1 is the datum.", 7)
    w.h2("Centreline apex points (XYZ)")
    rows = []
    for r in res:
        for i, (x, y, z) in enumerate(r.geom.apex_table()):
            nm = "END A" if i == 0 else ("END B" if i == len(r.geom.apex) - 1 else f"Apex {i}")
            rows.append([r.tube.id, nm, L2(x, u), L2(y, u), L2(z, u)])
    w.table([("Tube", 3, "left"), ("Point", 3, "left"), ("X in / mm", 6, "right"),
             ("Y in / mm", 6, "right"), ("Z in / mm", 6, "right")], rows)
    w.para("Origin = END A centreline, +X along the first leg, first bend in the XY plane (+Y toward "
           "its inside).", 7)
    # ---------------- nesting ------------------------------------------
    w.new_page("Stock layout")
    w.para(f"Stick {fmt_len(st.stock_length_mm, u)}, saw kerf {fmt_len(st.kerf_mm, u)}, end trim "
           f"{fmt_len(st.end_trim_mm, u)}, spacing {fmt_len(st.part_spacing_mm, u)}.", 8)
    rows = []
    for i, s in enumerate(sticks, 1):
        for tid, start, L in s.parts:
            rows.append([i, f"{inch(s.spec[0]):.3f} x {inch(s.spec[1]):.3f} {s.spec[2]}", tid,
                         L2(start, u), L2(L, u), ""])
        rows.append(["", "", "drop", "", L2(s.drop_mm, u), ""])
    w.table([("Stick", 2, "center"), ("Spec", 9, "left"), ("Part", 4, "left"),
             ("Start in / mm", 6, "right"), ("Length in / mm", 6, "right"), ("", 2, "left")], rows)
    # ---------------- toolpath preview --------------------------------
    from . import marks as MK
    from .gcode import PostConfig, stick_program
    w.new_page("Toolpaths (developed, per stick)")
    w.para("Developed cut paths per stick: X along the stick, theta around it. Blue = cuts, "
           "green = saddle marks, red = slots / wall features. Times are estimates from the "
           "default post settings.", 7.5)
    for i, s_ in enumerate(sticks, 1):
        d = W.Drawing(f"stick {i}")
        r0 = s_.spec[0] / 2.0
        C = 2 * math.pi * r0
        d.poly([(0, 0), (s_.length_mm, 0), (s_.length_mm, C), (0, C)], (0.6, 0.6, 0.6), 0.2,
               closed=True, layer="REF")
        for tid, start, L in s_.parts:
            r = sol.results[tid]
            dev = MK.developed_marks(r)
            for layer, col in (("cutpath", (0.05, 0.3, 0.85)), ("outline", (0.1, 0.55, 0.2)),
                               ("feature", (0.85, 0.1, 0.1))):
                for pl in dev[layer]:
                    pts = sorted(pl, key=lambda q: q[1] % (2 * math.pi)) if layer == "cutpath" else pl
                    d.poly([(start + st_, r0 * (th % (2 * math.pi))) for st_, th in pts], col, 0.3)
            d.text(start + L / 2, C + 4, tid, 8, align="center")
        _, stats = stick_program(sol, s_, PostConfig())
        w.h2(f"Stick {i}: {', '.join(p_[0] for p_ in s_.parts)} - est. {stats['minutes']:.1f} min, "
             f"{stats['starts']} starts")
        w.drawing_fit(d, 55.0)
    # ---------------- rulebook compliance ------------------------------
    if rulebook is not None:
        from .rules.report import add_compliance_pages
        add_compliance_pages(w, rulebook)
    if path:
        pdf.save(path)
    return pdf, sticks, unplaced
