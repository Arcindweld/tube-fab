"""Rulebook compliance engine.

evaluate(project, rules, gussets) -> Report

`rules` (stored in Project.rules) holds the vehicle data the checks need:

  pack               rule pack id (packs.PACKS)
  weight_lb          vehicle weight on the pack's weight basis
  homologation_year  year the car / cage is homologated or first logbooked
  route              "custom" (built to the drawings) | "homologated" (FIA/ASN form)
  open_car           True for open cockpit cars
  up, forward        vehicle frame axes in model coordinates
  driver_side        "left" | "right"
  occupants          number of seats (double diagonal rules)
  helmets            [{"center": [x,y,z] mm, "radius_mm": 150}]   (seated helmet)
  shoulder_point     [x,y,z] mm, driver shoulder (harness bar height / angle)
  door               {"sill_h_mm": .., "top_h_mm": ..}  door aperture heights (along up)
  axles              {"front": [x,y,z], "rear": [x,y,z]}  axle centre points
  plates             foot plate spec {"method": "welded"|"bolted", "thickness_mm",
                     "area_cm2", "min_side_mm", "max_side_mm", "bolts", "bolt_mm",
                     "grade", "backing": bool}
  confirmed          {checklist_id: True}  items the user has verified

Every check reports what was measured, what is required and the rule
reference.  Statuses:
  PASS / FAIL / WARN   measured against the pack
  CHECK                needs data or a shop verification the model cannot give
  INFO                 reported, not scored
  NA                   does not apply to this car / structure
"""
import copy
import datetime
import math
from dataclasses import dataclass, field

from ..vec import V3, v3, rotate
from ..units import inch, LB_PER_KG
from .roles import ROLES, Frame, assign, sample_cl, hoop_info
from .packs import (get_pack, MILD_SEAMLESS, MILD_DOM, MILD_ERW, ALLOY_4130, ALLOY_T45, DOCOL,
                    NOT_INCLUDED)

IN = 25.4
SCORED = ("PASS", "FAIL", "WARN", "CHECK")
GRADES = {"4.6": 1, "5": 2, "8.8": 2, "8": 3, "10.9": 3, "12.9": 4}


@dataclass
class Check:
    id: str
    title: str
    ref: str
    status: str
    measured: str = ""
    required: str = ""
    tubes: list = field(default_factory=list)
    group: str = ""
    weight: float = 1.0
    note: str = ""

    def to_dict(self):
        return dict(self.__dict__)


@dataclass
class Report:
    pack: dict
    rules: dict
    checks: list
    members: list
    ghosts: list
    score: int
    compliance_pct: float
    verdict: str
    counts: dict
    notes: list

    def failing_tubes(self, exclude=()):
        """Tubes named by FAIL checks (checks whose id starts with an `exclude` prefix skipped)."""
        out = set()
        for c in self.checks:
            if c.status == "FAIL" and not any(c.id.startswith(e) for e in exclude):
                out.update(c.tubes)
        return sorted(out)

    def to_dict(self):
        return {"pack": self.pack["id"], "verdict": self.verdict, "score": self.score,
                "compliance_pct": self.compliance_pct, "counts": self.counts,
                "checks": [c.to_dict() for c in self.checks], "members": self.members,
                "notes": self.notes,
                "ghosts": [{"p0": list(g["p0"]), "p1": list(g["p1"]), "label": g["label"]}
                           for g in self.ghosts]}


# ---------------------------------------------------------------------------
# formatting (always both units)
# ---------------------------------------------------------------------------

def L(v_mm):
    return f"{inch(v_mm):.2f} in / {v_mm:.0f} mm"


def SZ(od, wall):
    return f'{inch(od):.3f} x {inch(wall):.3f} in ({od:.1f} x {wall:.2f} mm)'


def W(lb):
    return f"{lb:,.0f} lb ({lb / LB_PER_KG:,.0f} kg)"


def material_class(m):
    s = (m or "").lower()
    if "docol" in s:
        return DOCOL
    if any(k in s for k in ("4130", "chromoly", "chrome moly", "crmo", "25crmo4")):
        return ALLOY_4130
    if "t45" in s:
        return ALLOY_T45
    if any(k in s for k in ("stainless", "alumin", "6061", "6063", "ti ", "ti-", "titanium")) \
            or s.startswith("ti"):
        return "non_steel"
    if any(k in s for k in ("erw", "hrew", "crew")):
        return MILD_ERW
    if "dom" in s:
        return MILD_DOM
    if any(k in s for k in ("seamless", "cds", "e235", "e355", "st52", "st35", "cold drawn")):
        return MILD_SEAMLESS
    if "s355" in s:
        return "structural"
    return "unknown"


MAT_NAMES = {MILD_SEAMLESS: "cold drawn seamless mild/carbon steel", MILD_DOM: "DOM mild steel",
             MILD_ERW: "ERW mild steel", ALLOY_4130: "4130 / 25CrMo4 alloy", ALLOY_T45: "T45",
             DOCOL: "Docol R8", "non_steel": "non-steel", "structural": "hot-finished structural",
             "unknown": "unrecognised material"}


def mat_group(cls):
    return "alloy" if cls in (ALLOY_4130, ALLOY_T45, DOCOL) else "mild"


# ---------------------------------------------------------------------------
# context: unsplit solve + roles + vehicle frame
# ---------------------------------------------------------------------------

class Ctx:
    def __init__(self, project, pack, rules):
        from ..project import solve
        p2 = copy.deepcopy(project)
        p2.settings.split_crossings = False
        self.sol = solve(p2)
        self.geoms = self.sol.geoms
        self.pack, self.rules = pack, rules
        self.fr = Frame(rules.get("up", (0, 0, 1)), rules.get("forward", (0, 1, 0)),
                        rules.get("driver_side", "left"))
        user = {t.id: getattr(t, "role", "") for t in self.sol.tubes}
        self.roles, self.auto = assign(self.geoms, self.sol.joints, self.fr, user)
        self.tube = {t.id: t for t in self.sol.tubes}
        self.samples = {t: sample_cl(g, 8.0) for t, g in self.geoms.items()}
        allp = [p for s in self.samples.values() for p in s] or [V3(0, 0, 0)]
        self.hmin = min(self.fr.h(p) for p in allp)
        self.hmax = max(self.fr.h(p) for p in allp)
        self.H = max(self.hmax - self.hmin, 1.0)
        self.weight_lb = rules.get("weight_lb")
        self.year = int(rules.get("homologation_year") or datetime.date.today().year)
        self.route = rules.get("route", "custom")
        self.open_car = bool(rules.get("open_car", False))
        self.helmets = [(v3(h["center"]), float(h.get("radius_mm", 150.0)))
                        for h in rules.get("helmets", []) if h.get("center")]
        self.confirmed = rules.get("confirmed", {})
        # main hoop reference
        mains = self.by_role("main_hoop")
        self.main = mains[0] if mains else None
        if self.main:
            mp = self.samples[self.main]
            self.r0 = (max(self.fr.r(p) for p in mp) + min(self.fr.r(p) for p in mp)) / 2
            self.f_main = sum(self.fr.f(p) for p in mp) / len(mp)
            self.main_info = hoop_info(self.geoms[self.main], self.fr)
        else:
            self.r0 = sum(self.fr.r(p) for p in allp) / len(allp)
            self.f_main = min(self.fr.f(p) for p in allp)
            self.main_info = None
        self.feet = self._feet()

    # -- helpers ---------------------------------------------------------
    def by_role(self, role):
        return [t for t, r in self.roles.items() if r == role]

    def top(self, tid):
        return max(self.samples[tid], key=self.fr.h)

    def side(self, tid):
        g = self.geoms[tid]
        mid = (g.end_point("A") + g.end_point("B")) * 0.5
        return self.fr.side(mid, self.r0)

    def _feet(self):
        out = []
        plates = {(p["tube"], p["end"]) for p in self.sol.project.plates}
        for tid, g in self.geoms.items():
            if g.tube.closed:
                continue
            for e in "AB":
                P = g.end_point(e)
                j = self.sol.joints.get((tid, e))
                cands = j.candidates if j else []
                frame_host = any(self.roles.get(h) == "rocker_bar" for h, _ in cands)
                low = self.fr.h(P) - self.hmin < 0.2 * self.H
                if low and (not cands or frame_host or (tid, e) in plates):
                    out.append((tid, e, P))
        return out

    def upper_bends(self, tid):
        """(bend, arc midpoint) of the bends in the top 40 % of the cage height."""
        g = self.geoms[tid]
        out = []
        for b in g.bends:
            mid = b.center + rotate(b.t_start - b.center, b.normal, b.angle / 2)
            if self.fr.h(mid) - self.hmin > 0.6 * self.H:
                out.append((b, mid))
        return out

    def corner(self, tid, side):
        ub = self.upper_bends(tid)
        if not ub:
            return None
        if side == "driver":
            pick = min if self.fr.driver_side == "left" else max
        else:
            pick = max if self.fr.driver_side == "left" else min
        return pick(ub, key=lambda x: self.fr.r(x[1]))[1]

    def hi_lo(self, tid):
        g = self.geoms[tid]
        a, b = g.end_point("A"), g.end_point("B")
        return (a, b) if self.fr.h(a) >= self.fr.h(b) else (b, a)

    def junctions_except(self, tid):
        """Points where other members meet (joint ends + hoop corner bends)."""
        pts = []
        for (t, e), j in self.sol.joints.items():
            if t == tid or not j.candidates:
                continue
            if all(h == tid for h, _ in j.candidates):
                continue
            pts.append(self.geoms[t].end_point(e))
        for t, r in self.roles.items():
            if r in ("main_hoop", "front_hoop", "lateral_hoop", "halo", "lateral_half") and t != tid:
                pts += [m for _, m in self.upper_bends(t)]
        return pts

    def dist_to_tubes(self, P, tids):
        best = (1e18, None)
        for t in tids:
            r = self.geoms[t].tube.od_mm / 2
            for q in self.samples[t]:
                d = (q - P).norm() - r
                if d < best[0]:
                    best = (d, t)
        return best


