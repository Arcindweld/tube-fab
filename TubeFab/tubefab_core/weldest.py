"""Weld estimate: joints, weld length, filler, gas, time and cost.

Measured from the model: the weld length of every coped, mitred or plate end,
taken along the real joint line on the tube OD, and of every butt seam.
Assumed (all editable in WeldSettings): bead size, travel speed, share of the
shift spent with the arc on, gas flow and filler loss.  It is a quoting aid,
not a weld procedure or a strength check.
"""
import math
from dataclasses import dataclass, field, asdict

from .units import inch, LB_PER_KG, MM_PER_IN

CUFT_PER_L = 1 / 28.316846592

# process: travel (in/min per pass), arc-on share, gas (cfh), filler efficiency, largest bead area (mm2)
PROCESSES = {
    "TIG": dict(travel_ipm=3.0, arc_share=0.30, gas_cfh=20.0, efficiency=0.90, bead_mm2=10.0),
    "MIG": dict(travel_ipm=12.0, arc_share=0.30, gas_cfh=35.0, efficiency=0.95, bead_mm2=20.0),
    "Flux-core": dict(travel_ipm=12.0, arc_share=0.30, gas_cfh=0.0, efficiency=0.80, bead_mm2=20.0),
}


@dataclass
class WeldSettings:
    process: str = "TIG"
    leg_factor: float = 1.0           # fillet leg / thinner wall
    reinforcement: float = 1.2        # real bead area / flat fillet area
    root_gap_mm: float = 0.0
    bevel_over_mm: float = 3.2        # butt seams thicker than this get a 60 deg V
    fitup_min: float = 5.0            # fit and tack, minutes per joint
    purge_cfh: float = 0.0
    travel_ipm: float = None          # None = the process value
    arc_share: float = None
    gas_cfh: float = None
    efficiency: float = None
    rate_per_h: float = 0.0           # 0 = no price
    filler_per_lb: float = 0.0
    gas_per_cuft: float = 0.0

    def value(self, k):
        v = getattr(self, k, None)
        return PROCESSES[self.process][k] if v is None else v

    def check(self):
        if self.process not in PROCESSES:
            raise ValueError(f"unknown weld process '{self.process}'")
        for k in ("travel_ipm", "arc_share", "efficiency"):
            if not self.value(k) > 0:
                raise ValueError(f"{k} must be more than 0")
        if self.value("arc_share") > 1 or self.value("efficiency") > 1:
            raise ValueError("arc share and filler efficiency can't be over 100 %")
        for k in ("leg_factor", "reinforcement", "root_gap_mm", "fitup_min", "purge_cfh", "rate_per_h",
                  "filler_per_lb", "gas_per_cuft"):
            if getattr(self, k) < 0:
                raise ValueError(f"{k} can't be negative")

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        return WeldSettings(**{k: v for k, v in (d or {}).items() if k in WeldSettings.__dataclass_fields__})


@dataclass
class Weld:
    joint: str
    kind: str                 # fillet | butt
    length_mm: float
    wall_mm: float
    od_mm: float
    area_mm2: float
    passes: int
    filler_kg: float          # bought, including losses
    arc_min: float
    total_min: float
    gas_cuft: float


@dataclass
class Estimate:
    settings: WeldSettings
    welds: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def total(self, k):
        return sum(getattr(w, k) for w in self.welds)

    @property
    def cost(self):
        s = self.settings
        return {"labour": self.total("total_min") / 60 * s.rate_per_h,
                "filler": self.total("filler_kg") * LB_PER_KG * s.filler_per_lb,
                "gas": self.total("gas_cuft") * s.gas_per_cuft}


def cut_length(cut, od_mm):
    """Length of the joint line on the tube OD (closed curve): the true contact
    line, not the cut, which sits a little back where the bore governs the fit."""
    line = cut.s_od if len(cut.s_od) == len(cut.thetas) else cut.s_fit
    r, n = od_mm / 2, len(line)
    if n < 3:
        return math.pi * od_mm
    tot = 0.0
    for i in range(n):
        j = (i + 1) % n
        dt = (cut.thetas[j] - cut.thetas[i]) % (2 * math.pi)
        tot += math.hypot(2 * r * math.sin(dt / 2), line[j] - line[i])
    return tot


