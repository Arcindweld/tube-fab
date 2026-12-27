"""Cut list, stock plan, piece drawings, end-cap flats and the project file."""
import csv
import io
import json
import math
import os
import re

from .shared.dxfwriter import DXF
from .shared.pdfwriter import PDF, LETTER
from .shared.report import Writer, L2, M
from .shared.units import inch, LB_PER_KG, fmt_len, fmt_mass


def safe(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_") or "job"


def cell(s):
    s = str(s)
    return "'" + s if s[:1] in "=+-@" else s


def sixteenths(mm):
    n = round(inch(mm) * 16)
    w, k = divmod(n, 16)
    if not k:
        return f'{w}"'
    g = math.gcd(k, 16)
    return f'{w}-{k // g}/{16 // g}"' if w else f'{k // g}/{16 // g}"'


def cut_list_csv(sol):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["Item", "Qty", "Family", "Section", "Material", "Length_in", "Length_nearest_16th", "Length_mm",
                "Short_side_in", "Short_side_mm", "End_A", "End_B", "Ends", "Each_lb", "Each_kg", "Total_lb",
                "Total_kg", "Members"])
    for p in sol.pieces:
        n = len(p.members)
        w.writerow([p.item, n, p.profile.family, cell(p.profile.name), cell(p.material), f"{inch(p.saw_mm):.3f}",
                    sixteenths(p.saw_mm), f"{p.saw_mm:.1f}", f"{inch(p.short_mm):.3f}", f"{p.short_mm:.1f}",
                    p.end_text("A"), p.end_text("B"), p.layout(), f"{p.mass_kg * LB_PER_KG:.2f}", f"{p.mass_kg:.2f}",
                    f"{n * p.mass_kg * LB_PER_KG:.2f}", f"{n * p.mass_kg:.2f}", cell(" ".join(p.members))])
    return f.getvalue()


def stock_rows(sol):
    sticks, unplaced = sol.stock_plan()
    items = {str(p.item): p for p in sol.pieces}
    rows = []
    for n, s in enumerate(sticks, 1):
        p = items[s.parts[0][0]]
        rows.append((n, p, s))
    return rows, unplaced


def stock_csv(sol):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["Stick", "Section", "Material", "Stock_in", "Stock_mm", "Cut", "Item", "Start_in", "Start_mm",
                "Length_in", "Length_mm", "Leftover_in", "Leftover_mm"])
    for n, p, s in stock_rows(sol)[0]:
        for k, (item, start, L) in enumerate(s.parts, 1):
            w.writerow([n, cell(p.profile.name), cell(p.material), f"{inch(s.length_mm):.2f}", f"{s.length_mm:.0f}", k, item,
                        f"{inch(start):.3f}", f"{start:.1f}", f"{inch(L):.3f}", f"{L:.1f}",
                        f"{inch(s.drop_mm):.2f}", f"{s.drop_mm:.0f}"])
    return f.getvalue()


# -- drawings ---------------------------------------------------------------

def _iso(w, sol, height=300.0):
    """Isometric line view with cut-list item numbers."""
    c30, s30 = math.cos(math.radians(30)), 0.5
    pr = lambda p: ((p[0] - p[1]) * c30, (p[0] + p[1]) * s30 + p[2])
    lines, tags = [], []
    for i in sol.order:
        g = sol.geo[i]
        A, B = sol.ends[i, "A"].s, sol.ends[i, "B"].s
        sec = g.section_points()
        a = [pr(g.a0 + r - g.d * s) for r, s in zip(sec, A)]
        b = [pr(g.a1 + r + g.d * s) for r, s in zip(sec, B)]
        step = 18 if g.prof.kind == "round" else 1
        lines += [(a[k], b[k]) for k in range(0, len(a), step)]
        for loop in (a, b):
            lines += list(zip(loop, loop[1:] + loop[:1]))
        tags.append((pr((g.a0 + g.a1) * 0.5), sol.item_of(i)))
    xs = [p[0] for l in lines for p in l]; ys = [p[1] for l in lines for p in l]
    W = LETTER[0] - 2 * M
    k = min(W / ((max(xs) - min(xs)) or 1), height / ((max(ys) - min(ys)) or 1))
    h = (max(ys) - min(ys)) * k
    w.need(h + 10)
    ox = M + (W - (max(xs) - min(xs)) * k) / 2 - min(xs) * k
    oy = w.y - h - min(ys) * k
    p = w.p
    p.stroke_rgb(.25, .3, .4); p.width(.35)
    for q, r in lines:
        p.line(ox + q[0] * k, oy + q[1] * k, ox + r[0] * k, oy + r[1] * k)
    for (x, y), n in tags:
        x, y = ox + x * k, oy + y * k
        p.fill_rgb(1, 1, 1); p.stroke_rgb(.75, .2, .1); p.width(.7)
        r = 6.5
        p.polyline([(x + r * math.cos(t * math.pi / 10), y + r * math.sin(t * math.pi / 10)) for t in range(20)],
                   closed=True, fill=True)
        p.fill_rgb(0, 0, 0)
        p.text(x, y - 2.6, str(n), 7.5, True, "center")
    w.y -= h + 14