def _ok(cond):
    return "PASS" if cond else "FAIL"


# ---------------------------------------------------------------------------
# individual check groups
# ---------------------------------------------------------------------------

def check_weight(ctx, out):
    p = ctx.pack
    if p.get("max_weight_lb") and ctx.weight_lb and ctx.weight_lb > p["max_weight_lb"]:
        out.append(Check("weight_limit", "Vehicle weight limit for this cage spec", p["max_weight_ref"],
                         "WARN", W(ctx.weight_lb), f"<= {W(p['max_weight_lb'])} or prior approval",
                         group="Materials and sizes"))


def check_materials(ctx, out):
    p = ctx.pack
    m = p["materials"]
    allowed = set(m["allowed"])
    if ctx.route == "homologated":
        allowed |= set(m.get("homologated_extra", []))
    classes = {}
    for tid, t in ctx.tube.items():
        c = material_class(t.material)
        classes.setdefault(c, []).append(tid)
    bad = {c: ts for c, ts in classes.items() if c not in allowed}
    verify = {c: ts for c, ts in bad.items() if c in m.get("verify", [])}
    for c in verify:
        bad.pop(c)
    desc = ", ".join(f"{MAT_NAMES.get(c, c)} ({len(ts)})" for c, ts in classes.items())
    if bad:
        out.append(Check("material", "Tube material", m["ref"], "FAIL", desc,
                         m.get("spec", ", ".join(MAT_NAMES[a] for a in m["allowed"])),
                         tubes=sorted(t for ts in bad.values() for t in ts), group="Materials and sizes",
                         weight=3.0, note="not allowed: " + ", ".join(MAT_NAMES.get(c, c) for c in bad)
                         + (". " + m["fail_note"] if m.get("fail_note") and MILD_DOM in bad else "")))
    else:
        out.append(Check("material", "Tube material", m["ref"], "PASS", desc,
                         m.get("spec", ""), group="Materials and sizes", weight=3.0))
    if verify:
        out.append(Check("material_verify", "Material needs checking against the listed materials",
                         m["ref"], "CHECK", ", ".join(MAT_NAMES[c] for c in verify), m.get("spec", ""),
                         tubes=sorted(t for ts in verify.values() for t in ts), group="Materials and sizes"))
    if m.get("no_mix"):
        groups = {mat_group(c) for c in classes if c not in ("unknown",)}
        out.append(Check("material_mix", "Alloy and mild steel not mixed", m["ref"],
                         _ok(len(groups) <= 1), ", ".join(sorted(groups)), "one family",
                         group="Materials and sizes", weight=2.0))


def member_class(pack, role, has_lateral=False):
    """Size class of a role in a pack, or None when the member may be any size."""
    p = pack
    if role == "optional":
        return None
    if p.get("required_roles_only") is not None and role not in p["required_roles_only"]:
        return None
    if role in p.get("member_class", {}):
        return p["member_class"][role]
    if role in p.get("primary_with_lateral", []) and has_lateral:
        return "primary"
    return p.get("default_class", "secondary")


def _member_class(ctx, role):
    return member_class(ctx.pack, role, bool(ctx.by_role("lateral_hoop")))


def size_rows(pack, cls, mg, weight_lb, bump=0):
    """(rows, problem): the size-table rows that apply.  problem = 'weight' | 'range' | None."""
    rows = [r for r in pack["sizes"] if r["cls"] in (cls, "all") and r["mat"] in ("any", mg)]
    weighted = [r for r in rows if r["lo"] is not None or r["hi"] is not None]
    if not weighted:
        return rows, None
    if weight_lb is None:
        return [], "weight"
    w = weight_lb
    ordered = sorted(weighted, key=lambda r: r["lo"] or 0)
    idx = [i for i, r in enumerate(ordered) if (r["lo"] or 0) <= w and (r["hi"] is None or w <= r["hi"])]
    if not idx:
        return [], "range"
    i = min(idx[0] + bump, len(ordered) - 1)
    return [ordered[i]], None


def required_sizes(pack, role, weight_lb, mg="mild", has_lateral=False, bump=0):
    """[(od_mm, wall_mm)] that satisfy the pack for a role (any one passes), or None for
    'any size'.  Raises ValueError when the weight is needed but missing / out of range."""
    cls = member_class(pack, role, has_lateral)
    if cls is None:
        return None
    rows, why = size_rows(pack, cls, mg, weight_lb, bump)
    if why == "weight":
        raise ValueError(f"{pack['short']} sizes depend on vehicle weight - enter it")
    if not rows:
        return None
    k = IN if pack["units"] == "in" else 1.0
    return [(a * k, b * k) for r in rows for a, b in r["alts"] + r.get("equiv", [])]


def check_sizes(ctx, out):
    p = ctx.pack
    unit_k = IN if p["units"] == "in" else 1.0
    tol = 0.02  # mm, rounding of nominal sizes
    if ctx.route == "homologated":
        out.append(Check("sizes", "Tube sizes", "homologation form", "INFO",
                         "homologated cage", "per the homologation form", group="Materials and sizes"))
        return
    lim = {l["role"]: l["max_bends"] for r in p.get("geometry", []) if r["type"] == "bend_limits"
           for l in r["limits"]}
    for tid, role in sorted(ctx.roles.items()):
        cls = _member_class(ctx, role)
        if cls is None:
            continue
        t = ctx.tube[tid]
        mg = mat_group(material_class(t.material))
        bump = 0
        if p.get("bend_overflow") and role in lim and len(ctx.geoms[tid].bends) > lim[role]:
            bump = 1
        rows, why = size_rows(p, cls, mg, ctx.weight_lb, bump)
        title = f"Tube size: {tid} ({ROLES[role]})"
        if why == "weight":
            out.append(Check(f"size_{tid}", title, p["sizes"][0]["ref"], "CHECK", SZ(t.od_mm, t.wall_mm),
                             f"enter the vehicle weight ({p['weight_basis']})", [tid], "Materials and sizes"))
            continue
        if not rows:
            continue
        alts = [(a * unit_k, b * unit_k) for r in rows for a, b in r["alts"]]
        eq = [(a * unit_k, b * unit_k) for r in rows for a, b in r.get("equiv", [])]
        ok = any(t.od_mm >= od - tol and t.wall_mm >= wl - tol for od, wl in alts + eq)
        req = " or ".join(SZ(a, b) for a, b in alts)
        if eq:
            req += " (or the printed imperial equivalent)"
        if ctx.weight_lb is not None and rows[0]["lo"] is not None:
            req += f" at {W(ctx.weight_lb)}"
        note = f"bend limit exceeded - next weight class ({p.get('bend_overflow_ref', '')})" if bump else ""
        wt = 3.0 if cls in ("primary", "main", "A", "required", "all") else 1.5
        out.append(Check(f"size_{tid}", title, rows[0]["ref"], _ok(ok), SZ(t.od_mm, t.wall_mm), req,
                         [tid], "Materials and sizes", wt, note))
    if p.get("wall_tol_in"):
        out.append(Check("wall_tol", "Wall thickness manufacturing tolerance", p["sizes"][0]["ref"], "INFO",
                         "", f"minus tolerance <= {p['wall_tol_in']:.3f} in ({p['wall_tol_in'] * IN:.2f} mm)",
                         group="Materials and sizes"))


