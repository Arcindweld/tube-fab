"""Bend die library, springback model and guided calibration.

A *die* describes one bending set-up (or one family of off-the-shelf mandrel
elbows).  Values flagged ``verified: false`` are generic starting points and
must be replaced with measurements of the real tooling before cutting stock.
"""
import json
import math
import os
from dataclasses import dataclass, field, asdict

from .units import mm

MATERIAL_DENSITY_G_CC = {
    "DOM 1020": 7.87, "DOM 1026": 7.87, "4130 chromoly": 7.85, "25CrMo4": 7.85,
    "T45": 7.85, "E235": 7.85, "HREW": 7.87, "304 stainless": 7.93,
    "316 stainless": 7.98, "6061 aluminium": 2.70, "Ti 6Al-4V": 4.43,
}


@dataclass
class Die:
    id: str
    name: str
    od_mm: float
    clr_nominal_mm: float
    kind: str = "bender"            # "bender" (rotary draw) | "mandrel" (bought elbows)
    wall_mm: float = 0.0            # tube spec the die/calibration was made with
    material: str = "DOM 1020"
    clr_released_mm: float = None   # measured CLR after release (calibration)
    max_angle_deg: float = 180.0
    clamp_len_mm: float = 76.2      # straight needed under the clamp block (grip)
    min_tail_mm: float = 0.0        # straight needed on the trailing side
    min_between_mm: float = None    # min straight between bends (default = clamp length)
    springback_points: list = field(default_factory=list)   # [[dial_deg, measured_deg], ...]
    consumption_k: float = 1.0      # stock consumed by an arc = k * R_released * theta
    rotation_offset_deg: float = 0.0  # signed correction added to every rotation
    start_mark_offset_mm: float = 0.0  # die tangent line -> the mark you line up to
    elbow_leg_mm: float = 0.0       # mandrel elbows: straight leg either side of the arc
    verified: bool = False
    notes: str = ""

    # --- derived values -------------------------------------------------
    @property
    def clr_mm(self):
        """CLR used for geometry: calibrated (released) if known, else nominal."""
        return self.clr_released_mm or self.clr_nominal_mm

    @property
    def min_between(self):
        return self.min_between_mm if self.min_between_mm is not None else self.clamp_len_mm

    def springback_fit(self):
        """Return (a, b) with measured = a*dial + b."""
        pts = [(float(d), float(m)) for d, m in self.springback_points if d and m]
        if not pts:
            return 1.0, 0.0
        if len(pts) == 1:
            d, m = pts[0]
            return m / d, 0.0          # proportional springback from a single test
        n = len(pts)
        sx = sum(p[0] for p in pts); sy = sum(p[1] for p in pts)
        sxx = sum(p[0] ** 2 for p in pts); sxy = sum(p[0] * p[1] for p in pts)
        den = n * sxx - sx * sx
        if abs(den) < 1e-12:
            d = sx / n; m = sy / n
            return m / d, 0.0
        a = (n * sxy - sx * sy) / den
        b = (sy - a * sx) / n
        return a, b

    def set_angle_deg(self, target_deg):
        """Bender dial setting that releases to target_deg."""
        if self.kind != "bender":
            return target_deg
        a, b = self.springback_fit()
        return (target_deg - b) / a

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        known = {k: d[k] for k in Die.__dataclass_fields__ if k in d}
        return Die(**known)


def solve_calibration(blank_len_mm, released_clr_mm, measured_angle_deg,
                      leg1_to_apex_mm, leg2_to_apex_mm, dial_angle_deg=None):
    """Guided calibration from one test bend on a straight blank.

    Measure each leg from the sawn end to the *apex* (intersection of the two
    leg centrelines).  For a 90 deg bend on a flat table that is: end to the
    far outside face of the other leg, minus OD/2.

    Returns dict(consumption_k, consumed_arc_mm, nominal_arc_mm, springback_point).
    """
    th = math.radians(measured_angle_deg)
    T = released_clr_mm * math.tan(th / 2.0)
    consumed = blank_len_mm - (leg1_to_apex_mm - T) - (leg2_to_apex_mm - T)
    nominal = released_clr_mm * th
    if consumed <= 0:
        raise ValueError("measurements are inconsistent (consumed arc <= 0)")
    out = {
        "consumption_k": consumed / nominal,
        "consumed_arc_mm": consumed,
        "nominal_arc_mm": nominal,
        "tangent_mm": T,
        "springback_point": None,
    }
    if dial_angle_deg:
        out["springback_point"] = [float(dial_angle_deg), float(measured_angle_deg)]
    return out


# ---------------------------------------------------------------------------
# Library persistence
# ---------------------------------------------------------------------------

