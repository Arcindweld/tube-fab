"""Project model and the full solve: joints, assembly order, end cuts,
blank lengths, bend schedules, marks and the design check.
"""
import copy
import json
import math
from dataclasses import dataclass, field

from .dies import DieLibrary, MATERIAL_DENSITY_G_CC
from .tube import Tube, TubeGeometry, Issue
from .vec import v3
from . import cope as C
from . import bending as B
from . import edit as E


@dataclass
class Settings:
    units: str = "in"              # primary display units: "in" | "mm"
    joint_tol_mm: float = 0.75     # end point must lie this close to a host centreline
    fitup_gap_mm: float = 0.0
    cope_profile: str = "fit"      # "fit" (no interference, radial) | "od"
    miter_corners: bool = True
    tabs: bool = False
    tab_width_mm: float = 6.35
    tab_clearance_mm: float = 0.15
    stock_length_mm: float = 6096.0   # 20 ft
    kerf_mm: float = 2.4
    end_trim_mm: float = 6.35         # squared-off stick end
    part_spacing_mm: float = 3.0
    feed: str = "auto"                # "auto" | "A>B" | "B>A"
    add_grip_stock: bool = True       # lengthen blanks that are short for the clamp
    job_name: str = "Untitled"
    tip_relief_mm: float = 0.0        # trim knife-edge cope tails this far below the long point
    split_crossings: bool = True      # split later tubes where they cross an earlier one
    host_radius_mm: float = 25.0      # search radius for re-hosting a brace end
    etch_ids: bool = True             # tube IDs / bend info in mark output
    etch_scale: float = 1.0           # 0.25 .. 4.0
    etch_style: str = "single"        # "single" (single-line) | "stencil" (cut-through)
    weld: dict = field(default_factory=dict)   # weld estimate settings (weldest.WeldSettings)

    def to_dict(self):
        return dict(self.__dict__)

    @staticmethod
    def from_dict(d):
        s = Settings()
        for k, v in d.items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s


@dataclass
class Project:
    tubes: list = field(default_factory=list)
    lib: DieLibrary = field(default_factory=DieLibrary)
    settings: Settings = field(default_factory=Settings)
    assembly_order: list = field(default_factory=list)   # tube ids, base first
    plates: list = field(default_factory=list)  # {"tube":id,"end":"A","point":[..],"normal":[..]}
    joint_overrides: list = field(default_factory=list)  # {"tube","end","kind":"cope|square|miter","hosts":[..]}
    rules: dict = field(default_factory=dict)   # rulebook check: pack + vehicle data (rules.engine)

    def to_json(self):
        return json.dumps({
            "format": "tubefab-project", "version": 1,
            "settings": self.settings.to_dict(),
            "assembly_order": self.assembly_order,
            "plates": self.plates,
            "joint_overrides": self.joint_overrides,
            "rules": self.rules,
            "tubes": [t.to_dict() for t in self.tubes],
            "die_library": json.loads(self.lib.to_json()),
        }, indent=2)

    @staticmethod
    def from_json(text):
        d = json.loads(text)
        lib = DieLibrary.from_json(json.dumps(d["die_library"])) if "die_library" in d \
            else DieLibrary()
        return Project(tubes=[Tube.from_dict(t) for t in d["tubes"]], lib=lib,
                       settings=Settings.from_dict(d.get("settings", {})),
                       assembly_order=d.get("assembly_order", []),
                       plates=d.get("plates", []),
                       joint_overrides=d.get("joint_overrides", []),
                       rules=d.get("rules", {}))


@dataclass
class TubeResult:
    geom: TubeGeometry
    cut_a: C.EndCut
    cut_b: C.EndCut
    z_a: float
    z_b: float
    feed: str
    rows: list
    marks: list
    grip_extra_a_mm: float = 0.0
    grip_extra_b_mm: float = 0.0
    landings: list = field(default_factory=list)   # marks other tubes leave on this one
    step: int = 0

    @property
    def blank_mm(self):
        """Saw length of the straight blank (includes any grip stock)."""
        return self.z_b - self.z_a

    @property
    def tube(self):
        return self.geom.tube


@dataclass
class Joint:
    branch: str
    end: str
    candidates: list          # [(tube_id, "interior"|"A"|"B")]


