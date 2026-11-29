"""Configurable rotary (tube) post: one program per stock stick.

X = along the stick (0 at the stick end on the chuck side), rotary = around
it, either as an A axis in degrees or as a wrapped linear Y axis (distance at
the OD).  Cuts are radial (torch normal to the tube).

Operation order per part: marks (IDs, bend ticks, clamp refs, datum, saddle
outlines) -> wall features (cut/mark) -> slots -> END A -> END B, so the part
stays attached until its last cut.

GENERIC POST: confirm axis directions, zero, units, torch/marker codes,
feeds, pierce and kerf against your controller, then dry-run in air and on
scrap before cutting a real part.
"""
import math
from dataclasses import dataclass, asdict

from .units import inch
from . import marks as MK


@dataclass
class PostConfig:
    name: str = "Generic rotary A (Mach3/4, LinuxCNC)"
    units: str = "mm"               # "mm" | "in" (machine output units)
    rotary: str = "A"               # "A" (degrees) | "Y" (wrapped distance at OD)
    rotary_sign: int = 1            # flip if the chuck turns the other way
    feed: float = 2000.0            # cut feed, units/min
    mark_feed: float = 4000.0
    plunge_feed: float = 500.0
    rapid_feed: float = 10000.0     # used only for the cycle-time estimate
    inverse_time: bool = False      # G93 for combined linear+rotary moves
    torch_on: str = "M3"
    torch_off: str = "M5"
    pierce_delay_s: float = 0.5
    use_z: bool = True
    z_safe: float = 10.0
    z_pierce: float = 3.8
    z_cut: float = 1.5
    kerf: float = 1.5               # mm, compensated toward the waste side
    lead_in: float = 3.0            # mm, axial into the waste
    segment_deg: float = 2.0        # max angular step
    program_end: str = "M30"
    cut_marks: bool = False         # write marking operations
    mark_on: str = "M7"
    mark_off: str = "M9"
    mark_ids: bool = True
    mark_outlines: bool = True
    mark_bends: bool = True
    mark_clamp: bool = True
    mark_datum: bool = True
    id_style: str = "single"        # "single" (mark) | "stencil" (cut through)
    id_scale: float = 1.0

    def to_dict(self):
        return asdict(self)


POSTS = {
    "Generic rotary A (Mach3/4, LinuxCNC)": dict(rotary="A", inverse_time=False),
    "Generic rotary A, inverse time (G93)": dict(rotary="A", inverse_time=True),
    "Wrapped Y axis (rotary as linear)": dict(rotary="Y"),
    "No Z axis (fixed torch height)": dict(rotary="A", use_z=False),
}


def preset(name, **over):
    cfg = PostConfig(name=name, **POSTS.get(name, {}))
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _f(v):
    return f"{v:.4f}".rstrip("0").rstrip(".")


class _Prog:
    def __init__(self, cfg, od_mm):
        self.c, self.r = cfg, od_mm / 2.0
        self.k = 1.0 if cfg.units == "mm" else 1 / 25.4
        self.lines = []
        self.last = (0.0, 0.0)
        self.time_s = 0.0
        self.pierces = 0
        self.cut_len = 0.0

    def emit(self, s):
        self.lines.append(s)

    def rot(self, theta):
        if self.c.rotary == "A":
            return f"A{_f(self.c.rotary_sign * math.degrees(theta))}"
        return f"Y{_f(self.c.rotary_sign * self.r * theta * self.k)}"

    def _dist(self, x, th):
        return math.hypot(x - self.last[0], (th - self.last[1]) * self.r)

    def move(self, x_mm, theta, rapid=False, feed=None):
        dist = self._dist(x_mm, theta)
        x = x_mm * self.k
        if rapid:
            self.emit(f"G0 X{_f(x)} {self.rot(theta)}")
            self.time_s += dist * self.k / self.c.rapid_feed * 60
        else:
            f = feed or self.c.feed
            if self.c.inverse_time:
                self.emit(f"G1 X{_f(x)} {self.rot(theta)} F{_f(f / max(dist * self.k, 1e-6))}")
            else:
                self.emit(f"G1 X{_f(x)} {self.rot(theta)} F{_f(f)}")
            self.time_s += dist * self.k / f * 60
            self.cut_len += dist
        self.last = (x_mm, theta)

    def z(self, v):
        if not self.c.use_z:
            return
        if v == self.c.z_safe:
            self.emit(f"G0 Z{_f(v * self.k)}")
        else:
            f = 60.0 if self.c.inverse_time else self.c.plunge_feed
            self.emit(f"G1 Z{_f(v * self.k)} F{_f(f)}")

    def start(self, x, th, on, delay=True):
        self.move(x, th, rapid=True)
        self.z(self.c.z_pierce)
        self.emit(on)
        if delay and self.c.pierce_delay_s:
            self.emit(f"G4 P{_f(self.c.pierce_delay_s)}")
            self.time_s += self.c.pierce_delay_s
        self.pierces += 1
        self.z(self.c.z_cut)

    def stop(self, off):
        self.emit(off)
        self.z(self.c.z_safe)