def _view(w, piece, axis, label, units):
    """Side view of a piece.  True angles; long pieces are broken in the middle."""
    sol, i, g = piece.sol, piece.rep, piece.g
    verts = piece.profile.vertices()
    k = 0 if axis == "u" else 1
    size = piece.profile.w if axis == "u" else piece.profile.h
    lo, hi = {}, {}
    for v, sa, sb in zip(verts, sol.ends[i, "A"].s, sol.ends[i, "B"].s):
        c = round(v[k], 3)
        lo[c] = min(lo.get(c, 1e9), -sa)
        hi[c] = max(hi.get(c, -1e9), g.length + sb)
    cs = sorted(lo)
    x0, x1 = min(lo.values()), max(hi.values())
    L = x1 - x0
    W = LETTER[0] - 2 * M - 130
    sc = min(34.0 / size, 40.0)
    broken = L * sc > W
    if not broken:
        sc = min(sc, W / L)
    half = W / 2 - 6
    X = lambda x: (x - x0) * sc if not broken or (x - x0) * sc < half else W - (x1 - x) * sc
    w.need(size * sc + 34)
    bx, by = M + 95, w.y - size * sc - 6
    P = lambda x, c: (bx + X(x), by + (c + size / 2) * sc)
    p = w.p
    p.fill_rgb(0, 0, 0); p.stroke_rgb(0, 0, 0); p.width(.9)
    left = [P(lo[c], c) for c in cs]; right = [P(hi[c], c) for c in cs]
    if broken:
        m = bx + W / 2
        top, bot = by + size * sc, by
        p.polyline([(m - 6, bot)] + left + [(m - 6, top)])
        p.polyline([(m + 6, bot)] + right + [(m + 6, top)])
        p.width(.5)
        for q in (m - 6, m + 6):
            p.polyline([(q, bot - 4), (q, by + size * sc * .4), (q - 3, by + size * sc * .45),
                        (q + 3, by + size * sc * .55), (q, by + size * sc * .6), (q, top + 4)])
    else:
        p.polyline(left + right[::-1], closed=True)
    p.text(M, by + size * sc / 2 + 2, label, 7.5, True)
    p.text(M, by + size * sc / 2 - 8, fmt_len(size, units), 7)
    y = by - 9
    p.width(.4)
    xa, xb = P(x0, 0)[0], P(x1, 0)[0]
    p.line(xa, by - 2, xa, y - 3); p.line(xb, by - 2, xb, y - 3); p.line(xa, y, xb, y)
    p.fill_rgb(1, 1, 1); mid = (xa + xb) / 2
    s = fmt_len(L, units)
    p.rect(mid - 48, y - 4, 96, 9, fill=True, stroke=False)
    p.fill_rgb(0, 0, 0); p.text(mid, y - 2.5, s, 7.5, True, "center")
    w.y = y - 14


