"""Synthetic scanned cabin (mm, X right, Y forward, Z up): floor with a tunnel,
side walls with tumblehome, a crowned roof, raked windscreen, dash, firewall,
seats and a parcel shelf.  Points ~15 mm apart, like a thinned scan."""
import math


def wall_u(h):
    return 720.0 if h < 550 else 720.0 - (h - 550.0) * (110.0 / 600.0)


def roof_h(r, f):
    base = 1180.0 - 0.00012 * r * r
    if f <= 900:
        return base
    return base - (f - 900.0) * (380.0 / 600.0)          # windscreen rake


def cabin_points(step=15.0):
    pts = []

    def rng(a, b):
        n = max(1, int((b - a) / step))
        return [a + (b - a) * i / n for i in range(n + 1)]
    for f in rng(-1400, 1600):
        for r in rng(-720, 720):
            h = 200.0 if abs(r) < 130 else 0.0            # floor + tunnel
            pts.append((r, f, h))
            if f <= 1500:
                rh = roof_h(r, f)
                if rh > 0 and abs(r) <= wall_u(rh):
                    pts.append((r, f, rh))
        for h in rng(0, 1180):
            u = wall_u(h)
            if h <= roof_h(u, f) + 5:
                pts.append((-u, f, h)); pts.append((u, f, h))
    for r in rng(-720, 720):                                # rear wall, firewall, dash face
        for h in rng(0, 1180):
            if abs(r) <= wall_u(h):
                pts.append((r, -1400.0, h))
        for h in rng(0, 800):
            if abs(r) <= wall_u(h):
                pts.append((r, 1600.0, h))
        for h in rng(550, 800):
            pts.append((r, 1150.0, h))
        for f in rng(1150, 1600):
            pts.append((r, f, 800.0))
        for f in rng(-1400, -800):                          # parcel shelf
            pts.append((r, f, 880.0))
    for sgn in (-1, 1):                                     # seats
        for r in rng(200, 600):
            for h in rng(200, 1000):
                pts.append((sgn * r, 30.0, h))
            for f in rng(30, 550):
                pts.append((sgn * r, f, 300.0))
    return pts


MAIN_POINT = (-650.0, -150.0, 900.0)
HELMET = (-400.0, 200.0, 950.0)
SHOULDER = (-400.0, 150.0, 700.0)
