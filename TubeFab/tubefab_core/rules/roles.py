"""Cage member roles and automatic tagging.

Rulebooks size and place members by what they do (main hoop, backstay,
door bar ...).  Each tube carries a role: the one the user set (Tube.role)
or, when blank, one guessed here from the geometry in the vehicle frame
(up / forward / right).  The guess is a starting point; the report marks
every auto-tagged member so it can be reviewed and overridden.
"""
import math

from ..vec import v3

ROLES = {
    "main_hoop": "Main hoop / main rollbar",
    "front_hoop": "Front hoop / front rollbar",
    "lateral_hoop": "Lateral (side) hoop",
    "lateral_half": "Lateral half rollbar (front leg + top rail)",
    "halo": "Halo / roof hoop",
    "a_pillar": "A-pillar / front down tube",
    "longitudinal": "Longitudinal top bar (roof rail)",
    "windscreen_pillar": "Windscreen pillar reinforcement",
    "backstay": "Backstay / rear brace",
    "main_diagonal": "Main hoop diagonal",
    "backstay_diagonal": "Backstay diagonal",
    "rear_transverse": "Rear transverse / backstay cross member",
    "harness_bar": "Harness bar / horizontal (seat) brace",
    "door_bar": "Door bar / side protection",
    "door_bar_vertical": "Door bar vertical connector",
    "roof_bar": "Roof reinforcement",
    "dash_bar": "Dash bar / front transverse member",
    "forward_brace": "Forward brace (open car)",
    "anti_intrusion": "Anti-intrusion (wheel) bar",
    "rocker_bar": "Rocker bar / sill bar",
    "seat_brace": "Seat back brace",
    "optional": "Optional / other",
}

HOOP_ROLES = ("main_hoop", "front_hoop", "lateral_hoop", "halo", "lateral_half")


class Frame:
    """Vehicle frame: up, forward, right (= forward x up)."""

    def __init__(self, up=(0, 0, 1), forward=(0, 1, 0), driver_side="left"):
        u = v3(up).unit()
        f = v3(forward)
        f = (f - u * f.dot(u)).unit()
        self.up, self.fwd = u, f
        self.right = f.cross(u).unit()
        self.driver_side = driver_side

    def h(self, p):
        return v3(p).dot(self.up)

    def f(self, p):
        return v3(p).dot(self.fwd)

    def r(self, p):
        return v3(p).dot(self.right)

    def side(self, p, r0=0.0):
        """'driver' / 'passenger' for a point, relative to cage centre r0."""
        left = self.r(p) < r0
        return "driver" if left == (self.driver_side == "left") else "passenger"


def sample_cl(g, step=8.0):
    """Points along the real centreline (straights and bend arcs)."""
    from ..vec import rotate
    pts = []
    for j, s in enumerate(g.straights):
        n = max(1, int(s.length / step))
        for i in range(n + 1):
            pts.append(s.p0 + s.d * (s.length * i / n))
        if j < len(g.bends):
            b = g.bends[j]
            k = max(2, int(b.arc_cl / step))
            v0 = b.t_start - b.center
            for i in range(1, k):
                pts.append(b.center + rotate(v0, b.normal, b.angle * i / k))
    return pts


def _plane_normal(pts):
    """Best-fit plane normal (smallest principal axis) by power iteration."""
    n = len(pts)
    c = v3((sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n))
    C = [[0.0] * 3 for _ in range(3)]
    for p in pts:
        d = v3(p) - c
        for i in range(3):
            for j in range(3):
                C[i][j] += d[i] * d[j]
    tr = C[0][0] + C[1][1] + C[2][2] + 1e-9
    # shift so the smallest eigenvalue becomes the largest
    M = [[(tr if i == j else 0.0) - C[i][j] for j in range(3)] for i in range(3)]
    v = v3((0.577, 0.577, 0.577))
    for _ in range(60):
        w = v3((sum(M[0][j] * v[j] for j in range(3)), sum(M[1][j] * v[j] for j in range(3)),
                sum(M[2][j] * v[j] for j in range(3))))
        if w.norm() < 1e-12:
            break
        v = w.unit()
    dev = max(abs((v3(p) - c).dot(v)) for p in pts)
    return v, c, dev


def hoop_info(g, fr):
    pts = sample_cl(g, 15.0)
    n, c, dev = _plane_normal(pts)
    return {"normal": n, "centre": c, "planar_dev": dev, "pts": pts}