class Solved:
    def __init__(self, project):
        self.project = project
        self.issues = []
        self.splits = []
        lib, st = project.lib, project.settings
        tubes = [copy.deepcopy(t) for t in project.tubes]
        by_id = {t.id: t for t in tubes}
        # hosted brace ends follow their host; chains (brace on brace on hoop)
        # are resolved by repeating until nothing moves
        geoms = {t.id: TubeGeometry(t, lib) for t in tubes}
        warned = set()
        for _pass in range(8):
            moved_any = False
            for t in tubes:
                for end, h in (t.hosted or {}).items():
                    hg = geoms.get(h.get("host"))
                    if hg is None:
                        alt = E.find_host(geoms, t.points[0 if end == "A" else -1],
                                          st.host_radius_mm, exclude=(t.id,))
                        if alt and not h.get("fixed_if_missing"):
                            h["host"], h["station"] = alt
                            hg = geoms[alt[0]]
                            if (t.id, end) not in warned:
                                self.issues.append(Issue("warning", "REHOSTED",
                                    f"END {end}: host missing, re-hosted to {alt[0]}", t.id))
                                warned.add((t.id, end))
                        else:
                            if (t.id, end) not in warned:
                                self.issues.append(Issue("warning", "HOST_MISSING",
                                    f"END {end}: host {h.get('host')} missing - point kept fixed", t.id))
                                warned.add((t.id, end))
                            continue
                    old = v3(t.points[0 if end == "A" else -1])
                    new = E.resolve_hosted(t, end, hg, h["station"])
                    if (new - old).norm() > 1e-6:
                        moved_any = True
                        geoms[t.id] = TubeGeometry(t, lib)
            if not moved_any:
                break
        # linked mirrors follow their source
        for t in tubes:
            if t.mirror_of:
                src = by_id.get(t.mirror_of.split("|")[0])
                if src is not None:
                    E.refresh_mirror(src, t)
        groups = self._groups(project.assembly_order)
        self.geoms = {t.id: TubeGeometry(t, lib) for t in tubes}
        self.joints = detect_joints(self.geoms, st.joint_tol_mm)
        flat = [i for g in groups for i in g]
        self.order = assembly_order(self.geoms, self.joints, flat, [])
        if st.split_crossings:
            tubes2, self.splits = E.split_crossings(tubes, lib, self.order, st.joint_tol_mm)
            if self.splits:
                tubes = tubes2
                rep_map = dict(self.splits)
                groups = [[p for i in g for p in rep_map.get(i, [i])] for g in groups]
                for old, pieces in self.splits:
                    self.issues.append(Issue("info", "CROSSING_SPLIT",
                        f"crosses an earlier tube - split into {', '.join(pieces)}", old))
                self.geoms = {t.id: TubeGeometry(t, lib) for t in tubes}
                self.joints = detect_joints(self.geoms, st.joint_tol_mm)
                flat = [i for g in groups for i in g]
                self.order = assembly_order(self.geoms, self.joints, flat, [])
        for g in self.geoms.values():
            self.issues.extend(g.issues)
        self.tubes = tubes
        # rank: members of one step share a rank (do not cope to each other)
        self.rank = {}
        if groups:
            for gi, g in enumerate(groups):
                for i in g:
                    self.rank[i] = gi
        n = len(self.rank)
        for i in self.order:
            if i not in self.rank:
                self.rank[i] = n; n += 1
        self.order = sorted(self.order, key=lambda i: self.rank[i])
        if project.assembly_order:
            unknown = [i for g in groups for i in g if i not in self.geoms]
            for u in unknown:
                self.issues.append(Issue("warning", "ORDER", f"assembly order names unknown tube {u}"))
        self.results = {}
        self._cuts()
        self._design_check()

    @staticmethod
    def _groups(order):
        """'A, B+C, D' style entries -> [[A], [B, C], [D]]."""
        out = []
        for e in order:
            parts = [p.strip() for p in str(e).split("+") if p.strip()]
            if parts:
                out.append(parts)
        return out

    # ------------------------------------------------------------------
    def _cuts(self):
        s = self.project.settings
        rank = self.rank
        cuts = {}
        plates = {(p["tube"], p["end"]): p for p in self.project.plates}
        overrides = {(o["tube"], o["end"]): o for o in self.project.joint_overrides}
        for tid, g in self.geoms.items():
            for end in ("A", "B"):
                ov = overrides.get((tid, end))
                if ov:
                    kind = ov.get("kind", "cope")
                    hosts = [h for h in ov.get("hosts", []) if h in self.geoms]
                    if kind == "square" or not hosts:
                        cuts[(tid, end)] = C.square_end(g, end)
                    elif kind == "miter":
                        h = self.geoms[hosts[0]]
                        hend = "A" if (h.end_point("A") - g.end_point(end)).norm() < \
                            (h.end_point("B") - g.end_point(end)).norm() else "B"
                        cuts[(tid, end)] = C.miter_end(g, end, h, hend, s.fitup_gap_mm)
                    else:
                        cut = C.cope_end(g, end, [self.geoms[h] for h in hosts],
                                         s.fitup_gap_mm, s.cope_profile)
                        E.tip_relief(cut, s.tip_relief_mm)
                        cuts[(tid, end)] = cut
                    continue
                if (tid, end) in plates:
                    p = plates[(tid, end)]
                    cuts[(tid, end)] = C.plane_end(g, end, p["point"], p["normal"],
                                                   s.fitup_gap_mm)
                    continue
                j = self.joints.get((tid, end))
                if not j or not j.candidates:
                    cuts[(tid, end)] = C.square_end(g, end)
                    continue
                earlier = [(h, how) for h, how in j.candidates if rank[h] < rank[tid]]
                for h, how in j.candidates:
                    if how == "interior" and rank[h] > rank[tid]:
                        self.issues.append(Issue("warning", "ORDER_LANDING",
                            f"END {end} lands on {h}, which is installed later - "
                            "its end is left square; reorder", tid))
                if not earlier:
                    # this tube goes in first; others fit to it.  Two-tube corner?
                    ends_here = [(h, how) for h, how in j.candidates if how in ("A", "B")]
                    if s.miter_corners and len(j.candidates) == 1 and ends_here:
                        h, hend = ends_here[0]
                        cuts[(tid, end)] = C.miter_end(g, end, self.geoms[h], hend,
                                                       s.fitup_gap_mm)
                    else:
                        cuts[(tid, end)] = C.square_end(g, end)
                    continue
                if (s.miter_corners and len(j.candidates) == 1
                        and earlier[0][1] in ("A", "B")):
                    h, hend = earlier[0]
                    cuts[(tid, end)] = C.miter_end(g, end, self.geoms[h], hend, s.fitup_gap_mm)
                    continue
                hosts = [self.geoms[h] for h, how in earlier]
                cut = C.cope_end(g, end, hosts, s.fitup_gap_mm, s.cope_profile)
                E.tip_relief(cut, s.tip_relief_mm)
                if s.tabs and len(hosts) == 1:
                    try:
                        C.add_tab(cut, g, hosts[0], width_mm=s.tab_width_mm,
                                  clearance_mm=s.tab_clearance_mm)
                    except ValueError as e:
                        cut.issues.append(("warning", "TAB_SKIPPED", str(e)))
                cuts[(tid, end)] = cut
        for tid, g in self.geoms.items():
            ca, cb = cuts[(tid, "A")], cuts[(tid, "B")]
            for cut in (ca, cb):
                for sev, code, msg in cut.issues:
                    self.issues.append(Issue(sev, code, msg, tid))
            z_a, z_b = C.blank_extents(ca, cb, g)
            feed_pref = g.tube.feed or s.feed
            if g.bends:
                if feed_pref == "auto":
                    feed, short, rows = B.choose_feed(g, self.project.lib, z_a, z_b)
                else:
                    feed = feed_pref
                    rows = B.schedule(g, self.project.lib, feed, z_a, z_b)
            else:
                feed, rows = "-", []
            ex_a = ex_b = 0.0
            if rows and s.add_grip_stock and rows[0].grip_short_mm > 0:
                if feed == "A>B":
                    ex_a = rows[0].grip_short_mm
                else:
                    ex_b = rows[0].grip_short_mm
                rows = B.schedule(g, self.project.lib, feed, z_a - ex_a, z_b + ex_b)
            res = TubeResult(geom=g, cut_a=ca, cut_b=cb, z_a=z_a - ex_a, z_b=z_b + ex_b,
                             feed=feed, rows=rows, marks=B.bend_marks(g, z_a - ex_a),
                             grip_extra_a_mm=ex_a, grip_extra_b_mm=ex_b,
                             step=sorted(set(self.rank.values())).index(self.rank[tid]) + 1)
            self.results[tid] = res
        # landing marks onto hosts
        for tid, res in self.results.items():
            for cut in (res.cut_a, res.cut_b):
                for hid, outline in cut.landing.items():
                    host = self.results[hid]
                    ref = cut.landing_ref[hid]
                    host.landings.append({
                        "branch": tid, "end": cut.end, "step": res.step,
                        "station": ref["station"] - host.z_a, "theta": ref["theta"],
                        "outline": [(st - host.z_a, th) for st, th in outline],
                        "slots": [[(st - host.z_a, th) for st, th in tab["slot_outline"]]
                                  for tab in cut.tabs if tab["host"] == hid],
                    })

    def _design_check(self):
        lib = self.project.lib
        for tid, r in self.results.items():
            g = r.geom
            for row in r.rows:
                if not row.grip_ok:
                    what = "added to the blank (trim after bending)" if \
                        (row.seq == 1 and self.project.settings.add_grip_stock) else "NOT added"
                    self.issues.append(Issue("warning", "GRIP",
                        f"bend {row.bend}: straight is {row.grip_short_mm:.1f} mm short of "
                        f"the die clamp ({row.die_name}); extra stock {what}", tid))
            extra = r.grip_extra_a_mm + r.grip_extra_b_mm
            if extra > 0:
                which = "END A" if r.grip_extra_a_mm else "END B"
                self.issues.append(Issue("info", "GRIP_STOCK",
                    f"{extra:.1f} mm grip stock added at {which}; bend first, then cut "
                    f"{which} to its template", tid))
            tail = B.tail_check(g, lib, r.rows) if r.rows else 0.0
            if tail > 0:
                self.issues.append(Issue("warning", "TAIL",
                    f"trailing straight is {tail:.1f} mm short of the die min tail", tid))
            # copes reaching into a bend zone of this tube
            if g.bends:
                first, last = g.straights[0], g.straights[-1]
                if r.cut_a.s_fit and -min(r.cut_a.s_fit) > first.length + 1e-6:
                    self.issues.append(Issue("error", "COPE_IN_BEND",
                        "END A cut reaches into bend 1 - lengthen the first straight", tid))
                if r.cut_b.s_fit and -min(r.cut_b.s_fit) > last.length + 1e-6:
                    self.issues.append(Issue("error", "COPE_IN_BEND",
                        f"END B cut reaches into bend {len(g.bends)} - lengthen the last straight",
                        tid))
            for L in r.landings:
                for b in g.bends:
                    if b.stock_start - r.z_a - 1 < L["station"] < b.stock_end - r.z_a + 1:
                        self.issues.append(Issue("warning", "LANDING_ON_BEND",
                            f"{L['branch']} lands on bend {b.index} - bend-zone fit, check", tid))
            if r.blank_mm > self.project.settings.stock_length_mm - self.project.settings.end_trim_mm:
                self.issues.append(Issue("error", "STOCK_FIT",
                    f"blank {r.blank_mm:.0f} mm is longer than the stock length", tid))
            die_kinds = {lib.get(b.die_id).kind for b in g.bends}
            if len(die_kinds) > 1:
                self.issues.append(Issue("warning", "MIXED_DIES",
                    "tube mixes bender bends and mandrel elbows", tid))

    # ------------------------------------------------------------------
    def density(self, tid):
        return MATERIAL_DENSITY_G_CC.get(self.geoms[tid].tube.material, 7.85)


