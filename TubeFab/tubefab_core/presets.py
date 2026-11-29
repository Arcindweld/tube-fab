"""Tube size presets (OD x wall) and material specs.

Sizes are common cage/chassis stock in inch and metric series.  Materials
cover the common cage specs; densities feed the weight calculations.
"""
from .units import mm

INCH_SIZES = [(1.0, 0.065), (1.0, 0.083), (1.0, 0.095), (1.0, 0.120),
              (1.25, 0.065), (1.25, 0.083), (1.25, 0.095), (1.25, 0.120),
              (1.375, 0.095), (1.5, 0.065), (1.5, 0.083), (1.5, 0.095), (1.5, 0.120),
              (1.5, 0.134), (1.625, 0.095), (1.625, 0.120), (1.75, 0.083), (1.75, 0.095),
              (1.75, 0.120), (1.75, 0.134), (2.0, 0.095), (2.0, 0.120), (2.0, 0.134),
              (2.0, 0.188)]
METRIC_SIZES = [(25.0, 2.0), (30.0, 2.0), (35.0, 2.0), (38.0, 2.5), (40.0, 2.0),
                (42.4, 2.6), (45.0, 2.5), (50.0, 2.5)]


def presets():
    """[(label, od_mm, wall_mm)] - 32 presets."""
    out = [(f'{od:.3f}" x {w:.3f}"', mm(od), mm(w)) for od, w in INCH_SIZES]
    out += [(f"{od:g} x {w:g} mm", od, w) for od, w in METRIC_SIZES]
    return out


MATERIALS = {
    # name: (density g/cc, note)
    "DOM 1020": (7.87, "ASTM A513 Type 5"),
    "DOM 1026": (7.87, "ASTM A513 Type 5"),
    "HREW 1020": (7.87, "ASTM A513 Type 1"),
    "CREW 1020": (7.87, "ASTM A513 Type 2"),
    "4130 chromoly": (7.85, "AISI 4130 N"),
    "25CrMo4": (7.85, "EN 10297 / FIA cage"),
    "Docol R8": (7.85, "SSAB Docol R8 (EN 10305-1)"),
    "CDS 1026 seamless": (7.87, "cold drawn seamless (ASTM A519)"),
    "T45": (7.85, "BS T45"),
    "E235": (7.85, "EN 10305"),
    "E355": (7.85, "EN 10305"),
    "S355": (7.85, "EN 10210"),
    "304 stainless": (7.93, ""),
    "316 stainless": (7.98, ""),
    "321 stainless": (7.92, ""),
    "6061-T6 aluminium": (2.70, ""),
    "6063 aluminium": (2.69, ""),
    "Ti 6Al-4V": (4.43, ""),
    "Ti grade 2": (4.51, ""),
}


def density(material):
    return MATERIALS.get(material, (7.85, ""))[0]


def material_size_choices():
    """Material + size combinations for the die editor (one list)."""
    out = []
    for name in MATERIALS:
        for label, od, w in presets():
            out.append((f"{name} {label}", name, od, w))
    return out
