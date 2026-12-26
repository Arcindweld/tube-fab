"""Section properties for the load check: area, second moments about principal axes,
torsion constant and section moduli.  mm, mm2, mm4, mm3.

Tube corners use the same outside radius as the model (profiles.Profile.r_out).
Torsion: round tube exact, closed rectangular tube by Bredt's thin-wall formula,
open shapes as sum(b t^3 / 3).  Shear centre offsets of angles and channels are
not modelled.
"""
import math
from dataclasses import dataclass


@dataclass
class SectionProps:
    A: float
    Iy: float            # about local y (resists deflection along local z)
    Iz: float            # about local z (resists deflection along local y)
    J: float
    Sy: float            # Iy / furthest fibre along z
    Sz: float
    theta: float         # principal axes: local y = u turned by theta about the member axis
    torsion_c: float     # tau = T * torsion_c (1/mm3)
    round: bool = False


def _rounded_rect(w, h, r, n=12):
    if r <= 1e-9:
        return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    pts = []
    for cx, cy, a0 in ((w / 2 - r, -h / 2 + r, -90), (w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                       (-w / 2 + r, -h / 2 + r, 180)):
        for k in range(n + 1):
            t = math.radians(a0 + 90 * k / n)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return pts


def _poly(pts):
    """(A, Sx, Sy, Ixx, Iyy, Ixy) about the origin for a counter-clockwise polygon."""
    A = Sx = Sy = Ixx = Iyy = Ixy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        c = x0 * y1 - x1 * y0
        A += c / 2
        Sx += (y0 + y1) * c / 6          # first moment about x axis = int y dA
        Sy += (x0 + x1) * c / 6
        Ixx += (y0 * y0 + y0 * y1 + y1 * y1) * c / 12
        Iyy += (x0 * x0 + x0 * x1 + x1 * x1) * c / 12
        Ixy += (x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * c / 24
    return A, Sx, Sy, Ixx, Iyy, Ixy


def _ccw(pts):
    a = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    return pts if a > 0 else pts[::-1]


def props(p):
    if p.kind == "round":
        ro, ri = p.w / 2, (p.w / 2 - p.t if p.t else 0.0)
        A = math.pi * (ro ** 2 - ri ** 2)
        I = math.pi / 4 * (ro ** 4 - ri ** 4)
        return SectionProps(A, I, I, 2 * I, I / ro, I / ro, 0.0, ro / (2 * I), True)
    if p.kind == "rect":
        outer = [_rounded_rect(p.w, p.h, p.r_out)]
        holes = [_rounded_rect(p.w - 2 * p.t, p.h - 2 * p.t, p.r_in)] if p.t else []
    else:
        outer, holes = [p.vertices()], []
    tot = [0.0] * 6
    for loop, sign in [(l, 1) for l in outer] + [(l, -1) for l in holes]:
        for k, v in enumerate(_poly(_ccw(list(loop)))):
            tot[k] += sign * v
    A, Sx, Sy, Ixx, Iyy, Ixy = tot
    cx, cy = Sy / A, Sx / A
    Ixx -= A * cy * cy; Iyy -= A * cx * cx; Ixy -= A * cx * cy
    # principal axes (theta from u toward v)
    th = 0.5 * math.atan2(2 * Ixy, Iyy - Ixx) if abs(Ixy) > 1e-6 * (Ixx + Iyy) else 0.0
    c, s = math.cos(th), math.sin(th)
    # local y = (c, s), local z = (-s, c) in section (u, v) coordinates
    Iz = Iyy * c * c + Ixx * s * s + 2 * Ixy * s * c      # int (y_local)^2 dA
    Iy = Iyy * s * s + Ixx * c * c - 2 * Ixy * s * c      # int (z_local)^2 dA
    vs = [((x - cx) * c + (y - cy) * s, -(x - cx) * s + (y - cy) * c) for x, y in outer[0]]
    ymax, zmax = max(abs(a) for a, _ in vs), max(abs(b) for _, b in vs)
    if p.kind == "rect" and p.t:
        wm, hm = p.w - p.t, p.h - p.t
        Am = wm * hm - (4 - math.pi) * max(0.0, p.r_out - p.t / 2) ** 2
        per = 2 * (wm + hm) - (8 - 2 * math.pi) * max(0.0, p.r_out - p.t / 2)
        J = 4 * Am * Am * p.t / per
        tc = 1 / (2 * Am * p.t)
    else:
        if p.kind in ("rect", "flat"):
            a, b = max(p.w, p.h), min(p.w, p.h)
            beta = 1 / 3 - 0.21 * b / a * (1 - (b / a) ** 4 / 12)       # Roark, solid rectangle
            J = beta * a * b ** 3
            tc = 1 / (J / b)
        else:
            plates = {"angle": [(p.w, p.t), (p.h - p.t, p.t)],
                      "channel": [(p.w, p.tf), (p.w, p.tf), (p.h - 2 * p.tf, p.t)],
                      "ibeam": [(p.w, p.tf), (p.w, p.tf), (p.h - 2 * p.tf, p.t)]}[p.kind]
            J = sum(b * t ** 3 / 3 for b, t in plates)
            tc = max(t for _, t in plates) / J
    return SectionProps(A, Iy, Iz, J, Iy / zmax, Iz / ymax, th, tc)