def check_bends(ctx, out):
    b = ctx.pack.get("bend", {})
    k = b.get("min_clr_d")
    if not k:
        return
    worst, fails = None, []
    for tid, g in ctx.geoms.items():
        for bd in g.bends:
            ratio = bd.radius / g.tube.od_mm
            if worst is None or ratio < worst[0]:
                worst = (ratio, tid, bd.index)
            if ratio < k - 1e-3:
                fails.append(f"{tid} bend {bd.index}: {ratio:.2f}D")
    if worst is None:
        return
    meas = f"smallest CLR {worst[0]:.2f} x OD ({worst[1]} bend {worst[2]})"
    out.append(Check("bend_clr", "Bend centreline radius", b["ref"], "FAIL" if fails else "PASS", meas,
                     f">= {k:g} x OD", sorted({f.split()[0] for f in fails}), "Bends", 2.0,
                     "; ".join(fails[:8])))
    if b.get("mandrel"):
        out.append(Check("bend_mandrel", "Mandrel bends", b["ref"], "CHECK", "", "mandrel bent", [],
                         "Bends"))
    if b.get("ovality"):
        out.append(Check("bend_oval", "Ovality after bending", b["ref"], "CHECK", "",
                         f"min/max OD >= {b['ovality']:.1f} at every bend (measure)", [], "Bends"))


def check_required(ctx, out):
    p = ctx.pack
    missing_roles = set()
    for req in p.get("required", []):
        if req.get("from_year") and ctx.year < req["from_year"]:
            out.append(Check(f"req_{req['id']}", req["title"], req["ref"], "NA",
                             f"year {ctx.year}", f"from {req['from_year']}", group="Required members"))
            continue
        if req.get("min_weight_lb"):
            if ctx.weight_lb is None:
                out.append(Check(f"req_{req['id']}", req["title"], req["ref"], "CHECK", "",
                                 "enter vehicle weight", group="Required members"))
                continue
            if ctx.weight_lb < req["min_weight_lb"]:
                continue
        if ctx.route == "homologated":
            out.append(Check(f"req_{req['id']}", req["title"], req["ref"], "INFO", "",
                             "per the homologation form", group="Required members"))
            continue
        best, best_miss = None, None
        for opt in req["options"]:
            opt = dict(opt)
            if req.get("multi_occupant") and int(ctx.rules.get("occupants", 1)) > 1:
                opt = {k: max(v, req["multi_occupant"]) for k, v in opt.items()}
            miss = {r: n - len(ctx.by_role(r)) for r, n in opt.items() if len(ctx.by_role(r)) < n}
            if best_miss is None or sum(miss.values()) < sum(best_miss.values()):
                best, best_miss = opt, miss
        ok = not best_miss
        per_side = req.get("per_side")
        side_note = ""
        if per_side and ok:
            role = next(iter(best))
            cnt = {"driver": 0, "passenger": 0}
            for t in ctx.by_role(role):
                cnt[ctx.side(t)] += 1
            ok = cnt["driver"] >= per_side and cnt["passenger"] >= per_side
            side_note = f"driver {cnt['driver']}, passenger {cnt['passenger']}"
            if not ok:
                best_miss = {role: per_side}
        if req.get("per_side_driver") and ok:
            role = next(iter(best))
            d = sum(1 for t in ctx.by_role(role) if ctx.side(t) == "driver")
            ok = d >= req["per_side_driver"]
            side_note = f"driver side {d}"
            if not ok:
                best_miss = {role: 1}
        have = ", ".join(f"{ROLES[r].split(' /')[0]} x{len(ctx.by_role(r))}" for r in best)
        need = ", ".join(f"{ROLES[r].split(' /')[0]} x{n}" for r, n in best.items())
        if per_side:
            need += f" ({per_side} per side)"
        status = "PASS" if ok else req.get("severity", "FAIL")
        tubes = [t for r in best for t in ctx.by_role(r)]
        out.append(Check(f"req_{req['id']}", req["title"], req["ref"], status,
                         (have + ("; " + side_note if side_note else "")) or "none", need, tubes,
                         "Required members", 3.0,
                         "" if ok else "missing: " + ", ".join(ROLES[r] for r in best_miss)))
        if not ok:
            missing_roles.update(best_miss)
    return missing_roles


def _leg_lean(ctx, g, end):
    """Rearward lean (deg) of the straight rising from END `end`."""
    s = g.straights[0] if end == "A" else g.straights[-1]
    d = s.d if end == "A" else -s.d
    if ctx.fr.h(g.end_point(end)) > ctx.fr.h(g.end_point("B" if end == "A" else "A")):
        d = -d
    if d.dot(ctx.fr.up) < 0:
        d = -d
    return math.degrees(math.atan2(-d.dot(ctx.fr.fwd), d.dot(ctx.fr.up))), \
        math.degrees(math.acos(max(-1.0, min(1.0, abs(d.dot(ctx.fr.up))))))