def detect_joints(geoms, tol):
    joints = {}
    for tid, g in geoms.items():
        for end in ("A", "B"):
            P = g.end_point(end)
            cands = []
            for hid, h in geoms.items():
                if hid == tid:
                    continue
                loc = h.locate(P)
                if loc["dist"] > tol:
                    # maybe P coincides with an end of h
                    pass
                at_end = None
                for he in ("A", "B"):
                    if (h.end_point(he) - P).norm() <= tol:
                        at_end = he
                if at_end:
                    cands.append((hid, at_end))
                elif loc["dist"] <= tol:
                    cands.append((hid, "interior"))
            joints[(tid, end)] = Joint(tid, end, cands)
    return joints


def assembly_order(geoms, joints, given, issues):
    ids = list(geoms.keys())
    if given:
        missing = [i for i in ids if i not in given]
        unknown = [i for i in given if i not in geoms]
        for u in unknown:
            issues.append(Issue("warning", "ORDER", f"assembly order names unknown tube {u}"))
        order = [i for i in given if i in geoms] + missing
        if missing:
            issues.append(Issue("info", "ORDER",
                                f"not in assembly order, appended: {', '.join(missing)}"))
        return order
    # auto: a tube whose end lands on the INTERIOR of another must come after it
    after = {i: set() for i in ids}
    for (tid, end), j in joints.items():
        for hid, how in j.candidates:
            if how == "interior":
                after[tid].add(hid)
    order, done = [], set()
    remaining = sorted(ids, key=_natural)
    while remaining:
        ready = [i for i in remaining if after[i] <= done]
        if not ready:
            i = remaining[0]
            issues.append(Issue("warning", "ORDER_CYCLE",
                                f"circular fit-up involving {i}; set the assembly order", i))
            ready = [i]
        # prefer tubes nobody lands on last; take the first ready
        nxt = ready[0]
        order.append(nxt)
        done.add(nxt)
        remaining.remove(nxt)
    return order


def _natural(s):
    import re
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]


def solve(project):
    return Solved(project)
