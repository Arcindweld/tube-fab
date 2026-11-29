"""Generic configurable rotary (tube) post: one program per stock stick.

X = along the stick (0 at the stick end in the chuck side), rotary = around
it, either as an A axis in degrees or as a wrapped linear Y axis (distance at
the OD).  The cut is radial (torch normal to the tube).

THIS IS A GENERIC POST.  Confirm axis directions, zero, units, torch codes,
feeds, pierce and kerf against your controller and dry-run in air / on scrap
before cutting a real part.
"""
import math
from dataclasses import dataclass

from .units import inch


@dataclass
class PostConfig:
    name: str = "Generic rotary (Mach3/4 / LinuxCNC style)"
    units: str = "mm"               # "mm" | "in" (machine output units)
    rotary: str = "A"               # "A" (degrees) | "Y" (wrapped distance at OD)
    rotary_sign: int = 1            # flip if the chuck turns the other way
    feed: float = 2000.0            # units/min
    plunge_feed: float = 500.0      # units/min for Z moves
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
    cut_marks: bool = False
    mark_on: str = "M7"
    mark_off: str = "M9"


def _f(v):
    return f"{v:.4f}".rstrip("0").rstrip(".")


class _Prog:
    def __init__(self, cfg, od_mm):
        self.c, self.r = cfg, od_mm / 2.0
        self.k = 1.0 if cfg.units == "mm" else 1 / 25.4
        self.lines = []
        self.last = None

    def emit(self, s):
        self.lines.append(s)

    def rot(self, theta):
        if self.c.rotary == "A":
            return f"A{_f(self.c.rotary_sign * math.degrees(theta))}"
        return f"Y{_f(self.c.rotary_sign * self.r * theta * self.k)}"

    def move(self, x_mm, theta, rapid=False):
        x = x_mm * self.k
        if rapid:
            self.emit(f"G0 X{_f(x)} {self.rot(theta)}")
        else:
            if self.c.inverse_time and self.last is not None:
                dx = abs(x_mm - self.last[0]); da = abs(theta - self.last[1]) * self.r
                dist = math.hypot(dx, da) * self.k
                f = self.c.feed / max(dist, 1e-6)
                self.emit(f"G1 X{_f(x)} {self.rot(theta)} F{_f(f)}")
            else:
                self.emit(f"G1 X{_f(x)} {self.rot(theta)} F{_f(self.c.feed)}")
        self.last = (x_mm, theta)

    def z(self, v):
        if self.c.use_z:
            if v == self.c.z_safe:
                self.emit(f"G0 Z{_f(v * self.k)}")
            else:
                f = 60.0 if self.c.inverse_time else self.c.plunge_feed   # G93: 1 s move
                self.emit(f"G1 Z{_f(v * self.k)} F{_f(f)}")


def _loop(prog, pts, cfg, waste_dir):
    """pts: [(x_mm, theta)] closed loop in theta order; waste_dir +1/-1 in X."""
    off = waste_dir * cfg.kerf / 2.0
    p = [(x + off, th) for x, th in pts]
    x0, t0 = p[0]
    prog.move(x0 + waste_dir * cfg.lead_in, t0, rapid=True)
    if cfg.use_z:
        prog.z(cfg.z_pierce)
    prog.emit(cfg.torch_on)
    if cfg.pierce_delay_s:
        prog.emit(f"G4 P{_f(cfg.pierce_delay_s)}")
    if cfg.use_z:
        prog.z(cfg.z_cut)
    prog.move(x0, t0)
    for x, th in p[1:]:
        prog.move(x, th)
    prog.move(x0, t0 + 2 * math.pi)        # close the loop going round once
    prog.emit(cfg.torch_off)
    if cfg.use_z:
        prog.z(cfg.z_safe)


def _resample(cut_pts, max_step):
    """cut_pts: [(theta, x)] sorted by theta over 0..2pi; reduce/merge to steps."""
    cut_pts = sorted(cut_pts)
    out, last = [], None
    for th, x in cut_pts:
        if last is None or th - last >= max_step - 1e-12:
            out.append((x, th)); last = th
    return out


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
    if cfg.use_z:
        prog.z(cfg.z_safe)
    step = math.radians(cfg.segment_deg)
    for tid, start, L in stick.parts:
        r = sol.results[tid]
        g = r.geom
        prog.emit(f"( part {tid}: {L:.2f} mm / {inch(L):.3f} in from X{start:.2f} mm )")
        # end A (waste toward -X), end B (waste toward +X)
        for cut, wd in ((r.cut_a, -1), (r.cut_b, +1)):
            if cut.end == "A":
                st = [(th, start + (-s - r.z_a)) for th, s in zip(cut.thetas, cut.s_fit)]
            else:
                st = [(th, start + (g.stock_length + s - r.z_a)) for th, s in zip(cut.thetas, cut.s_fit)]
            prog.emit(f"( {tid} END {cut.end} {cut.kind} )")
            _loop(prog, _resample(st, step), cfg, wd)
        for L_ in r.landings:
            for slot in L_.get("slots", []):
                prog.emit(f"( {tid} slot for {L_['branch']} - cut inside, kerf NOT compensated )")
                pts = [(start + stn, th) for stn, th in slot]
                x0, t0 = pts[0]
                prog.move(x0, t0, rapid=True)
                if cfg.use_z:
                    prog.z(cfg.z_pierce)
                prog.emit(cfg.torch_on)
                if cfg.pierce_delay_s:
                    prog.emit(f"G4 P{_f(cfg.pierce_delay_s)}")
                if cfg.use_z:
                    prog.z(cfg.z_cut)
                for x, th in pts[1:] + [pts[0]]:
                    prog.move(x, th)
                prog.emit(cfg.torch_off)
                if cfg.use_z:
                    prog.z(cfg.z_safe)
        if cfg.cut_marks:
            for m in r.marks:
                x = start + m["station"]
                prog.move(x, m["theta"] - math.radians(4), rapid=True)
                prog.emit(cfg.mark_on)
                prog.move(x, m["theta"] + math.radians(4))
                prog.emit(cfg.mark_off)
    prog.emit(cfg.program_end)
    return "\n".join(prog.lines) + "\n"