def check_geometry(ctx, out):
    p = ctx.pack
    fr = ctx.fr
    G = "Geometry and placement"
    if ctx.route == "homologated":
        out.append(Check("geometry", "Cage geometry", "homologation form", "INFO", "",
                         "per the homologation form", group=G))
        return
    for rule in p.get("geometry", []):
        t = rule["type"]
        ref = rule["ref"]
        if t == "hoop_vertical":
            for tid in ctx.by_role(rule["role"]):
                n = hoop_info(ctx.geoms[tid], fr)["normal"]
                tilt = math.degrees(math.asin(min(1.0, abs(n.dot(fr.up)))))
                out.append(Check(f"vert_{tid}", f"{ROLES[rule['role']]} from vertical", ref,
                                 _ok(tilt <= rule["max_deg"] + 1e-6), f"{tilt:.1f} deg",
                                 f"<= {rule['max_deg']:g} deg", [tid], G, 2.0))
        elif t == "hoop_planar":
            for tid in ctx.by_role(rule["role"]):
                dev = hoop_info(ctx.geoms[tid], fr)["planar_dev"]
                out.append(Check(f"plane_{tid}", f"{ROLES[rule['role']]} in a single plane", ref,
                                 _ok(dev <= rule["max_mm"]), f"max out of plane {L(dev)}",
                                 f"<= {L(rule['max_mm'])} (modelling tolerance)", [tid], G))
        elif t == "single_piece":
            for role in rule["roles"]:
                ids = ctx.by_role(role)
                splits = [o for o, _ in ctx.sol.splits] if hasattr(ctx.sol, "splits") else []
                if role in ("main_hoop",) and len(ids) > 1:
                    out.append(Check(f"piece_{role}", f"{ROLES[role]} one continuous piece", ref, "FAIL",
                                     f"{len(ids)} tubes tagged", "1", ids, G, 2.0))
                for tid in ids:
                    if tid in splits:
                        out.append(Check(f"piece_{tid}", f"{ROLES[role]} one continuous piece", ref,
                                         "FAIL", "split by a crossing tube", "continuous", [tid], G, 2.0))
            out.append(Check("piece_shop", "Hoops bent from one length (no butt joints in the shop)", ref,
                             "CHECK", "", "continuous tube, no crimping or wall failure", group=G))
        elif t == "front_leg_rearward":
            for role in rule["roles"]:
                for tid in ctx.by_role(role):
                    g = ctx.geoms[tid]
                    for e in "AB":
                        if fr.h(g.end_point(e)) - ctx.hmin > 0.3 * ctx.H:
                            continue
                        if ctx.fr.f(g.end_point(e)) < ctx.f_main + 150 and role != "front_hoop":
                            continue          # the rear (vertical) pillar of a lateral hoop
                        lean, _ = _leg_lean(ctx, g, e)
                        out.append(Check(f"lean_{tid}{e}", f"{tid} END {e} front pillar lean", ref,
                                         _ok(lean <= rule["max_deg"] + 1e-6),
                                         f"{lean + 0.0:.1f} deg rearward".replace("-0.0", "0.0"), f"<= {rule['max_deg']:g} deg rearward",
                                         [tid], G))
        elif t == "uprights_vertical":
            for tid, role in ctx.roles.items():
                if role not in ("main_hoop", "front_hoop", "lateral_hoop", "a_pillar", "lateral_half"):
                    continue
                g = ctx.geoms[tid]
                for e in "AB":
                    if fr.h(g.end_point(e)) - ctx.hmin > 0.3 * ctx.H:
                        continue
                    _, ang = _leg_lean(ctx, g, e)
                    out.append(Check(f"upr_{tid}{e}", f"Upright {tid} END {e} from vertical", ref,
                                     _ok(ang <= rule["max_deg"] + 1e-6), f"{ang:.1f} deg",
                                     f"<= {rule['max_deg']:g} deg (else add uprights)", [tid], G))
        elif t in ("backstay_from_vertical", "diagonal_from_vertical"):
            role = "backstay" if t == "backstay_from_vertical" else "main_diagonal"
            for tid in ctx.by_role(role):
                hi, lo = ctx.hi_lo(tid)
                d = (hi - lo).unit()
                ang = math.degrees(math.acos(min(1.0, abs(d.dot(fr.up)))))
                ok = ang >= rule["min_deg"] - 1e-6 and ang <= rule.get("max_deg", 90) + 1e-6
                req = f">= {rule['min_deg']:g} deg" + (f" and <= {rule['max_deg']:g} deg"
                                                       if rule.get("max_deg") else "")
                out.append(Check(f"bsv_{tid}", f"{ROLES[role]} {tid} from vertical", ref, _ok(ok),
                                 f"{ang:.1f} deg", req, [tid], G, 1.5))
        elif t == "backstay_included":
            if not ctx.main_info:
                continue
            n = ctx.main_info["normal"]
            for tid in ctx.by_role("backstay"):
                hi, lo = ctx.hi_lo(tid)
                d = (hi - lo).unit()
                ang = math.degrees(math.asin(min(1.0, abs(d.dot(n)))))
                out.append(Check(f"bsi_{tid}", f"Rear brace {tid} angle to the main hoop", ref,
                                 _ok(ang >= rule["min_deg"] - 1e-6), f"{ang:.1f} deg",
                                 f">= {rule['min_deg']:g} deg included", [tid], G, 1.5))
        elif t == "backstay_below_top":
            if not ctx.main:
                continue
            top_h = fr.h(ctx.top(ctx.main))
            for tid in ctx.by_role("backstay"):
                hi, _ = ctx.hi_lo(tid)
                dz = top_h - fr.h(hi)
                out.append(Check(f"bst_{tid}", f"Rear brace {tid} attachment below hoop top", ref,
                                 _ok(dz <= rule["max_mm"] + 0.5), L(dz), f"<= {L(rule['max_mm'])}",
                                 [tid], G, 1.5))
        elif t == "backstay_top_third":
            if not ctx.main:
                continue
            mp = ctx.samples[ctx.main]
            h0, h1 = min(fr.h(q) for q in mp), max(fr.h(q) for q in mp)
            for tid in ctx.by_role("backstay"):
                hi, _ = ctx.hi_lo(tid)
                frac = (fr.h(hi) - h0) / max(h1 - h0, 1.0)
                out.append(Check(f"btt_{tid}", f"Brace {tid} attached in the top third of the hoop", ref,
                                 _ok(frac >= 2 / 3 - 1e-3), f"at {frac * 100:.0f} % of hoop height",
                                 ">= 67 %", [tid], G))
        elif t == "backstay_from_bend":
            if not ctx.main:
                continue
            ub = [m for _, m in ctx.upper_bends(ctx.main)]
            for tid in ctx.by_role("backstay"):
                hi, _ = ctx.hi_lo(tid)
                if not ub:
                    break
                d = min((hi - m).norm() for m in ub)
                if rule.get("max_mm"):
                    out.append(Check(f"bsb_{tid}", f"Backstay {tid} to the upper outer bend", ref,
                                     _ok(d <= rule["max_mm"]), L(d), f"<= {L(rule['max_mm'])}", [tid], G))
                else:
                    out.append(Check(f"bsb_{tid}", f"Backstay {tid} to the upper outer bend", ref, "INFO",
                                     L(d), rule.get("note", ""), [tid], G))
        elif t == "diagonal_fia":
            if not ctx.main:
                continue
            bsj = [ctx.hi_lo(b)[0] for b in ctx.by_role("backstay")]
            main_feet = [P for tid, e, P in ctx.feet if tid == ctx.main] or \
                [ctx.geoms[ctx.main].end_point(e) for e in "AB"]
            for tid in ctx.by_role("main_diagonal"):
                hi, lo = ctx.hi_lo(tid)
                if bsj:
                    du = min((hi - q).norm() for q in bsj)
                    out.append(Check(f"dgu_{tid}", f"Diagonal {tid} upper end to backstay junction", ref,
                                     _ok(du <= rule["upper_mm"]), L(du), f"<= {L(rule['upper_mm'])}",
                                     [tid], G, 1.5))
                dl = min((lo - q).norm() for q in main_feet)
                out.append(Check(f"dgl_{tid}", f"Diagonal {tid} lower end to mounting foot", ref,
                                 _ok(dl <= rule["lower_mm"]), L(dl), f"<= {L(rule['lower_mm'])}", [tid], G, 1.5))
        elif t == "diagonal_corner":
            if not ctx.main:
                continue
            c = ctx.corner(ctx.main, "driver")
            g = ctx.geoms[ctx.main]
            for tid in ctx.by_role("main_diagonal"):
                hi, lo = ctx.hi_lo(tid)
                if c is not None:
                    du = (hi - c).norm()
                    out.append(Check(f"dgc_{tid}", f"Diagonal {tid} to driver-side upper corner", ref,
                                     _ok(du <= rule["upper_mm"]), L(du), f"<= {L(rule['upper_mm'])}",
                                     [tid], G, 1.5))
                if rule.get("lower_mm"):
                    feet = [g.end_point(e) for e in "AB"]
                    opp = [q for q in feet if fr.side(q, ctx.r0) != "driver"] or feet
                    dl = min((lo - q).norm() for q in opp)
                    out.append(Check(f"dgb_{tid}", f"Diagonal {tid} to the opposite base plate", ref,
                                     _ok(dl <= rule["lower_mm"]), L(dl), f"<= {L(rule['lower_mm'])}",
                                     [tid], G, 1.5))
        elif t == "diagonal_span":
            if not ctx.main:
                continue
            mp = ctx.samples[ctx.main]
            wid = max(fr.r(q) for q in mp) - min(fr.r(q) for q in mp)
            hgt = max(fr.h(q) for q in mp) - min(fr.h(q) for q in mp)
            for tid in ctx.by_role("main_diagonal"):
                a, b = ctx.geoms[tid].end_point("A"), ctx.geoms[tid].end_point("B")
                sw, sh = abs(fr.r(a) - fr.r(b)) / wid, abs(fr.h(a) - fr.h(b)) / hgt
                out.append(Check(f"dgs_{tid}", f"Diagonal {tid} span", ref,
                                 _ok(sw >= rule["width_frac"] and sh >= rule["height_frac"]),
                                 f"{sw * 100:.0f} % width, {sh * 100:.0f} % height",
                                 f">= {rule['width_frac'] * 100:.0f} % width and "
                                 f">= {rule['height_frac'] * 100:.0f} % height", [tid], G))
        elif t == "door_bars":
            cnt = {"driver": 0, "passenger": 0}
            for tid in ctx.by_role("door_bar"):
                cnt[ctx.side(tid)] += 1
            ok = cnt["driver"] >= rule["driver"] and cnt["passenger"] >= rule["passenger"]
            out.append(Check("door_count", "Door bars per side", ref, _ok(ok),
                             f"driver {cnt['driver']}, passenger {cnt['passenger']}",
                             f"driver >= {rule['driver']}, passenger >= {rule['passenger']}"
                             + (" (an X counts as 2)" if rule.get("x_counts") else ""),
                             ctx.by_role("door_bar"), G, 2.0))
        elif t == "door_height":
            door = ctx.rules.get("door") or {}
            if door.get("sill_h_mm") is None or door.get("top_h_mm") is None:
                out.append(Check("door_height", "Door bar height vs door aperture", ref, "CHECK", "",
                                 "enter door sill and top heights", ctx.by_role("door_bar"), G))
                continue
            half = door["sill_h_mm"] + 0.5 * (door["top_h_mm"] - door["sill_h_mm"])
            for side in ("driver", "passenger"):
                ids = [d for d in ctx.by_role("door_bar") if ctx.side(d) == side]
                if not ids:
                    continue
                if rule["mode"] == "upper_min_half":
                    top = max(fr.h(q) for d in ids for q in ctx.samples[d])
                    out.append(Check(f"door_h_{side}", f"Upper door bar height ({side})", ref,
                                     _ok(top >= half - 0.5), L(top - door["sill_h_mm"]) + " above sill",
                                     f">= half the door height ({L(half - door['sill_h_mm'])})", ids, G))
                else:
                    top = max(fr.h(ctx.geoms[d].end_point(e)) for d in ids for e in "AB")
                    out.append(Check(f"door_h_{side}", f"Door bar upper attachment ({side})", ref,
                                     _ok(top <= half + 0.5), L(top - door["sill_h_mm"]) + " above sill",
                                     f"<= half the aperture height ({L(half - door['sill_h_mm'])})", ids, G))
        elif t == "door_angle":
            for tid in ctx.by_role("door_bar"):
                hi, lo = ctx.hi_lo(tid)
                d = (hi - lo).unit()
                ang = math.degrees(math.asin(min(1.0, abs(d.dot(fr.up)))))
                if ang > 30:      # X members are not 'longitudinal' bars
                    continue
                out.append(Check(f"door_a_{tid}", f"Door bar {tid} angle to horizontal", ref,
                                 _ok(ang <= rule["max_deg"]), f"{ang:.1f} deg", f"<= {rule['max_deg']:g} deg",
                                 [tid], G))
        elif t == "door_verticals":
            for side in ("driver", "passenger"):
                ids = [d for d in ctx.by_role("door_bar") if ctx.side(d) == side]
                if len(ids) < 2:
                    continue
                crossing = any(_seg_dist(ctx, a, b) < ctx.geoms[a].tube.od_mm
                               for i, a in enumerate(ids) for b in ids[i + 1:])
                if crossing:
                    out.append(Check(f"door_v_{side}", f"Door bar verticals ({side})", ref, "NA",
                                     "bars form an X", "not needed for an X", ids, G))
                    continue
                v = [d for d in ctx.by_role("door_bar_vertical") if ctx.side(d) == side]
                out.append(Check(f"door_v_{side}", f"Door bar verticals ({side})", ref,
                                 _ok(len(v) >= rule["min"]), str(len(v)), f">= {rule['min']}", ids + v, G))
        elif t == "junction_ends":
            for role in rule["roles"]:
                for tid in ctx.by_role(role):
                    J = ctx.junctions_except(tid)
                    if not J:
                        continue
                    g = ctx.geoms[tid]
                    worst = max(min((g.end_point(e) - q).norm() for q in J) for e in "AB")
                    out.append(Check(f"je_{tid}", f"{ROLES[role]} {tid} ends at junctions", ref,
                                     _ok(worst <= rule["max_mm"]), L(worst), f"<= {L(rule['max_mm'])}",
                                     [tid], G))
        elif t == "windscreen_pillar":
            for tid in ctx.by_role("windscreen_pillar"):
                g = ctx.geoms[tid]
                mb = max([math.degrees(b.angle) for b in g.bends] or [0.0])
                out.append(Check(f"wpb_{tid}", f"Windscreen pillar {tid} bend", ref,
                                 _ok(mb <= rule["max_bend_deg"] + 1e-6), f"{mb:.1f} deg",
                                 f"<= {rule['max_bend_deg']:g} deg", [tid], G))
                hi, lo = ctx.hi_lo(tid)
                J = ctx.junctions_except(tid)
                if J:
                    du = min((hi - q).norm() for q in J)
                    out.append(Check(f"wpu_{tid}", f"Windscreen pillar {tid} upper end to junction", ref,
                                     _ok(du <= rule["upper_mm"]), L(du), f"<= {L(rule['upper_mm'])}", [tid], G))
                front_feet = [P for _, _, P in ctx.feet if fr.f(P) > ctx.f_main + 150]
                if front_feet:
                    dl = min((lo - q).norm() for q in front_feet)
                    out.append(Check(f"wpl_{tid}", f"Windscreen pillar {tid} lower end to front foot", ref,
                                     _ok(dl <= rule["lower_mm"]), L(dl), f"<= {L(rule['lower_mm'])}", [tid], G))
        elif t == "feet":
            n = len(ctx.feet)
            ok = n >= rule["min"] and (rule.get("max") is None or n <= rule["max"])
            req = f">= {rule['min']}" + (f" and <= {rule['max']}" if rule.get("max") else "")
            out.append(Check("feet", "Mounting points", ref, _ok(ok), str(n), req,
                             sorted({t for t, _, _ in ctx.feet}), G, 2.0,
                             "free tube ends in the bottom 20 % of the cage, or on a rocker bar / plate"))
        elif t in ("helmet_clearance", "helmet_below_top", "helmet_line", "hoop_behind_helmet"):
            if rule.get("open_only") and not ctx.open_car:
                continue
            _helmet_rule(ctx, rule, out)
        elif t == "harness_height":
            sp = ctx.rules.get("shoulder_point")
            bars = ctx.by_role("harness_bar")
            if not bars:
                continue
            if not sp:
                out.append(Check("harn_h", "Harness / horizontal brace height", ref, "CHECK", "",
                                 "enter the driver shoulder point", bars, G))
                continue
            sh = fr.h(v3(sp))
            hb = max(sum(fr.h(q) for q in ctx.samples[b]) / len(ctx.samples[b]) for b in bars)
            dz = hb - sh
            ok = dz <= rule.get("max_above_mm", 0.0) + 0.5
            req = "no higher than the shoulders"
            if rule.get("max_below_mm") is not None:
                ok = ok and -dz <= rule["max_below_mm"] + 0.5
                req += f", no more than {L(rule['max_below_mm'])} below"
            out.append(Check("harn_h", "Harness / horizontal brace height", ref, _ok(ok),
                             (L(dz) + " above" if dz >= 0 else L(-dz) + " below") + " shoulder", req, bars, G))
        elif t == "harness_angle":
            sp = ctx.rules.get("shoulder_point")
            bars = ctx.by_role("harness_bar")
            if not bars:
                continue
            if not sp:
                out.append(Check("harn_a", "Shoulder harness angle", ref, "CHECK", "",
                                 "enter the driver shoulder point", bars, G))
                continue
            S = v3(sp)
            q = min((q for b in bars for q in ctx.samples[b]),
                    key=lambda q: abs(fr.r(q) - fr.r(S)))
            horiz = abs(fr.f(S) - fr.f(q))
            down = math.degrees(math.atan2(fr.h(S) - fr.h(q), max(horiz, 1e-6)))
            out.append(Check("harn_a", "Shoulder harness angle (shoulder to bar)", ref,
                             _ok(down <= rule["max_down_deg"]), f"{down:.1f} deg down",
                             f"<= {rule['max_down_deg']:g} deg below horizontal", bars, G))
        elif t == "leg_spacing":
            if not ctx.main:
                continue
            g = ctx.geoms[ctx.main]
            gap = abs(fr.r(g.end_point("A")) - fr.r(g.end_point("B"))) - g.tube.od_mm
            out.append(Check("legs", "Hoop vertical sides apart (inside)", ref,
                             _ok(gap > rule["min_mm"]), L(gap), f"> {L(rule['min_mm'])}", [ctx.main], G))
        elif t == "cage_extent":
            ax = ctx.rules.get("axles") or {}
            if not ax.get("front") or not ax.get("rear"):
                out.append(Check("extent", "Cage longitudinal extent vs axles", ref, "CHECK", "",
                                 "pick the front and rear axle centres", group=G))
                continue
            ff, fr_ = fr.f(v3(ax["front"])), fr.f(v3(ax["rear"]))
            allp = [q for s in ctx.samples.values() for q in s]
            fmax, fmin = max(fr.f(q) for q in allp), min(fr.f(q) for q in allp)
            ok = fmax <= ff + rule["front_mm"] + 0.5 and fmin >= fr_ - rule["rear_mm"] - 0.5
            out.append(Check("extent", "Cage longitudinal extent vs axles", ref, _ok(ok),
                             f"front {L(fmax - ff)} past front axle, rear {L(fr_ - fmin)} past rear axle",
                             f"front <= {L(rule['front_mm'])}, rear <= {L(rule['rear_mm'])}", group=G))
        elif t == "straight_members":
            for role in rule["roles"]:
                for tid in ctx.by_role(role):
                    nb = len(ctx.geoms[tid].bends)
                    out.append(Check(f"str_{tid}", f"{ROLES[role]} {tid} straight", ref, _ok(nb == 0),
                                     f"{nb} bends", "no bends", [tid], G))
                    if rule.get("horizontal"):
                        hi, lo = ctx.hi_lo(tid)
                        ang = math.degrees(math.asin(min(1.0, abs((hi - lo).unit().dot(fr.up)))))
                        out.append(Check(f"hor_{tid}", f"{ROLES[role]} {tid} horizontal", ref,
                                         _ok(ang <= 3.0), f"{ang:.1f} deg", "horizontal (<= 3 deg modelled)",
                                         [tid], G))
        elif t == "bend_limits":
            for lim in rule["limits"]:
                for tid in ctx.by_role(lim["role"]):
                    g = ctx.geoms[tid]
                    nb = len(g.bends)
                    tot = sum(math.degrees(b.angle) for b in g.bends)
                    ok = nb <= lim["max_bends"]
                    req = f"<= {lim['max_bends']} bends"
                    meas = f"{nb} bends"
                    if lim.get("total_deg") and nb:
                        c, tol = lim["total_deg"]
                        ok = ok and abs(tot - c) <= tol + 1e-6
                        req += f", total {c:g} +/- {tol:g} deg"
                        meas += f", total {tot:.1f} deg"
                    if lim["role"] == "a_pillar":
                        req = req.replace("bends", "bends (down tubes)")
                    out.append(Check(f"bl_{tid}", f"{ROLES[lim['role']]} {tid} bends", ref, _ok(ok), meas, req,
                                     [tid], G))
        elif t == "same_od":
            if not ctx.main:
                continue
            od = ctx.geoms[ctx.main].tube.od_mm
            for role in rule["roles"]:
                for tid in ctx.by_role(role):
                    o = ctx.geoms[tid].tube.od_mm
                    out.append(Check(f"od_{tid}", f"{ROLES[role]} {tid} same diameter as the roll bar", ref,
                                     _ok(o >= od - 0.05), SZ(o, ctx.geoms[tid].tube.wall_mm),
                                     f"OD {inch(od):.3f} in ({od:.1f} mm)", [tid], G))


