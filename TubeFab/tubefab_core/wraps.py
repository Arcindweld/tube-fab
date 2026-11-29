"""1:1 wrap templates: cope / miter / plate bands for tube ends, landing
(saddle) templates and slot outlines for host tubes, and the developed
(flat) blank pattern.

Band convention (all bands)
---------------------------
* The band is exactly one OD circumference wide; its left and right edges
  are the theta-0 line (outside of bend 1 = the scribe line).  A dashed glue
  strip continues past the right edge.
* The cut end is at the TOP of the band.  Below the profile is KEEP, above
  is WASTE.  Theta increases to the right when the band is wrapped printed
  side out with the cut end pointing up.
"""
import math

from .drawing import Drawing, BLACK, BLUE, RED, GREY, AMBER, GREEN
from .units import fmt_len, fmt_len_short, inch

TWO_PI = 2 * math.pi


def _x_of_theta(theta, r, end):
    t = theta % TWO_PI
    if end == "A":
        t = (TWO_PI - t) % TWO_PI
    return r * t


def _sorted_profile(cut, r, z_of_s):
    pts = []
    for t, s in zip(cut.thetas, cut.s_fit):
        pts.append((_x_of_theta(t, r, cut.end), z_of_s(s)))
    pts.sort()
    # close the seam
    C = TWO_PI * r
    if pts:
        y0 = pts[0][1] if pts[0][0] < 1e-9 else None
        if y0 is not None:
            pts.append((C, y0))
    return pts


def end_band(res, cut, units="in", fmt_host=None):
    g = res.geom
    t = g.tube
    r = t.od_mm / 2.0
    C = TWO_PI * r
    s_long, s_short = cut.s_long, cut.s_short
    keep = 25.4
    waste = 12.7
    # y = keep + (s - s_short): profile line; band from 0 to keep+depth+waste
    z = lambda s: keep + (s - s_short)
    H = keep + (s_long - s_short) + waste
    d = Drawing(f"{t.id} END {cut.end}")
    d.poly([(0, 0), (C, 0), (C, H), (0, H)], color=GREY, width=0.25, closed=True, layer="REF")
    d.poly([(C, 0), (C + 12.7, 0), (C + 12.7, H), (C, H)], color=GREY, width=0.2,
           dash=(2, 2), layer="REF")
    d.text(C + 6.35, H / 2, "GLUE", 6, GREY, "center")
    prof = _sorted_profile(cut, r, z)
    d.poly(prof, color=BLUE, width=0.35, layer="CUT")
    # long-point line (sawn end)
    d.line((0, z(s_long)), (C, z(s_long)), color=RED, width=0.2, dash=(3, 1.5), layer="REF")
    # theta ticks along the bottom and on the profile
    for deg in range(0, 360, 15):
        x = _x_of_theta(math.radians(deg), r, cut.end)
        big = deg % 90 == 0
        d.line((x, 0), (x, 6 if big else 3), color=BLACK, width=0.25, layer="SCRIBE")
        if big:
            d.text(x + (1.2 if x < C - 5 else -1.2), 7, f"T{deg}°",
                   6, BLACK, "left" if x < C - 5 else "right")
    d.line((0, 0), (0, H), color=BLUE, width=0.5, layer="SCRIBE")
    d.text(1.5, H - 4, "THETA 0 / SCRIBE LINE", 6, BLUE)
    # labels
    host = ", ".join(cut.hosts) if cut.hosts else ""
    if cut.kind == "cope":
        hdr = f"{t.id} END {cut.end}: COPE onto {host}"
    elif cut.kind == "miter":
        hdr = f"{t.id} END {cut.end}: MITER to {host}"
    else:
        hdr = f"{t.id} END {cut.end}: PLATE TRIM"
    d.text(C / 2, z(s_short) - 7, "KEEP", 9, GREEN, "center", True)
    d.text(C / 2, H - 6, "WASTE", 8, RED, "center", True)
    d.text(0, H + 9, hdr, 9, BLACK, bold=True)
    spec = (f"Tube {fmt_len(t.od_mm, units)} OD x {fmt_len(t.wall_mm, units)} wall  |  "
            f"tip-to-throat {fmt_len(cut.depth_mm, units)}  |  step {res.step}")
    d.text(0, H + 3, spec, 6.5)
    lines = ["Saw the blank to length (long points). Wrap printed side out, cut end up,",
             "theta-0 edges on the scribe line, red dashed line on the sawn end.",
             "Trace the blue line; cut radially (square to the surface) on the WASTE side."]
    if cut.notcher:
        n = cut.notcher
        lines.append(f"Notcher: {fmt_len(n['hole_saw_mm'], units)} hole saw, "
                     f"{n['included_deg']:.1f}° between tubes "
                     f"({n['notcher_from_square_deg']:.1f}° from square), offset "
                     f"{fmt_len(n['offset_mm'], units)}, throats at T{math.degrees(n['throat_theta']):.0f}"
                     f"\u00b0 / T{math.degrees(n['throat_theta']) + 180:.0f}\u00b0")
    if cut.tabs:
        lines.append(f"{len(cut.tabs)} tab(s) - test-fit tab and slot on scrap first.")
    for i, ln in enumerate(lines):
        d.text(0, -5 - 3.4 * i, ln, 6)
    return d