def build_pdf(sol, path):
    st = sol.frame.settings
    u = st.units
    pdf = PDF("FrameFab cut sheet")
    w = Writer(pdf, f"FrameFab cut sheet - {st.job_name}", u)
    unit = "in / mm" if u == "in" else "mm / in"
    w.new_page(st.job_name)
    tot = sum(len(p.members) * p.mass_kg for p in sol.pieces)
    w.para(f"{len(sol.order)} members, {len(sol.pieces)} different pieces, {fmt_mass(tot, u)}. "
           "Circled numbers are the cut-list items.", 9)
    _iso(w, sol)
    errs = [i for i in sol.issues if i.severity != "info"]
    if errs:
        w.h2("Check these first")
        for i in errs:
            w.para(str(i), 8, color=(.7, .1, 0) if i.severity == "error" else (0, 0, 0))
    w.h2("Cut list")
    w.table([("Item", .5, "right"), ("Qty", .5, "right"), ("Section", 2.6, "left"), (f"Length {unit}", 1.7, "right"),
             ("1/16", .9, "right"), ("End A", 1.3, "left"), ("End B", 1.3, "left"), ("Ends", .9, "left"),
             ("Each lb / kg", 1.3, "right")],
            [(p.item, len(p.members), p.profile.name if p.profile.kind != "rect" else p.profile.name + " tube",
              L2(p.saw_mm, u), sixteenths(p.saw_mm), p.end_text("A"), p.end_text("B"), p.layout(),
              f"{p.mass_kg * LB_PER_KG:.2f} / {p.mass_kg:.2f}") for p in sol.pieces])
    w.para("Length is long point to long point. Angles are off a square cut; W tilts across the width, H across the "
           "height. Opposed ends lean toward each other, parallel ends lean the same way.")
    rows, unplaced = stock_rows(sol)
    w.h2("Stock to buy and cut")
    tally = {}
    for _, p, s in rows:
        k = (p.profile.name, p.material)
        tally[k] = tally.get(k, 0) + 1
    for (n, m), q in tally.items():
        w.para(f"{q} x {fmt_len(st.stock_length_mm, u, 1, 0)} of {n}, {m}", 9, True)
    w.table([("Stick", .5, "right"), ("Section", 1.8, "left"), ("Cuts, in order (item: length)", 5.2, "left"),
             (f"Left over {unit}", 1.5, "right")],
            [r for n, p, s in rows for r in _stick_rows(n, p, s, u)])
    w.para(f"Allows {fmt_len(st.kerf_mm, u)} per cut and {fmt_len(st.end_trim_mm, u)} to square each stick. Angled cuts are "
           "not nested into each other, so real waste can be a little lower.")
    if unplaced:
        w.para("Too long for the stock: item " + ", ".join(sorted({str(x[0]) for x in unplaced})), 9, True, (.7, .1, 0))
    wr = weld_estimate(sol)
    if wr:
        w.h2("Welding (estimate)")
        T = sum(r[1] for r in wr)
        w.para(f"{len(wr)} joints, {inch(T):.1f} in ({T:.0f} mm) of weld, about {sum(r[5] for r in wr) / 60:.1f} h to fit "
               "and TIG weld. Assumed: fillet leg = the thinner wall, 3 in/min (76 mm/min), arc on 30 % of the time, "
               "5 min fit and tack per joint. Weld lengths are measured on the member outlines.")
    if sol.frame.caps:
        w.need(60)
        w.h2("End caps")
        rowsc = []
        for (W_, H_, r, t), q in cap_groups(sol):
            rowsc.append((q, L2(W_, u), L2(H_, u), L2(r, u), L2(t, u)))
        w.table([("Qty", .5, "right")] + [(f"{n} {unit}", 1.5, "right") for n in ("Width", "Height", "Corner R", "Thick")], rowsc)
    w.new_page("Piece drawings")
    w.para("True angles, not to scale along the length. Check every angle against the frame before cutting a batch.")
    for p in sol.pieces:
        w.need(150)
        w.h2(f"Item {p.item}: {len(p.members)} off, {p.profile.name}, {p.material}")
        w.para(f"Members {', '.join(p.members)}. End A {p.end_text('A')}, end B {p.end_text('B')}"
               + (f", {p.layout()}" if p.layout() else "") + f". Short side {fmt_len(p.short_mm, u)}.")
        same = p.end_text("A") == p.end_text("B") == "square" and abs(p.profile.w - p.profile.h) < 1e-6
        _view(w, p, "v", "Both views" if same else "Height view", u)
        if not same and (p.profile.kind != "round" or p.layout() == "twisted"):
            _view(w, p, "u", "Width view", u)
        if "cope" in (p.a.kind, p.b.kind):
            w.para("Coped end: cut from the model (STEP) or scribe to fit.", 8, True)
    pdf.save(path)


def _stick_rows(n, p, s, u):
    cuts = [f"{i}: {inch(L):.2f} in ({L:.0f} mm)" if u == "in" else f"{i}: {L:.0f} mm ({inch(L):.2f} in)"
            for i, _, L in s.parts]
    out = []
    for k in range(0, len(cuts), 3):
        out.append((n if not k else "", p.profile.name if not k else "", ",  ".join(cuts[k:k + 3]),
                    L2(s.drop_mm, u) if not k else ""))
    return out


def cap_groups(sol):
    g = {}
    for c in sol.frame.caps:
        k = tuple(round(x, 3) for x in sol.cap(c))
        g[k] = g.get(k, 0) + 1
    return sorted(g.items())


def rounded_rect(w, h, r, n=16):
    if r <= 0:
        return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    pts = []
    for cx, cy, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180),
                       (w / 2 - r, -h / 2 + r, 270)):
        pts += [(cx + r * math.cos(math.radians(a0 + 90 * k / n)), cy + r * math.sin(math.radians(a0 + 90 * k / n)))
                for k in range(n + 1)]
    return [p for k, p in enumerate(pts) if math.dist(p, pts[k - 1]) > 1e-6]