def _seg_dist(ctx, a, b):
    return min((p - q).norm() for p in ctx.samples[a] for q in ctx.samples[b])


def _helmet_rule(ctx, rule, out):
    fr = ctx.fr
    G = "Occupant clearance"
    t, ref = rule["type"], rule["ref"]
    if not ctx.helmets:
        out.append(Check(t, "Helmet clearance (" + t.replace("_", " ") + ")", ref, "CHECK", "",
                         "place the seated helmet(s)", group=G))
        return
    for i, (c, r) in enumerate(ctx.helmets, 1):
        if t == "helmet_clearance":
            ids = list(ctx.geoms)
            if rule.get("forward_only"):
                ids = [x for x in ids if max(fr.f(q) for q in ctx.samples[x]) > fr.f(c)]
            d, tid = ctx.dist_to_tubes(c, ids)
            gap = d - r
            out.append(Check(f"hc{i}", f"Helmet {i} to nearest tube" + (" (forward of seat back)"
                                                                        if rule.get("forward_only") else ""),
                             ref, _ok(gap >= rule["min_mm"]), f"{L(gap)} ({tid})", f">= {L(rule['min_mm'])}",
                             [tid] if tid else [], G, 2.0))
        elif t == "helmet_below_top":
            hoops = ctx.by_role(rule["role"])
            if not hoops:
                continue
            top = max(fr.h(ctx.top(x)) for x in hoops) - ctx.geoms[hoops[0]].tube.od_mm / 2
            gap = top - (fr.h(c) + r)
            ok = gap >= rule["min_mm"]
            note = ""
            if not ok and rule.get("alt_roof_mm"):
                note = f"also passes if the bar is within {L(rule['alt_roof_mm'])} of the roof"
            out.append(Check(f"ht{i}", f"Hoop top above helmet {i}", ref, "PASS" if ok else
                             ("WARN" if note else "FAIL"), L(gap), f">= {L(rule['min_mm'])}", hoops, G, 2.0,
                             note))
        elif t == "helmet_line":
            fronts = ctx.by_role("front_hoop") + ctx.by_role("halo") + ctx.by_role("lateral_hoop")
            if not ctx.main or not fronts:
                continue
            a = ctx.top(ctx.main)
            b = max((ctx.top(x) for x in fronts), key=fr.f)
            fa, fb = fr.f(a), fr.f(b)
            if abs(fb - fa) < 1e-6:
                continue
            k = (fr.f(c) - fa) / (fb - fa)
            line_h = fr.h(a) + k * (fr.h(b) - fr.h(a))
            gap = line_h - (fr.h(c) + r)
            out.append(Check(f"hl{i}", f"Helmet {i} below the line across the hoop tops", ref,
                             _ok(gap >= rule["min_mm"]), L(gap), f">= {L(rule['min_mm'])}", [ctx.main], G, 2.0))
        elif t == "hoop_behind_helmet":
            if not ctx.main:
                continue
            fh = fr.f(ctx.top(ctx.main))
            back = fr.f(c) - r - fh
            ok = back >= -0.5 and (rule.get("max_mm") is None or back <= rule["max_mm"])
            req = "helmet in front of the hoop" + (f", hoop within {L(rule['max_mm'])} behind"
                                                   if rule.get("max_mm") else "")
            out.append(Check(f"hb{i}", f"Main hoop behind helmet {i}", ref, _ok(ok), L(back), req,
                             [ctx.main], G, 2.0))