def landing_band(host_res, landing, units="in"):
    """Saddle outline template for where a branch lands on a host tube."""
    t = host_res.tube
    R = t.od_mm / 2.0
    C = TWO_PI * R
    pts = landing["outline"]
    if not pts:
        return None
    ref = landing["theta"]
    # unwrap thetas around the reference, centre the band on the reference theta
    def x_of(th):
        dt = (th - ref + math.pi) % TWO_PI - math.pi
        return C / 2 + R * dt
    sts = [p[0] for p in pts]
    st0 = math.floor(min(sts) / 25.4 - 0.5) * 25.4         # round reference station (inch)
    st1 = max(sts) + 12.7
    H = st1 - st0
    d = Drawing(f"{t.id} landing {landing['branch']}")
    d.poly([(0, 0), (C, 0), (C, H), (0, H)], color=GREY, width=0.25, closed=True, layer="REF")
    loop = [(x_of(th), st - st0) for st, th in pts]     # natural order = closed saddle loop
    d.poly(loop, color=BLUE, width=0.35, closed=True, layer="SCRIBE")
    for slot in landing.get("slots", []):
        sl = [(x_of(th), st - st0) for st, th in slot]
        d.poly(sl, color=RED, width=0.35, closed=True, layer="SLOT")
        d.text(sum(p[0] for p in sl) / len(sl), max(p[1] for p in sl) + 1.5, "CUT SLOT", 5.5,
               RED, "center")
    # reference lines: centre (landing theta) and the theta-0 line if on the band
    d.line((C / 2, 0), (C / 2, H), color=AMBER, width=0.25, dash=(2, 1), layer="REF")
    d.text(C / 2 + 1, H - 4, f"T{math.degrees(ref) % 360:.0f}°", 6, AMBER)
    x0 = x_of(0.0)
    if 0 <= x0 <= C:
        d.line((x0, 0), (x0, H), color=BLUE, width=0.4, layer="SCRIBE")
        d.text(x0 + 1, 2, "T0", 6, BLUE)
    d.line((0, 0), (C, 0), color=RED, width=0.5, layer="REF")
    d.text(0, H + 9, f"{t.id}: landing of {landing['branch']} END {landing['end']} "
                     f"(assembly step {landing['step']})", 9, bold=True)
    d.text(0, H + 3, f"Red bottom edge (END A side) = {fmt_len(st0, units)} from {t.id} END A.  "
                     f"Centre line = T{math.degrees(ref) % 360:.0f}°.", 6.5)
    d.text(0, -5, "Wrap on the host with the red edge on the station mark and the amber line on its "
                  "theta; scribe the blue saddle outline.", 6)
    return d


def flat_blank(res, units="in"):
    """Developed blank: station (x) vs circumference (y, OD), with end cuts,
    bend zones, bend marks and landings.  1:1 (for DXF / laser / plasma)."""
    g = res.geom
    t = g.tube
    r = t.od_mm / 2.0
    C = TWO_PI * r
    L = res.blank_mm
    d = Drawing(f"{t.id} developed blank")

    def y_of(th):
        # outside view with END A on the left: theta increases DOWNWARD
        return r * ((-th) % TWO_PI)
    # end profiles (stations from END A blank end)
    pa = sorted(((y_of(th), -s - res.z_a) for th, s in zip(res.cut_a.thetas, res.cut_a.s_fit)))
    pb = sorted(((y_of(th), g.stock_length + s - res.z_a)
                 for th, s in zip(res.cut_b.thetas, res.cut_b.s_fit)))
    d.poly([(x, y) for y, x in pa] + [(pa[0][1], C)], color=BLUE, width=0.35, layer="CUT")
    d.poly([(x, y) for y, x in pb] + [(pb[0][1], C)], color=BLUE, width=0.35, layer="CUT")
    d.line((0, 0), (L, 0), color=GREY, width=0.2, dash=(3, 2), layer="REF")
    d.line((0, C), (L, C), color=GREY, width=0.2, dash=(3, 2), layer="REF")
    for b in g.bends:
        x0, x1 = b.stock_start - res.z_a, b.stock_end - res.z_a
        d.line((x0, 0), (x0, C), color=AMBER, width=0.3, layer="SCRIBE")
        d.line((x1, 0), (x1, C), color=AMBER, width=0.3, layer="SCRIBE")
        d.text((x0 + x1) / 2, C + 3, f"B{b.index} {math.degrees(b.angle):.1f}°", 7, AMBER, "center")
    for L_ in res.landings:
        pts = sorted(((st, y_of(th)) for st, th in L_["outline"]), key=lambda p: p[1])
        if pts:
            d.poly(pts, color=GREEN, width=0.3, layer="SCRIBE")
        for slot in L_.get("slots", []):
            d.poly([(st, y_of(th)) for st, th in slot], color=RED, width=0.35, closed=True,
                   layer="SLOT")
    for deg in (0, 90, 180, 270):
        y = y_of(math.radians(deg))
        d.line((-4, y), (0, y), color=BLACK, width=0.25, layer="REF")
        d.text(-5, y - 1, f"T{deg}", 6, BLACK, "right")
    d.text(0, C + 10, f"{t.id}  blank {fmt_len(L, units)}  OD {fmt_len(t.od_mm, units)}  "
                      "(outside view, END A left; y = OD/2 x angle)", 8, bold=True)
    return d
