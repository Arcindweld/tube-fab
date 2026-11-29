"""Six-point test cage (inches, Z up, +Y forward, driver on the left / -X).

Main hoop at Y=0, a front hoop following the A-pillars, two roof rails, a roof
bar, backstays from the top of the hoop legs, a main hoop diagonal, a harness
bar, two door bars per side and a dash bar.  Used by the rulebook tests.
"""
from tubefab_core.dies import DieLibrary, default_dies
from tubefab_core.tube import Tube
from tubefab_core.project import Project, Settings
from tubefab_core.units import mm


def P(x, y, z):
    return (mm(x), mm(y), mm(z))


def cage_project(material="DOM 1020", big=(1.75, 0.120), small=(1.5, 0.120), roles=None, **rules):
    lib = DieLibrary(default_dies())
    B, S = (mm(big[0]), mm(big[1])), (mm(small[0]), mm(small[1]))
    die_b = f"rd-{big[0]:.3f}x6.0"
    die_s = f"rd-{small[0]:.3f}x6.0" if small[0] in (1.5, 1.75, 2.0) else ""
    T = [
        Tube("MH", [P(-24, 0, 0), P(-24, 0, 44), P(24, 0, 44), P(24, 0, 0)], *B, die_ids=[die_b],
             material=material, name="Main hoop"),
        Tube("FH", [P(-23, 44, 0), P(-23, 44, 20), P(-21, 12, 44), P(21, 12, 44), P(23, 44, 20),
                    P(23, 44, 0)], *S, die_ids=[die_s] if die_s else [], material=material, name="Front hoop"),
        Tube("LL", [P(-14, 0, 44), P(-14, 12, 44)], *S, material=material, name="Roof rail L"),
        Tube("LR", [P(14, 0, 44), P(14, 12, 44)], *S, material=material, name="Roof rail R"),
        Tube("RB", [P(-14, 0, 44), P(14, 12, 44)], *S, material=material, name="Roof bar"),
        Tube("BL", [P(-24, 0, 37), P(-24, -33, 0)], *S, material=material, name="Backstay L"),
        Tube("BR", [P(24, 0, 37), P(24, -33, 0)], *S, material=material, name="Backstay R"),
        Tube("DG", [P(-24, 0, 36), P(24, 0, 3)], *S, material=material, name="Main diagonal"),
        Tube("HB", [P(-24, 0, 26), P(24, 0, 26)], *S, material=material, name="Harness bar"),
        Tube("D1L", [P(-24, 0, 6), P(-23, 44, 6)], *S, material=material, name="Door bar L low"),
        Tube("D2L", [P(-24, 0, 13), P(-23, 44, 13)], *S, material=material, name="Door bar L high"),
        Tube("D1R", [P(24, 0, 6), P(23, 44, 6)], *S, material=material, name="Door bar R low"),
        Tube("D2R", [P(24, 0, 13), P(23, 44, 13)], *S, material=material, name="Door bar R high"),
        Tube("DB", [P(-23, 44, 16.5), P(23, 44, 16.5)], *S, material=material, name="Dash bar"),
    ]
    for t in T:
        if roles and t.id in roles:
            t.role = roles[t.id]
    r = {"pack": "fia-253-8-2020", "weight_lb": 2600, "homologation_year": 2026, "route": "custom",
         "up": [0, 0, 1], "forward": [0, 1, 0], "driver_side": "left",
         "helmets": [{"center": list(P(-12, 6, 36)), "radius_mm": 150.0}],
         "shoulder_point": list(P(-12, 4, 25)),
         "door": {"sill_h_mm": mm(4), "top_h_mm": mm(40)},
         "plates": {"method": "welded", "thickness_mm": 3.0, "area_cm2": 130.0, "min_side_mm": 100.0,
                    "max_side_mm": 130.0}}
    r.update(rules)
    return Project(tubes=T, lib=lib, settings=Settings(job_name="Test cage"), rules=r)


EXPECTED_ROLES = {"MH": "main_hoop", "FH": "front_hoop", "LL": "longitudinal", "LR": "longitudinal",
                  "RB": "roof_bar", "BL": "backstay", "BR": "backstay", "DG": "main_diagonal",
                  "HB": "harness_bar", "D1L": "door_bar", "D2L": "door_bar", "D1R": "door_bar",
                  "D2R": "door_bar", "DB": "dash_bar"}