def _grade_ok(have, need):
    return GRADES.get(str(have), 0) >= GRADES.get(str(need), 0)


def check_plates(ctx, out):
    rule = ctx.pack.get("plates")
    if not rule:
        return
    G, ref = "Mounting plates", rule["ref"]
    spec = ctx.rules.get("plates")
    if not spec:
        out.append(Check("plates", "Foot / mounting plates", ref, "CHECK", "",
                         "enter the foot plate spec", group=G))
        return
    meth = spec.get("method", "welded")
    t = spec.get("thickness_mm")
    res = []

    def add(id_, title, ok, meas, req):
        res.append(Check(id_, title, ref, _ok(ok), meas, req, group=G, weight=1.5))

    if t is not None:
        if rule.get("min_thickness_mm"):
            add("pl_t", "Plate thickness", t >= rule["min_thickness_mm"] - 1e-3, L2(t),
                f">= {L2(rule['min_thickness_mm'])}")
        if meth == "welded" and rule.get("welded_t_mm"):
            lo, hi = rule["welded_t_mm"]
            add("pl_tw", "Welded plate thickness", t >= lo - 1e-3 and (hi is None or t <= hi + 1e-3), L2(t),
                f">= {L2(lo)}" + (f" and <= {L2(hi)}" if hi else ""))
        if meth == "bolted" and rule.get("bolted_t_mm"):
            add("pl_tb", "Bolted plate thickness", t >= rule["bolted_t_mm"] - 1e-3, L2(t),
                f">= {L2(rule['bolted_t_mm'])}")
        if meth == "bolted" and rule.get("bolted_t_min") == "tube_wall":
            wmax = max((ctx.tube[x].wall_mm for x, _, _ in ctx.feet), default=0.0)
            add("pl_tw2", "Bolted plate at least the tube wall", t >= wmax - 1e-3, L2(t), f">= {L2(wmax)}")
        if rule.get("max_t_mm"):
            add("pl_tmax", "Plate thickness", t <= rule["max_t_mm"] + 1e-3, L2(t), f"<= {L2(rule['max_t_mm'])}")
    a = spec.get("area_cm2")
    if a is not None:
        if rule.get("min_area_cm2"):
            add("pl_a", "Plate area", a >= rule["min_area_cm2"] - 1e-3, A2(a), f">= {A2(rule['min_area_cm2'])}")
        if rule.get("max_area_cm2"):
            add("pl_amax", "Plate area", a <= rule["max_area_cm2"] + 1e-3, A2(a), f"<= {A2(rule['max_area_cm2'])}")
        nt = rule.get("national_table")
        if nt and ctx.weight_lb:
            kg = ctx.weight_lb / LB_PER_KG
            row = next(r for r in nt if r[0] is None or kg <= r[0])
            res.append(Check("pl_nat", "National alternative foot area (Table J-3)", ref,
                             "PASS" if a >= row[1] else "INFO", A2(a), f">= {A2(row[1])}, min side {L(row[2])}",
                             group=G))
    if spec.get("min_side_mm") is not None and rule.get("min_side_mm"):
        add("pl_smin", "Plate side length", spec["min_side_mm"] >= rule["min_side_mm"] - 0.5,
            L(spec["min_side_mm"]), f">= {L(rule['min_side_mm'])}")
    if spec.get("max_side_mm") is not None and rule.get("max_side_mm"):
        add("pl_smax", "Plate side length", spec["max_side_mm"] <= rule["max_side_mm"] + 0.5,
            L(spec["max_side_mm"]), f"<= {L(rule['max_side_mm'])}")
    if meth == "bolted":
        if rule.get("welded_only"):
            res.append(Check("pl_bolt", "Mounting plates welded to the structure", ref, "FAIL", "bolted",
                             "fully welded", group=G, weight=2.0))
        if rule.get("min_bolts") and spec.get("bolts") is not None:
            add("pl_n", "Bolts per plate", spec["bolts"] >= rule["min_bolts"], str(spec["bolts"]),
                f">= {rule['min_bolts']}")
        if rule.get("min_bolt_mm") and spec.get("bolt_mm") is not None:
            add("pl_d", "Bolt diameter", spec["bolt_mm"] >= rule["min_bolt_mm"] - 0.05, L2(spec["bolt_mm"]),
                f">= {L2(rule['min_bolt_mm'])}")
        if rule.get("min_grade") and spec.get("grade"):
            add("pl_g", "Bolt grade", _grade_ok(spec["grade"], rule["min_grade"]), str(spec["grade"]),
                f">= {rule['min_grade']}")
        if rule.get("bolted_backing") or rule.get("both_sides"):
            add("pl_bk", "Backing / counter plate", bool(spec.get("backing")),
                "yes" if spec.get("backing") else "no", "equal plate on the opposite side")
        if rule.get("bolt_angle_deg"):
            res.append(Check("pl_ang", "Angle between bolts", ref, "CHECK", "",
                             f">= {rule['bolt_angle_deg']:g} deg", group=G))
        if rule.get("backstay"):
            res.append(Check("pl_bs", "Backstay feet", ref, "CHECK", "",
                             f">= {rule['backstay']['min_bolts']} bolts, >= {A2(rule['backstay']['min_area_cm2'])}"
                             " (or one bolt in double shear)", group=G))
    if rule.get("plate_in"):
        w_, h_, t_ = rule["plate_in"]
        res.append(Check("pl_nhra", "Floor plates (unibody, stock floor)", ref, "CHECK",
                         "", f"{w_} x {h_} x {t_} in top and bottom, >= {rule['min_bolts']} x 3/8 in bolts", group=G))
    out.extend(res)


