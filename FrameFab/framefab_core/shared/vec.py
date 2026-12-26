# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""Small 3D vector helpers (stdlib only: Fusion's bundled Python has no numpy).

All core geometry is in millimetres and radians unless a name says otherwise.
"""
import math

EPS = 1e-9


class V3(tuple):
    __slots__ = ()

    def __new__(cls, x=0.0, y=0.0, z=0.0):
        return tuple.__new__(cls, (float(x), float(y), float(z)))

    x = property(lambda s: s[0])
    y = property(lambda s: s[1])
    z = property(lambda s: s[2])

    def __reduce__(self):            # copy / deepcopy / pickle
        return (V3, (self[0], self[1], self[2]))

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self                  # immutable

    def __add__(self, o):
        return V3(self[0] + o[0], self[1] + o[1], self[2] + o[2])

    def __sub__(self, o):
        return V3(self[0] - o[0], self[1] - o[1], self[2] - o[2])

    def __mul__(self, k):
        return V3(self[0] * k, self[1] * k, self[2] * k)

    __rmul__ = __mul__

    def __truediv__(self, k):
        return V3(self[0] / k, self[1] / k, self[2] / k)

    def __neg__(self):
        return V3(-self[0], -self[1], -self[2])

    def dot(self, o):
        return self[0] * o[0] + self[1] * o[1] + self[2] * o[2]

    def cross(self, o):
        return V3(self[1] * o[2] - self[2] * o[1],
                  self[2] * o[0] - self[0] * o[2],
                  self[0] * o[1] - self[1] * o[0])

    def norm(self):
        return math.sqrt(self.dot(self))

    def unit(self):
        n = self.norm()
        if n < EPS:
            raise ValueError("cannot normalise a zero-length vector")
        return self / n

    def as_list(self):
        return [self[0], self[1], self[2]]


def v3(p):
    return p if isinstance(p, V3) else V3(*p)


def angle_between(a, b):
    """Unsigned angle between two vectors, robust near 0 and pi."""
    a, b = v3(a), v3(b)
    return math.atan2(a.cross(b).norm(), a.dot(b))


def signed_angle(a, b, axis):
    """Signed angle from a to b about axis (right-hand rule), in (-pi, pi]."""
    a, b, axis = v3(a), v3(b), v3(axis).unit()
    return math.atan2(axis.dot(a.cross(b)), a.dot(b))


def rotate(v, axis, ang):
    """Rodrigues rotation of v about unit axis by ang (right-hand)."""
    v, k = v3(v), v3(axis).unit()
    c, s = math.cos(ang), math.sin(ang)
    return v * c + k.cross(v) * s + k * (k.dot(v) * (1 - c))


def perp_component(v, axis):
    v, k = v3(v), v3(axis).unit()
    return v - k * v.dot(k)


def any_perpendicular(axis, prefer=(0.0, 0.0, 1.0)):
    """Unit vector perpendicular to axis, as close as possible to `prefer`."""
    axis = v3(axis).unit()
    for cand in (prefer, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
        p = perp_component(cand, axis)
        if p.norm() > 1e-6:
            return p.unit()
    raise ValueError("degenerate axis")


def point_line_distance(p, a, d):
    """Distance from point p to the infinite line a + t*d (d need not be unit)."""
    d = v3(d).unit()
    return perp_component(v3(p) - v3(a), d).norm()


def closest_param_on_segment(p, a, b):
    """Return (t in [0,1], distance) of the closest point of segment ab to p."""
    a, b, p = v3(a), v3(b), v3(p)
    ab = b - a
    L2 = ab.dot(ab)
    if L2 < EPS:
        return 0.0, (p - a).norm()
    t = max(0.0, min(1.0, (p - a).dot(ab) / L2))
    return t, (p - (a + ab * t)).norm()