def _d(id_, name, od_in, clr_in, wall_in, clamp_in, **kw):
    return Die(id=id_, name=name, od_mm=mm(od_in), clr_nominal_mm=mm(clr_in),
               wall_mm=mm(wall_in), clamp_len_mm=mm(clamp_in), **kw)


def default_dies():
    """Generic starting library.  NOT measured tooling - verify before use."""
    note = "Generic starting values (assumed). Measure your die and calibrate."
    dies = [
        _d("rd-1.000x3.5", '1.000" OD x 3.5" CLR', 1.0, 3.5, 0.095, 2.5, notes=note),
        _d("rd-1.250x4.5", '1.250" OD x 4.5" CLR', 1.25, 4.5, 0.095, 3.0, notes=note),
        _d("rd-1.500x4.5", '1.500" OD x 4.5" CLR', 1.5, 4.5, 0.120, 3.0, notes=note),
        _d("rd-1.500x5.5", '1.500" OD x 5.5" CLR', 1.5, 5.5, 0.120, 3.0, notes=note),
        _d("rd-1.500x6.0", '1.500" OD x 6.0" CLR', 1.5, 6.0, 0.120, 3.0, notes=note),
        _d("rd-1.625x5.5", '1.625" OD x 5.5" CLR', 1.625, 5.5, 0.120, 3.0, notes=note),
        _d("rd-1.750x5.5", '1.750" OD x 5.5" CLR', 1.75, 5.5, 0.120, 3.5, notes=note),
        _d("rd-1.750x6.0", '1.750" OD x 6.0" CLR', 1.75, 6.0, 0.120, 3.5, notes=note),
        _d("rd-1.750x7.0", '1.750" OD x 7.0" CLR', 1.75, 7.0, 0.120, 3.5, notes=note),
        _d("rd-2.000x6.0", '2.000" OD x 6.0" CLR', 2.0, 6.0, 0.120, 4.0, notes=note),
        _d("rd-2.000x7.0", '2.000" OD x 7.0" CLR', 2.0, 7.0, 0.120, 4.0, notes=note),
        Die(id="rd-38x150", name="38 mm OD x 150 mm CLR", od_mm=38.0,
            clr_nominal_mm=150.0, wall_mm=2.5, clamp_len_mm=76.0,
            material="25CrMo4", notes=note),
        Die(id="rd-45x175", name="45 mm OD x 175 mm CLR", od_mm=45.0,
            clr_nominal_mm=175.0, wall_mm=2.5, clamp_len_mm=90.0,
            material="T45", notes=note),
        # Off-the-shelf mandrel elbows (supplier bends, welded in).  CLR/legs
        # vary by supplier (JMD, Stainless Bros, Vibrant, ...): enter theirs.
        _d("mb-1.500x2.25", 'Mandrel elbow 1.50" OD x 2.25" CLR (1.5D)', 1.5, 2.25,
           0.065, 0.0, kind="mandrel", material="304 stainless",
           elbow_leg_mm=mm(1.0), notes="Supplier elbow - enter the supplier's CLR and leg length."),
        _d("mb-1.750x2.625", 'Mandrel elbow 1.75" OD x 2.625" CLR (1.5D)', 1.75, 2.625,
           0.065, 0.0, kind="mandrel", material="304 stainless",
           elbow_leg_mm=mm(1.0), notes="Supplier elbow - enter the supplier's CLR and leg length."),
        _d("mb-2.000x3.0", 'Mandrel elbow 2.00" OD x 3.0" CLR (1.5D)', 2.0, 3.0,
           0.065, 0.0, kind="mandrel", material="304 stainless",
           elbow_leg_mm=mm(1.0), notes="Supplier elbow - enter the supplier's CLR and leg length."),
    ]
    return dies


class DieLibrary:
    def __init__(self, dies=None, default_id=None):
        self.dies = {d.id: d for d in (dies if dies is not None else default_dies())}
        self.default_id = default_id

    def get(self, die_id):
        if die_id not in self.dies:
            raise KeyError(f"die '{die_id}' is not in the library")
        return self.dies[die_id]

    def add(self, die):
        self.dies[die.id] = die

    def for_od(self, od_mm, tol=0.05):
        return [d for d in self.dies.values() if abs(d.od_mm - od_mm) <= tol]

    def to_json(self):
        return json.dumps({"default_id": self.default_id,
                           "dies": [d.to_dict() for d in self.dies.values()]}, indent=2)

    @staticmethod
    def from_json(text):
        data = json.loads(text)
        return DieLibrary([Die.from_dict(d) for d in data.get("dies", [])],
                          data.get("default_id"))

    def save(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(self.to_json())
        os.replace(tmp, path)

    @staticmethod
    def load(path):
        if not os.path.exists(path):
            return DieLibrary()
        with open(path, encoding="utf-8") as f:
            return DieLibrary.from_json(f.read())