def caps_dxf(sol, units):
    d = DXF(units)
    f = 1 / 25.4 if units == "in" else 1.0
    x = 0.0
    for (w, h, r, t), q in cap_groups(sol):
        x += w / 2
        d.polyline([((px + x) * f, py * f) for px, py in rounded_rect(w, h, r, 32)], True, "CUT")
        d.text(((x - w / 2) * f, (-h / 2 - 8) * f), f"QTY {q}  T {inch(t):.3f} in / {t:.2f} mm", 4 * f, "NOTES")
        x += w / 2 + 25
    return d


def export_all(sol, folder):
    os.makedirs(folder, exist_ok=True)
    job = safe(sol.frame.settings.job_name)
    out = {}

    def text(key, name, s):
        p = os.path.join(folder, f"{job}_{name}")
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(s)
        out[key] = p
    text("cut_csv", "cut_list.csv", cut_list_csv(sol))
    text("stock_csv", "stock_plan.csv", stock_csv(sol))
    text("project", "frame.framefab.json", json.dumps(sol.frame.to_dict(), indent=1))
    text("weld_csv", "weld_estimate.csv", weld_csv(sol, weld_estimate(sol)))
    out["pdf"] = os.path.join(folder, f"{job}_cut_sheet.pdf")
    build_pdf(sol, out["pdf"])
    if sol.frame.caps:
        for u in ("in", "mm"):
            out[f"caps_{u}"] = os.path.join(folder, f"{job}_end_caps_{u}.dxf")
            caps_dxf(sol, u).save(out[f"caps_{u}"])
    return out


# -- weld estimate --------------------------------------------------------

PROCESSES = {"TIG": dict(ipm=3.0, cfh=20.0, eff=0.90), "MIG": dict(ipm=12.0, cfh=35.0, eff=0.95),
             "Flux-core": dict(ipm=12.0, cfh=0.0, eff=0.80)}


def weld_estimate(sol, process="TIG", leg_factor=1.0, arc_share=0.30, fitup_min=5.0, rate_per_h=0.0):
    """Weld length of every joint, measured on the member outlines where they meet:
    [(joint, length mm, wall mm, filler kg, arc min, total min)].  Assumed: fillet leg =
    leg_factor x the thinner wall, 1.2 x the flat fillet area, the travel speed and gas of
    the process.  Same method as TubeFab's weld estimate."""
    from .frame import DENSITY
    p = PROCESSES[process]
    rows, seen = [], set()
    for i in sol.order:
        g = sol.geo[i]
        for e in "AB":
            end = sol.ends[i, e]
            if not end.hosts:
                continue
            hosts = [h for h, _ in end.hosts]
            key = frozenset([(i, e)] + [(h, x) for h, x in end.hosts if x in "AB"])
            # a corner is welded once: skip the second member of a miter or butt pair
            if end.kind in ("miter", "butt", "square") and key in seen:
                continue
            seen.add(key)
            for h, x in end.hosts:
                if x in "AB":
                    seen.add(frozenset([(h, x), (i, e)]))
            pts = [g.axis_end(e) + r + g.out(e) * s for r, s in zip(g.section_points(), end.s)]
            L = sum((a - b).norm() for a, b in zip(pts, pts[1:] + pts[:1]))
            t = min([g.prof.t or g.prof.w] + [sol.geo[h].prof.t or sol.geo[h].prof.w for h in hosts])
            z = t * leg_factor
            kg = 0.5 * z * z * 1.2 * L * DENSITY.get(g.m.material, 7.85) * 1e-6 / p["eff"]
            arc = L / 25.4 / p["ipm"]
            rows.append((f"{i} END {e} to {' + '.join(hosts)}", L, t, kg, arc, arc / arc_share + fitup_min))
    return rows


def weld_csv(sol, rows):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["Joint", "Weld_in", "Weld_mm", "Thinner_wall_in", "Thinner_wall_mm", "Filler_lb", "Filler_kg",
                "Arc_min", "Total_min"])
    for j, L, t, kg, arc, tot in rows:
        w.writerow([j, f"{inch(L):.2f}", f"{L:.1f}", f"{inch(t):.3f}", f"{t:.2f}", f"{kg * LB_PER_KG:.3f}", f"{kg:.3f}",
                    f"{arc:.1f}", f"{tot:.1f}"])
    T = [sum(r[k] for r in rows) for k in range(1, 6)]
    w.writerow([f"TOTAL ({len(rows)} joints)", f"{inch(T[0]):.2f}", f"{T[0]:.1f}", "", "", f"{T[2] * LB_PER_KG:.3f}",
                f"{T[2]:.3f}", f"{T[3]:.1f}", f"{T[4]:.1f}"])
    return f.getvalue()