def bead_area(kind, wall, s):
    if kind == "fillet":
        z = wall * s.leg_factor
        return 0.5 * z * z * s.reinforcement + s.root_gap_mm * wall
    top = s.root_gap_mm
    area = s.root_gap_mm * wall
    if wall > s.bevel_over_mm:
        h = wall - min(1.6, wall / 2)              # 1.6 mm land
        area += h * h * math.tan(math.radians(30))
        top += 2 * h * math.tan(math.radians(30))
    return area + 2 / 3 * (top + 3.0) * 1.0        # cap: 1 mm high, 1.5 mm past each edge


def estimate(sol, settings=None):
    s = settings or WeldSettings.from_dict(getattr(sol.project.settings, "weld", None))
    s.check()
    est = Estimate(s)
    seen = set()

    def add(joint, kind, length, wall, od, density):
        area = bead_area(kind, wall, s)
        passes = max(1, math.ceil(area / PROCESSES[s.process]["bead_mm2"] - 1e-9))
        arc = length / MM_PER_IN / s.value("travel_ipm") * passes
        est.welds.append(Weld(joint, kind, length, wall, od, area, passes,
                              area * length * density * 1e-6 / s.value("efficiency"), arc,
                              arc / s.value("arc_share") + s.fitup_min,
                              arc / 60 * (s.value("gas_cfh") + s.purge_cfh)))

    geoms = sol.geoms
    for tid in sol.order:
        r, g = sol.results[tid], geoms[tid]
        t, rho = g.tube, sol.density(tid)
        if t.closed:
            add(f"{tid} seam", "butt", math.pi * t.od_mm, t.wall_mm, t.od_mm, rho)
        for cut in (r.cut_a, r.cut_b):
            if t.closed:
                break
            end = cut.end
            if cut.kind in ("cope", "plate"):
                hosts = [h for h in cut.hosts if h in geoms]
                wall = min([t.wall_mm] + [geoms[h].tube.wall_mm for h in hosts])
                add(f"{tid} END {end} to " + (" + ".join(hosts) or "plate"), "fillet",
                    cut_length(cut, t.od_mm), wall, t.od_mm, rho)
                continue
            cands = sol.joints[(tid, end)].candidates if (tid, end) in sol.joints else []
            ends = [(h, how) for h, how in cands if how in ("A", "B")]
            if cut.kind == "miter" and cut.hosts:
                ends = [e for e in ends if e[0] == cut.hosts[0]] or [(cut.hosts[0], "?")]
            mates = []
            for h, he in ends:
                hr = sol.results[h]
                hc = hr.cut_a if he == "A" else hr.cut_b
                if he != "?" and hc.kind == "cope" and tid in hc.hosts:
                    continue                       # counted once, on the coped end
                if cut.kind == "square" and he != "?":
                    if hc.kind != "square" or abs(g.end_axis_out(end).dot(geoms[h].end_axis_out(he))) < 0.9962:
                        continue                   # square ends only butt when they are in line
                mates.append((h, he))
            for h, he in mates[:1]:
                key = frozenset(((tid, end), (h, he)))
                if key in seen:
                    continue
                seen.add(key)
                ht = geoms[h].tube
                add(f"{tid} END {end} to {h}", "butt", cut_length(cut, t.od_mm),
                    min(t.wall_mm, ht.wall_mm), t.od_mm, rho)
            if cut.kind == "square" and not mates and \
                    not any(tid in (c.hosts or []) for h, he in ends for c in
                            ((sol.results[h].cut_a if he == "A" else sol.results[h].cut_b),)):
                est.notes.append(f"{tid} END {end}: square end, " +
                                 ("touches another tube but has no fitted cut, so no weld is counted."
                                  if cands else "open, so no weld is counted."))
        # welded-in mandrel elbows
        dies = [sol.project.lib.get(b.die_id) for b in g.bends]
        if any(d.kind == "mandrel" for d in dies):
            pieces = 0
            for j, st in enumerate(g.straights):
                net = st.length
                if j > 0 and dies[j - 1].kind == "mandrel":
                    net -= dies[j - 1].elbow_leg_mm
                if j < len(dies) and dies[j].kind == "mandrel":
                    net -= dies[j].elbow_leg_mm
                pieces += (net > 0.5) + (j < len(dies) and dies[j].kind == "mandrel")
            for i in range(pieces - 1):
                add(f"{tid} elbow seam {i + 1}", "butt", math.pi * t.od_mm, t.wall_mm, t.od_mm, rho)
    est.notes.append("Gussets, tabs and mounting plates welded on separately are not counted.")
    return est