def L2(v):
    return f"{inch(v):.3f} in / {v:.2f} mm"


def A2(cm2):
    return f"{cm2 / 6.4516:.1f} sq in / {cm2:.0f} cm2"


def check_gussets(ctx, out, gussets):
    rule = ctx.pack.get("gussets")
    if not rule:
        return
    G, ref = "Gussets", rule["ref"]
    if rule.get("from_year") and ctx.year < rule["from_year"]:
        return
    if not gussets:
        st = "FAIL" if rule.get("required") else ("CHECK" if rule.get("min_per_junction") else "INFO")
        if rule.get("recommend"):
            st = "INFO"
        req = "gussets at junctions" + (f" (>= {rule['min_per_junction']} per listed junction)"
                                        if rule.get("min_per_junction") else "")
        out.append(Check("gus_none", "Gussets", ref, st, "none modelled",
                         req + (" - recommended" if rule.get("recommend") else ""), group=G))
        return
    nodes = []
    for (tid, e), j in ctx.sol.joints.items():
        if j.candidates:
            ods = [ctx.geoms[tid].tube.od_mm] + [ctx.geoms[h].tube.od_mm for h, _ in j.candidates]
            nodes.append((ctx.geoms[tid].end_point(e), max(ods)))
    for i, g in enumerate(gussets, 1):
        poly = [v3(p) for p in g["poly3d"]]
        cen = poly[0]
        for q in poly[1:]:
            cen = cen + q
        cen = cen * (1.0 / len(poly))
        node, D = min(nodes, key=lambda n: (n[0] - cen).norm()) if nodes else (cen, 0.0)
        leg = max((q - node).norm() for q in poly)
        tk = g.get("thickness", 0.0)
        if rule.get("min_t_mm"):
            out.append(Check(f"gus_t{i}", f"Gusset {i} thickness", ref, _ok(tk >= rule["min_t_mm"] - 1e-3),
                             L2(tk), f">= {L2(rule['min_t_mm'])}", group=G))
        if rule.get("max_t_mm"):
            out.append(Check(f"gus_tm{i}", f"Gusset {i} thickness", ref, _ok(tk <= rule["max_t_mm"] + 1e-3),
                             L2(tk), f"<= {L2(rule['max_t_mm'])}", group=G))
        if rule.get("leg_min_d") and D:
            ok = rule["leg_min_d"] * D - 1 <= leg <= rule["leg_max_d"] * D + 1
            out.append(Check(f"gus_l{i}", f"Gusset {i} extent from the junction", ref, _ok(ok),
                             f"{L(leg)} = {leg / D:.1f} x D", f"{rule['leg_min_d']:g}-{rule['leg_max_d']:g} x D "
                             f"({L(rule['leg_min_d'] * D)} - {L(rule['leg_max_d'] * D)})", group=G))
        if rule.get("min_leg_mm"):
            out.append(Check(f"gus_lm{i}", f"Gusset {i} leg", ref, _ok(leg >= rule["min_leg_mm"] - 1), L(leg),
                             f">= {L(rule['min_leg_mm'])}", group=G))
    if rule.get("max_r_d"):
        out.append(Check("gus_r", "Gusset apex cut-out radius / holes", ref, "CHECK", "",
                         f"radius <= {rule['max_r_d']:g} x D, holes <= D", group=G))


def check_list(ctx, out):
    for c in ctx.pack.get("checklist", []):
        ap = c.get("applies", {})
        if ap.get("route") and ap["route"] != ctx.route:
            continue
        done = bool(ctx.confirmed.get(c["id"]))
        out.append(Check(f"cl_{c['id']}", c["text"], c["ref"], "PASS" if done else "CHECK",
                         "confirmed" if done else "", "shop / inspection item", group="Checklist",
                         weight=1.0))
    if ctx.route == "homologated":
        done = bool(ctx.confirmed.get("homol_form"))
        out.append(Check("cl_homol_form", "Homologation form, extension and ID plate on hand; cage built "
                         "and fitted exactly as homologated", "homologation", "PASS" if done else "CHECK",
                         group="Checklist", weight=3.0))


# ---------------------------------------------------------------------------
# ghost bars: suggested members for what is missing
# ---------------------------------------------------------------------------