def auto_roles(geoms, joints, fr, closed_ids=()):
    """Guess a role for every tube.  Returns {tube_id: role}."""
    if not geoms:
        return {}
    samples = {t: sample_cl(g, 20.0) for t, g in geoms.items()}
    allp = [p for s in samples.values() for p in s]
    hmin = min(fr.h(p) for p in allp)
    hmax = max(fr.h(p) for p in allp)
    H = max(hmax - hmin, 1.0)
    roles = {}
    hoops = []
    for tid, g in geoms.items():
        if not g.bends:
            continue
        pts = samples[tid]
        e_low = [fr.h(g.end_point(e)) - hmin < 0.3 * H for e in "AB"]
        top = max(fr.h(p) for p in pts) - hmin
        lowest = min(fr.h(p) for p in pts) - hmin
        info = hoop_info(g, fr)
        nrm = info["normal"]
        if g.tube.closed or lowest > 0.55 * H:
            if lowest > 0.55 * H:
                roles[tid] = "halo"
                continue
        if all(e_low) and top > 0.6 * H:
            span_f = max(fr.f(p) for p in pts) - min(fr.f(p) for p in pts)
            span_r = max(fr.r(p) for p in pts) - min(fr.r(p) for p in pts)
            if abs(nrm.dot(fr.fwd)) > 0.75 and info["planar_dev"] < 0.08 * H:
                hoops.append((tid, "T", sum(fr.f(p) for p in pts) / len(pts)))
            elif abs(nrm.dot(fr.right)) > 0.75 and info["planar_dev"] < 0.08 * H:
                roles[tid] = "lateral_hoop"
            elif span_r > span_f:
                hoops.append((tid, "T", sum(fr.f(p) for p in pts) / len(pts)))
            else:
                roles[tid] = "lateral_hoop"
        elif sum(e_low) == 1 and top > 0.6 * H:
            # front leg rising into a roof rail
            roles[tid] = "lateral_half"
    hoops.sort(key=lambda x: x[2])           # rearmost first
    main = None
    if hoops:
        main = hoops[0][0]
        roles[main] = "main_hoop"
        for tid, _, _ in hoops[1:]:
            roles[tid] = "front_hoop"
    # reference values from the main hoop (or the whole cage)
    if main:
        mp = samples[main]
        f_main = sum(fr.f(p) for p in mp) / len(mp)
        r0 = (max(fr.r(p) for p in mp) + min(fr.r(p) for p in mp)) / 2
        half_w = (max(fr.r(p) for p in mp) - min(fr.r(p) for p in mp)) / 2
    else:
        f_main = min(fr.f(p) for p in allp)
        r0 = sum(fr.r(p) for p in allp) / len(allp)
        half_w = (max(fr.r(p) for p in allp) - min(fr.r(p) for p in allp)) / 2
    half_w = max(half_w, 1.0)

    def lands_on(tid, role):
        out = []
        for e in "AB":
            j = joints.get((tid, e))
            if j:
                out += [h for h, _ in j.candidates if roles.get(h) == role]
        return out

    for tid, g in geoms.items():
        if tid in roles:
            continue
        a, b = g.end_point("A"), g.end_point("B")
        d = b - a
        L = d.norm()
        if L < 1e-6:
            roles[tid] = "optional"
            continue
        d = d / L
        du, df, dr = abs(d.dot(fr.up)), abs(d.dot(fr.fwd)), abs(d.dot(fr.right))
        mid = (a + b) * 0.5
        hm = fr.h(mid) - hmin
        fm = fr.f(mid) - f_main
        rm = abs(fr.r(mid) - r0)
        hi, lo = (a, b) if fr.h(a) >= fr.h(b) else (b, a)
        on_main = bool(lands_on(tid, "main_hoop"))
        if g.bends and len(g.bends) >= 1 and hm > 0.5 * H and fm > 0 and du > 0.3:
            roles[tid] = "a_pillar"
        elif on_main and df < 0.35 and du > 0.15 and dr > 0.15:
            roles[tid] = "main_diagonal"
        elif (fr.h(hi) - hmin > 0.55 * H and fr.f(lo) < fr.f(hi) - 80 and du > 0.25
              and fr.f(hi) - f_main < 150):
            roles[tid] = "backstay"
        elif hm > 0.8 * H and df > 0.8:
            roles[tid] = "longitudinal"
        elif hm > 0.8 * H:
            roles[tid] = "roof_bar"
        elif dr > 0.85 and abs(fm) < 150 and on_main:
            roles[tid] = "harness_bar"
        elif dr > 0.85 and fm < -80:
            roles[tid] = "rear_transverse"
        elif dr > 0.8 and fm > 400:
            roles[tid] = "dash_bar"
        elif rm > 0.6 * half_w and du < 0.6 and df > 0.5 and hm < 0.6 * H:
            roles[tid] = "door_bar"
        elif rm > 0.6 * half_w and du > 0.6 and hm < 0.6 * H and L < 0.6 * H:
            roles[tid] = "door_bar_vertical"
        elif fm > 0 and du > 0.4 and hm > 0.35 * H:
            roles[tid] = "windscreen_pillar"
        else:
            roles[tid] = "optional"
    # backstay-to-backstay diagonals (rear of the main hoop, both ends on backstays)
    for tid, g in geoms.items():
        if roles.get(tid) in ("optional", "rear_transverse"):
            if len(set(lands_on(tid, "backstay"))) >= 2:
                a, b = g.end_point("A"), g.end_point("B")
                if abs(fr.h(a) - fr.h(b)) > 0.15 * H:
                    roles[tid] = "backstay_diagonal"
    return roles


def assign(geoms, joints, fr, user_roles):
    """Merge user roles over the automatic guess.
    Returns (roles, auto_ids)."""
    auto = auto_roles(geoms, joints, fr)
    roles, auto_ids = {}, []
    for tid in geoms:
        r = (user_roles or {}).get(tid) or ""
        if r and r in ROLES:
            roles[tid] = r
        else:
            roles[tid] = auto.get(tid, "optional")
            auto_ids.append(tid)
    return roles, auto_ids