def to_csv(est):
    from .benddata import _q
    out = ["Joint,Type,OD_in,OD_mm,Wall_in,Wall_mm,Weld_in,Weld_mm,Passes,Filler_lb,Filler_kg,Arc_min,"
           "Total_min,Gas_cuft,Gas_L"]
    for w in est.welds:
        out.append(f"{_q(w.joint)},{w.kind},{inch(w.od_mm):.3f},{w.od_mm:.2f},{inch(w.wall_mm):.3f},"
                   f"{w.wall_mm:.2f},{inch(w.length_mm):.2f},{w.length_mm:.1f},{w.passes},"
                   f"{w.filler_kg * LB_PER_KG:.4f},{w.filler_kg:.4f},{w.arc_min:.1f},{w.total_min:.1f},"
                   f"{w.gas_cuft:.2f},{w.gas_cuft / CUFT_PER_L:.1f}")
    T = est.total
    out.append(f"TOTAL ({len(est.welds)} joints),,,,,,{inch(T('length_mm')):.2f},{T('length_mm'):.1f},,"
               f"{T('filler_kg') * LB_PER_KG:.4f},{T('filler_kg'):.4f},{T('arc_min'):.1f},"
               f"{T('total_min'):.1f},{T('gas_cuft'):.2f},{T('gas_cuft') / CUFT_PER_L:.1f}")
    return "\n".join(out) + "\n"


def assumptions(est):
    s = est.settings
    v = s.value
    return (f"{s.process}: fillet leg {s.leg_factor:g} x the thinner wall, travel {v('travel_ipm'):g} in/min "
            f"({v('travel_ipm') * MM_PER_IN:.0f} mm/min) per pass, arc on {v('arc_share') * 100:.0f} % of welding "
            f"time, {s.fitup_min:g} min fit and tack per joint, gas {v('gas_cfh'):g} cfh "
            f"({v('gas_cfh') / CUFT_PER_L / 60:.1f} L/min), purge {s.purge_cfh:g} cfh, "
            f"{v('efficiency') * 100:.0f} % of the filler ends up in the weld.")


def summary(est):
    T, L = est.total, []
    L.append(f"{len(est.welds)} welds, {inch(T('length_mm')):.1f} in ({T('length_mm'):.0f} mm) of weld")
    L.append(f"Filler {T('filler_kg') * LB_PER_KG:.2f} lb ({T('filler_kg'):.2f} kg), "
             f"gas {T('gas_cuft'):.0f} cu ft ({T('gas_cuft') / CUFT_PER_L:.0f} L)")
    L.append(f"Arc time {T('arc_min') / 60:.1f} h, fit and weld {T('total_min') / 60:.1f} h")
    if s_any(est.settings):
        c = est.cost
        L.append(f"Cost ${sum(c.values()):,.2f} (labor ${c['labour']:,.2f}, filler ${c['filler']:,.2f}, "
                 f"gas ${c['gas']:,.2f})")
    return "\n".join(L)


def s_any(s):
    return any((s.rate_per_h, s.filler_per_lb, s.gas_per_cuft))


def build_pdf(est, path, job, primary="in"):
    from .packet import Writer, L2
    from .pdfwriter import PDF
    pdf = PDF()
    w = Writer(pdf, f"TubeFab weld estimate - {job}", primary)
    w.new_page("Weld estimate")
    for ln in summary(est).splitlines():
        w.para(ln, 9, True)
    unit = "in / mm" if primary == "in" else "mm / in"
    w.table([("Joint", 3.2, "left"), ("Type", 0.8, "left"), (f"OD {unit}", 1.5, "right"),
             (f"Wall {unit}", 1.4, "right"), (f"Weld {unit}", 1.7, "right"), ("Passes", 0.7, "right"),
             ("Filler lb / kg", 1.4, "right"), ("Arc min", 0.8, "right"), ("Total min", 0.9, "right")],
            [(x.joint[:40], x.kind, L2(x.od_mm, primary), L2(x.wall_mm, primary), L2(x.length_mm, primary),
              x.passes, f"{x.filler_kg * LB_PER_KG:.3f} / {x.filler_kg:.3f}", f"{x.arc_min:.1f}",
              f"{x.total_min:.1f}") for x in est.welds])
    w.y -= 8
    w.h2("How it was worked out")
    w.para("Measured: weld lengths follow the real joint line on each tube's OD.")
    w.para("Assumed: " + assumptions(est))
    for n in est.notes:
        w.para(n)
    w.para("An estimate for quoting. It is not a weld procedure or a strength check.")
    pdf.save(path)