def _resample(pts, max_step):
    """pts [(theta, x)] -> [(x, theta)] sorted by theta, thinned to max_step."""
    pts = sorted(pts)
    out, last = [], None
    for th, x in pts:
        if last is None or th - last >= max_step - 1e-12:
            out.append((x, th)); last = th
    return out


def _end_loop(prog, pts, cfg, waste_dir):
    off = waste_dir * cfg.kerf / 2.0
    p = [(x + off, th) for x, th in pts]
    x0, t0 = p[0]
    prog.start(x0 + waste_dir * cfg.lead_in, t0, cfg.torch_on)
    prog.move(x0, t0)
    for x, th in p[1:]:
        prog.move(x, th)
    prog.move(x0, t0 + 2 * math.pi)
    prog.stop(cfg.torch_off)


def _poly(prog, pts, on, off, feed=None, close=False):
    if len(pts) < 2:
        return
    x0, t0 = pts[0]
    prog.start(x0, t0, on, delay=(on == prog.c.torch_on))
    for x, th in pts[1:] + ([pts[0]] if close else []):
        prog.move(x, th, feed=feed)
    prog.stop(off)


def stick_program(sol, stick, cfg, stick_no=1):
    first = sol.results[stick.parts[0][0]].tube
    prog = _Prog(cfg, first.od_mm)
    u = "G21" if cfg.units == "mm" else "G20"
    prog.emit(f"( TubeFab rotary program - stick {stick_no} )")
    prog.emit(f"( stock {inch(stick.spec[0]):.3f} in OD x {inch(stick.spec[1]):.3f} in wall "
              f"{stick.spec[2]}, length {stick.length_mm:.1f} mm / {inch(stick.length_mm):.3f} in )")
    prog.emit(f"( post: {cfg.name} - GENERIC: verify on scrap before use )")
    prog.emit("( X0 = stick end at the chuck side, rotary 0 = part T0 scribe line )")
    prog.emit("( G4 P = seconds - check your controller; A-only moves at F are deg/min in G94 )")
    prog.emit(f"{u} G90 G17 G40 G49 G80" + (" G93" if cfg.inverse_time else " G94"))
    prog.z(cfg.z_safe)
    step = math.radians(cfg.segment_deg)
    for tid, start, L in stick.parts:
        r = sol.results[tid]
        g = r.geom
        prog.emit(f"( part {tid}: {L:.2f} mm / {inch(L):.3f} in from X{start:.2f} mm )")
        dev = MK.developed_marks(r)
        if cfg.cut_marks:
            for layer, on in (("datum", cfg.mark_datum), ("bend", cfg.mark_bends),
                              ("clamp", cfg.mark_clamp), ("outline", cfg.mark_outlines)):
                if not on:
                    continue
                for pl in dev[layer]:
                    prog.emit(f"( {tid} mark: {layer} )")
                    _poly(prog, [(start + s, t) for s, t in pl], cfg.mark_on, cfg.mark_off,
                          cfg.mark_feed)
            if cfg.mark_ids and cfg.id_style == "single":
                prog.emit(f"( {tid} mark: ID )")
                for pl in MK.id_text_strokes(r, scale=cfg.id_scale):
                    _poly(prog, [(start + s, t) for s, t in pl], cfg.mark_on, cfg.mark_off,
                          cfg.mark_feed)
        if cfg.mark_ids and cfg.id_style == "stencil":
            prog.emit(f"( {tid} ID stencil - cut through )")
            for pl in MK.id_text_strokes(r, scale=cfg.id_scale, style="stencil"):
                _poly(prog, [(start + s, t) for s, t in pl], cfg.torch_on, cfg.torch_off)
        for f in g.tube.features or []:
            mode = f.get("mode", "cut")
            if mode == "skip":
                continue
            prog.emit(f"( {tid} wall feature {f.get('id', '')} - {mode} )")
            pts = [(start + s, t) for s, t in f["loop"]]
            if mode == "cut":
                _poly(prog, pts, cfg.torch_on, cfg.torch_off, close=True)
            else:
                _poly(prog, pts, cfg.mark_on, cfg.mark_off, cfg.mark_feed, close=True)
        for L_ in r.landings:
            for slot in L_.get("slots", []):
                prog.emit(f"( {tid} slot for {L_['branch']} - cut inside, kerf NOT compensated )")
                _poly(prog, [(start + s, t) for s, t in slot], cfg.torch_on, cfg.torch_off,
                      close=True)
        for cut, wd in ((r.cut_a, -1), (r.cut_b, +1)):
            if cut.end == "A":
                st = [(th, start + (-s - r.z_a)) for th, s in zip(cut.thetas, cut.s_fit)]
            else:
                st = [(th, start + (g.stock_length + s - r.z_a)) for th, s in zip(cut.thetas, cut.s_fit)]
            prog.emit(f"( {tid} END {cut.end} {cut.kind} )")
            _end_loop(prog, _resample(st, step), cfg, wd)
    prog.emit(f"( estimate: {prog.time_s / 60:.1f} min, {prog.pierces} starts, "
              f"{prog.cut_len / 1000:.2f} m of path )")
    prog.emit(cfg.program_end)
    return "\n".join(prog.lines) + "\n", {"minutes": prog.time_s / 60, "starts": prog.pierces,
                                          "path_m": prog.cut_len / 1000}