def ghosts(ctx, missing):
    out = []
    if not ctx.main:
        return out
    fr = ctx.fr
    g = ctx.geoms[ctx.main]
    feet = [g.end_point(e) for e in "AB"]
    cd = ctx.corner(ctx.main, "driver")
    cp = ctx.corner(ctx.main, "passenger")
    if "main_diagonal" in missing and cd is not None:
        opp = [q for q in feet if fr.side(q, ctx.r0) != "driver"] or feet
        out.append({"p0": cd, "p1": opp[0], "label": "main hoop diagonal"})
    if "backstay" in missing:
        for c in (cd, cp):
            if c is None:
                continue
            h = fr.h(c) - ctx.hmin
            p1 = c - fr.up * h - fr.fwd * (h * math.tan(math.radians(40)))
            out.append({"p0": c, "p1": p1, "label": "backstay (40 deg)"})
    if "harness_bar" in missing and len(feet) == 2 and cd is not None:
        hh = ctx.hmin + 0.62 * ctx.H
        pts = []
        for q in feet:
            loc = min(ctx.samples[ctx.main], key=lambda s: abs(fr.h(s) - hh) + 0.01 * (s - q).norm())
            pts.append(loc)
        out.append({"p0": pts[0], "p1": pts[1], "label": "harness bar"})
    if "door_bar" in missing:
        fronts = [t for t in ctx.roles if ctx.roles[t] in ("front_hoop", "a_pillar", "lateral_hoop",
                                                           "lateral_half")]
        if fronts:
            for side in ("driver", "passenger"):
                mq = [q for q in ctx.samples[ctx.main] if fr.side(q, ctx.r0) == side]
                fq = [q for t in fronts for q in ctx.samples[t] if fr.side(q, ctx.r0) == side
                      and fr.f(q) > ctx.f_main + 200]
                if not mq or not fq:
                    continue
                for frac in (0.25, 0.45):
                    hh = ctx.hmin + frac * ctx.H
                    a = min(mq, key=lambda s: abs(fr.h(s) - hh))
                    b = min(fq, key=lambda s: abs(fr.h(s) - hh) - 0.001 * fr.f(s))
                    out.append({"p0": a, "p1": b, "label": f"door bar ({side})"})
    if "roof_bar" in missing:
        fronts = [t for t in ctx.roles if ctx.roles[t] in ("front_hoop", "halo", "lateral_hoop")]
        if fronts and cd is not None and cp is not None:
            ftop = [q for t in fronts for q in ctx.samples[t] if fr.h(q) - ctx.hmin > 0.85 * ctx.H]
            if ftop:
                fd = max((q for q in ftop if fr.side(q, ctx.r0) == "driver"), key=fr.f, default=None)
                fp = max((q for q in ftop if fr.side(q, ctx.r0) != "driver"), key=fr.f, default=None)
                if fd is not None and fp is not None:
                    out.append({"p0": cd, "p1": fp, "label": "roof X"})
                    out.append({"p0": cp, "p1": fd, "label": "roof X"})
    return out


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

def _score(ctx, checks):
    """TubeFab safety score, 0-100: 70 points from the weighted mandatory checks
    (PASS 1, WARN / CHECK 0.5, FAIL 0) plus up to 30 points for reinforcement
    beyond the minimum (the pack's bonus members, double diagonal, two door
    bars per side, occupant envelope placed)."""
    scored = [c for c in checks if c.status in SCORED]
    tot = sum(c.weight for c in scored) or 1.0
    got = sum(c.weight * {"PASS": 1.0, "WARN": 0.5, "CHECK": 0.5, "FAIL": 0.0}[c.status] for c in scored)
    base = 70.0 * got / tot
    extras = ctx.pack.get("bonus", [])
    bonus = sum(20.0 / len(extras) for r in extras if ctx.by_role(r)) if extras else 0.0
    if len(ctx.by_role("main_diagonal")) >= 2:
        bonus += 4.0
    cnt = {"driver": 0, "passenger": 0}
    for t in ctx.by_role("door_bar"):
        cnt[ctx.side(t)] += 1
    if min(cnt.values()) >= 2:
        bonus += 4.0
    if ctx.helmets:
        bonus += 2.0
    return int(round(min(100.0, base + min(30.0, bonus))))


def evaluate(project, rules=None, gussets=None):
    rules = dict(rules if rules is not None else (getattr(project, "rules", None) or {}))
    pack = get_pack(rules.get("pack") or "fia-253-8-2020")
    ctx = Ctx(project, pack, rules)
    checks = []
    check_weight(ctx, checks)
    check_materials(ctx, checks)
    check_sizes(ctx, checks)
    check_bends(ctx, checks)
    missing = check_required(ctx, checks) or set()
    check_geometry(ctx, checks)
    check_plates(ctx, checks)
    check_gussets(ctx, checks, gussets)
    check_list(ctx, checks)
    counts = {s: sum(1 for c in checks if c.status == s) for s in ("PASS", "FAIL", "WARN", "CHECK",
                                                                   "INFO", "NA")}
    scored = [c for c in checks if c.status in SCORED]
    pct = 100.0 * sum(1 for c in scored if c.status == "PASS") / max(len(scored), 1)
    if counts["FAIL"]:
        verdict = "NOT COMPLIANT"
    elif counts["WARN"] or counts["CHECK"]:
        verdict = "INCOMPLETE"
    else:
        verdict = "MEETS"
    notes = []
    if pack.get("note"):
        notes.append(pack["note"])
    if pack["confidence"] != "rulebook":
        notes.append("Partial pack: only the values readable from the source are checked - "
                     "verify against the full current rulebook.")
    if ctx.auto:
        notes.append(f"{len(ctx.auto)} member roles were guessed from geometry - review them "
                     "(Tag Members) before relying on the result.")
    notes.append("Vehicle frame: up " + _ax(ctx.fr.up) + ", forward " + _ax(ctx.fr.fwd) +
                 f", driver {ctx.fr.driver_side}.")
    notes.append("This check measures the model against the rulebook numbers. The scrutineer / "
                 "technical inspector has the final word; always build to the current rulebook.")
    members = [{"id": t, "role": r, "label": ROLES[r], "auto": t in ctx.auto,
                "size": SZ(ctx.tube[t].od_mm, ctx.tube[t].wall_mm), "material": ctx.tube[t].material}
               for t, r in sorted(ctx.roles.items())]
    return Report(pack, rules, checks, members, ghosts(ctx, missing), _score(ctx, checks),
                  round(pct, 1), verdict, counts, notes)


def _ax(v):
    names = [("+X", (1, 0, 0)), ("-X", (-1, 0, 0)), ("+Y", (0, 1, 0)), ("-Y", (0, -1, 0)),
             ("+Z", (0, 0, 1)), ("-Z", (0, 0, -1))]
    for n, a in names:
        if v3(a).dot(v) > 0.999:
            return n
    return f"({v[0]:.2f}, {v[1]:.2f}, {v[2]:.2f})"


def report_text(rep):
    p = rep.pack
    lines = [f"TubeFab rulebook check - {p['body']} {p['short']}",
             f"{p['title']}", f"Edition: {p['edition']}", f"Source: {p['source']}",
             f"Pack confidence: {p['confidence']}", "",
             f"VERDICT: {rep.verdict}   compliance {rep.compliance_pct:.0f} %   safety score {rep.score}/100",
             "counts: " + ", ".join(f"{k} {v}" for k, v in rep.counts.items()), ""]
    for n in rep.notes:
        lines.append("note: " + n)
    lines.append("")
    grp = None
    for c in rep.checks:
        if c.group != grp:
            grp = c.group
            lines += ["", f"== {grp} =="]
        lines.append(f"[{c.status:5}] {c.title}  ({c.ref})")
        if c.measured or c.required:
            lines.append(f"        measured: {c.measured or '-'}   required: {c.required or '-'}")
        if c.tubes:
            lines.append(f"        tubes: {', '.join(c.tubes)}")
        if c.note:
            lines.append(f"        {c.note}")
    lines += ["", "== Members =="]
    for m in rep.members:
        lines.append(f"{m['id']:8} {m['label']:42} {m['size']}  {m['material']}"
                     + ("  (auto)" if m["auto"] else ""))
    if rep.ghosts:
        lines += ["", "== Suggested members (ghost bars) =="]
        for g in rep.ghosts:
            lines.append(f"{g['label']}: {_pt(g['p0'])} -> {_pt(g['p1'])}")
    lines += ["", "Rulebooks not built in: " + "; ".join(f"{k} ({v})" for k, v in NOT_INCLUDED.items())]
    return "\n".join(lines) + "\n"


def _pt(p):
    return "(" + ", ".join(f"{inch(c):.2f} in/{c:.0f} mm" for c in p) + ")"
