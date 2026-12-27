# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""Unit conversion and dual-unit (inch + metric) formatting.

Every drawing and table this add-in writes shows inches AND millimetres.
"""
import math

MM_PER_IN = 25.4
LB_PER_KG = 2.2046226218


def mm(inches):
    return inches * MM_PER_IN


def inch(mm_value):
    return mm_value / MM_PER_IN


def fmt_len(mm_value, primary="in", in_dp=3, mm_dp=1):
    """'12.500 in (317.5 mm)' or '317.5 mm (12.500 in)'."""
    i = f"{inch(mm_value):.{in_dp}f} in"
    m = f"{mm_value:.{mm_dp}f} mm"
    return f"{i} ({m})" if primary == "in" else f"{m} ({i})"


def fmt_len_short(mm_value, primary="in", in_dp=3, mm_dp=1):
    """Compact form for table cells: '12.500 / 317.5'."""
    i = f"{inch(mm_value):.{in_dp}f}"
    m = f"{mm_value:.{mm_dp}f}"
    return f"{i} / {m}" if primary == "in" else f"{m} / {i}"


def fmt_deg(rad, dp=1):
    return f"{math.degrees(rad):.{dp}f}°"


def fmt_mass(kg, primary="in"):
    lb = kg * LB_PER_KG
    return f"{lb:.2f} lb ({kg:.2f} kg)" if primary == "in" else f"{kg:.2f} kg ({lb:.2f} lb)"
